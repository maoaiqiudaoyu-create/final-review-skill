"""Build or independently read back a compact, editable review sheet."""
import argparse
import io
import json
import os
import re
import sys
import tempfile
from hashlib import sha256
from pathlib import Path
from zipfile import BadZipFile

sys.dont_write_bytecode = True
from check_content import InputProblem, course_path
from patch_docx import read_package, package_document
from docx import Document
from docx.enum.text import WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor, Twips

COLORS = {"填空": "0000FF", "选择": "C0504D", "简答": "8064A2",
          "计算": "52762A", "程序设计": "52762A", "作图": "52762A",
          "判断": "C0504D", "名词解释": "8064A2", "综合应用": "52762A"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique_fields(pairs):
    values = {}
    for key, value in pairs:
        require(key not in values, f"重复字段或题号 {key}")
        values[key] = value
    return values


def paragraph(doc, kind="text"):
    p = doc.add_paragraph()
    fmt = p.paragraph_format
    fmt.widow_control = False
    fmt.keep_with_next = kind == "heading"
    fmt.space_before = Twips(36 if kind == "heading" else 0)
    fmt.space_after = Twips(18 if kind == "heading" else 8)
    fmt.line_spacing = 200 / 240 if kind == "text" else 1.0
    grid = OxmlElement("w:snapToGrid")
    grid.set(qn("w:val"), "0")
    p._p.get_or_add_pPr().find(qn("w:spacing")).addprevious(grid)
    return p


def write(p, text, color, font, heading=False):
    require(isinstance(text, str) and text.strip() and not re.search(r'[\x00-\x1f]', text),
            "空文本或非法换行，请用独立步骤")
    for part in re.split(r'(\{[~_][^{}]+\})', text):
        if not part:
            continue
        script = part.startswith(("{_", "{~"))
        if script:
            require(part.endswith("}"), "上下标未闭合")
        run = p.add_run(part[2:-1] if script else part)
        run.font.name = "Arial"
        run._element.rPr.rFonts.set(qn("w:eastAsia"), font)
        run.font.size = Pt(9 if heading else 5.5)
        run.font.color.rgb = RGBColor.from_string(color)
        run.bold = heading
        if script:
            if part[1] == "_":
                run.font.subscript = True
            else:
                run.font.superscript = True


def bookmark(p, number, key):
    start = OxmlElement("w:bookmarkStart")
    start.set(qn("w:id"), str(number))
    start.set(qn("w:name"), key)
    p._p.insert(1, start)
    end = OxmlElement("w:bookmarkEnd")
    end.set(qn("w:id"), str(number))
    p._p.append(end)


def build(plan, images):
    doc = Document()
    font = plan["font"]
    require(isinstance(font, str) and font.strip(), "指定实际可用的中文字体")
    doc.styles["Normal"].font.size = Pt(5.5)
    section = doc.sections[0]
    section.page_width, section.page_height = Twips(11906), Twips(16838)
    section.left_margin = section.right_margin = Twips(450)
    section.top_margin, section.bottom_margin = Twips(170), Twips(330)
    columns = section._sectPr.find(qn("w:cols"))
    columns.set(qn("w:num"), "3")
    columns.set(qn("w:space"), "170")
    section._sectPr.find(qn("w:docGrid")).set(qn("w:linePitch"), "300")
    expected = plan["expected"]
    breaks = plan.get("break_before", [])
    require(len(set(breaks)) == len(breaks) <= 2, "三栏最多两个不同分栏点")
    seen = set()
    kinds = set()
    for index, group in enumerate(plan["groups"]):
        kind = group["kind"]
        items = group["items"]
        require(kind in COLORS and kind not in kinds and items, "题型未知、重复或为空")
        kinds.add(kind)
        color = COLORS[kind]
        for position, item in enumerate(items):
            key = item["id"]
            require(re.fullmatch(r'q_[0-9a-f]{32}', key) and key not in seen, f"题号异常 {key}")
            spec = expected[key]
            require(isinstance(item.get("steps", []), list), f"步骤须为数组 {key}")
            allowed = {"id", "cue", "answer", "steps"}
            if kind == "选择":
                allowed.update(("letter", "note"))
            require(set(item) <= allowed, f"存在未处理的题目字段 {key}")
            require(spec["kind"] == kind, f"题型错位 {key}")
            if key in breaks:
                require(seen, "首题前不能分栏")
                spacer = paragraph(doc, "break")
                spacer.paragraph_format.line_spacing = Pt(1)
                spacer.paragraph_format.space_after = Pt(0)
                spacer.add_run().add_break(WD_BREAK.COLUMN)
            seen.add(key)
            if position == 0:
                title = f'{"一二三四五六七八九"[index]}、{kind}题（{len(items)} 题）'
                write(paragraph(doc, "heading"), title, "0F4C81", font, True)
            cue, answer = item["cue"], item["answer"]
            require(re.search(r'[\w\u4e00-\u9fff]', cue) and
                    not re.fullmatch(r'[第题\d.、\s]+', cue), f"缺题眼 {key}")
            require(answer.strip(), f"缺答案 {key}")
            short = kind in ("填空", "选择", "判断")
            p = paragraph(doc)
            if kind == "选择":
                letter = spec["letter"]
                require(re.fullmatch("[A-Z]+", letter) and item["letter"] == letter,
                        f"选项不一致 {key}")
                require(not re.fullmatch(r'[A-Z、，,（）()\s]+', answer), f"缺选项内容 {key}")
                write(p, cue + "→" + answer + "（" + letter + "）" + item.get("note", ""), color, font)
            else:
                write(p, cue + ("→" if short else "："), "FF0000", font)
                write(p, answer, color, font)
            bookmark(p, len(seen), key)
            lines = [p.text]
            figures = []
            for step in item.get("steps", []):
                if isinstance(step, str):
                    p = paragraph(doc)
                    write(p, step, color, font)
                    lines.append(p.text)
                else:
                    require(isinstance(step, dict) and set(step) == {"image", "width_pt"},
                            f"图件字段不完整 {key}")
                    raw = images[step["image"]]
                    figures.append(sha256(raw).hexdigest())
                    width = step["width_pt"]
                    require(0 < width <= 177 and raw.startswith(b"\x89PNG\r\n\x1a\n"), "图片尺寸或类型错误")
                    p.paragraph_format.keep_with_next = True
                    p = paragraph(doc, "picture")
                    p.alignment = 1
                    p.add_run().add_picture(io.BytesIO(raw), width=Pt(width))
            require(figures == spec.get("images", []), f"图件缺失或错配 {key}")
            if "step_count" in spec:
                require(len(lines)-1 == spec["step_count"], f"文字步骤数不符 {key}")
            tokens = spec["must"]
            require(isinstance(tokens, list) and tokens and all(
                isinstance(t, str) and t.strip() and t in "\n".join(lines) for t in tokens),
                f"必保信息缺失 {key}")
    require(seen and seen == set(expected) and set(breaks) <= seen, "题集或分栏锚点不匹配")
    stream = io.BytesIO()
    doc.save(stream)
    return stream.getvalue()


def signature(raw):
    parts = read_package(raw, "sheet.docx")
    package_document(parts, "sheet.docx")
    return {name: sha256(data).hexdigest() for name, data in parts.items()
            if name.startswith("word/")}


def create_candidate(path, raw):
    # Publish the complete candidate in one operation, never replace an existing file.
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
    try:
        os.link(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--course-root", required=True, type=Path)
    parser.add_argument("--plan", required=True)
    parser.add_argument("--image", action="append", default=[])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--build")
    mode.add_argument("--check")
    args = parser.parse_args()
    root = args.course_root.resolve(strict=True)
    output = course_path(root, args.build or args.check)
    require(output.suffix.lower() == ".docx", "仅支持 DOCX")
    plan = json.loads(course_path(root, args.plan).read_text(encoding="utf-8"),
                      object_pairs_hook=unique_fields)
    images = {name: course_path(root, name).read_bytes() for name in args.image}
    raw = build(plan, images)
    expected = signature(raw)
    if args.check:
        raw = output.read_bytes()
        actual = signature(raw)
        changed = sorted(k for k in actual.keys() | expected.keys() if actual.get(k) != expected.get(k))
        require(not changed, f"候选与计划部件存在差异，需复核 {changed[:8]}")
    else:
        create_candidate(output, raw)
    print(json.dumps({"questions": len(plan["expected"]), "sha256": sha256(raw).hexdigest(),
                      "visual": "not_run", "release_allowed": False}))


if __name__ == "__main__":
    try:
        main()
    except (InputProblem, ValueError, OSError, TypeError, KeyError, AttributeError, BadZipFile) as exc:
        sys.exit(f"一页纸检查失败：{exc}")
