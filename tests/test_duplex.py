"""Self-contained electrical fundamentals example. No course files required."""
from pathlib import Path
import os
import sys
import unittest
from io import BytesIO
from tempfile import TemporaryDirectory

from docx import Document
from docx.enum.text import WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt, RGBColor

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"course-review-builder"/"scripts"))
from crb_duplex import Sheet
from crb_duplex_flow import build, verify

FACES = [
    ("01  选择题", "A23D34", [
        ("恒压下电阻加倍，电流如何变？", "A 加倍   B 减半   → B，I = U / R"),
        ("两只 6 Ω 电阻并联，等效电阻？", "A 3 Ω   B 12 Ω   → A，等值并联减半"),
        ("电压表怎么接？", "A 串联   B 并联   → B，跨接被测元件")]),
    ("01  判断题", "134EB7", [
        ("串联电阻的电流相同。", "对。电荷只有一条通路。"),
        ("并联电阻的电流总相同。", "错。电压相同，电流还取决于阻值。"),
        ("理想电压表的内阻为零。", "错。内阻无限大，不分流。")]),
    ("02  名词解释", "70428A", [
        ("电流 I", "单位时间通过截面的电荷量，单位 A。"),
        ("电压 U", "电路中两点的电势差，单位 V。"),
        ("电功率 P", "单位时间内转换的电能，单位 W。")]),
    ("02  简答题", "70428A", [
        ("串联为什么分压？", "电流相同，阻值越大，分压越大。"),
        ("并联为什么分流？", "电压相同，阻值越小，支路电流越大。"),
        ("功率和电能有何区别？", "功率表示快慢，电能表示累计量。")]),
    ("03  公式速记", "386422", [
        ("欧姆定律 · 线性电阻", "I = U / R，电压除以电阻。"),
        ("直流电阻耗散功率", "P = UI = I²R = U² / R。"),
        ("恒功率用电器消耗的电能", "E = Pt，瓦乘秒得到焦耳。")]),
    ("03  计算题", "386422", [
        ("2 Ω 与 4 Ω 串联接 12 V，求电流。", "I = 12 / (2 + 4) = 2 A"),
        ("8 Ω 电阻流过 0.5 A，求功率。", "P = 0.5² × 8 = 2 W"),
        ("5 W 灯泡亮 2 分钟，求电能。", "E = 5 × (2 × 60) = 600 J")]),
]


def sample():
    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Mm(210), Mm(297)
    sec.left_margin = sec.right_margin = Mm(9)
    sec.top_margin = sec.bottom_margin = Mm(10)
    cols = sec._sectPr.find(qn("w:cols"))
    cols.set(qn("w:num"), "3")
    cols.set(qn("w:space"), "260")

    def line(text, color, size, keep=False):
        p = doc.add_paragraph()
        fmt = p.paragraph_format
        fmt.keep_with_next = keep
        fmt.line_spacing = 1.0
        fmt.space_after = Pt(1 if keep else 4)
        r = p.add_run(text)
        r.font.size, r.font.name = Pt(size), "Arial"
        r.font.color.rgb = RGBColor.from_string(color)
        r._element.rPr.rFonts.set(qn("w:eastAsia"), "Heiti SC")
        return p

    for i, (title, color, rows) in enumerate(FACES):
        if i in (2, 4):
            doc.add_paragraph().add_run().add_break(WD_BREAK.COLUMN)
        heading = line(title, "0F4C81", 12, True)
        level = OxmlElement("w:outlineLvl")
        level.set(qn("w:val"), "0")
        heading._p.get_or_add_pPr().append(level)
        for question, answer in rows:
            line(question, "C62418", 8, True)
            line(answer, color, 8)
    data = BytesIO()
    doc.save(data)
    return data.getvalue()


class Duplex(unittest.TestCase):
    def test_long_edge(self):
        s = Sheet(sample())
        plan = s.propose()
        order = s.verify(s.build(plan, 80), plan, 80)["page_order"]
        self.assertEqual([s.by_id[f[0]].kind for f in order],
                         ["选择", "名词解释", "公式", "计算", "简答", "判断"])
        self.assertEqual([len(f) for f in order], [7] * 6)  # heading + 3 question and answer pairs
        self.assertEqual([len(face) for card in plan["cards"] for face in card.values()], [3] * 6)

    def test_missing_group(self):
        s = Sheet(sample())
        plan = s.propose()
        plan["cards"][0]["front"].pop()
        with self.assertRaises(ValueError):
            s.order(plan)

    @unittest.skipUnless(os.getenv("CRB_RENDER"), "Requires LibreOffice")
    def test_render(self):
        with TemporaryDirectory() as t:
            src = Path(t).resolve() / "demo.docx"
            src.write_bytes(sample())
            work = src.parent / "trial"
            build(src, work)
            verify(src, work)
