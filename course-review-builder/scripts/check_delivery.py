#!/usr/bin/env python3
"""Read back a candidate and verify its independent delivery evidence."""
import csv
from hashlib import sha256
from io import StringIO
from pathlib import Path
import re
import stat
import struct
import sys
import zlib

sys.dont_write_bytecode = True
from check_content import (InputProblem, Parser, Review, SHA, Snapshot, check_manifest, check_projection, encoded,
                           course_path, field, ids, load_authorized, nonempty, path_parts, pattern, resolve_task, verify_sources)
from patch_docx import (MAIN, W, children, normalized_tree, package_document, parse_xml, read_package, word)


BASE_GATES = {"Q02","Q04","Q05","Q06","Q09","Q10","Q11"}
VISUAL_CODES = {f"C{i:02d}" for i in range(1,19)}
SUPPORTED = {"docx","md","csv","txt","pdf"}
RENDER_KINDS = {"target_ui","target_export","target_print_pdf"}
STATUS = {"passed","failed","not_run","insufficient_evidence","not_applicable"}
BOOKMARK_QID = re.compile(r"q_[0-9a-f]{32}q?\Z")
MD_ANCHOR = re.compile(r"<!--\s*(q_[0-9a-f]{32})\s*-->")
SPACING = {"line","lineRule","before","after"}
MAX_BYTES = 256*1024*1024


def digest(data):
    return sha256(data).hexdigest()


def fail(status, code, location, message):
    raise InputProblem(status,code,location,message)


def args_for(argv):
    parser=Parser(description=__doc__)
    parser.add_argument("--course-root",required=True)
    task=parser.add_mutually_exclusive_group(required=True)
    task.add_argument("--task")
    task.add_argument("--task-stdin",action="store_true")
    target=parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--manifest")
    target.add_argument("--artifact")
    parser.add_argument("--expected")
    parser.add_argument("--baseline")
    parser.add_argument("--data")
    parser.add_argument("--layout-evidence")
    parser.add_argument("--report-out")
    return parser.parse_args(argv)


def read_authorized(root, relative, task):
    if path_parts(relative) is None:
        fail(1,"unsafe_path","cli","只接受授权课程根内相对路径")
    if relative not in task["read_paths"]:
        fail(1,"path_not_authorized",relative,"输入或证据不在获准读取清单")
    path=course_path(root,relative)
    if not path.is_file():
        fail(6,"input_unavailable",relative,"已登记的文件无法读取")
    if path.stat().st_size>MAX_BYTES:
        fail(5,"input_limit",relative,"文件超出只读核验大小范围")
    return path.read_bytes()


def sole(parent, tag, location):
    matches=children(parent,tag)
    if len(matches)>1:
        fail(5,"ambiguous_structure",location,"局部 OOXML 属性重复")
    return matches[0] if matches else None


def docx_paragraph(paragraph):
    chunks=[]
    for element in paragraph.getElementsByTagNameNS(W,"t"):
        chunks.append("".join(x.data for x in element.childNodes if x.nodeType in (3,4)))
    return "".join(chunks)


def png_dimensions(raw,loc):
    if len(raw)<45 or raw[:8]!=b"\x89PNG\r\n\x1a\n":
        fail(1,"invalid_page_image",loc,"实页证据须为有效 PNG")
    offset=8
    dimensions=None
    seen_data=False
    while offset+12<=len(raw):
        length,tag=struct.unpack_from(">I4s",raw,offset)
        end=offset+12+length
        if end>len(raw) or zlib.crc32(raw[offset+4:end-4])!=struct.unpack_from(">I",raw,end-4)[0]:
            break
        if offset==8 and tag==b"IHDR" and length==13:
            dimensions=struct.unpack_from(">II",raw,offset+8)
        if tag==b"IDAT" and length:
            seen_data=True
        if tag==b"IEND" and not length and dimensions and seen_data and end==len(raw):
            return dimensions
        offset=end
    fail(1,"invalid_page_image",loc,"PNG 部件损坏或缺少像素数据")


def pdf_envelope(raw,location):
    if not raw.startswith(b"%PDF-") or not raw.rstrip().endswith(b"%%EOF"):
        fail(1,"invalid_pdf",location,"PDF 缺少文件头或结束标记")


def actor_review(entry, artifact_sha):
    return (isinstance(entry,dict) and entry.get("file_sha256")==artifact_sha and
            nonempty(entry.get("reviewer")) and nonempty(entry.get("method")) and
            nonempty(entry.get("scope")) and nonempty(entry.get("time")))


class Delivery:
    def __init__(self,args,root,task,review):
        self.args=args
        self.root=root
        self.task=task
        self.r=review
        self.manifest=None
        self.expected={}
        self.doc=None
        self.parts=None
        self.text=""
        self.anchors={}
        self.bookmarks={}
        self.question_order=[]
        self.body_paragraphs=[]
        self.binding_ok=False
        self.workdir_writable=not task.get("read_only",True)

    def load(self,rel):
        return load_authorized(self.root,rel,self.task)

    def raw(self,rel):
        return read_authorized(self.root,rel,self.task)

    def issue(self,gate,code,loc,msg):
        self.r.issue(gate,code,loc,msg)

    def pending(self,gate,code,loc,msg):
        self.r.defer(gate,code,loc,msg)

    def linear_text(self,content):
        try:
            return content.decode("utf-8")
        except UnicodeError:
            fail(5,"unsupported_encoding",self.artifact,"首版文本需 UTF-8")

    def open(self):
        if self.args.expected:
            self.expected,_=self.load(self.args.expected)
            if not isinstance(self.expected,dict):
                fail(5,"expected_shape",self.args.expected,"独立期望须为 JSON 对象")
        self.artifact=self.args.artifact
        if self.args.manifest:
            self.manifest,_=self.load(self.args.manifest)
            m=self.manifest
            if not self.r.record(m,self.args.manifest,"Q11",
                    ("artifact_id","artifact_rev","course_id","task_id","mode","base_artifact_rev","snapshot",
                     "answer_policy","reads","file"),
                    ("block_anchors","gates","layout_ref","expected_qids","protection_map","config_sha256",
                     "rules_sha256","content_sha256","answer_tracks","source_versions","object_versions",
                     "previous_rev","scope_selector")):
                fail(1,"manifest_shape",self.args.manifest,"需要一份具体成品清单")
            if m["course_id"]!=self.task["course_id"] or not all(nonempty(m[k]) for k in ("artifact_id","artifact_rev")):
                fail(1,"manifest_identity",self.args.manifest,"清单与课程或版本身份不符")
            self.artifact=field(m["file"],"path")
        raw=self.raw(self.artifact)
        self.artifact_sha=digest(raw)
        fmt=Path(self.artifact).suffix.lower().lstrip(".")
        if fmt not in SUPPORTED:
            fail(5,"unsupported_format",self.artifact,"仅支持限定 DOCX、UTF-8 文本、Markdown、CSV 及有附带读取证据的 PDF")
        self.format=fmt
        self.r.findings["artifact"]={"path":self.artifact,"sha256":self.artifact_sha,"format":fmt}
        if self.manifest is not None:
            info=self.manifest["file"]
            if info.get("sha256")!=self.artifact_sha or info.get("format")!=fmt:
                fail(1,"artifact_digest_or_format",self.artifact,"清单格式或摘要不符")
            if self.expected and any(self.expected.get(k)!=self.manifest[k] for k in ("artifact_id","artifact_rev")):
                fail(1,"expected_identity",self.args.expected,"独立期望与成品身份不一致")
            self.binding_ok=True
            self.r.mark("Q11")
        elif "Q11" in self.r.required:
            self.pending("Q11","unregistered","artifact","无清单，只报告有限核查")
        if fmt=="docx":
            self.parts=read_package(raw,self.artifact)
            self.doc=package_document(self.parts,self.artifact)
            self.r.findings["package_members"]={k:digest(v) for k,v in self.parts.items()}
            self.read_docx()
        elif fmt=="pdf":
            pdf_envelope(raw,self.artifact)
            self.pending("Q09","pdf_parser_evidence_pending",self.artifact,"需摘要绑定的宿主解析证据")
            return
        else:
            self.text=self.linear_text(raw)
            if not self.text.strip() or "\x00" in self.text:
                fail(1,"empty_text",self.artifact,"文档无可核文本或含二进制字符")
            if fmt=="md":
                matches=list(MD_ANCHOR.finditer(self.text))
                for i,m in enumerate(matches):
                    end=matches[i+1].start() if i+1<len(matches) else len(self.text)
                    self.add_anchor(m.group(1),self.text[m.end():end])
            if fmt=="csv":
                self.read_csv()
        self.r.mark("Q09")

    def add_anchor(self,key,value):
        if key in self.anchors:
            self.issue("Q02","duplicate_question_anchor",self.artifact,"同一个输出题目锚点重复")
        self.anchors[key]=value
        self.question_order.append(key)

    def read_csv(self):
        try:
            reader=csv.DictReader(StringIO(self.text),strict=True)
            if not reader.fieldnames or not ids(reader.fieldnames):
                fail(1,"csv_headers",self.artifact,"CSV 表头为空或重复")
            for row in reader:
                if None in row or None in row.values():
                    fail(1,"csv_columns",self.artifact,"CSV 行字段数不符")
                if "qid" in row:
                    self.add_anchor(row["qid"],"\n".join(row.values()))
        except csv.Error:
            fail(1,"invalid_csv",self.artifact,"CSV 无法按一致语法解析")

    def read_docx(self):
        body=sole(self.doc.documentElement,"body",self.artifact)
        self.body_paragraphs=children(body,"p")
        records=[]
        for i,p in enumerate(self.body_paragraphs):
            for bookmark in children(p,"bookmarkStart"):
                label=bookmark.getAttributeNS(W,"name")
                if BOOKMARK_QID.fullmatch(label):
                    key=label[:34]
                    self.bookmarks[key]=label
                    records.append((key,i))
        for i,(key,pos) in enumerate(records):
            end=records[i+1][1] if i+1<len(records) else len(self.body_paragraphs)
            self.add_anchor(key,"\n".join(docx_paragraph(p) for p in self.body_paragraphs[pos:end]))
        self.text="\n".join(docx_paragraph(p) for p in body.getElementsByTagNameNS(W,"p"))
        self.r.findings.update({"logical_qids":self.question_order,
             "objects":{tag:len(body.getElementsByTagNameNS(W,tag)) for tag in ("tbl","drawing","sectPr")}})

    def read_expected(self):
        if not self.expected:
            for gate in ("Q02","Q04","Q06"):
                if gate in self.r.required:
                    self.pending(gate,"expected_missing","expected","缺独立期望，结构回读不能单独给出此门槛结论")
            return
        e=self.expected
        qids=e.get("qids")
        if qids is not None:
            if not ids(qids) or qids!=self.question_order:
                self.issue("Q02","question_order_or_identity",self.artifact,"实读题目 ID、顺序或数量不符合独立期望")
            else:
                self.r.mark("Q02")
            declared=field(self.manifest,"expected_qids")
            if self.manifest is not None and declared!=qids:
                self.issue("Q11","manifest_qids",self.args.manifest,"清单题目与独立期望不一致")
            if self.manifest is not None and self.format=="docx" and ids(qids):
                declared_anchors=self.manifest.get("block_anchors")
                if (not isinstance(declared_anchors,dict) or set(declared_anchors)!=set(qids) or any(
                    field(declared_anchors[k],"member")!=MAIN or field(declared_anchors[k],"bookmark")!=self.bookmarks.get(k)
                    for k in qids)):
                    self.issue("Q11","manifest_anchor",self.args.manifest,"清单锚点与正文独立回读不符")
        expected_headings=e.get("headings")
        if expected_headings is not None:
            actual=self.text.splitlines()
            if not ids(expected_headings) or any(title not in actual for title in expected_headings):
                self.issue("Q06","heading_mismatch",self.artifact,"期望标题未在成品完整出现")
            elif [actual.index(title) for title in expected_headings]!=sorted(actual.index(title) for title in expected_headings):
                self.issue("Q06","heading_sequence",self.artifact,"标题顺序与期望不符")
            else:
                self.r.mark("Q06")
        blocks=e.get("blocks")
        if blocks is not None:
            if not isinstance(blocks,dict) or not ids(qids) or set(blocks)!=set(qids):
                self.issue("Q04","block_expectations",self.args.expected,"独立保护项须覆盖每个期望题目")
            else:
                self.r.mark("Q04")
                for key,entry in blocks.items():
                    self.read_block(key,entry)
        all_text=e.get("document_text")
        if all_text is not None:
            if not ids(all_text) or any(value not in self.text for value in all_text):
                self.issue("Q04","document_literals",self.artifact,"跨题的公式标题、表格或末项有遗漏")
        self.check_attestations()

    def read_block(self,key,entry):
        where=self.artifact+"#"+key
        expected=field(entry,"contains")
        if not ids(expected) or not expected:
            self.issue("Q04","block_expectations",self.args.expected,"保护文字须为非空列表")
            return
        actual=self.anchors.get(key,"")
        if any(value not in actual for value in expected):
            self.issue("Q04","protected_literal_missing",where,"题目关键文字、选项或口径不同")
        forbidden=field(entry,"forbidden",[])
        quote_patterns=field(entry,"forbidden_document",[])
        if not ids(forbidden) or not ids(quote_patterns):
            self.issue("Q04","forbidden_expectations",self.args.expected,"禁止项列表格式无效")
        elif any(value in actual for value in forbidden) or any(self.package_contains(value) for value in quote_patterns):
            self.issue("Q04","blank_leak",where,"留空约束的禁止文本在可读部件中出现")
        lines=field(entry,"write_lines")
        mark=field(entry,"write_mark")
        if lines is not None and (type(lines) is not int or lines<1 or not nonempty(mark) or
                                  sum(row.strip()==mark for row in actual.splitlines())<lines):
            self.issue("Q04","write_space_missing",where,"实读书写区未达到约定的占位行数")

    def package_contains(self,word_text):
        if self.parts is None:
            return word_text in self.text
        for name,raw in self.parts.items():
            if not name.endswith((".xml",".rels")):
                continue
            dom=parse_xml(raw,name)
            chunks=[]
            for element in dom.getElementsByTagName("*"):
                if element.hasAttributes() and any(word_text in attr.value for attr in element.attributes.values()):
                    return True
                chunks.extend(n.data for n in element.childNodes if n.nodeType in (3,4))
            if word_text in "".join(chunks):
                return True
        return False

    def check_attestations(self):
        att=self.expected.get("reviews",{})
        if not isinstance(att,dict):
            self.issue("Q11","reviews_shape",self.args.expected,"人工或 Agent 复核记录须为对象")
            return
        for gate in ("Q01","Q03","Q04","Q07","Q12"):
            if gate not in self.r.required and gate not in att:
                continue
            item=att.get(gate)
            if not actor_review(item,self.artifact_sha) or field(item,"state") not in ("passed","failed"):
                self.pending(gate,"independent_review_missing",self.args.expected,"缺同摘要的独立内容、字体或许可复核")
            elif item["state"]=="failed":
                self.issue(gate,"independent_review_failed",self.args.expected,"独立复核确认有未解决问题")
            else:
                self.r.mark(gate)

    def dependency_checks(self):
        if self.manifest is None:
            return
        m=self.manifest
        path=self.args.manifest
        recipe=field(m.get("extensions"),"delivery",{})
        if not isinstance(recipe,dict):
            self.issue("Q05","delivery_extensions",path,"交付附加记录格式无效")
            return
        self.r.findings["snapshot"]=m["snapshot"]
        if not self.args.data:
            self.pending("Q05","snapshot_missing","data","缺当前课程快照，不能验证时效")
            return
        data,data_sha=self.load(self.args.data)
        internal=Review(self.r.task_id)
        snapshot=Snapshot(data,internal,self.args.data)
        snapshot.validate()
        if snapshot.course!=self.task["course_id"]:
            self.issue("Q05","course_mismatch",self.args.data,"快照与经授权课程不同")
            return
        verify_sources(snapshot,self.root,set(self.task["read_paths"]))
        base=base_sha=None
        if recipe.get("baseline_data"):
            base,base_sha=self.load(recipe["baseline_data"])
            if field(base,"schema_version")!="1.0" or field(field(base,"course"),"id")!=snapshot.course:
                fail(1,"course_mismatch",recipe["baseline_data"],"历史快照与当前课程不同")
        manifest_input=m
        if recipe.get("history_manifest"):
            old,_=self.load(recipe["history_manifest"])
            history=field(old,"manifests",[old])
            if not isinstance(history,list) or not all(isinstance(row,dict) for row in history):
                fail(5,"history_shape",recipe["history_manifest"],"历史成品清单集合形状错误")
            manifest_input={"schema_version":"1.0","manifests":[*history,m]}
        check_manifest(snapshot,manifest_input,path,base,base_sha,data_sha,{})
        current=[entry for entry in internal.findings["artifacts"] if
                 entry["artifact_id"]==m["artifact_id"] and entry["artifact_rev"]==m["artifact_rev"]]
        freshness=current[0] if len(current)==1 else {}
        self.r.findings["freshness"]=freshness
        for item in internal.issues:
            if item["code"]=="artifact_stale" and freshness.get("state")=="current":
                continue
            self.copy_issue(item)
        if freshness.get("state")=="current":
            self.r.mark("Q05")
        else:
            self.pending("Q05","freshness_unproven",path,"不能确认当前候选的字段读集")
        loc=recipe.get("projection")
        if not loc or not pattern(SHA,m.get("content_sha256")):
            self.pending("Q04","projection_missing",path,"未关联封存保护投影")
            return
        projection,projection_sha=self.load(loc)
        if projection_sha!=m["content_sha256"]:
            self.issue("Q04","projection_digest",loc,"投影摘要不符")
            return
        check_proj=Review(self.r.task_id)
        snapshot.review=check_proj
        policies=self.task.get("answer_policy",{})
        if not isinstance(policies,dict):
            fail(1,"task_policy","task/answer_policy","答案策略须是题目到状态的对象")
        check_projection(snapshot,projection,loc,policies)
        for item in check_proj.issues:
            self.copy_issue(item)
        blocks=field(projection,"blocks",[projection])
        if not isinstance(blocks,list):
            return
        qblocks=[b for b in blocks if field(field(b,"subject"),"kind")=="question"]
        qids=[field(field(b,"subject"),"id") for b in qblocks]
        if not ids(qids):
            self.issue("Q04","projection_question_ids",loc,"投影题目 ID 无效")
            return
        tracks=dict(zip(qids,(field(b,"answer_track") for b in qblocks)))
        if qids!=self.question_order or tracks!=m.get("answer_tracks"):
            self.issue("Q04","projection_identity",loc,"成品题目 ID 或清单口径与投影不一致")
        for row in qblocks:
            qid=row["subject"]["id"]
            if row.get("answer_policy")=="blank_requested":
                own=field(field(self.expected.get("blocks"),qid),"write_lines")
                lines=field(field(field(row,"payload"),"write_zone"),"lines")
                if type(own) is not int or type(lines) is not int or own<lines:
                    self.pending("Q04","blank_expectation_missing",loc,"留空投影缺独立成品行数期望")
        if any(b.get("answer_policy")=="show" for b in qblocks):
            self.r.required.add("Q03")
            answer_review=field(self.expected.get("reviews"),"Q03")
            if not actor_review(answer_review,self.artifact_sha) or answer_review.get("state")!="passed":
                self.pending("Q03","answer_review_missing",loc,"口径已回核，专业内容需独立复核")

    def copy_issue(self,item):
        self.r.issue(item["rule"],item["code"],item["location"],item["message"],item["qid"],item["type"])

    def scope_checks(self):
        e=self.expected.get("scope",{})
        kind=field(e,"kind")
        if self.args.baseline:
            raw=self.raw(self.args.baseline)
            frozen= self.task.get("baseline",{})
            if (digest(raw)!=field(e,"baseline_sha256") or self.args.baseline!=field(frozen,"current_path")
                or digest(raw)!=field(frozen,"current_sha256")):
                self.issue("Q10","scope_baseline_digest",self.args.baseline,"用户稿路径或摘要未同时绑定期望及任务")
                return
            if kind=="exact" and digest(raw)==self.artifact_sha:
                self.r.mark("Q10")
            elif kind=="exact":
                self.issue("Q10","unexpected_change",self.artifact,"只允许完全一致")
            elif kind=="docx_fields" and self.format=="docx":
                check_docx_scope(self,raw,e)
            else:
                self.pending("Q10","scope_type_pending",self.artifact,"缺匹配的局改白名单")
        elif self.manifest is None:
            self.r.mark("Q10")
            self.r.findings["scope"]="limited_read_only"
        elif kind=="new" and field(self.task.get("baseline"),"candidate_path")==self.artifact:
            self.r.mark("Q10")
            self.r.findings["scope"]="independent_candidate"
        else:
            self.pending("Q10","scope_evidence_missing",self.artifact,"缺用户稿或独立候选路径授权")
        patch=field(e,"patch_report")
        if patch:
            proof,_=self.load(patch)
            evidence=field(proof,"findings")
            if (field(proof,"tool")!="patch_docx.py" or field(proof,"status")!="passed" or
                field(field(evidence,"candidate"),"sha256")!=self.artifact_sha or
                field(field(evidence,"current"),"sha256")!=field(e,"baseline_sha256") or
                field(field(evidence,"structure"),"non_target_xml")!="identical_after_reversing_only_allowed_fields"):
                self.issue("Q10","patch_proof_mismatch",patch,"局改报告缺可绑定的候选、U 稿或结构证据")

    def visual_checks(self):
        loc=self.args.layout_evidence
        target=self.expected.get("target")
        if not loc:
            if "Q08" in self.r.required or target is not None:
                self.r.issue("Q08","render_missing","layout","缺指定应用实显；保留待验候选",state="not_run")
            return
        if not isinstance(target,dict) or not all(nonempty(target.get(k)) for k in ("application","version","platform")):
            self.pending("Q08","target_unspecified",loc,"缺独立目标应用、版本或平台约束")
            return
        layout,_=self.load(loc)
        if (field(layout,"schema_version")!="1.0" or field(layout,"course_id")!=self.task["course_id"]
            or field(layout,"artifact_id")!=self.expected.get("artifact_id")):
            self.issue("Q08","layout_identity",loc,"排版记录与成品或课程身份不符")
            return
        renders=layout.get("renders")
        if not isinstance(renders,list) or not renders:
            self.r.issue("Q08","render_missing",loc,"未取得真实目标页",state="not_run")
            return
        applicable=[row for row in renders if isinstance(row,dict) and row.get("source_kind") in RENDER_KINDS]
        if not applicable:
            self.r.issue("Q08","proxy_only",loc,"只有代理、结构或实印记录，没有目标应用实页",state="not_run")
            return
        matches=[row for row in applicable if row.get("file_sha256")==self.artifact_sha and
                 row.get("artifact_id")==self.expected.get("artifact_id") and
                 row.get("artifact_rev")==self.expected.get("artifact_rev")]
        if not matches:
            self.issue("Q08","render_stale",loc,"旧候选实显不得用于新候选")
            return
        if len(matches)!=1:
            self.pending("Q08","render_ambiguous",loc,"须指定唯一主实显记录")
            return
        assess_real_pages(self,matches[0],layout.get("issues"),target,loc)


def field_target(p, row, loc):
    field_id=row["field"]
    if field_id.startswith("spacing."):
        return sole(p,"pPr",loc),"spacing",field_id.split(".")[1]
    runs=children(p,"r")
    index=row.get("run")
    if type(index) is not int or not 1<=index<=len(runs):
        fail(5,"scope_run",loc,"直接 run 不可定位")
    run=runs[index-1]
    if field_id=="text":
        return run,"t",None
    return sole(run,"rPr",loc),("sz" if field_id=="font_size" else "color"),"val"


def redact_allowed(document,selectors,loc):
    body=sole(document.documentElement,"body",loc)
    ordered=children(body,"p")
    values=[]
    for row in selectors:
        pos=row["paragraph"]-1
        if not 0<=pos<len(ordered):
            fail(1,"scope_paragraph",loc,"授权段落位置已变化")
        parent,name,key=field_target(ordered[pos],row,loc)
        node=sole(parent,name,loc) if parent is not None else None
        if node is None:
            values.append(None)
            continue
        if key is None:
            if len(node.childNodes)!=1 or node.firstChild.nodeType!=3:
                fail(5,"scope_text",loc,"只能比较可直接定位的单个纯文本节点")
            values.append(node.firstChild.data)
            node.firstChild.data="__AUTHORIZED_FIELD__"
        else:
            values.append(node.getAttributeNS(W,key) if node.hasAttributeNS(W,key) else None)
            if node.hasAttributeNS(W,key):
                node.removeAttributeNS(W,key)
            if not node.attributes.length and not node.hasChildNodes():
                parent.removeChild(node)
                if not parent.attributes.length and not parent.hasChildNodes():
                    parent.parentNode.removeChild(parent)
    return normalized_tree(document),values


def check_docx_scope(ctx,baseline,scope):
    selectors=scope.get("allowed_changes")
    loc=ctx.args.expected
    if not isinstance(selectors,list) or not selectors:
        fail(1,"scope_whitelist",loc,"现有稿局改须有独立位置白名单")
    declared=ctx.task.get("allowed_fields")
    seen=set()
    for row in selectors:
        p,tag=field(row,"paragraph"),field(row,"field")
        run=field(row,"run")
        if (not isinstance(row,dict) or type(p) is not int or p<1 or not isinstance(tag,str) or
            tag not in {"text","font_size","font_color",*("spacing."+k for k in SPACING)}):
            fail(1,"scope_whitelist",loc,"局改字段或段落不可识别")
        if not tag.startswith("spacing.") and (type(run) is not int or run<1):
            fail(1,"scope_whitelist",loc,"文本或字形字段须标明 run")
        signature=f"p{p}:"+("" if tag.startswith("spacing.") else f"r{run}:")+tag
        if not ids(declared) or signature not in declared or signature in seen:
            fail(1,"scope_whitelist",loc,"期望位置未获准或有重复")
        seen.add(signature)
    old_parts=read_package(baseline,ctx.args.baseline)
    if old_parts.keys()!=ctx.parts.keys() or any(v!=ctx.parts[k] for k,v in old_parts.items() if k!=MAIN):
        ctx.issue("Q10","non_target_member",ctx.artifact,"非正文成员变化")
        return
    before,old_values=redact_allowed(package_document(old_parts,ctx.args.baseline),selectors,ctx.args.baseline)
    after,new_values=redact_allowed(package_document(ctx.parts,ctx.artifact),selectors,ctx.artifact)
    if before!=after:
        ctx.issue("Q10","non_target_xml",ctx.artifact,"非授权 XML 或文字发生变化")
        return
    if any(("old" in row and row["old"]!=old) or ("new" in row and row["new"]!=new)
           for row,old,new in zip(selectors,old_values,new_values)):
        ctx.issue("Q10","target_value_mismatch",ctx.artifact,"实际局改值与冻结期望不符")
        return
    ctx.r.mark("Q10")
    ctx.r.findings["scope"]={"authorized_fields":sorted(seen),"changed_count":sum(a!=b for a,b in zip(old_values,new_values)),
                             "other_members_identical":True,"other_xml_identical":True}


def assess_pdf(ctx, row, count, target, loc):
    ref=row.get("pdf")
    path=field(ref,"path")
    if not isinstance(ref,dict) or not nonempty(path) or not pattern(SHA,ref.get("sha256")):
        ctx.pending("Q08","pdf_binding_missing",loc,"目标打印 PDF 缺文件或摘要")
        return
    raw=ctx.raw(path)
    if digest(raw)!=ref["sha256"]:
        ctx.issue("Q08","pdf_digest",path,"目标打印 PDF 摘要不符")
        return
    pdf_envelope(raw,path)
    metrics=ref.get("readback")
    if not nonempty(metrics) or not pattern(SHA,ref.get("readback_sha256")):
        ctx.pending("Q08","pdf_readback_missing",path,"缺独立页数解析记录")
        return
    record,record_sha=ctx.load(metrics)
    pages=field(record,"pages")
    if (record_sha!=ref["readback_sha256"] or field(record,"pdf")!=Path(path).name or
        field(record,"page_count")!=count or not isinstance(pages,list) or
        [field(p,"page") for p in pages]!=list(range(1,count+1))):
        ctx.issue("Q08","pdf_readback_mismatch",metrics,"实际 PDF 页数记录与当前导出证据不同")
    if target.get("require_pdf_consistency") is True:
        consistency=row.get("pdf_consistency")
        if not actor_review(consistency,ctx.artifact_sha) or field(consistency,"pdf_sha256")!=ref["sha256"]:
            ctx.pending("Q08","pdf_content_pending",loc,"缺与 DOCX 和 PDF 双摘要绑定的逐页一致性复核")
        elif consistency.get("state")=="failed":
            ctx.issue("Q08","pdf_content_mismatch",loc,"独立复核发现 DOCX 与实际 PDF 不一致")
        elif consistency.get("state")!="passed":
            ctx.pending("Q08","pdf_content_pending",loc,"一致性复核尚未通过")


def assess_real_pages(ctx,row,issues,target,loc):
    r=ctx.r
    engine=row.get("engine")
    if (field(engine,"target") is not True or not nonempty(field(engine,"mode"))
        or any(field(engine,key)!=target[key] for key in ("application","version","platform"))):
        ctx.issue("Q08","engine_mismatch",loc,"证据不是指定目标应用、版本及平台产生的页面")
        return
    count=row.get("page_count")
    if type(count) is not int or not 1<=count<=200 or row.get("page_count_state")!="observed":
        ctx.pending("Q08","page_count_pending",loc,"缺目标应用观察所得页数")
        return
    limit=target.get("max_pages")
    if limit is not None and (type(limit) is not int or limit<1):
        fail(1,"target_page_limit",loc,"授权页上限须为正整数")
    if limit and count>limit:
        ctx.issue("Q08","C15_page_limit",loc,"实际页数超过授权上限")
    expected_pages=list(range(1,count+1))
    pages=row.get("pages")
    if (row.get("checked_pages")!=expected_pages or not isinstance(pages,list) or
        [field(p,"page") for p in pages]!=expected_pages):
        ctx.pending("Q08","page_coverage",loc,"真实实显的完整页、顺序或覆盖缺失")
        return
    all_refs=[]
    for p in pages:
        path=field(p,"path")
        if (field(p,"coverage")!="full_page" or not nonempty(path) or path in all_refs or
            not pattern(SHA,field(p,"sha256"))):
            ctx.pending("Q08","page_coverage",loc,"须逐页提供完整、独立且可校验的证据")
            return
        raw=ctx.raw(path)
        if digest(raw)!=p["sha256"]:
            ctx.issue("Q08","page_digest",path,"实页证据字节变化")
            return
        dimensions=png_dimensions(raw,path)
        if min(dimensions)<480:
            ctx.pending("Q08","page_resolution_pending",path,"页面图可核尺寸不足")
            return
        all_refs.append(path)
    if target.get("require_actual_fonts") is True and not ids(field(row.get("font_evidence"),"actual_families")):
        ctx.pending("Q07","font_families_unknown",loc,"已核可见字形，指定的实际字体身份仍缺宿主证据")
    gray=row.get("grayscale")
    if gray is not None or target.get("require_grayscale") is True:
        gray_path=field(gray,"path")
        if not nonempty(gray_path) or not pattern(SHA,field(gray,"sha256")):
            ctx.pending("Q08","grayscale_evidence_pending",loc,"缺同源灰度图或摘要")
        else:
            gray_raw=ctx.raw(gray_path)
            if digest(gray_raw)!=gray["sha256"]:
                ctx.issue("Q08","grayscale_digest",gray_path,"灰度证据摘要不符")
            else:
                png_dimensions(gray_raw,gray_path)
    if not actor_review(row.get("review"),ctx.artifact_sha):
        ctx.pending("Q08","visual_review_missing",loc,"只有页面文件，缺同摘要的逐页人工或 Agent 复核")
    checks=row.get("visual_checks")
    if not isinstance(checks,dict) or set(checks)!=VISUAL_CODES:
        ctx.pending("Q08","visual_checks_incomplete",loc,"缺 C01–C18 的适用性及状态记录")
    else:
        for code,item in sorted(checks.items()):
            state=field(item,"state")
            if not isinstance(state,str) or state not in STATUS or not nonempty(field(item,"reason")):
                ctx.pending("Q08","visual_checks_incomplete",loc+"/"+code,"缺视觉判定和范围")
            elif state=="failed":
                ctx.issue("Q08",code,loc+"/visual_checks/"+code,"实际页记录有未解决的视觉问题")
            elif state in ("not_run","insufficient_evidence"):
                ctx.pending("Q08",code,loc+"/visual_checks/"+code,"真实页面的适用分项仍待核")
            elif state=="not_applicable" and code in {"C01","C03","C14","C15","C18"}:
                ctx.pending("Q08","visual_checks_incomplete",loc+"/"+code,"页覆盖、读回与裁切属于基本范围")
    if not isinstance(issues,list) or any(not isinstance(item,dict) for item in issues):
        ctx.pending("Q08","visual_issues_missing",loc,"缺问题及修正状态数组")
    else:
        for entry in issues:
            if entry.get("file_sha256")==ctx.artifact_sha and entry.get("state")!="resolved":
                if entry.get("state")=="failed":
                    ctx.issue("Q08","unresolved_visual_issue",loc,"当前摘要仍有未解决的已确认异常")
                else:
                    ctx.pending("Q08","unresolved_visual_issue",loc,"当前摘要仍有未核异常")
    if row["source_kind"] in ("target_print_pdf","target_export") or target.get("require_pdf_consistency") is True:
        assess_pdf(ctx,row,count,target,loc)
    r.findings["render"]={"source_kind":row["source_kind"],"page_count":count,"engine":engine,
                           "pages":all_refs,"file_sha256":ctx.artifact_sha}
    if not any(item["rule"]=="Q08" for item in r.issues):
        r.mark("Q08")


def install_gate_requirements(ctx,args):
    if ctx.manifest is None:
        return
    ctx.r.required.update(BASE_GATES)
    if ctx.format=="docx":
        ctx.r.required.update(("Q07","Q08"))
    policies=ctx.manifest.get("answer_policy",{})
    if policies=="blank_requested" or isinstance(policies,dict) and "blank_requested" in policies.values():
        ctx.r.required.add("Q12")
    if ctx.expected.get("target") is not None or args.layout_evidence:
        ctx.r.required.add("Q08")


def execute(args,r):
    root_input=Path(args.course_root)
    info=root_input.lstat()
    if not stat.S_ISDIR(info.st_mode) or getattr(info,"st_file_attributes",0)&0x400:
        fail(1,"unsafe_path","cli","课程根须为实际目录")
    root=root_input.resolve(strict=True)
    task=resolve_task(args,root,r)
    output=None
    if args.report_out:
        relative=args.report_out
        if (task.get("read_only",True) or relative not in task.get("write_paths",[]) or
            relative in task["read_paths"] or Path(relative).suffix!=".json" or Path(relative).name=="run-state.json"):
            fail(1,"write_not_authorized","cli","仅允许获准的独立诊断 JSON，不写活动指针")
        output=course_path(root,relative)
        if output.exists():
            fail(4,"report_exists",relative,"保留已有诊断，不覆盖")
    ctx=Delivery(args,root,task,r)
    ctx.open()
    install_gate_requirements(ctx,args)
    ctx.read_expected()
    ctx.dependency_checks()
    ctx.scope_checks()
    if args.layout_evidence and ctx.manifest and ctx.manifest.get("layout_ref") not in (None,args.layout_evidence):
        ctx.issue("Q08","layout_reference",args.layout_evidence,"证据路径与封存清单不一致")
    else:
        ctx.visual_checks()
    authorized=(ctx.binding_ok and ctx.workdir_writable and ids(task.get("targets")) and
                task.get("mode")=="release_review" and ctx.manifest["artifact_id"] in task["targets"])
    if task.get("mode")=="release_review" and not authorized:
        r.issue("Q11","release_unauthorized","task/targets","当前任务未授权放行该成品")
    before_report,details=r.result()
    allowed=bool(authorized and before_report==0 and all(
        item["state"]=="passed" for item in details["checks"] if item["required"]))
    r.findings["release_conditions"]={"authorized":bool(authorized),"binding":ctx.binding_ok,
                                      "required":sorted(r.required),"pointer_written":False}
    r.findings["review_limits"]=("对授权输入、结构、依赖及独立复核记录作确定性检查；"
                                  "专业结论、视觉可读性及应用来源仍依赖具约束的人工证据。")
    if output:
        try:
            with output.open("xb") as stream:
                r.outputs.append({"path":args.report_out,"kind":"diagnostic"})
                _,output_json=result_for(r,allowed)
                stream.write(encoded(output_json))
        except FileExistsError:
            fail(4,"report_exists",args.report_out,"保留已有诊断，不覆盖")
    return allowed


def result_for(review,allowed):
    status,result=review.result()
    result.update(tool="check_delivery.py",release_allowed=allowed)
    return status,result


def main(argv=None):
    review=Review()
    review.findings={}
    allowed=False
    try:
        allowed=execute(args_for(argv),review)
    except InputProblem as error:
        review.terminal=error.status
        rule="Q10" if error.code in ("write_not_authorized","unsafe_path","path_not_authorized") else "Q11"
        if error.code in ("invalid_page_image","invalid_pdf"):
            rule="Q08"
        state={1:"failed",2:"insufficient_evidence"}.get(error.status,"not_run")
        review.issue(rule,error.code,error.location,error.message,state=state)
    except OSError as error:
        review.terminal=6
        review.issue("Q09","environment_unavailable","cli",f"文件操作不可用（{type(error).__name__}）",state="not_run")
    except RecursionError:
        review.terminal=5
        review.issue("Q09","input_depth","cli","输入超过可靠解析深度",state="not_run")
    status,result=result_for(review,allowed)
    sys.stdout.buffer.write(encoded(result))
    return status


if __name__=="__main__":
    sys.exit(main())

