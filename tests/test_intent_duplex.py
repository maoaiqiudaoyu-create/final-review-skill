"""Scope and non-mutation tests for the optional cut-card derivative."""
from pathlib import Path
import unittest
from unittest.mock import patch

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"course-review-builder"/"scripts"))
from crb_flow import start
from crb_intake import intake
from crb_intent import parse


class DuplexIntent(unittest.TestCase):
    def test_derive_only(self):
        for query in (
            '做一份三栏双面裁切版',
            '电路一页纸做成三栏双面裁切版',
            '把现有一页纸改成双面裁切版',
            '用原来的一页纸，给我做双面裁切版，先不要改原文件',
            '按电路的双面试样做一份',
            '参照物理那份双面裁切试印版，给我也做一份',
            '只要双面复习卡，不要生成大纲和普通一页纸',
            '请把附件转成双面卡',
            '做三栏正反面裁切版，字号行距保持不变',
            '照之前的做法生成一页纸双面裁切打印版',
            '我要一份三栏双面裁切试印版',
            '用现有一页纸，另做一份双面裁切版',
            '照电路样张给我再做一份双面裁切一页纸',
            '参考电路的双面试样整理这批题目',
        ):
            with self.subTest(query=query):
                p = parse(query, False, True)
                self.assertEqual((p['route'], p['targets']), ('duplex', ['duplex']))
                self.assertFalse(p['read_only'])

    def test_inherit_only_in_active_work(self):
        request = parse('做一份双面裁切版', True)
        for message, attached in [('', True), ('继续', False)]:
            p = parse(message, True, attached, request)
            self.assertEqual((p['route'], p['targets']), ('duplex', ['duplex']))
        self.assertEqual(parse('', False, True, request)['route'], 'clarify')
        self.assertEqual(parse('', True, True, parse('只看双面卡', True))['route'], 'clarify')
        self.assertEqual(parse('最终打印版', True, True, request)['route'], 'sheet')
        self.assertEqual(parse('只要普通一页纸，不做双面裁切', True, True, request)['route'], 'sheet')

    def test_no_extra_outputs(self):
        for query, route in (
            ('按以前的要求整理', 'pair'), ('生成最终打印版', 'sheet'),
            ('整理但不要改原件', 'pair'), ('只生成大纲，不要一页纸', 'outline'),
            ('只做一页纸，不要生成大纲', 'sheet'),
            ('按以前的要求整理，不要双面裁切版', 'pair'),
            ('只做一页纸，双面裁切版不要做', 'sheet'),
            ('参考电路双面裁切样张，只生成普通一页纸', 'sheet'),
            ('参考双面试样，生成大纲', 'outline'),
            ('先不生成双面裁切版，只做大纲', 'outline'),
            ('只交普通一页纸，双面卡不用', 'sheet'),
            ('看看这份双面裁切版有没有问题', 'inspect'),
            ('只读检查这份双面复习卡', 'inspect'),
            ('双面裁切版为什么左右对调', 'explain'),
            ('只改双面裁切版第5题，不要同步其他版本', 'edit'),
            ('只把第5题改成双面卡上的答案', 'edit'),
            ('只改第5题，不要同步双面裁切版', 'edit'),
            ('同步双面裁切版', 'sync'), ('撤销上次双面卡的修改', 'sync'),
        ):
            with self.subTest(query=query):
                self.assertEqual(parse(query, True, True)['route'], route)
        for query in ('双面打印', '不要双面裁切版', '不需要双面裁切版',
                      '双面试印样张', '试一下双面打印可以吗',
                      '能生成双面裁切卡吗？', '先给双面裁切版方案，不要生成文件',
                      '只讨论做双面裁切的方案', '不要把一页纸改成双面裁切版',
                      '我刚刚做了一份双面裁切版', '我没有让你做双面试印版',
                      '写一份制作双面卡的方案', '双面裁切版只做第5题',
                      '如果要做双面裁切版，怎么处理', '已经做过双面卡了'):
            with self.subTest(query=query):
                self.assertTrue(parse(query, True, True)['read_only'])

    def test_extra_requires_an_explicit_target(self):
        for query, expected in (
            ('按以前的要求整理，另加一份双面裁切版', {'outline', 'sheet', 'duplex'}),
            ('只生成大纲和双面卡', {'outline', 'duplex'}),
            ('普通一页纸和双面裁切版各做一份', {'sheet', 'duplex'}),
            ('做一页纸，另外再给我一份双面裁切版', {'sheet', 'duplex'}),
            ('双面裁切试印版和一页纸都要', {'sheet', 'duplex'}),
        ):
            with self.subTest(query=query):
                plan = parse(query, True, True)
                self.assertEqual(plan['route'], 'custom')
                self.assertEqual(set(plan['targets']), expected)

    def test_no_regular_creation_or_intake(self):
        for query in ('做双面卡', '生成大纲和双面裁切版', '只看这张双面卡'):
            with self.subTest(query=query), patch('crb_intake.inventory', side_effect=AssertionError), \
                 patch('crb_flow.ordinary', side_effect=AssertionError):
                self.assertEqual(intake(query, [Path('absent.docx')], True)['inputs'], [])
                self.assertEqual(start(query, [Path('absent.docx')], Path('absent'), True)['created'], [])


if __name__ == '__main__':
    unittest.main()
