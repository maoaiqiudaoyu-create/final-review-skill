#!/usr/bin/env python3
"""Check course snapshots and projections without changing course data."""

import argparse
import hashlib
import json
import math
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import stat
import sys


STATES = ("passed", "check_failed", "insufficient_evidence", "not_run",
          "operation_conflict", "unsupported_input", "environment_unavailable")
QUESTION_ID = re.compile(r"q_[0-9a-f]{12}4[0-9a-f]{3}[89ab][0-9a-f]{15}\Z")
COURSE_ID = re.compile(r"c_[0-9a-f]{12}4[0-9a-f]{3}[89ab][0-9a-f]{15}\Z")
SHA = re.compile(r"[0-9a-f]{64}\Z")
REV = re.compile(r"r[0-9]{4,}\Z")
Q_ID = re.compile(r"Q(?:0[1-9]|1[0-2])\Z")
TYPES = set("fill single_choice multi_choice true_false definition short_answer calculation proof drawing circuit programming composite unknown".split())
MODES = {"outline", "by_type", "recite", "one_page", "custom"}
TRACKS = {"original", "exam", "professional"}
ROLES = {"prompt", "condition", "answer", "explanation"}
SET_FIELDS = {"chapter_ids", "topic_ids", "evidence_ids", "option_ids",
              "answer_ids", "protect_ids", "replacement_ids"}
MAPS = ("sources", "chapters", "topics", "questions", "objects", "answers",
        "evidence", "conflicts", "confirmations")
MISSING = object()


class InputProblem(Exception):
    def __init__(self, status, code, location, message):
        self.status, self.code, self.location, self.message = status, code, location, message


class ObjectPairs(list):
    pass


def pointer_path(at, key):
    return at + "/" + str(key).replace("~", "~0").replace("/", "~1")


def pointer_parts(pointer):
    if not isinstance(pointer, str) or (pointer and not pointer.startswith("/")) or re.search(r"~(?![01])", pointer):
        return None
    return [part.replace("~1", "/").replace("~0", "~") for part in pointer[1:].split("/")] if pointer else []


def lookup(value, pointer):
    parts = pointer_parts(pointer)
    if parts is None:
        return MISSING
    for part in parts:
        if isinstance(value, dict):
            value = value.get(part, MISSING)
        elif isinstance(value, list) and re.fullmatch(r"0|[1-9][0-9]*", part) and len(part) <= 12:
            index = int(part)
            value = value[index] if index < len(value) else MISSING
        else:
            return MISSING
    return value


def parse_json(raw, label):
    def convert(value, at):
        if isinstance(value, ObjectPairs):
            result = {}
            for key, child in value:
                location = pointer_path(at, key)
                if key in result:
                    raise InputProblem(1, "duplicate_key", label + location, "JSON 对象键重复")
                result[key] = convert(child, location)
            return result
        if isinstance(value, list):
            return [convert(child, pointer_path(at, i)) for i, child in enumerate(value)]
        if isinstance(value, float) and not math.isfinite(value):
            raise InputProblem(1, "nonfinite_number", label + at, "JSON 数值必须有限")
        if isinstance(value, str):
            value.encode("utf-8")
        return value

    try:
        parsed = json.loads(raw.decode("utf-8"), object_pairs_hook=ObjectPairs, parse_constant=float)
        return convert(parsed, "")
    except (UnicodeError, ValueError, RecursionError) as error:
        line = f"（第 {error.lineno} 行第 {error.colno} 列）" if isinstance(error, json.JSONDecodeError) else ""
        raise InputProblem(1, "invalid_json", label, "须为有效 UTF-8 JSON" + line) from error


def field_hash(value, pointer=""):
    def canonical(item, key):
        if isinstance(item, dict):
            return {name: canonical(member, name) for name, member in item.items()}
        if isinstance(item, list):
            members = [canonical(member, "") for member in item]
            if key in SET_FIELDS and all(isinstance(member, str) for member in members):
                return sorted(members)
            return members
        return item

    parts = pointer_parts(pointer) or []
    data = json.dumps(canonical(value, parts[-1] if parts else ""), sort_keys=True,
                      ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def path_parts(value):
    if not isinstance(value, str) or not value or "\\" in value or ":" in value or "\x00" in value:
        return None
    parts = value.split("/")
    if PurePosixPath(value).is_absolute() or PureWindowsPath(value).drive:
        return None
    windows_devices = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$",
                       *(f"COM{i}" for i in "123456789¹²³"), *(f"LPT{i}" for i in "123456789¹²³")}
    if any(part in {"", ".", ".."} or part.endswith((" ", ".")) or
           any(ord(ch)<32 or ch in '<>"|?*' for ch in part) or
           part.split(".",1)[0].upper() in windows_devices for part in parts):
        return None
    return parts


def course_path(root, rel):
    parts = path_parts(rel)
    if parts is None:
        raise InputProblem(1, "unsafe_path", "", "路径须为课程根内的相对路径，使用 / 分隔")
    path = root
    for part in parts:
        path = path / part
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise InputProblem(1, "unsafe_path", rel, "路径包含符号链接或重解析点")
    if not path.resolve().is_relative_to(root):
        raise InputProblem(1, "unsafe_path", rel, "路径超出课程根")
    return path


def read_bytes(root, rel):
    try:
        path = course_path(root, rel)
        if not path.is_file():
            raise InputProblem(6, "input_unavailable", rel, "缺少可读的普通文件")
        return path.read_bytes()
    except OSError as error:
        raise InputProblem(6, "input_unavailable", rel, f"文件不可读（{error.__class__.__name__}）") from error


def ids(value):
    return (isinstance(value, list) and all(nonempty(item) for item in value)
            and len(value) == len(set(value)))


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def count(value):
    return type(value) is int and value >= 0


def numeric_text(value):
    return isinstance(value, str) and bool(re.fullmatch(r"[+−-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+−-]?\d+)?", value))


def pattern(regex, value):
    return isinstance(value, str) and regex.fullmatch(value) is not None


def one_of(value, choices):
    return isinstance(value, str) and value in choices


class Review:
    def __init__(self, task_id=None, required=()):
        self.task_id = task_id
        self.required = set(required)
        self.issues = []
        self.check_states = {}
        self.outputs = []
        self.findings = {"source_digests": {}, "artifacts": [], "agent_review": []}
        self.terminal = None

    def mark(self, rule, status="passed"):
        rank = {"not_applicable": 0, "not_run": 1, "passed": 2,
                "insufficient_evidence": 3, "failed": 4}
        if rank[status] > rank[self.check_states.get(rule, "not_applicable")]:
            self.check_states[rule] = status

    def issue(self, rule, code, at, message, qid=None, state="failed", recovery="核对授权来源或契约后重新检查"):
        self.mark(rule, state)
        self.issues.append(dict(rule=rule, code=code, type=state, qid=qid,
                                location=at, message=message, recovery=recovery))

    def defer(self, rule, code, at, message, qid=None):
        self.issue(rule, code, at, message, qid, "insufficient_evidence")

    def abort(self, error):
        self.terminal = error.status
        state = "failed" if error.status == 1 else "not_run"
        self.issue("Q10" if error.code in {"unsafe_path", "path_not_authorized", "write_not_authorized"} else "Q02",
                   error.code, error.location, error.message, state=state)

    def manual(self, rule, at, reason, qid=None):
        self.findings["agent_review"].append(dict(rule=rule, location=at, qid=qid, reason=reason))

    def result(self):
        checks = []
        for rule in sorted(self.check_states.keys() | self.required):
            state = self.check_states.get(rule, "not_run")
            evidence = [issue["location"] for issue in self.issues if issue["rule"] == rule]
            checks.append(dict(id=rule, required=rule in self.required, state=state,
                               evidence_refs=sorted(set(evidence)),
                               reason=("只报告本脚本实际执行的确定性范围" if state == "passed"
                                       else "见问题位置或尚缺当前检查的请求/输入")))
        states = {check["state"] for check in checks}
        if self.terminal is not None:
            status = self.terminal
        elif "failed" in states:
            status = 1
        elif "insufficient_evidence" in states:
            status = 2
        elif any(c["required"] and c["state"] == "not_run" for c in checks) or "passed" not in states:
            status = 3
        else:
            status = 0
        return status, dict(report_version="1.0", tool="check_content.py", task_id=self.task_id,
                            status=STATES[status], summary={"issues": len(self.issues),
                            "checks": len(checks)}, checks=checks, issues=self.issues,
                            outputs=self.outputs, release_allowed=None, findings=self.findings)

    def record(self, obj, at, rule, mandatory, optional=(), qid=None):
        if not isinstance(obj, dict):
            self.issue(rule, "field_type", at, "须为 JSON 对象", qid)
            return False
        for name in sorted(set(mandatory) - obj.keys()):
            self.issue(rule, "field_required", pointer_path(at, name), "缺必填字段", qid)
        allowed = set(mandatory) | set(optional) | {"extensions"}
        for name in sorted(obj.keys() - allowed):
            self.issue(rule, "unknown_field", pointer_path(at, name), "未识别字段应评审后纳入契约", qid)
        if "extensions" in obj and not isinstance(obj["extensions"], dict):
            self.issue(rule, "field_type", at + "/extensions", "扩展须为命名空间对象", qid)
        return set(mandatory) <= obj.keys()

    def envelope(self, obj, at, rule, predicate, qid=None):
        if not self.record(obj, at, rule, ("state",), ("value", "reason", "conflict_id"), qid):
            return MISSING
        state = obj["state"]
        if state == "known":
            if not predicate(obj.get("value", MISSING)) or "conflict_id" in obj:
                self.issue(rule, "state_value", at, "known 须提供类型正确的值", qid)
                return MISSING
            return obj["value"]
        if (not one_of(state, ("unknown", "missing", "not_applicable", "conflict"))
                or "value" in obj or not nonempty(obj.get("reason"))
                or ("conflict_id" in obj) != (state == "conflict")
                or (state == "conflict" and not nonempty(obj["conflict_id"]))):
            self.issue(rule, "state_value", at, "状态、理由、冲突引用和值不匹配", qid)
        return MISSING


def graph_cycles(edges):
    done = set()
    for node in edges:
        active = set()
        while isinstance(node, str) and node in edges and node not in done:
            if node in active:
                yield node
                break
            active.add(node)
            node = edges[node]
        done.update(active)


def entries(mapping):
    return mapping.items() if isinstance(mapping, dict) else ()


def values(array):
    return array if isinstance(array, list) else ()


def field(obj, name, default=None):
    return obj.get(name, default) if isinstance(obj, dict) else default



class Snapshot:
    def __init__(self, data, review, label):
        self.data, self.review, self.label = data, review, label
        self.tables = {name: dict(entries(field(data, name))) for name in MAPS}
        self.rev = field(data, "rev_id")
        self.course = field(field(data, "course"), "id")
        self.unverified_sources = set()
        self.evidence_sources = {}

    def find(self, table, key):
        return self.tables[table].get(key) if isinstance(key, str) else None

    def issue(self, rule, code, at, message, qid=None):
        self.review.issue(rule, code, self.label + at, message, qid)

    def pending(self, rule, code, at, message, qid=None):
        self.review.defer(rule, code, self.label + at, message, qid)

    def ref(self, table, key, at, rule, qid=None):
        target = self.find(table, key)
        if not isinstance(target, dict):
            self.issue(rule, table.removesuffix("s") + "_reference", at, f"无有效 {table} 引用", qid)
            return {}
        return target

    def refs(self, table, keys, at, rule, qid=None):
        if not ids(keys):
            self.issue(rule, "invalid_id_list", at, "须为无重复非空 ID 数组", qid)
            return
        for i, key in enumerate(keys):
            self.ref(table, key, pointer_path(at, i), rule, qid)

    def locate(self, ref, at, qid=None):
        if not self.review.record(ref, self.label + at, "Q01", ("source_id", "role", "position"),
                                  ("source_label", "object_id"), qid):
            return
        self.ref("sources", ref["source_id"], at + "/source_id", "Q01", qid)
        if not one_of(ref["role"], ("prompt", "option", "continuation", "answer", "evidence", "object")):
            self.issue("Q01", "locator_role", at + "/role", "定位角色无效", qid)
        pos = self.review.envelope(ref["position"], self.label + at + "/position", "Q01",
                                   lambda v: isinstance(v, dict), qid)
        if pos is MISSING:
            self.pending("Q01", "locator_pending", at, "来源位置待核", qid)
            return
        kind, box = pos.get("kind"), pos.get("box")
        if kind == "pdf_page":
            valid = count(pos.get("page")) and pos["page"] > 0
        elif kind == "text_lines":
            valid = all(count(pos.get(k)) for k in ("start", "end")) and 1 <= pos["start"] <= pos["end"]
        elif kind == "image":
            valid = box is None or (isinstance(box, list) and len(box) == 4
                and all(type(n) in (int, float) and 0 <= n <= 1 for n in box)
                and box[2] > 0 and box[3] > 0 and box[0]+box[2] <= 1 and box[1]+box[3] <= 1)
        else:
            valid = kind == "docx" and path_parts(pos.get("part")) is not None and nonempty(pos.get("anchor"))
        if not valid:
            self.issue("Q01", "invalid_locator", at + "/position/value", "页、行、图框或段落定位不合法", qid)
        if "object_id" in ref:
            self.ref("objects", ref["object_id"], at + "/object_id", "Q04", qid)

    def locations(self, items, at, qid=None):
        if not isinstance(items, list) or not items:
            self.issue("Q01", "locators_required", at, "须提供来源定位数组", qid)
            return
        for i, loc in enumerate(items):
            self.locate(loc, pointer_path(at, i), qid)

    def validate(self):
        r = self.review
        if not isinstance(self.data, dict):
            raise InputProblem(5, "unsupported_shape", self.label, "课程快照根须是对象")
        version = self.data.get("schema_version", MISSING)
        if version is not MISSING and version != "1.0":
            if isinstance(version, str) and re.fullmatch(r"\d+\.\d+", version):
                raise InputProblem(5, "unsupported_version", self.label + "/schema_version", "仅支持已冻结的 1.0")
            self.issue("Q02", "field_type", "/schema_version", "版本须为 major.minor 字符串")
        for rule in ("Q01","Q02","Q03","Q04"):
            r.mark(rule)
        r.record(self.data, self.label, "Q02", ("schema_version", "rev_id", "course", "sources", "questions", "order"),
                 ("chapters", "topics", "objects", "answers", "evidence", "conflicts", "confirmations",
                  "observations", "requirements", "revision_store"))
        course = self.data.get("course")
        if r.record(course, self.label + "/course", "Q02", ("id", "title"), ("scope",)):
            if not pattern(COURSE_ID, self.course) or not nonempty(course["title"]) or ("scope" in course and not nonempty(course["scope"])):
                self.issue("Q02", "course_identity", "/course", "课程 ID、标题或范围不合法")
        if not pattern(REV, self.rev):
            self.issue("Q05", "revision_id", "/rev_id", "快照修订 ID 不合法")
        if "revision_store" in self.data and not path_parts(self.data["revision_store"]):
            self.issue("Q10", "unsafe_path", "/revision_store", "修订索引须使用课程内相对路径")
        for name in MAPS:
            if name in self.data and not isinstance(self.data[name], dict):
                self.issue("Q02", "field_type", "/" + name, "须为键控对象")
            for key, item in self.tables[name].items():
                if not nonempty(key) or not isinstance(item, dict):
                    self.issue("Q02", "map_entry", pointer_path("/"+name, key), "ID 不能为空且条目须为对象")
        self.validate_sources()
        self.validate_questions()
        validate_evidence(self)
        validate_rules_and_counts(self)

    def validate_sources(self):
        edges = {}
        for sid, item in self.tables["sources"].items():
            at = pointer_path("/sources", sid)
            if not self.review.record(item, self.label + at, "Q01", ("path", "sha256", "kind", "read_state"), ("supersedes",)):
                continue
            if path_parts(item["path"]) is None:
                self.issue("Q10", "unsafe_path", at+"/path", "来源路径须在课程根内")
            if not one_of(item["kind"], ("text", "pdf", "image", "docx", "other")) or not one_of(item["read_state"], ("unread", "read", "unavailable")):
                self.issue("Q01", "source_type", at, "来源类型或读取状态无效")
            if not pattern(SHA, item["sha256"]):
                self.review.envelope(item["sha256"], self.label+at+"/sha256", "Q01", lambda v: False)
                if field(item["sha256"], "state") not in ("missing", "unknown") or item["read_state"] == "read":
                    self.issue("Q01", "source_digest", at+"/sha256", "已读来源需字节 SHA-256")
                else:
                    self.unverified_sources.add(sid)
                    self.pending("Q01", "source_unverified", at, "未取得可核实的来源摘要")
            if "supersedes" in item:
                self.ref("sources", item["supersedes"], at+"/supersedes", "Q01")
                edges[sid] = item["supersedes"]
        for sid in graph_cycles(edges):
            self.issue("Q01", "source_cycle", pointer_path("/sources", sid), "来源版本回指成环")

    def validate_questions(self):
        questions = self.tables["questions"]
        parents, merges = {}, {}
        for qid, q in questions.items():
            at = pointer_path("/questions", qid)
            if not pattern(QUESTION_ID, qid):
                self.issue("Q02", "question_id", at, "题 ID 须为固定 UUIDv4", qid)
            if not self.review.record(q, self.label+at, "Q02",
                    ("type","raw_prompt","prompt","locators","original_answers","protect","review"),
                    ("status","original_label","display_label","options","option_order","slots","parent_id",
                     "child_order","common_conditions","common_refs","chapter_ids","topic_ids","object_refs",
                     "answer_use","issues","merged_into","replacement_ids","reason"), qid):
                continue
            kind, status = q["type"], q.get("status", "active")
            if not one_of(kind, TYPES) or not one_of(status, ("active","merged","retired")):
                self.issue("Q02", "question_type", at, "题型或题目状态无效", qid)
            if kind == "unknown":
                self.pending("Q02", "question_type_pending", at+"/type", "题型待核", qid)
            review_state = field(q["review"], "prompt")
            if not one_of(review_state, ("unreviewed","reviewed","disputed")):
                self.issue("Q02","prompt_review",at+"/review/prompt","题干核对状态无效",qid)
            elif review_state != "reviewed" and status == "active":
                self.pending("Q02","prompt_pending",at+"/review/prompt","题干未完成证据复核",qid)
            for name in ("raw_prompt","prompt","original_label","display_label"):
                if name in q:
                    val = self.review.envelope(q[name],self.label+at+"/"+name,"Q02",nonempty,qid)
                    if name in ("raw_prompt","prompt") and val is MISSING and status=="active":
                        self.pending("Q02","prompt_pending",at+"/"+name,"题干待核",qid)
            self.locations(q["locators"], at+"/locators", qid)
            self.refs("chapters",q.get("chapter_ids",[]),at+"/chapter_ids","Q02",qid)
            self.refs("topics",q.get("topic_ids",[]),at+"/topic_ids","Q02",qid)
            validate_options(self,q,at,qid)
            if "parent_id" in q:
                parents[qid] = q["parent_id"]
                parent = self.ref("questions",q["parent_id"],at+"/parent_id","Q02",qid)
                if qid not in values(parent.get("child_order")) or "parent_id" in parent:
                    self.issue("Q02","parent_relationship",at+"/parent_id","父题必须反向引用且首版限一层",qid)
            children=q.get("child_order",[])
            if kind=="composite" and not children:
                self.issue("Q02","children_required",at+"/child_order","综合题须有子题",qid)
            self.refs("questions",children,at+"/child_order","Q02",qid)
            for child in values(children):
                if field(self.find("questions",child),"parent_id")!=qid:
                    self.issue("Q02","child_relationship",at+"/child_order","子题未指向本父题",qid)
            validate_conditions(self,q,at,qid)
            if status=="merged":
                merges[qid]=q.get("merged_into")
                self.ref("questions",merges[qid],at+"/merged_into","Q02",qid)
            if "replacement_ids" in q:
                self.refs("questions",q["replacement_ids"],at+"/replacement_ids","Q02",qid)
            validate_protection(self,q,at,qid)
        for code, edges in (("parent_cycle",parents),("merge_cycle",merges)):
            for qid in graph_cycles(edges):
                self.issue("Q02",code,pointer_path("/questions",qid),"题目引用成环",qid)
        active={qid for qid,q in questions.items() if field(q,"status","active")=="active"}
        top=active-parents.keys()
        order=self.data.get("order")
        if not ids(order) or set(order)!=top:
            self.issue("Q02","top_order_mismatch","/order","必须恰好列出有效顶层题，一题一次")
        self.review.findings["logical_counts"]={"top":len(top),"children":len(active-top),"inactive":len(questions)-len(active)}
        validate_topics_objects(self)


def validate_options(s,q,at,qid):
    if one_of(q["type"],("single_choice","multi_choice")) or "options" in q:
        options,order=q.get("options"),q.get("option_order")
        if not isinstance(options,dict) or not options or not ids(order) or set(order)!=options.keys():
            s.issue("Q02","option_identity",at+"/options","稳定选项集合与顺序不匹配",qid)
            return
        for oid,option in options.items():
            op=pointer_path(at+"/options",oid)
            if not nonempty(oid):
                s.issue("Q02","option_identity",op,"选项 ID 不得为空",qid)
            for name in ("original_label","text"):
                location=op+"/"+name
                if s.review.envelope(field(option,name),s.label+location,"Q02",nonempty,qid) is MISSING:
                    s.pending("Q02","option_pending",location,"选项待核",qid)
    if q["type"]=="fill" and (not ids(q.get("slots")) or not q["slots"]):
        s.issue("Q02","slots_required",at+"/slots","填空题须有按序稳定空位 ID",qid)


def validate_conditions(s,q,at,qid):
    common,refs=q.get("common_conditions",{}),q.get("common_refs",[])
    if not isinstance(common,dict) or not isinstance(refs,list):
        s.issue("Q04","common_condition_type",at,"公共条件表或引用数组不合法",qid)
        return
    for cid,row in common.items():
        pos=pointer_path(at+"/common_conditions",cid)
        protected=field(row,"protect_ids")
        if (not nonempty(cid) or not nonempty(field(row,"text")) or not ids(protected) or not protected
                or not set(protected)<=dict(entries(q["protect"])).keys()):
            s.issue("Q04","common_condition",pos,"公共条件须有内容及保护引用",qid)
        s.locations(field(row,"locators"),pos+"/locators",qid)
    parent=s.find("questions",q.get("parent_id"))
    parent_common=dict(entries(field(parent,"common_conditions")))
    found=set()
    for i,ref in enumerate(refs):
        pid,cid=field(ref,"qid"),field(ref,"condition_id")
        if not nonempty(pid) or not nonempty(cid) or pid!=q.get("parent_id") or cid not in parent_common:
            s.issue("Q04","common_condition_reference",pointer_path(at+"/common_refs",i),"公共条件不存在或不属于父题",qid)
        elif cid in found:
            s.issue("Q04","common_condition_duplicate",at+"/common_refs","公共条件引用重复",qid)
        else:
            found.add(cid)
    required={k for k,row in parent_common.items() if field(row,"protect_ids")}
    if not required<=found:
        s.issue("Q04","common_condition_missing",at+"/common_refs","遗漏父题必保公共条件",qid)


def validate_topics_objects(s):
    edges={}
    for cid,row in s.tables["chapters"].items():
        at=pointer_path("/chapters",cid)
        if not nonempty(field(row,"title")):
            s.issue("Q02","chapter_title",at,"章节须提供标题")
        if isinstance(row,dict) and "parent_id" in row:
            s.ref("chapters",row["parent_id"],at+"/parent_id","Q02")
            edges[cid]=row["parent_id"]
    for cid in graph_cycles(edges):
        s.issue("Q02","chapter_cycle",pointer_path("/chapters",cid),"章节引用成环")
    for tid,row in s.tables["topics"].items():
        at=pointer_path("/topics",tid)
        if not nonempty(field(row,"title")) or ("text" in dict(entries(row)) and not nonempty(row["text"])):
            s.issue("Q02","topic_content",at,"知识点标题和已登记内容须非空")
        s.refs("chapters",field(row,"chapter_ids",[]),at+"/chapter_ids","Q02")
        if "locators" in dict(entries(row)) or field(row,"text") and not nonempty(field(row,"authored_basis")):
            s.locations(field(row,"locators"),at+"/locators")
    for oid,row in s.tables["objects"].items():
        at=pointer_path("/objects",oid)
        if not one_of(field(row,"kind"),("formula","figure","table")):
            s.issue("Q04","object_type",at+"/kind","对象类型无效")
        rep=s.review.envelope(field(row,"representation"),s.label+at+"/representation","Q04",
                              lambda v: nonempty(v) or isinstance(v,dict) and bool(v))
        if rep is MISSING:
            s.pending("Q04","object_pending",at+"/representation","对象内容待核")
        if "locators" in dict(entries(row)) or not nonempty(field(row,"authored_basis")):
            s.locations(field(row,"locators"),at+"/locators")



def validate_evidence(s):
    r=s.review
    categories={"source_excerpt","reproducible_derivation","external_reference","exam_instruction","user_instruction"}
    for eid,ev in s.tables["evidence"].items():
        at=pointer_path("/evidence",eid)
        if not r.record(ev,s.label+at,"Q03",("kind","ref"),("scope","limits","verified_by")):
            continue
        kind,ref=ev["kind"],ev["ref"]
        locators=[]
        if one_of(kind,("source_excerpt","exam_instruction")) or isinstance(ref,dict) and "source_id" in ref:
            s.locate(ref,at+"/ref")
            locators=[ref]
        elif kind=="reproducible_derivation":
            steps=field(ref,"steps")
            locators=field(ref,"basis")
            s.locations(locators,at+"/ref/basis")
            if not isinstance(steps,list) or not steps or not all(nonempty(step) for step in steps):
                s.issue("Q03","derivation_evidence",at+"/ref/steps","推导须有可复核步骤")
        elif kind=="external_reference":
            if not all(nonempty(field(ref,name)) for name in ("citation","version","excerpt")):
                s.issue("Q03","external_evidence",at+"/ref","外证须有出处、版本及片段")
        elif kind=="user_instruction":
            if not nonempty(field(ref,"statement")) or not nonempty(field(ref,"task_id")):
                s.issue("Q03","user_evidence",at+"/ref","用户确认须能回查任务及明确要求")
        if not one_of(kind,categories) or ("scope" in ev and not nonempty(ev["scope"])):
            s.issue("Q03","evidence_type",at,"证据类型或范围无效")
        s.evidence_sources[eid]={field(loc,"source_id") for loc in values(locators) if nonempty(field(loc,"source_id"))}

    for aid,answer in s.tables["answers"].items():
        at=pointer_path("/answers",aid)
        if not r.record(answer,s.label+at,"Q03",("qid","origin","value","evidence_ids","verification"),
                        ("applicability","supersedes","note","raw")):
            continue
        qid=answer["qid"]
        q=s.ref("questions",qid,at+"/qid","Q03")
        if not one_of(answer["origin"],("source_record","derivation","external_reference","teacher_exam","user_input")) or \
                not one_of(answer["verification"],("unverified","supported","contested","rejected")):
            s.issue("Q03","answer_state",at,"答案来源或核实状态无效",qid)
        s.refs("evidence",answer["evidence_ids"],at+"/evidence_ids","Q03",qid)
        kinds={field(s.find("evidence",e),"kind") for e in values(answer["evidence_ids"])
               if isinstance(field(s.find("evidence",e),"kind"),str)}
        if answer["origin"]=="source_record" and "source_excerpt" not in kinds:
            s.issue("Q03","original_evidence",at,"原始答案需原文证据",qid)
        if answer["verification"]=="supported" and not kinds.intersection({"reproducible_derivation","external_reference"}):
            s.issue("Q03","professional_evidence",at,"专业核实需推导或适用外证",qid)
        if "supersedes" in answer:
            prev=s.ref("answers",answer["supersedes"],at+"/supersedes","Q03",qid)
            if prev.get("qid")!=qid:
                s.issue("Q03","answer_revision",at+"/supersedes","替代关系只能连接同题答案",qid)
        validate_answer_value(s,q,answer["value"],at+"/value",qid)
    for aid in graph_cycles({k:field(v,"supersedes") for k,v in s.tables["answers"].items() if field(v,"supersedes") is not None}):
        s.issue("Q03","answer_revision_cycle",pointer_path("/answers",aid),"答案替代成环")

    rules=field(field(s.data,"requirements"),"answer_policy",{})
    for cid,c in s.tables["confirmations"].items():
        at=pointer_path("/confirmations",cid)
        if not r.record(c,s.label+at,"Q03",("status","subject","scope","evidence_id"),("time",)):
            continue
        evidence=s.ref("evidence",c["evidence_id"],at+"/evidence_id","Q03")
        subject=c["subject"]
        if (not one_of(c["status"],("pending","accepted","rejected","revoked")) or not nonempty(c["scope"])
                or not nonempty(subject) or (subject not in s.tables["answers"] and subject not in dict(entries(rules)) and not pattern(REV,subject))
                or evidence.get("kind") not in ("user_instruction","exam_instruction")):
            s.issue("Q03","confirmation_invalid",at,"确认对象、范围、状态或证据无效")

    for qid,q in s.tables["questions"].items():
        at=pointer_path("/questions",qid)
        originals=r.envelope(field(q,"original_answers"),s.label+at+"/original_answers","Q03",ids,qid)
        for aid in values(originals):
            rec=s.ref("answers",aid,at+"/original_answers","Q03",qid)
            if rec.get("qid")!=qid or rec.get("origin")!="source_record":
                s.issue("Q03","original_track",at+"/original_answers","原始轨必须指向同题原始记录",qid)
        choices=field(q,"answer_use",{})
        if not isinstance(choices,dict):
            s.issue("Q03","field_type",at+"/answer_use","轨道须为键控对象",qid)
        for track,choice in entries(choices):
            pos=pointer_path(at+"/answer_use",track)
            if track not in TRACKS:
                s.issue("Q03","answer_track",pos,"未知答案轨道",qid)
                continue
            value=r.envelope(choice,s.label+pos,"Q03",lambda v:isinstance(v,dict),qid)
            if value is MISSING:
                if field(choice,"state")=="conflict":
                    c=s.ref("conflicts",field(choice,"conflict_id"),pos,"Q03",qid)
                    if field(c,"qid")!=qid:
                        s.issue("Q03","conflict_question",pos,"轨道冲突须属同题",qid)
                continue
            aid,scope=value.get("answer_id"),value.get("scope")
            answer=s.ref("answers",aid,pos+"/value/answer_id","Q03",qid)
            if answer.get("qid")!=qid or not nonempty(scope):
                s.issue("Q03","track_scope",pos,"轨道须引用同题答案并提供范围",qid)
                continue
            if track=="original" and aid not in values(originals):
                s.issue("Q03","original_track",pos,"原始选择缺相应原始记录",qid)
            if track=="professional" and answer.get("verification")!="supported":
                s.pending("Q03","professional_pending",pos,"专业选择缺核实证据",qid)
            confirmation=value.get("confirmation_id")
            ev=[s.find("evidence",e) for e in values(answer.get("evidence_ids"))]
            confirmed=False
            if "confirmation_id" in value:
                c=s.ref("confirmations",confirmation,pos+"/value/confirmation_id","Q03",qid)
                confirmed=c.get("status")=="accepted" and c.get("subject")==aid and c.get("scope")==scope
                if not confirmed:
                    s.issue("Q03","confirmation_scope",pos,"确认状态、答案或适用范围不匹配",qid)
            teaching=any(field(e,"kind")=="exam_instruction" and field(e,"scope")==scope for e in ev)
            if track=="exam" and not (teaching or confirmed):
                s.pending("Q03","exam_scope_pending",pos,"缺同范围考试依据或确认",qid)
            if "applicability" in answer and answer["applicability"]!=scope:
                s.issue("Q03","track_scope",pos,"候选答案适用范围与轨道范围冲突",qid)

    for cid,c in s.tables["conflicts"].items():
        at=pointer_path("/conflicts",cid)
        if not r.record(c,s.label+at,"Q03",("qid","answer_ids","status","at"),("resolution",)):
            continue
        qid=c["qid"]
        q=s.ref("questions",qid,at+"/qid","Q03")
        s.refs("answers",c["answer_ids"],at+"/answer_ids","Q03",qid)
        if (len(values(c["answer_ids"]))<2 or any(field(s.find("answers",aid),"qid")!=qid for aid in values(c["answer_ids"]))
                or lookup(s.data,c["at"]) is MISSING):
            s.issue("Q03","conflict_reference",at,"冲突须关联同题的至少两个有效候选和定位",qid)
        if c["status"]=="unresolved":
            s.pending("Q03","unresolved_conflict",at,"保留候选分歧，需 Agent 查证其适用条件",qid)
        elif c["status"]=="split_by_scope":
            mapping=c.get("resolution")
            resolved=[]
            for track,aid in entries(mapping):
                if track not in TRACKS:
                    continue
                chosen=field(field(field(q,"answer_use"),track),"value")
                if aid not in values(c["answer_ids"]) or field(chosen,"answer_id")!=aid:
                    s.issue("Q03","conflict_resolution",at,"分轨解析须匹配本题所选答案",qid)
                elif nonempty(aid) and nonempty(field(chosen,"scope")):
                    resolved.append((aid,chosen["scope"]))
            if len({aid for aid,_ in resolved})<2 or len({scope for _,scope in resolved})<2:
                s.issue("Q03","conflict_resolution",at,"合法分轨须有不同候选及不同范围",qid)
        elif c["status"]=="resolved":
            decision=c.get("resolution")
            s.ref("confirmations",field(decision,"confirmation_id"),at+"/resolution/confirmation_id","Q03",qid)
            if not nonempty(field(decision,"basis")):
                s.issue("Q03","conflict_resolution",at,"已解决冲突须记处理依据",qid)
        else:
            s.issue("Q03","conflict_status",at,"冲突状态无效",qid)
    r.manual("Q03",s.label+"/answers","由 Agent 复盘证据适用性、推导和答案正确性")


def validate_answer_value(s,q,value,at,qid):
    kind=field(value,"kind")
    qtype=q.get("type")
    if not one_of(kind,("options","slots","boolean","quantity","text")):
        s.issue("Q03","answer_value",at,"答案数据类型无效",qid)
        return
    required={"single_choice":"options","multi_choice":"options","fill":"slots","true_false":"boolean"}
    if isinstance(qtype,str) and qtype in required and kind!=required[qtype]:
        s.issue("Q03","answer_value",at,"答案类型和题型不匹配",qid)
    if kind=="options":
        choices=field(value,"option_ids")
        if not ids(choices) or not choices or not set(choices)<=dict(entries(q.get("options"))).keys() or \
                (qtype=="single_choice" and len(choices)!=1):
            s.issue("Q03","answer_options",at,"答案的稳定选项集合无效",qid)
    elif kind=="slots":
        slots=field(value,"values")
        if not isinstance(slots,dict) or set(slots)!=set(x for x in values(q.get("slots")) if isinstance(x,str)) or \
                any(v is None or (isinstance(v,str) and not nonempty(v)) for v in dict(entries(slots)).values()):
            s.issue("Q03","answer_slots",at,"填空答案须覆盖所有稳定空位",qid)
    elif kind=="quantity":
        if not numeric_text(field(value,"number")) or not nonempty(field(value,"unit")):
            s.issue("Q03","answer_quantity",at,"数量答案须有数值字符串和单位",qid)
    elif kind=="text" and not nonempty(field(value,"text",field(value,"value"))):
        s.issue("Q03","answer_text",at,"文字答案不能为空",qid)
    elif kind=="boolean" and type(field(value,"value")) is not bool:
        s.issue("Q03","answer_boolean",at,"判断答案须为布尔值",qid)


def validate_rules_and_counts(s):
    observed=s.data.get("observations",[])
    if not isinstance(observed,list):
        s.issue("Q02","field_type","/observations","题量观察须为数组")
    result=[]
    for i,row in enumerate(values(observed)):
        at=pointer_path("/observations",i)
        if not s.review.record(row,s.label+at,"Q02",("scope_id","source_id","locator","metric","level","count")):
            continue
        s.ref("sources",row["source_id"],at+"/source_id","Q01")
        s.locate(row["locator"],at+"/locator")
        s.review.envelope(row["count"],s.label+at+"/count","Q02",count)
        if not nonempty(row["scope_id"]) or row["source_id"]!=field(row["locator"],"source_id") or \
                not one_of(row["metric"],("declared","recognized")) or not one_of(row["level"],("top","child","unknown")):
            s.issue("Q02","observation_scope",at,"题量须明确范围、来源、口径和层级")
        else:
            result.append({k:row[k] for k in ("scope_id","source_id","metric","level","count")})
    s.review.findings["observations"]=result
    req=s.data.get("requirements",{})
    if not s.review.record(req,s.label+"/requirements","Q04",(),("answer_policy",)):
        return
    rules=req.get("answer_policy",{})
    if not isinstance(rules,dict):
        s.issue("Q04","policy_rules","/requirements/answer_policy","留空规则须按 ID 键控")
    for rid,row in entries(rules):
        at=pointer_path("/requirements/answer_policy",rid)
        if not s.review.record(row,s.label+at,"Q04",("policy","confirmation_id"),("id","qid","type","mode","scope")):
            continue
        if not one_of(row["policy"],("show","blank_requested")) or not any(k in row for k in ("qid","type","mode")):
            s.issue("Q04","policy_scope",at,"作答策略须限定题、题型或模式")
        if "id" in row and row["id"]!=rid:
            s.issue("Q04","policy_scope",at+"/id","冗余规则 ID 必须与键相符")
        if "qid" in row:
            s.ref("questions",row["qid"],at+"/qid","Q04")
        if ("type" in row and not one_of(row["type"],TYPES)) or ("mode" in row and not one_of(row["mode"],MODES)):
            s.issue("Q04","policy_scope",at,"题型或模式不合法")
        c=s.ref("confirmations",row["confirmation_id"],at+"/confirmation_id","Q04")
        if c.get("subject")!=rid or c.get("status")!="accepted" or ("scope" in row and row["scope"]!=c.get("scope")):
            s.issue("Q04","policy_confirmation",at,"缺失适用留空授权或授权范围不匹配")

    def check_conflict_envelopes(obj, at, qid=None):
        if isinstance(obj,dict):
            if obj.get("state")=="conflict":
                entry=s.ref("conflicts",obj.get("conflict_id"),at+"/conflict_id","Q03",qid)
                if qid is not None and entry.get("qid")!=qid:
                    s.issue("Q03","conflict_question",at,"冲突引用须属于同题",qid)
            for key,val in obj.items():
                if key!="extensions":
                    check_conflict_envelopes(val,pointer_path(at,key),key if at=="/questions" else qid)
        elif isinstance(obj,list):
            for i,val in enumerate(obj):
                check_conflict_envelopes(val,pointer_path(at,i),qid)
    check_conflict_envelopes(s.data,"")


PROTECT_KINDS = {"negation", "amount_unit", "sign", "formula", "condition", "choice_set",
                 "relation", "object", "key_point", "blank"}
MANDATORY_KINDS = {"calculation": {"amount_unit", "condition", "formula", "object"},
                   "proof": {"condition", "formula", "object"}}
BLANK_KEYS = {"prompt", "common_refs", "common_conditions", "objects", "options", "slots", "write_zone"}
ANSWER_KEYS = ("answer", "solution", "explanation", "hint", "result", "step", "hidden", "correct",
               "答案", "解析", "提示", "解题", "结果", "参考解")


def normalize_sign(value):
    return value.replace("−", "-")


def match_protected(kind, expected, actual):
    if kind == "amount_unit":
        if isinstance(actual, dict):
            keys = ("number", "unit") + (("quantity",) if "quantity" in expected else ())
            return all(key in actual and isinstance(actual[key], str)
                       and normalize_sign(actual[key]) == normalize_sign(expected[key]) for key in keys)
        if not isinstance(actual, str):
            return False
        quantity = (re.escape(normalize_sign(expected["quantity"])) + r"\s*=\s*"
                    if "quantity" in expected else "")
        number = re.escape(normalize_sign(expected["number"]))
        unit = re.escape(expected["unit"])
        return bool(re.search(r"(?<![0-9.＋+−-])" + quantity + number +
                              r"\s*" + unit + r"(?![A-Za-z0-9/²³·])", normalize_sign(actual)))
    if kind == "choice_set":
        actual = field(actual, "option_ids", actual)
        return ids(actual) and set(actual) == set(expected)
    if kind == "formula" and isinstance(actual, dict):
        return expected in (actual.get("raw"), actual.get("normalized"))
    if kind == "object":
        return actual == expected or field(actual, "object_id") == expected or (
            isinstance(actual, list) and any(item == expected or field(item, "object_id") == expected for item in actual))
    if isinstance(expected, str) and isinstance(actual, str):
        if kind in ("negation", "condition", "key_point"):
            return expected in actual
        if kind == "sign":
            literal = re.escape(normalize_sign(expected))
            return bool(re.search(r"(?<![+\d.-])" + literal + r"(?![\d.])", normalize_sign(actual)))
    return expected == actual


def validate_protection(s, q, at, qid):
    rules = q["protect"]
    if not isinstance(rules, dict) or not rules and (q.get("status", "active") == "active" or not nonempty(q.get("reason"))):
        s.issue("Q04", "protection_missing", at+"/protect", "有效题须登记必保信息；退役豁免须附理由", qid)
    present = set()
    objects = set()
    for i, ref in enumerate(values(q.get("object_refs"))):
        pos = pointer_path(at+"/object_refs", i)
        if s.review.record(ref, s.label+pos, "Q04", ("object_id", "role"), qid=qid):
            s.ref("objects", ref["object_id"], pos+"/object_id", "Q04", qid)
            if nonempty(ref["object_id"]):
                objects.add(ref["object_id"])
            if not one_of(ref["role"], ROLES):
                s.issue("Q04", "object_role", pos, "对象角色无效", qid)
    if "object_refs" in q and not isinstance(q["object_refs"], list):
        s.issue("Q04", "field_type", at+"/object_refs", "对象引用须为数组", qid)
    for pid, rule in entries(rules):
        pos = pointer_path(at+"/protect", pid)
        if not s.review.record(rule, s.label+pos, "Q04", ("kind", "at", "role", "expected"), ("when",), qid):
            continue
        kind, expected = rule["kind"], rule["expected"]
        if not nonempty(pid) or not one_of(kind, PROTECT_KINDS) or not one_of(rule["role"], ROLES):
            s.issue("Q04", "protection_type", pos, "保护 ID、类型或角色无效", qid)
            continue
        present.add(kind)
        when = rule.get("when", {})
        if not isinstance(when, dict) or set(when)-{"mode", "track"} or any(
            key in when and not one_of(when[key], allowed) for key,allowed in (("mode",MODES),("track",TRACKS))):
            s.issue("Q04", "protection_scope", pos+"/when", "保护范围限已知模式或轨道", qid)
        valid_value = (isinstance(expected, dict) and not (expected.keys()-{"number","unit","quantity"})
                       and numeric_text(expected.get("number")) and nonempty(expected.get("unit"))
                       and ("quantity" not in expected or nonempty(expected["quantity"]))) if kind=="amount_unit" else (
                       ids(expected) and bool(expected) if kind=="choice_set" else (
                       isinstance(expected, (dict,list)) and bool(expected) if kind=="relation" else (
                       type(expected) is bool if kind=="blank" else nonempty(expected))))
        parts = pointer_parts(rule["at"]) or []
        owned = len(parts)>=2 and ((parts[0]=="questions" and parts[1] in (qid,q.get("parent_id"))) or
                (parts[0]=="objects" and parts[1] in objects) or
                (parts[0]=="answers" and field(s.find("answers",parts[1]),"qid")==qid))
        if not valid_value or not owned:
            s.issue("Q04", "protection_reference", pos, "保护值类型无效、定位越过本题关系或找不到位置", qid)
            continue
        actual = lookup(s.data, rule["at"])
        if actual is MISSING or kind!="blank" and not match_protected(kind, expected, actual):
            s.issue("Q04", "protection_baseline", pos, "已登记必保字段与快照定位不匹配", qid)
    kind = q["type"]
    if one_of(kind, MANDATORY_KINDS) and q.get("status","active")=="active" and not present.intersection(MANDATORY_KINDS[kind]):
        s.pending("Q04","calculation_conditions_pending",at+"/protect","计算或证明所需前提及公式保护待核",qid)


def blank_violations(obj, path=""):
    if isinstance(obj, dict):
        for key, value in obj.items():
            normalized = re.sub(r"[^a-z]", "", key.lower())
            pos = pointer_path(path, key)
            if any(word in normalized or word in key for word in ANSWER_KEYS):
                yield pos
            yield from blank_violations(value, pos)
    elif isinstance(obj, list):
        for i,item in enumerate(obj):
            yield from blank_violations(item, pointer_path(path, i))
    elif isinstance(obj,str) and re.search(r"(?:答案|解析|提示|解)\s*[:：]", obj):
        yield path


def check_blank(s,q,b,at):
    payload=b["payload"]
    qid=b["subject"]["id"]
    def leak(location, code="blank_answer_leak"):
        s.review.issue("Q04",code,location,"留空块含禁止输出的字段、对象或可确定的答案内容",qid)
    for key in payload.keys()-BLANK_KEYS:
        leak(pointer_path(at+"/payload",key))
    for path in blank_violations(payload):
        leak(at+"/payload"+path)
    zone=payload.get("write_zone")
    if not isinstance(zone,dict) or zone.get("kind")!="blank" or type(zone.get("lines")) is not int or zone["lines"]<1:
        leak(at+"/payload/write_zone","blank_space_missing")
    allowed={field(ref,"object_id") for ref in values(q.get("object_refs"))
             if field(ref,"role") in ("prompt","condition") and nonempty(field(ref,"object_id"))}
    for i,obj in enumerate(values(payload.get("objects"))):
        oid=field(obj,"object_id",obj)
        if not nonempty(oid) or oid not in allowed or field(obj,"role","prompt") not in ("prompt","condition"):
            leak(pointer_path(at+"/payload/objects",i))
    if "objects" in payload and not isinstance(payload["objects"],list):
        leak(at+"/payload/objects")
    if isinstance(zone,dict) and zone.keys()-{"kind","lines","label"}:
        leak(at+"/payload/write_zone")
    for key in ("options","slots","common_conditions"):
        if key in payload and not isinstance(payload[key],list):
            leak(pointer_path(at+"/payload",key))
    fragments=[]
    for a in s.tables["answers"].values():
        v=field(a,"value")
        if field(a,"qid")==qid and field(v,"kind")=="quantity" and numeric_text(field(v,"number")) and nonempty(field(v,"unit")):
            fragments.append(("amount_unit",{"number":v["number"],"unit":v["unit"]}))
        text=field(v,"text",field(v,"value"))
        if field(a,"qid")==qid and field(v,"kind")=="text" and nonempty(text) and len(text.strip())>=4:
            fragments.append(("literal",text))
    for rule in dict(entries(q.get("protect"))).values():
        if field(rule,"role") in ("answer","explanation") and field(rule,"kind")=="formula" and nonempty(field(rule,"expected")):
            fragments.append(("formula",rule["expected"]))
    baseline=field(field(q,"prompt"),"value","")
    def text_leaks(value,path):
        if isinstance(value,str):
            for kind,expected in fragments:
                literal = kind in ("formula","literal")
                present = expected in value if literal else match_protected(kind,expected,value)
                already = isinstance(baseline,str) and expected in baseline if literal else match_protected(kind,expected,baseline)
                if present and not already:
                    leak(path)
                    break
        elif isinstance(value,list):
            for i,obj in enumerate(value):
                text_leaks(obj,pointer_path(path,i))
        elif isinstance(value,dict):
            for key,obj in value.items():
                text_leaks(obj,pointer_path(path,key))
    text_leaks(payload,at+"/payload")
    s.review.manual("Q04",at+"/payload","语义复核暗示、公式变形、图像、隐藏层和实际留白；私有数据保留原答案",qid)


def verify_reads(s, reads, at, baseline=None, bid=None):
    r=s.review
    if not isinstance(reads,list) or not reads:
        r.issue("Q05","reads_required",at,"需非空字段依赖数组")
        return [], True
    changed, seen, unverified = [], set(), False
    for i,row in enumerate(reads):
        pos=pointer_path(at,i)
        if not r.record(row,pos,"Q05",("block_id","pointer","value_sha256")):
            unverified=True
            continue
        block, pointer, digest=row["block_id"],row["pointer"],row["value_sha256"]
        parts=pointer_parts(pointer) or []
        if (not nonempty(block) or bid is not None and block!=bid or not parts or
            parts[0] not in (*MAPS,"course","order","requirements") or
            (parts[0] in MAPS and len(parts)<3) or not pattern(SHA,digest)):
            r.issue("Q05","read_reference",pos,"块、摘要或字段级依赖指针无效")
            unverified=True
            continue
        if (block,pointer) in seen:
            r.issue("Q05","read_duplicate",pos,"块内字段读依赖重复")
        seen.add((block,pointer))
        if baseline is not None:
            old=lookup(baseline,pointer)
            if old is MISSING or field_hash(old,pointer)!=digest:
                r.issue("Q05","read_baseline",pos,"引用不存在或已封存依赖摘要与基线不符")
                unverified=True
                continue
        current=lookup(s.data,pointer)
        if current is MISSING or field_hash(current,pointer)!=digest:
            changed.append(dict(block_id=block,pointer=pointer))
        elif len(parts)>1:
            table,key=parts[:2]
            if ((table=="sources" and key in s.unverified_sources) or
                (table=="evidence" and s.evidence_sources.get(key,set()) & s.unverified_sources)):
                unverified=True
                r.defer("Q05","read_source_pending",pos,"依赖的来源证据待复核")
    return changed, unverified


def check_projection(s, projection, label, policies):
    r=s.review
    r.mark("Q04")
    if isinstance(projection,dict) and "blocks" in projection:
        if not r.record(projection,label,"Q04",("schema_version","blocks")):
            return
        if projection["schema_version"]!="1.0":
            raise InputProblem(5,"unsupported_projection",label,"仅支持投影版本 1.0")
        blocks=projection["blocks"]
        if not isinstance(blocks,list) or not blocks:
            r.issue("Q04","projection_blocks",label+"/blocks","需非空投影块数组")
            return
        locations=[(pointer_path(label+"/blocks",i),b) for i,b in enumerate(blocks)]
    else:
        locations=[(label,projection)]
    seen=set()
    for at,b in locations:
        if not r.record(b,at,"Q04",("block_id","subject","mode","display_label","answer_policy","payload",
                                   "protection_map","reads"),("answer_track","answer_scope")):
            continue
        if not nonempty(b["block_id"]) or b["block_id"] in seen or not one_of(b["mode"],MODES) or not isinstance(b["payload"],dict):
            r.issue("Q04","block_identity",at,"块 ID 不唯一、模式无效或载荷不是对象")
            continue
        seen.add(b["block_id"])
        r.envelope(b["display_label"],at+"/display_label","Q02",nonempty)
        kind,qid=field(b["subject"],"kind"),field(b["subject"],"id")
        table={"question":"questions","topic":"topics"}.get(kind) if isinstance(kind,str) else None
        q=s.find(table,qid) if table else None
        if not isinstance(q,dict) or field(q,"status","active")!="active":
            r.issue("Q02","projection_subject",at+"/subject","投影须引用有效题目或知识点")
            continue
        policy=b["answer_policy"]
        if not one_of(policy,("blank_requested","show","not_applicable")):
            r.issue("Q04","projection_policy",at+"/answer_policy","投影作答策略无效",qid)
        requirements=field(field(s.data,"requirements"),"answer_policy",{})
        must_blank=policies.get(qid)=="blank_requested" or any(
            field(rule,"policy")=="blank_requested" and all(
                field(rule,k,v)==v for k,v in (("qid",qid),("type",field(q,"type")),("mode",b["mode"])))
            for rule in dict(entries(requirements)).values())
        if must_blank and policy!="blank_requested":
            r.issue("Q04","blank_policy_violation",at+"/answer_policy","任务要求留空",qid)
        if policy=="blank_requested":
            if kind!="question" or not must_blank:
                r.issue("Q04","blank_policy_unauthorized",at+"/answer_policy","留空需明确适用授权",qid)
            check_blank(s,q,b,at)
        elif policy=="show" and kind=="question":
            expected=field(field(field(q.get("answer_use"),b.get("answer_track") if isinstance(b.get("answer_track"),str) else ""),"value"),"answer_id")
            chosen=s.find("answers",expected)
            scope=field(field(field(q.get("answer_use"),b.get("answer_track") if isinstance(b.get("answer_track"),str) else ""),"value"),"scope")
            actual=b["payload"].get("answer")
            if not chosen or "answer_scope" in b and b["answer_scope"]!=scope or not isinstance(actual,dict) or actual.get("answer_id")!=expected:
                r.issue("Q03","projection_answer_track",at+"/payload/answer","所示答须关联有效指定轨道、范围与答案 ID",qid)
            elif field(chosen["value"],"kind") in ("options","slots","boolean","quantity"):
                if "value" not in actual or field_hash(actual["value"])!=field_hash(chosen["value"]):
                    r.issue("Q04","projected_answer_changed",at+"/payload/answer/value","结构化答案与所用轨道不一致",qid)
            r.manual("Q03",at+"/payload/answer","复核答案正确性及表达适用条件",qid)
        rules=dict(entries(q.get("protect")))
        maps=b["protection_map"]
        mapped=set()
        if not isinstance(maps,list):
            r.issue("Q04","protection_map_type",at+"/protection_map","须为数组",qid)
        for i,row in enumerate(values(maps)):
            pos=pointer_path(at+"/protection_map",i)
            if not r.record(row,pos,"Q04",("key","block_id","position","disposition","basis"),qid=qid):
                continue
            pid, disp = row["key"], row["disposition"]
            rule=rules.get(pid) if isinstance(pid,str) else None
            if not isinstance(rule,dict) or pid in mapped or row["block_id"]!=b["block_id"] or not nonempty(row["basis"]):
                r.issue("Q04","protection_map_reference",pos,"映射无有效保护项、定位范围或依据",qid)
                continue
            mapped.add(pid)
            position="/payload/prompt" if row["position"]=="prompt" else row["position"]
            actual=lookup(b,position) if isinstance(position,str) and position.startswith("/payload/") else MISSING
            if disp=="withheld" and policy=="blank_requested" and rule.get("role") in ("answer","explanation") and position=="private_only":
                continue
            if actual is MISSING or disp not in ("kept","equivalent") or (policy=="blank_requested" and rule.get("role") in ("answer","explanation")):
                r.issue("Q04","protection_not_mapped",pos,"保护项未落在有效输出或未按留空隐去",qid)
            elif disp=="equivalent":
                r.defer("Q04","equivalence_requires_review",pos,"改写等价性需要独立语义复核",qid)
                r.manual("Q04",pos,"对照原题、证据和输出判断等价",qid)
            elif rule.get("kind")!="blank" and not match_protected(rule.get("kind"),rule.get("expected"),actual):
                r.issue("Q04","protected_value_changed",at+position,"必保值缺失或变化",qid)
        for pid, rule in rules.items():
            guard=field(rule,"when",{})
            if pid not in mapped and field(guard,"mode",b["mode"])==b["mode"] and field(
                guard,"track",b.get("answer_track"))==b.get("answer_track"):
                r.issue("Q04","protection_omitted",pointer_path(at+"/protection_map",pid),"遗漏本投影适用的保护项",qid)
        common=field(q,"common_refs",[])
        if common:
            if b["payload"].get("common_refs")!=common:
                r.issue("Q04","shared_condition_omitted",at+"/payload/common_refs","投影遗漏共享条件关系",qid)
            for ref in values(common):
                parent=s.find("questions",field(ref,"qid"))
                text=field(field(field(parent,"common_conditions"),field(ref,"condition_id") if nonempty(field(ref,"condition_id")) else ""),"text")
                if nonempty(text) and not any(text in item for item in [b["payload"].get("prompt"),*values(b["payload"].get("common_conditions"))] if isinstance(item,str)):
                    r.defer("Q04","common_condition_render_pending",at+"/payload","需出示公共条件原文或核实同稿锚点",qid)
        for obj in values(field(q,"object_refs")):
            oid=field(obj,"object_id")
            if field(obj,"role") in ("prompt","condition") and nonempty(oid) and not match_protected("object",oid,b["payload"].get("objects")):
                r.issue("Q04","prompt_object_omitted",at+"/payload/objects","题干或条件对象没有出现在输出载荷",qid)
        r.mark("Q05")
        verify_reads(s,b["reads"],at+"/reads",s.data,b["block_id"])
        r.manual("Q04",at+"/payload","核否定作用域、单位与公式等价、原题关键条件和题型得分点",qid)


def verify_sources(s, root, allowed):
    affected = {}
    for qid,q in s.tables["questions"].items():
        refs={field(item,"source_id") for item in values(field(q,"locators")) if nonempty(field(item,"source_id"))}
        for a in s.tables["answers"].values():
            if field(a,"qid")==qid:
                for eid in values(field(a,"evidence_ids")):
                    if isinstance(eid,str):
                        refs.update(s.evidence_sources.get(eid,()))
        for sid in refs:
            affected.setdefault(sid,set()).add(qid)
    for sid,row in s.tables["sources"].items():
        rel,digest=field(row,"path"),field(row,"sha256")
        if not pattern(SHA,digest) or path_parts(rel) is None:
            continue
        at=pointer_path("/sources",sid)
        observed=None
        if rel not in allowed:
            code="source_not_authorized"
        elif field(row,"read_state")!="read":
            code="source_unverified"
        else:
            try:
                observed=hashlib.sha256(read_bytes(root,rel)).hexdigest()
            except InputProblem as error:
                if error.status==1:
                    s.issue("Q10",error.code,at+"/path",error.message)
                code="source_unavailable"
            else:
                code="source_changed" if digest!=observed else "matched"
        s.review.findings["source_digests"][sid]=dict(state=code,actual_sha256=observed,
                                                    affected_qids=sorted(affected.get(sid,())))
        if code!="matched":
            s.unverified_sources.add(sid)
            s.pending("Q01",code,at,"来源字节未能匹配；保留原记录并复核关联位置")
            for qid in sorted(affected.get(sid,())):
                s.review.manual("Q03",s.label+at,"核题干、对象和受影响答案证据",qid)


def check_original_records(s, baseline):
    for aid, answer in entries(field(baseline,"answers")):
        if field(answer,"origin")=="source_record":
            for name in ("qid","origin","value","evidence_ids","raw"):
                if field(answer,name,MISSING)!=field(s.find("answers",aid),name,MISSING):
                    s.issue("Q03","original_overwritten",pointer_path("/answers",aid)+"/"+name,
                            "原始记录需保留；新增答案候选或原文勘误记录",field(answer,"qid"))
    for qid,q in entries(field(baseline,"questions")):
        current=s.find("questions",qid)
        if not isinstance(current,dict):
            s.issue("Q02","history_question_removed",pointer_path("/questions",qid),"保留旧 ID，使用合并或退役状态",qid)
        old=field(field(q,"original_answers"),"value",[])
        new=field(field(current,"original_answers"),"value",[])
        if any(aid not in values(new) for aid in values(old)):
            s.issue("Q03","original_reference_removed",pointer_path("/questions",qid)+"/original_answers",
                    "历史原始答案引用需保留",qid)
    for sid,row in entries(field(baseline,"sources")):
        old=field(row,"sha256")
        if pattern(SHA,old) and field(s.find("sources",sid),"sha256")!=old:
            s.issue("Q01","source_history_changed",pointer_path("/sources",sid),"原来源摘要应保留，变化需另建来源 ID")
    for eid,row in entries(field(baseline,"evidence")):
        if field(row,"kind")=="source_excerpt" and row!=s.find("evidence",eid):
            s.issue("Q03","original_evidence_changed",pointer_path("/evidence",eid),"原文证据需保留，勘误另建记录")


def check_revisions(s,index,label,base,base_sha,current_sha,base_path,data_path):
    r=s.review
    r.mark("Q05")
    if not r.record(index,label,"Q05",("schema_version","course_id","revisions")):
        return {}
    rows=index["revisions"]
    if index["schema_version"]!="1.0" or index["course_id"]!=s.course or not isinstance(rows,dict):
        r.issue("Q05","revision_index_identity",label,"索引版本、课程身份或修订表不匹配")
        return {}
    edges={}
    for rev,row in rows.items():
        at=pointer_path(label+"/revisions",rev)
        required=("parent_rev","base_sha256","snapshot_sha256","snapshot_path","changes","reason","evidence_ids","approval","created_at")
        if not r.record(row,at,"Q05",required,("restores_rev",)):
            continue
        parent=row["parent_rev"]
        edges[rev]=parent
        if (not pattern(REV,rev) or not pattern(SHA,row["snapshot_sha256"]) or not path_parts(row["snapshot_path"])
            or not nonempty(row["reason"]) or not nonempty(row["created_at"])
            or not (nonempty(row["approval"]) or isinstance(row["approval"],dict) and bool(row["approval"]))
            or not ids(row["evidence_ids"]) or any(not s.find("evidence",eid) for eid in values(row["evidence_ids"]))
            or not isinstance(row["changes"],list) or any(not isinstance(c,dict) for c in values(row["changes"]))):
            r.issue("Q05","revision_record",at,"修订身份、快照引用、证据或变动记录无效")
        for i,change in enumerate(values(row["changes"])):
            if not isinstance(change,dict):
                continue
            pointer = change.get("pointer")
            if not pointer_parts(pointer) or not one_of(change.get("operation"),("add","remove","replace","restore")) or not (
                ("before_sha256" in change and "after_sha256" in change
                 and all(change[k] is None or pattern(SHA,change[k]) for k in ("before_sha256","after_sha256")))
                or pattern(REV,change.get("snapshot_rev")) and change["snapshot_rev"] in rows):
                r.issue("Q05","revision_change_reference",pointer_path(at+"/changes",i),"变动须声明指针、操作与前后摘要或可追溯快照")
        if parent is None:
            valid=row["base_sha256"] is None
        else:
            valid=(pattern(REV,parent) and pattern(REV,rev) and int(parent[1:])<int(rev[1:])
                   and pattern(SHA,row["base_sha256"]) and field(rows.get(parent),"snapshot_sha256")==row["base_sha256"])
        if not valid:
            r.issue("Q05","revision_parent",at+"/parent_rev","父修订须存在、比当前早并匹配基线摘要")
    for rev in graph_cycles(edges):
        r.issue("Q05","revision_cycle",pointer_path(label+"/revisions",rev),"修订链出现循环")
    if list(edges.values()).count(None)!=1:
        r.issue("Q05","revision_root",label+"/revisions","一个课程修订索引须有且仅有一个根")
    for rev,row in entries(rows):
        target=field(row,"restores_rev",MISSING)
        if target is MISSING:
            continue
        cursor=edges.get(rev)
        visited=set()
        while isinstance(cursor,str) and cursor not in visited and cursor!=target:
            visited.add(cursor)
            cursor=edges.get(cursor)
        if not isinstance(target,str) or cursor!=target or target not in rows:
            r.issue("Q05","revision_restore",pointer_path(label+"/revisions",rev)+"/restores_rev","回退必须引用祖先快照")
    for rev,sha,path in [(s.rev,current_sha,data_path)]+(
            [(field(base,"rev_id"),base_sha,base_path)] if base is not None else []):
        row=rows.get(rev) if isinstance(rev,str) else None
        if field(row,"snapshot_sha256")!=sha or field(row,"snapshot_path")!=path:
            r.issue("Q05","revision_snapshot_binding",label+"/revisions","当前或显式基线快照路径/字节与索引不匹配")
    return rows


def scope_ids(data, selector):
    ordered=selector["order_sensitive"]
    questions=dict(entries(field(data,"questions")))
    if ordered:
        top=list(values(field(data,"order")))
        keys=[item for qid in top for item in (qid,*values(field(questions.get(qid) if isinstance(qid,str) else None,"child_order")))]
    else:
        keys=sorted(questions)
    return [qid for qid in keys if isinstance(qid,str) and field(questions.get(qid),"status","active")=="active"
            and ("chapter_id" not in selector or selector["chapter_id"] in values(field(questions.get(qid),"chapter_ids")))
            and ("type" not in selector or selector["type"]==field(questions.get(qid),"type"))]


def check_manifest(s, manifest, label, base, base_sha, current_sha, revisions):
    r=s.review
    r.mark("Q05")
    if isinstance(manifest,dict) and "manifests" in manifest:
        if not r.record(manifest,label,"Q05",("schema_version","manifests")):
            return
        if manifest["schema_version"]!="1.0" or not isinstance(manifest["manifests"],list) or not manifest["manifests"]:
            raise InputProblem(5,"unsupported_manifest",label,"需版本 1.0 的非空清单数组")
        manifests=[(pointer_path(label+"/manifests",i),row) for i,row in enumerate(manifest["manifests"])]
    else:
        manifests=[(label,manifest)]
    identities=set()
    for at,row in manifests:
        mandatory=("artifact_id","artifact_rev","course_id","file","base_artifact_rev","mode","task_id",
                   "answer_policy","snapshot","reads")
        optional=("previous_rev","scope_selector","block_anchors","gates","layout_ref","expected_qids",
                  "protection_map","config_sha256","rules_sha256","content_sha256","answer_tracks","source_versions","object_versions")
        if not r.record(row,at,"Q05",mandatory,optional):
            continue
        aid,rev=row["artifact_id"],row["artifact_rev"]
        if (not nonempty(aid) or not nonempty(rev) or (aid,rev) in identities or row["course_id"]!=s.course or
            not one_of(row["mode"],MODES) or not nonempty(row["task_id"]) or
            not (one_of(row["answer_policy"],("show","blank_requested","not_applicable")) or isinstance(row["answer_policy"],dict)) or
            any(field(row,k) is not None and (not nonempty(row[k]) or row[k]==rev) for k in ("base_artifact_rev","previous_rev")) or
            any(k in row and not pattern(SHA,row[k]) for k in ("content_sha256","config_sha256","rules_sha256")) or
            not path_parts(field(row["file"],"path")) or not pattern(SHA,field(row["file"],"sha256")) or not nonempty(field(row["file"],"format"))):
            r.issue("Q05","artifact_identity",at,"成品身份、路径、策略或上游版本不合法")
            continue
        identities.add((aid,rev))
        related=[row[k] for k in ("base_artifact_rev","previous_rev") if row.get(k) is not None]
        known={field(item,"artifact_rev") for _,item in manifests if field(item,"artifact_id")==aid
               and nonempty(field(item,"artifact_rev"))}
        unknown_version=any(parent not in known for parent in related)
        if unknown_version:
            r.defer("Q05","artifact_version_pending",at,"共同成品版本或前次生效版本未提供；需查真实历史清单")
        for role in ("base_artifact_rev","previous_rev"):
            edges={field(item,"artifact_rev"):field(item,role) for _,item in manifests
                   if field(item,"artifact_id")==aid and nonempty(field(item,"artifact_rev"))}
            if list(graph_cycles(edges)):
                r.issue("Q05","artifact_version_cycle",at+"/"+role,"同一成品历史引用成环")
                unknown_version=True
        snap=row["snapshot"]
        use_rev,use_sha=field(snap,"rev_id"),field(snap,"sha256")
        if not pattern(REV,use_rev) or not pattern(SHA,use_sha):
            r.issue("Q05","artifact_snapshot",at+"/snapshot","需绑定快照修订及字节摘要")
            continue
        baseline=None
        for known,sha in ((s.data,current_sha),(base,base_sha)):
            if known is not None and field(known,"rev_id")==use_rev:
                if sha==use_sha:
                    baseline=known
                    break
                r.issue("Q05","artifact_baseline_digest",at+"/snapshot","同一修订字节摘要不符")
        if revisions and (use_rev not in revisions or field(revisions[use_rev],"snapshot_sha256")!=use_sha):
            r.issue("Q05","artifact_revision_reference",at+"/snapshot","快照未登记或与索引摘要不一致")
        pending=baseline is None
        if pending:
            r.defer("Q05","artifact_baseline_pending",at+"/snapshot","缺与清单同摘要的独立内容基线")
        changes, uncertain=verify_reads(s,row["reads"],at+"/reads",baseline)
        if "scope_selector" in row:
            selector=row["scope_selector"]
            if (not isinstance(selector,dict) or selector.get("version")!=1 or
                type(selector.get("version")) is not int or type(selector.get("order_sensitive")) is not bool or
                not pattern(SHA,selector.get("ids_sha256")) or
                ("chapter_id" in selector and not nonempty(selector["chapter_id"])) or
                ("type" in selector and not one_of(selector["type"],TYPES))):
                r.issue("Q05","artifact_scope_selector",at+"/scope_selector","范围选择器版本或形状不受支持")
                uncertain=True
            else:
                if baseline is not None and field_hash(scope_ids(baseline,selector))!=selector["ids_sha256"]:
                    r.issue("Q05","scope_baseline",at+"/scope_selector","题集摘要与历史快照不符")
                    uncertain=True
                if field_hash(scope_ids(s.data,selector))!=selector["ids_sha256"]:
                    changes.append(dict(block_id=None,pointer="/scope_selector"))
        state="needs_review" if pending or uncertain or unknown_version else "stale" if changes else "current"
        r.findings["artifacts"].append(dict(artifact_id=aid,artifact_rev=rev,state=state,changed_reads=changes))
        if state=="stale":
            r.issue("Q05","artifact_stale",at+"/reads","依赖字段或选题范围发生变化；仅报告待同步候选")


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise InputProblem(5,"invalid_arguments","cli","参数组合不受支持；请运行 --help")


def arguments(argv):
    parser=Parser(description="只读检查课程内容、输出投影及成品字段依赖；输出 UTF-8 JSON。")
    parser.add_argument("--course-root", required=True, help="明确授权的课程根目录")
    task=parser.add_mutually_exclusive_group(required=True)
    task.add_argument("--task", help="课程根相对任务单")
    task.add_argument("--task-stdin", action="store_true", help="从标准输入取得任务单")
    parser.add_argument("--data", required=True, help="内容快照")
    parser.add_argument("--base-data", help="只读基线快照")
    parser.add_argument("--manifest", help="已封存的成品读依赖清单")
    parser.add_argument("--projection", help="渲染前的课程投影")
    parser.add_argument("--revision-index", help="修订链索引")
    parser.add_argument("--report-out", help="经授权独占创建新报告")
    return parser.parse_args(argv)


def resolve_task(args,root,r):
    label=args.task if args.task is not None else "stdin"
    raw=read_bytes(root,args.task) if args.task is not None else sys.stdin.buffer.read()
    task=parse_json(raw,label)
    if not r.record(task,label,"Q10",("task_id","course_id","mode","read_paths"),
                    ("write_paths","read_only","required_checks","answer_policy","baseline","targets","allowed_fields")):
        raise InputProblem(1,"task_invalid",label,"任务单不满足最低授权契约")
    if nonempty(task["task_id"]):
        r.task_id=task["task_id"]
    reads,writes=task["read_paths"],task.get("write_paths",[])
    checks=task.get("required_checks",[])
    if (not r.task_id or not pattern(COURSE_ID,task["course_id"]) or not nonempty(task["mode"])
        or not ids(reads) or not ids(writes) or any(path_parts(p) is None for p in reads+writes)
        or not ids(checks) or not all(pattern(Q_ID,rule) for rule in checks)
        or type(task.get("read_only",True)) is not bool):
        raise InputProblem(1,"task_invalid",label,"课程、读写白名单、模式或必验项无效")
    if any(issue["type"]=="failed" for issue in r.issues):
        raise InputProblem(1,"task_invalid",label,"任务单有不支持的字段")
    r.required.update(checks)
    return task


def load_authorized(root,rel,task):
    if path_parts(rel) is None:
        raise InputProblem(1,"unsafe_path","cli","输入路径须为无回跳的课程内相对路径")
    if rel not in task["read_paths"]:
        raise InputProblem(1,"path_not_authorized",rel,"任务单未授权读取该路径")
    raw=read_bytes(root,rel)
    return parse_json(raw,rel), hashlib.sha256(raw).hexdigest()


def save_report(path,rel,r):
    try:
        with path.open("xb") as stream:
            r.outputs.append(dict(path=rel,kind="diagnostic"))
            stream.write(encoded(r.result()[1]))
    except FileExistsError as error:
        raise InputProblem(4,"report_exists",rel,"输出已存在，保留原文件") from error
    except OSError as error:
        if r.outputs and r.outputs[-1]["path"]==rel:
            r.outputs.pop()
            path.unlink(missing_ok=True)
        raise InputProblem(6,"report_unavailable",rel,"无法写入获准证据位置") from error


def encoded(value):
    return (json.dumps(value,ensure_ascii=False,indent=2)+"\n").encode("utf-8")


def main(argv=None):
    r=Review()
    try:
        args=arguments(argv)
        root_input=Path(args.course_root)
        if root_input.is_symlink() or getattr(root_input.lstat(),"st_file_attributes",0)&0x400:
            raise InputProblem(1,"unsafe_path","cli","课程根须为实际目录")
        root=root_input.resolve(strict=True)
        if not root.is_dir():
            raise InputProblem(6,"root_unavailable","cli","课程根不可用")
        task=resolve_task(args,root,r)
        report_path=None
        if args.report_out:
            if (task.get("read_only",True) or args.report_out not in task.get("write_paths",[])
                or args.report_out in task["read_paths"] or args.report_out==args.task):
                raise InputProblem(1,"write_not_authorized","cli","只读执行或缺少新诊断路径的明确写入授权")
            report_path=course_path(root,args.report_out)
            if report_path.exists():
                raise InputProblem(4,"report_exists",args.report_out,"输出已存在，保留原文件")
        data,sha=load_authorized(root,args.data,task)
        r.findings["snapshot"]={"path":args.data,"sha256":sha}
        s=Snapshot(data,r,args.data)
        s.validate()
        if s.course!=task["course_id"]:
            raise InputProblem(1,"course_mismatch",args.data+"/course/id","输入课程与任务授权不一致")
        r.mark("Q10")
        policies=task.get("answer_policy",{})
        if not isinstance(policies,dict) or any(s.find("questions",qid) is None or not one_of(v,("show","blank_requested"))
                                               for qid,v in entries(policies)):
            raise InputProblem(1,"task_policy_invalid","task/answer_policy","任务作答策略须引用同课题目并明确显示或留空")
        verify_sources(s,root,set(task["read_paths"]))
        base=base_sha=None
        if args.base_data:
            base,base_sha=load_authorized(root,args.base_data,task)
            if field(field(base,"course"),"id")!=s.course or field(base,"schema_version")!="1.0" or not pattern(REV,field(base,"rev_id")):
                raise InputProblem(1,"baseline_invalid",args.base_data,"基线版本、身份或课程无效")
            if field(base,"rev_id")==s.rev and base_sha!=sha:
                r.issue("Q05","duplicate_revision_bytes",args.base_data,"同一修订 ID 不得绑定不同字节")
            check_original_records(s,base)
            r.mark("Q05")
        revisions={}
        revrel=args.revision_index or field(s.data,"revision_store")
        if isinstance(revrel,str):
            if args.revision_index or revrel in task["read_paths"]:
                index,_=load_authorized(root,revrel,task)
                revisions=check_revisions(s,index,revrel,base,base_sha,sha,args.base_data,args.data)
            else:
                r.defer("Q05","revision_index_pending","/revision_store","已登记索引未获准读取")
        if args.manifest:
            evidence,_=load_authorized(root,args.manifest,task)
            check_manifest(s,evidence,args.manifest,base,base_sha,sha,revisions)
        r.findings["projection_state"]="not_run"
        if args.projection:
            projection,projection_sha=load_authorized(root,args.projection,task)
            r.findings["projection"]={"path":args.projection,"sha256":projection_sha}
            blocked=any(i["rule"] in ("Q01","Q02","Q03","Q04") and i["type"]=="failed" for i in r.issues)
            if not blocked:
                start=len(r.issues)
                check_projection(s,projection,args.projection,policies)
                statuses={item["type"] for item in r.issues[start:]}
                r.findings["projection_state"]=("failed" if "failed" in statuses else
                                               "insufficient_evidence" if "insufficient_evidence" in statuses else "passed")
        elif any(v=="blank_requested" for v in policies.values()):
            r.defer("Q04","blank_projection_pending","task/answer_policy","本次没有投影，无法检查实际留空")
        if report_path is not None:
            save_report(report_path,args.report_out,r)
    except InputProblem as error:
        r.abort(error)
    except OSError as error:
        r.abort(InputProblem(6,"environment_unavailable","cli",f"环境不可读（{error.__class__.__name__}）"))
    except RecursionError:
        r.abort(InputProblem(5,"input_depth","cli","输入嵌套超出本机处理范围"))
    status,result=r.result()
    sys.stdout.buffer.write(encoded(result))
    return status


if __name__=="__main__":
    sys.exit(main())

