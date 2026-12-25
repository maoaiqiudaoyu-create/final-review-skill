"""Public 3.0 smoke tests. All inputs live in a temporary course directory."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

from pptx import Presentation

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "course-review-builder" / "scripts"))
from crb_bank import load, profile
from crb_delta import compare_both
from crb_flow import resume, start
from crb_intake import intake
from crb_intent import parse
from crb_preference import record
from crb_science import run


class PublicWorkflow(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.raw = self.root / "练习题.txt"
        self.raw.write_text("计算题\n1. 已知 U=9 V，R=3 kΩ，求电流 I。", encoding="utf-8")
        self.work = self.root / "work"

    def test_followup(self):
        first = parse("只生成大纲，不要一页纸", True, True)
        self.assertEqual(first["route"], "outline")
        self.assertEqual(parse("", True, True, first)["route"], "outline")
        self.assertEqual(parse("", False, True)["route"], "clarify")
        self.assertEqual(parse("改成只要一页纸", True, True, first)["route"], "sheet")

    def test_do_not_start_a_new_build(self):
        before = self.raw.read_bytes()
        for text in ("只查漏题", "讲一下第 1 题", "只改第 1 题答案", "撤销上次修改"):
            with self.subTest(text=text):
                self.assertEqual(start(text, [self.raw], self.work, True)["created"], [])
        self.assertEqual(list(self.root.iterdir()), [self.raw])
        self.assertEqual(self.raw.read_bytes(), before)

    def test_resume_checks_original(self):
        self.assertEqual(start("按以前的要求整理", [self.raw], self.work, True)["state"], "source_review")
        source = self.work / "bank" / "source.json"
        self.assertEqual(load(source)["counts"], {"计算": 1})
        self.assertEqual(resume(self.work)["state"], "source_review")
        before = source.read_bytes()
        self.raw.write_text("计算题\n1. 条件有变。", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "原始资料已变"):
            resume(self.work)
        self.assertEqual(source.read_bytes(), before)

    def test_option_reorder(self):
        a = dict(id="orig", kind="选择", question="哪个是奇数？", options=["A. 7", "B. 8"], letter="A")
        b = dict(a, id="updated", options=["A. 8", "B. 7"], letter="B")
        ok = compare_both([a], [b])
        self.assertTrue(ok["forward"][0]["option_reordered"])
        self.assertEqual(ok["proposed_ids"], {"updated": "orig"})
        stale = compare_both([a], [dict(b, letter="A")])
        self.assertTrue(stale["forward"][0]["answer_changed"])
        self.assertFalse(stale["proposed_ids"])

    def test_units(self):
        spec = dict(module="formula", expression="U/R", given={"U": "9 V", "R": "3 kΩ"},
                    variable="I", decimals=2, unit="mA")
        q = dict(question="已知 U=9 V，R=3 kΩ，求电流 I。")
        a = dict(answer="I=3.00 mA", short="I=3.00 mA", analysis=[], steps=[])
        self.assertAlmostEqual(run(spec, q, a)["SI"], .003)
        with self.assertRaises(ValueError):
            run(spec, q, dict(a, short="I=3 A"))

    def test_course_preference(self):
        events = self.root / "preference-events.json"
        record(events, "以后这门课选择答案色用AA1414", {"choice_color": "AA1414"}, "示例甲", "选择")
        self.assertEqual(profile(self.root, "示例甲")[0]["choice_color"], "AA1414")
        self.assertNotEqual(profile(self.root, "示例乙")[0]["choice_color"], "AA1414")

    def test_slide_census(self):
        deck = Presentation()
        for number in (1, 2):
            slide = deck.slides.add_slide(deck.slide_layouts[6])
            slide.shapes.add_textbox(0, 0, 3000000, 500000).text = f"填空题\n{number}. {number} 加 1 等于____。"
        path = self.root / "复习题.pptx"
        deck.save(path)
        info = intake("整理", [path], True)["inputs"][0]
        self.assertEqual(info["census"]["mode"], "independent-pptx")
        self.assertEqual(len(info["census"]["pages"]), 2)


if __name__ == "__main__":
    unittest.main()
