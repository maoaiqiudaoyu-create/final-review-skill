"""Self-contained tests using three synthetic questions, without WPS or a printer."""
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "course-review-builder" / "scripts"
sys.path.insert(0, str(SCRIPTS))
from crb import build, verify
from crb_bank import Bank
from crb_scan import digest, route


class PublicSkill(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.out = self.base / "draft"
        self.original = self.base / "sample.txt"
        questions = [
            dict(id="a", kind="填空", question="一小时有____分钟。", slots=["60"], must=["一小时"]),
            dict(id="b", kind="选择", question="下列哪个数是偶数？",
                 options=["A. 3", "B. 4"], letter="B", must=["偶数"]),
            dict(id="c", kind="判断", question="正方形有四条边。", verdict="√", must=["正方形"]),
        ]
        self.original.write_text("\n".join(
            " ".join([q["question"], *q.get("options", [])]) for q in questions
        ), encoding="utf-8")
        for i, q in enumerate(questions, 1):
            q.update(source="sample", loc=f"第{i}行")
        source = dict(course="基础练习", items=questions, sources={"sample": digest(self.original)},
                      counts={"填空": 1, "选择": 1, "判断": 1})
        self.cards = [
            dict(id="a", cue="一小时的分钟数", answer="60", short="60", analysis=["每小时等于60分钟。"], basis="时间换算"),
            dict(id="b", cue="3 和 4 中的偶数", answer="4", short="4", analysis=["4能被2整除。"], basis="偶数定义"),
            dict(id="c", cue="正方形有四条边", answer="√", short="√", analysis=["正方形属于四边形。"], basis="正方形定义"),
        ]
        self.write("source.json", source)
        self.write("answers.json", dict(items=self.cards))

    def write(self, name, data):
        (self.base / name).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def test_intent(self):
        for message, expected in [
            ("帮我整理一下", "pair"), ("只做一页纸", "sheet"),
            ("只查漏题", "inspect"), ("只改第5题答案", "edit"), ("这道题怎么算", "explain"),
        ]:
            with self.subTest(message=message):
                self.assertEqual(route(message, True, True), expected)

    def test_pair_and_readback(self):
        render = os.environ.get("CRB_RENDER") == "1"
        build(self.base, self.out, origins=[self.original], proxy=render)
        receipt = json.loads((self.out / "receipt.json").read_text(encoding="utf-8"))
        self.assertEqual(set(receipt["selected"]), {"outline", "sheet"})
        self.assertEqual(verify(self.base, self.out), {"verified": 2, "release_allowed": False})
        if render:
            self.assertNotIn("environment_error", receipt)
            for info in receipt["selected"].values():
                self.assertTrue(info["proxy_ok"], info)
        with self.assertRaises(ValueError):
            build(self.base, self.out, origins=[self.original], proxy=False)

    def test_changed_source(self):
        self.original.write_text("已更改", encoding="utf-8")
        with self.assertRaises(ValueError):
            build(self.base, self.out, origins=[self.original], proxy=False)
        self.assertFalse(self.out.exists())

    def test_bad_choice(self):
        self.cards[1]["short"] = "3"
        self.write("answers.json", dict(items=self.cards))
        with self.assertRaises(ValueError):
            Bank(self.base)


if __name__ == "__main__":
    unittest.main()
