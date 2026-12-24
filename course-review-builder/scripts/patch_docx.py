#!/usr/bin/env python3
"""Apply a narrow, three-way OOXML patch to an independent DOCX candidate."""
import argparse
import hashlib
from io import BytesIO
from pathlib import Path, PurePosixPath
import posixpath
import re
import stat
import sys
import unicodedata
import zlib
from urllib.parse import unquote, urlsplit
from xml.dom import Node, minidom
from xml.parsers.expat import ExpatError
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile

sys.dont_write_bytecode = True
from check_content import (InputProblem, Parser, Review, SHA, course_path, encoded, ids,
                           load_authorized, nonempty, path_parts, pattern, resolve_task)


W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
RELS = "http://schemas.openxmlformats.org/package/2006/relationships"
TYPES = "http://schemas.openxmlformats.org/package/2006/content-types"
XML = "http://www.w3.org/XML/1998/namespace"
MAIN = "word/document.xml"
DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
MAX_MEMBER = 64 * 1024 * 1024
MAX_PACKAGE = 256 * 1024 * 1024
RUN_PROPS = ("rStyle", "rFonts", "b", "bCs", "i", "iCs", "caps", "smallCaps", "strike",
             "dstrike", "outline", "shadow", "emboss", "imprint", "noProof", "snapToGrid",
             "vanish", "webHidden", "color", "spacing", "w", "kern", "position", "sz", "szCs",
             "highlight", "u", "effect", "bdr", "shd", "fitText", "vertAlign", "rtl", "cs",
             "em", "lang", "eastAsianLayout", "specVanish", "oMath", "rPrChange")
PARA_PROPS = ("pStyle", "keepNext", "keepLines", "pageBreakBefore", "framePr", "widowControl",
              "numPr", "suppressLineNumbers", "pBdr", "shd", "tabs", "suppressAutoHyphens",
              "kinsoku", "wordWrap", "overflowPunct", "topLinePunct", "autoSpaceDE", "autoSpaceDN",
              "bidi", "adjustRightInd", "snapToGrid", "spacing", "ind", "contextualSpacing",
              "mirrorIndents", "suppressOverlap", "jc", "textDirection", "textAlignment",
              "textboxTightWrap", "outlineLvl", "divId", "cnfStyle", "rPr", "sectPr", "pPrChange")
COMPLEX = {"ins", "del", "moveFrom", "moveTo", "fldSimple", "fldChar", "instrText",
           "pPrChange", "rPrChange", "sectPrChange", "tblPrChange", "numberingChange",
           "altChunk", "object", "subDoc", "contentPart", "control", "attachedTemplate"}
TARGET_RUN_FLAGS = {"vanish", "webHidden", "specVanish", "rtl", "cs"}
OPERATIONS = {"replace_text": {"text"}, "replace_answer": {"text"}, "set_font_size": {"font_size"},
              "set_font_color": {"font_color"}, "set_spacing": {"spacing.line","spacing.before","spacing.after"}}


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def fail(status, code, at, message):
    raise InputProblem(status, code, at, message)


def word(node, name):
    return node.nodeType == Node.ELEMENT_NODE and node.namespaceURI == W and node.localName == name


def children(node, name):
    return [child for child in node.childNodes if word(child, name)]


def only(node, name, at):
    found=children(node,name)
    if len(found)>1:
        fail(5,"duplicate_property",at,"重复的 OOXML 定位或样式声明")
    return found[0] if found else None


def text_of(node):
    return "".join(item.data for item in node.childNodes if item.nodeType in (Node.TEXT_NODE,Node.CDATA_SECTION_NODE))


def parse_xml(raw, at):
    # Restrict XML encoding before scanning for DTDs. XML entries with UTF-16 are unsupported.
    if b"\x00" in raw or re.search(rb"<!\s*(?:DOCTYPE|ENTITY)\b",raw,re.I):
        fail(5,"unsafe_xml",at,"不接受 DTD、实体声明或非 UTF-8 结构")
    try:
        text=raw.decode("utf-8-sig")
        return minidom.parseString(text)
    except (ExpatError,UnicodeError):
        fail(5,"invalid_xml",at,"不能可靠解析 XML")


def zip_name(info, at):
    name=info.filename
    if (name!=info.orig_filename or path_parts(name.rstrip("/")) is None
            or info.is_dir() or info.flag_bits & 1 or stat.S_ISLNK(info.external_attr>>16)
            or info.compress_type not in (ZIP_STORED,ZIP_DEFLATED)):
        fail(5,"unsafe_member",at,"不支持的包成员路径、目录、链接、加密或压缩方式")
    if name.startswith("_xmlsignatures/") or name.lower().endswith((".sigs",".bin",".exe")):
        fail(5,"unsupported_member",at,"签名、宏或二进制活动部件不在首版范围")
    return name


def read_package(raw, at):
    try:
        with ZipFile(BytesIO(raw)) as archive:
            infos=archive.infolist()
            if len(infos)>1024 or sum(i.file_size for i in infos)>MAX_PACKAGE:
                fail(5,"package_limit",at,"包的成员数或解压体积超过限定")
            parts, spellings = {}, set()
            for info in infos:
                name=zip_name(info,at)
                folded=unicodedata.normalize("NFC",name).casefold()
                if folded in spellings or info.file_size>MAX_MEMBER:
                    fail(5,"package_member",at,"成员重复或超过单成员大小限制")
                spellings.add(folded)
                parts[name]=archive.read(info)
    except (BadZipFile,RuntimeError,NotImplementedError,EOFError,zlib.error):
        fail(5,"invalid_package",at,"无法完整读取普通 DOCX 包")
    return parts


def relationship_target(source, target, at):
    try:
        decoded=unquote(target,errors="strict")
        url=urlsplit(decoded)
    except (ValueError,UnicodeError):
        fail(5,"unsafe_relationship",at,"关系目标无法规范化")
    if url.scheme or url.netloc or url.query or url.fragment or "\\" in decoded:
        fail(5,"unsafe_relationship",at,"仅支持包内静态关系")
    resolved=posixpath.normpath(decoded[1:] if decoded.startswith("/") else
                               posixpath.join(posixpath.dirname(source),decoded))
    if path_parts(resolved) is None:
        fail(5,"unsafe_relationship",at,"包内关系越界")
    return resolved


def package_document(parts, at):
    required={MAIN,"[Content_Types].xml","_rels/.rels"}
    if not required<=parts.keys():
        fail(5,"package_parts",at,"缺少正文、包根关系或内容类型")
    parsed={name:parse_xml(raw,at+"/"+name) for name,raw in parts.items() if name.endswith((".xml",".rels"))}
    types=parsed["[Content_Types].xml"]
    names=[n.getAttribute("PartName") for n in types.getElementsByTagNameNS(TYPES,"Override")
           if n.getAttribute("ContentType")==DOCX_TYPE]
    if names!=["/"+MAIN]:
        fail(5,"document_type",at,"仅支持普通的 OOXML Transitional DOCX")
    rel_ids={}
    for name,doc in parsed.items():
        if not name.endswith(".rels"):
            continue
        if name=="_rels/.rels":
            source=""
        else:
            path=PurePosixPath(name)
            if path.parent.name!="_rels" or not path.name.endswith(".rels"):
                fail(5,"relationship_part",at+"/"+name,"关系部件路径无效")
            source=(path.parent.parent/path.name[:-5]).as_posix()
            if source not in parts:
                fail(5,"relationship_part",at+"/"+name,"关系所属部件缺失")
        relation_list=doc.getElementsByTagNameNS(RELS,"Relationship")
        rel_ids[source]={}
        for rel in relation_list:
            key=rel.getAttribute("Id")
            if not key or key in rel_ids[source] or rel.getAttribute("TargetMode") not in ("","Internal"):
                fail(5,"relationship_mode",at+"/"+name,"外部链接或重复关系不在自动编辑范围")
            rel_type=rel.getAttribute("Type")
            if not rel_type or any(term in rel_type.lower() for term in
                                   ("digital-signature","vbaproject","activex","oleobject","externallink")):
                fail(5,"unsupported_relationship",at+"/"+name,"活动或签名关系不在首版范围")
            target=relationship_target(source,rel.getAttribute("Target"),at+"/"+name)
            if target not in parts:
                fail(1,"dangling_relationship",at+"/"+name,"包内关系目标不存在")
            rel_ids[source][key]=(rel_type,target)
    if [target for typ,target in rel_ids.get("",{}).values() if typ==OFFICE+"/officeDocument"]!=[MAIN]:
        fail(5,"document_relationship",at,"正文包根关系无效")
    for name,doc in parsed.items():
        if not name.startswith("word/") or not name.endswith(".xml"):
            continue
        for node in doc.getElementsByTagName("*"):
            for key in ("id","embed","link"):
                if node.hasAttributeNS(OFFICE,key) and node.getAttributeNS(OFFICE,key) not in rel_ids.get(name,{}):
                    fail(1,"unresolved_relationship_id",at+"/"+name,"XML 引用缺少对应关系")
            if node.namespaceURI==W and node.localName in COMPLEX:
                fail(5,"complex_ooxml",at+"/"+name,"遇到修订、复杂域、子文档或活动对象")
    root=parsed[MAIN].documentElement
    if not word(root,"document") or not root.prefix or only(root,"body",at) is None:
        fail(5,"unsupported_document",at,"需要可定位的标准命名空间正文")
    return parsed[MAIN]


def authorize_read(root, rel, task):
    if path_parts(rel) is None:
        fail(1,"unsafe_path","cli","只接受授权课程根内相对路径")
    if rel not in task["read_paths"]:
        fail(1,"path_not_authorized",rel,"文件未获读取授权")
    path=course_path(root,rel)
    if not path.is_file():
        fail(6,"input_unavailable",rel,"缺少可读的普通文件")
    if path.stat().st_size>MAX_PACKAGE:
        fail(5,"package_limit",rel,"包超过限定大小")
    return path.read_bytes()


def locator_hash(prefix,suffix):
    return sha(encoded([prefix,suffix]))


def validate_plan(plan, task, label):
    mandatory={"artifact_id","base_artifact_rev","baseline_sha256","current_sha256","operations","allowed_fields"}
    if (not isinstance(plan,dict) or not mandatory<=plan.keys() or plan.keys()-mandatory-{"evidence_refs"}
            or any(not nonempty(plan[k]) for k in ("artifact_id","base_artifact_rev"))
            or any(not pattern(SHA,plan[k]) for k in ("baseline_sha256","current_sha256"))):
        fail(1,"plan_invalid",label,"计划缺成品关系、摘要、操作或白名单")
    if not ids(task.get("targets")) or plan["artifact_id"] not in task["targets"]:
        fail(1,"write_not_authorized",label+"/artifact_id","成品未列入任务授权")
    frozen=task.get("baseline")
    if not isinstance(frozen,dict) or frozen.get("artifact_rev")!=plan["base_artifact_rev"] or frozen.get("sha256")!=plan["baseline_sha256"]:
        fail(2,"baseline_untrusted",label+"/baseline_sha256","任务未提供可信共同基线版本及摘要")
    for allow in (plan["allowed_fields"],task.get("allowed_fields")):
        if not ids(allow) or not allow:
            fail(1,"write_not_authorized",label+"/allowed_fields","计划与任务必须分别声明字段白名单")
    operations=plan["operations"]
    if not isinstance(operations,list) or not 1<=len(operations)<=32:
        fail(5,"operation_count",label+"/operations","只支持 1–32 个限定操作")
    for i,op in enumerate(operations):
        at=f"{label}/operations/{i}"
        keys={"op","block_id","member","anchor","field","old","new"}
        if not isinstance(op,dict) or set(op)!=keys or not nonempty(op.get("block_id")):
            fail(1,"operation_invalid",at,"操作字段或块身份不完整")
        action,field=op["op"],op["field"]
        if not isinstance(action,str) or not isinstance(field,str) or field not in OPERATIONS.get(action,()) or op["member"]!=MAIN:
            fail(5,"unsupported_operation",at,"仅支持正文白名单内的文字及直接格式操作")
        authorization=f"{op['block_id']}|{MAIN}|{field}"
        if authorization not in plan["allowed_fields"] or authorization not in task["allowed_fields"]:
            fail(1,"write_not_authorized",at,"目标字段不在计划和任务授权交集")
        anchor=op["anchor"]
        if (not isinstance(anchor,dict) or set(anchor)-{"prefix","suffix","context_sha256","bookmark"}
                or not all(isinstance(anchor.get(k),str) for k in ("prefix","suffix"))
                or anchor.get("context_sha256")!=locator_hash(anchor["prefix"],anchor["suffix"])
                or not (anchor["prefix"] or anchor["suffix"] or nonempty(anchor.get("bookmark")))
                or "bookmark" in anchor and not nonempty(anchor["bookmark"])):
            fail(1,"invalid_anchor",at+"/anchor","须有上下文指纹及可区分的字串或书签")
        permitted_anchors=frozen.get("anchors")
        expected_anchor={"context_sha256":anchor["context_sha256"],"bookmark":anchor.get("bookmark")}
        if not isinstance(permitted_anchors,dict) or permitted_anchors.get(op["block_id"])!=expected_anchor:
            fail(1,"write_not_authorized",at+"/anchor","定位上下文或书签与授权任务不一致")
        for k in ("old","new"):
            value=op[k]
            if field=="text":
                valid=nonempty(value) and all(ch not in "\r\n\t" and
                    (0x20<=ord(ch)<=0xD7FF or 0xE000<=ord(ch)<=0xFFFD or 0x10000<=ord(ch)<=0x10FFFF)
                    for ch in value)
            elif value is None:
                valid=k=="old"
            elif field=="font_color":
                valid=isinstance(value,str) and re.fullmatch("[0-9A-F]{6}",value)
            else:
                ranges={"font_size":(2,200),"spacing.line":(120,720),"spacing.before":(0,1440),"spacing.after":(0,1440)}
                lower,upper=ranges[field]
                valid=type(value) is int and lower<=value<=upper
            if not valid:
                fail(5,"unsupported_value",at+"/"+k,"值类型、单位或范围不在首版白名单")
    return operations


def locate(document, op, at):
    anchor=op["anchor"]
    prefix,suffix=anchor["prefix"],anchor["suffix"]
    body=only(document.documentElement,"body",at)
    paragraphs=children(body,"p")
    if "bookmark" in anchor:
        marks=[node for node in document.getElementsByTagNameNS(W,"bookmarkStart")
               if node.getAttributeNS(W,"name")==anchor["bookmark"]]
        if len(marks)!=1 or marks[0].parentNode not in paragraphs:
            fail(4,"anchor_not_unique",at,"书签须唯一且位于正文直接段落")
        paragraphs=[marks[0].parentNode]
    elif len(prefix.strip())+len(suffix.strip())<8:
        fail(1,"weak_anchor",at,"非书签定位须有实质上下文，不能仅以显示题号定位")

    candidates=[]
    for p in paragraphs:
        segments=[(leaf, text_of(leaf)) for leaf in p.getElementsByTagNameNS(W,"t")]
        full="".join(value for _,value in segments)
        if full.startswith(prefix) and full.endswith(suffix) and len(full)>len(prefix)+len(suffix):
            candidates.append((p,segments,len(prefix),len(full)-len(suffix)))
    if len(candidates)!=1:
        fail(4,"anchor_not_unique",at,"上下文未唯一匹配，保留用户稿")
    p,segments,start,end=candidates[0]
    if any(child.nodeType==Node.ELEMENT_NODE and not any(word(child,n) for n in
           ("pPr","r","commentRangeStart","commentRangeEnd","bookmarkStart","bookmarkEnd",
            "proofErr","permStart","permEnd")) for child in p.childNodes):
        fail(5,"unsupported_anchor_structure",at,"目标段落含公式、图形、链接或其他复杂结构")
    if op["field"].startswith("spacing."):
        if any(any(n.nodeType==Node.ELEMENT_NODE and not any(word(n,x) for x in
                   ("rPr","t","commentReference")) for n in run.childNodes) for run in children(p,"r")):
            fail(5,"unsupported_anchor_structure",at,"未知段内对象，保留原行高")
        return p
    pos=0
    for node,value in segments:
        if pos==start and pos+len(value)==end:
            run=node.parentNode
            if (not word(run,"r") or run.parentNode is not p
                or len(children(run,"t"))!=1 or any(
                n.nodeType==Node.ELEMENT_NODE and not (word(n,"t") or word(n,"rPr")) for n in run.childNodes)
                or len(node.childNodes)!=1 or node.firstChild.nodeType!=Node.TEXT_NODE):
                break
            props=only(run,"rPr",at)
            if props is not None and any(children(props,f) for f in TARGET_RUN_FLAGS):
                fail(5,"unsupported_target_run",at,"隐藏及复杂字体的文字 run 需人工处理")
            return node if op["field"]=="text" else run
        pos+=len(value)
    fail(5,"cross_node_target",at,"目标范围须恰好对齐一个纯文本 run，跨节点需人工处理")


def field_spec(field):
    if field.startswith("spacing."):
        return "pPr","spacing",field.split(".")[1],PARA_PROPS
    return "rPr",("sz" if field=="font_size" else "color"),"val",RUN_PROPS


def property_parts(node, field, at):
    group,leaf,attribute,order=field_spec(field)
    props=only(node,group,at)
    item=only(props,leaf,at) if props is not None else None
    return props,item,attribute,order


def get_value(node, field, at):
    if field=="text":
        return text_of(node)
    _,item,attr,_=property_parts(node,field,at)
    if item is None:
        return None
    if field=="font_color" and any(item.hasAttributeNS(W,k) for k in ("themeColor","themeTint","themeShade")):
        fail(5,"theme_color",at,"主题色需在目标应用中确认并处理")
    if field.startswith("spacing."):
        if attr=="line" and item.getAttributeNS(W,"lineRule") not in ("","auto"):
            fail(5,"unsupported_spacing_rule",at,"只支持自动行距比例，保留精确和最小行距")
        if attr in ("before","after") and (item.hasAttributeNS(W,attr+"Lines") or
                item.getAttributeNS(W,attr+"Autospacing") in ("true","1","on")):
            fail(5,"unsupported_spacing_rule",at,"自动或按行的段间距需人工处理")
    if not item.hasAttributeNS(W,attr):
        return None
    value=item.getAttributeNS(W,attr)
    if field=="font_color":
        if not re.fullmatch("[0-9A-Fa-f]{6}",value):
            fail(5,"unsupported_color",at,"直接色值不是六位 RGB")
        return value.upper()
    if not re.fullmatch(r"\d{1,5}",value):
        fail(5,"unsupported_property",at,"不是可解析的直接字号或段落间距")
    return int(value)


def element(owner, name):
    doc=owner.ownerDocument
    return doc.createElementNS(W,doc.documentElement.prefix+":"+name)


def set_value(node, field, value, at):
    if field=="text":
        if value.strip()!=value and node.getAttributeNS(XML,"space")!="preserve":
            fail(5,"whitespace_mode",at,"目标 run 未授权改变空白语义")
        node.firstChild.data=value
        return
    props, item, attr, order=property_parts(node,field,at)
    group,leaf,_,_=field_spec(field)
    if props is None:
        props=element(node,group)
        node.insertBefore(props,node.firstChild)
    if item is None:
        item=element(props,leaf)
        later=set(order[order.index(leaf)+1:])
        sibling=next((n for n in props.childNodes if n.nodeType==Node.ELEMENT_NODE and
                      n.namespaceURI==W and n.localName in later),None)
        props.insertBefore(item,sibling)
    prefix=node.ownerDocument.documentElement.prefix
    item.setAttributeNS(W,prefix+":"+attr,str(value))


def address(node):
    result=[]
    while node.parentNode is not None:
        parent=node.parentNode
        result.append(parent.childNodes.index(node))
        node=parent
    return tuple(reversed(result))


def at_address(document, path):
    node=document
    for index in path:
        node=node.childNodes[index]
    return node


def state_for_undo(node,field,at):
    if field=="text":
        return text_of(node)
    props,item,attr,_=property_parts(node,field,at)
    return (props is not None,item is not None,item.getAttributeNodeNS(W,attr).cloneNode(True)
            if item is not None and item.hasAttributeNS(W,attr) else None)


def undo(node, field, state, at):
    if field=="text":
        node.firstChild.data=state
        return
    had_group,had_leaf,previous=state
    props,item,attr,_=property_parts(node,field,at)
    if item.hasAttributeNS(W,attr):
        item.removeAttributeNS(W,attr)
    if previous is not None:
        item.setAttributeNodeNS(previous)
    if not had_leaf and not item.attributes.length and not item.hasChildNodes():
        props.removeChild(item)
    if not had_group and not props.attributes.length and not props.hasChildNodes():
        node.removeChild(props)


def normalized_tree(node):
    if node.nodeType==Node.ELEMENT_NODE:
        attributes=sorted((a.namespaceURI or "",a.name,a.value) for a in node.attributes.values())
        return (node.nodeType,node.tagName,attributes,tuple(normalized_tree(n) for n in node.childNodes))
    if node.nodeType==Node.DOCUMENT_NODE:
        return (node.nodeType,tuple(normalized_tree(n) for n in node.childNodes))
    return (node.nodeType,node.nodeName,node.nodeValue)


def plans_for(base,user,operations,label):
    planned=[]
    seen=set()
    seen_base=set()
    report=[]
    for index,op in enumerate(operations):
        at=f"{label}/operations/{index}"
        field=op["field"]
        b,u=locate(base,op,at),locate(user,op,at)
        keys=(id(b),field),(id(u),field)
        if keys[0] in seen_base or keys[1] in seen:
            fail(4,"overlapping_operations",at,"实际目标字段被重复指定")
        seen_base.add(keys[0])
        seen.add(keys[1])
        old,current=get_value(b,field,at),get_value(u,field,at)
        if old!=op["old"]:
            fail(4,"baseline_value_mismatch",at+"/old","共同基线当前字段与预期旧值不符")
        if current not in (old,op["new"]):
            fail(4,"same_field_conflict",at,"用户当前值和请求值冲突，候选未写入")
        state="already_applied" if current==op["new"] else "candidate_change"
        report.append({"block_id":op["block_id"],"member":MAIN,"field":field,"before":current,
                       "after":op["new"],"state":state,"location":at,"context_sha256":op["anchor"]["context_sha256"],
                       "baseline_xml_path":list(address(b)),"user_xml_path":list(address(u))})
        if state=="candidate_change":
            planned.append((u,field,op["new"],state_for_undo(u,field,at),at))
    return planned,report


def make_candidate(current_parts,document,planning):
    original_tree=normalized_tree(document)
    for node,field,value,_,at in planning:
        set_value(node,field,value,at)
    edits=[(address(node),field,value,state,at) for node,field,value,state,at in planning]
    buffer=BytesIO()
    with ZipFile(buffer,"w",ZIP_DEFLATED) as archive:
        for name,content in current_parts.items():
            archive.writestr(name,document.toxml(encoding="UTF-8") if name==MAIN else content)
    candidate=buffer.getvalue()
    out=read_package(candidate,"candidate")
    if out.keys()!=current_parts.keys():
        fail(1,"member_set_changed","candidate","成员集合有未授权变化")
    changed=[name for name,value in out.items() if current_parts[name]!=value]
    if changed!=[MAIN]:
        fail(1,"unexpected_member_change","candidate","候选只允许目标正文部件变化")
    verification=package_document(out,"candidate")
    selected=[(at_address(verification,path),field,value,state,at) for path,field,value,state,at in edits]
    for node,field,value,_,at in selected:
        if get_value(node,field,at)!=value:
            fail(1,"candidate_value_mismatch",at,"对候选回读的目标字段与计划不符")
    for node,field,_,state,at in reversed(selected):
        undo(node,field,state,at)
    if normalized_tree(verification)!=original_tree:
        fail(1,"non_target_xml_change","candidate","去除获准字段后与用户当前稿结构不一致")
    return candidate,{"members":len(out),"unchanged_members":len(out)-1,"changed_members":changed,
                      "non_target_xml":"identical_after_reversing_only_allowed_fields",
                      "parts":{name:{"before":sha(current_parts[name]),"after":sha(content)}
                               for name,content in out.items()}}


def args_for(argv):
    parser=Parser(description=__doc__)
    parser.add_argument("--course-root",required=True)
    task=parser.add_mutually_exclusive_group(required=True)
    task.add_argument("--task")
    task.add_argument("--task-stdin",action="store_true")
    parser.add_argument("--baseline",required=True)
    parser.add_argument("--current",required=True)
    parser.add_argument("--patch-plan",required=True)
    flags=parser.add_mutually_exclusive_group()
    flags.add_argument("--dry-run",action="store_true")
    flags.add_argument("--apply",action="store_true")
    parser.add_argument("--candidate-dir")
    args=parser.parse_args(argv)
    if bool(args.candidate_dir)!=args.apply:
        fail(5,"invalid_arguments","cli","--candidate-dir 与 --apply 同时使用")
    return args


def apply_candidate(root,args,task,raw,expected):
    path=course_path(root,args.candidate_dir)
    relative=args.candidate_dir+"/candidate.docx"
    output=course_path(root,relative)
    created_dir=False
    created_file=False
    try:
        path.mkdir()
        created_dir=True
        with output.open("xb") as stream:
            created_file=True
            stream.write(raw)
        if output.read_bytes()!=raw:
            fail(1,"output_digest","candidate","候选写盘回核不一致")
        verify_inputs(root,task,expected)
    except FileExistsError:
        fail(4,"candidate_exists",args.candidate_dir,"候选位置已经存在，保留之前的候选")
    finally:
        if sys.exc_info()[0] is not None and created_dir:
            if created_file:
                output.unlink(missing_ok=True)
            try:
                path.rmdir()
            except OSError:
                pass
    return relative


def verify_inputs(root,task,expected):
    for relative,digest in expected.items():
        if sha(authorize_read(root,relative,task))!=digest:
            fail(4,"document_digest_changed",relative,"文档或计划摘要变化，重新冻结后再执行")


def run(args,review):
    root_input=Path(args.course_root)
    info=root_input.lstat()
    if not stat.S_ISDIR(info.st_mode) or getattr(info,"st_file_attributes",0)&0x400:
        fail(1,"unsafe_path","cli","课程根须为实际目录")
    root=root_input.resolve(strict=True)
    task=resolve_task(args,root,review)
    for relative in (args.baseline,args.current,args.patch_plan):
        if path_parts(relative) is None:
            fail(1,"unsafe_path","cli","只接受授权课程根内相对路径")
        if relative not in task["read_paths"]:
            fail(1,"path_not_authorized",relative,"文件未获读取授权")
    if args.current==args.baseline or not all(p.lower().endswith(".docx") for p in (args.current,args.baseline)):
        fail(5,"expected_docx","cli","须明确传入各自路径的共同基线与用户当前 DOCX")
    if args.apply:
        if (task.get("read_only",True) or args.candidate_dir not in task.get("write_paths",[])
                or args.candidate_dir+"/candidate.docx" not in task["write_paths"]):
            fail(1,"write_not_authorized","cli","仅允许任务明确授权的新候选目录及文件")
        if course_path(root,args.candidate_dir).exists():
            fail(4,"candidate_exists",args.candidate_dir,"候选位置已经存在")
    plan,plan_sha=load_authorized(root,args.patch_plan,task)
    operations=validate_plan(plan,task,args.patch_plan)
    identity=task["baseline"]
    if (identity.get("path")!=args.baseline or identity.get("current_path")!=args.current
            or identity.get("current_sha256")!=plan["current_sha256"]):
        fail(4,"document_digest_changed",args.current,"两个文档路径或用户稿摘要未获本任务冻结")
    base=authorize_read(root,args.baseline,task)
    current=authorize_read(root,args.current,task)
    expected={args.baseline:plan["baseline_sha256"],args.current:plan["current_sha256"],args.patch_plan:plan_sha}
    review.findings.update({"mode":"apply" if args.apply else "dry_run",
          "baseline":{"path":args.baseline,"sha256":sha(base)},"current":{"path":args.current,"sha256":sha(current)},
          "plan_sha256":plan_sha,"task_record_sha256":sha(encoded(task)),"candidate":None,"visual_state":"not_run","publication":"unchanged"})
    for relative,actual in ((args.baseline,base),(args.current,current)):
        if sha(actual)!=expected[relative]:
            fail(4,"document_digest_changed",relative,"文档与计划冻结摘要不一致")
    base_doc=package_document(read_package(base,args.baseline),args.baseline)
    parts=read_package(current,args.current)
    user_doc=package_document(parts,args.current)
    planned,report=plans_for(base_doc,user_doc,operations,args.patch_plan)
    review.findings["operations"]=report
    review.mark("Q09")
    review.mark("Q10")
    review.manual("Q08","candidate","结构复核未验证目标应用实显、字体替代或实际行高")
    if not planned:
        review.findings["write_state"]="no_changes"
        return
    candidate,diff=make_candidate(parts,user_doc,planned)
    review.findings["structure"]=diff
    verify_inputs(root,task,expected)
    if args.apply:
        output=apply_candidate(root,args,task,candidate,expected)
        review.outputs.append({"path":output,"kind":"docx_candidate","sha256":sha(candidate)})
        review.findings["candidate"]={"path":output,"sha256":sha(candidate)}
        review.findings["write_state"]="candidate_saved"
    else:
        review.findings["write_state"]="not_run"


def main(argv=None):
    review=Review()
    review.findings={"agent_review":[]}
    try:
        run(args_for(argv),review)
    except InputProblem as error:
        review.terminal=error.status
        rule="Q10" if error.code in ("write_not_authorized","path_not_authorized","unsafe_path","candidate_exists",
                                    "same_field_conflict","document_digest_changed","baseline_untrusted",
                                    "baseline_value_mismatch","anchor_not_unique") else "Q09"
        state={1:"failed",2:"insufficient_evidence"}.get(error.status,"not_run")
        review.issue(rule,error.code,error.location,error.message,state=state)
    except OSError as error:
        review.terminal=6
        review.issue("Q09","environment_unavailable","cli",f"文件操作不可用（{type(error).__name__}）",state="not_run")
    except RecursionError:
        review.terminal=5
        review.issue("Q09","input_depth","cli","文档结构超过可靠解析的层级",state="not_run")
    status,result=review.result()
    result["tool"]="patch_docx.py"
    sys.stdout.buffer.write(encoded(result))
    return status


if __name__=="__main__":
    sys.exit(main())

