"""規則表讀取（rules_v2）：使用中的規則表可讀、結構化欄位還原成判讀條件。"""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

from openpyxl import load_workbook
from bridgefill.core.conditions import condition
from bridgefill.core.conditions import keyword_score
from bridgefill.core.policy import automatic_plan, counted_by_sides
from bridgefill.core.rules_v2 import read_rules, synthesize_note

GUARD_NOTES = {                                        # 護欄高度分段：相鄰兩段不重疊、也不留空隙
    '2-55': '讀取到護欄高度小於0.30m時使用',
    '2-40': '優先選擇，或讀取到護欄高度大於等於0.85m小於1.10m時使用',
    '2-41': '讀取到護欄高度大於等於0.60m小於0.85m時使用',
    '2-42': '讀取到護欄高度大於等於0.30m小於0.60m時使用',
}


class CurrentRulesTests(unittest.TestCase):
    """使用中的規則表 1116：可讀取、劣化ID 不重複、主梁與橫隔梁／橋面板的劣化類型已區隔。"""

    def test_rules_file(self):
        from collections import Counter
        from bridgefill.core.data import component_repairs
        path = ROOT / 'templates' / 'rules' / '劣化說明與維修單價v3.xlsx'
        rules = read_rules(path)
        self.assertGreater(len(rules), 450)
        workbook = load_workbook(path, read_only=True)
        ids = Counter()
        for sheet in workbook.worksheets:
            rows = sheet.iter_rows(values_only=True)
            headers = list(next(rows, ()))
            if '劣化ID' in headers:
                ids.update(str(r[headers.index('劣化ID')]) for r in rows if r and r[headers.index('劣化ID')])
        workbook.close()
        self.assertEqual([k for k, v in ids.items() if v > 1], [])
        main = {r['deterioration'] for r in component_repairs(rules, '主梁') if '剝落' in r['deterioration']}
        self.assertNotIn('混凝土剝落、破碎、鋼筋外露、銹蝕', main)
        self.assertTrue(component_repairs(rules, '護床工'))


class SynthesizeTests(unittest.TestCase):
    def test_manual_and_keywords(self):
        self.assertEqual(synthesize_note({'處理方式': '手動', '任一關鍵字': '坑洞'}), '手動處理')
        self.assertEqual(synthesize_note({'任一關鍵字': '碎裂、破碎', '必要關鍵字': '鋼筋外露'}),
                         '有關鍵字[碎裂]與[鋼筋外露]或[破碎]與[鋼筋外露]即可使用')

    def test_required_words_apply_to_every_keyword(self):
        """抿石子剝落（任一：破損、剝落；必要：抿石子）：只寫「破損」不可對到。"""
        note = synthesize_note({'任一關鍵字': '破損、剝落', '必要關鍵字': '抿石子'})
        self.assertIsNone(keyword_score(note, 'S1 破損'))
        self.assertIsNone(keyword_score(note, 'S1 剝落'))
        self.assertIsNotNone(keyword_score(note, 'S1 抿石子破損'))
        self.assertIsNotNone(keyword_score(note, 'S1 抿石子剝落'))
        bolts = synthesize_note({'任一關鍵字': '生銹、銹蝕', '必要關鍵字': '螺栓群'})
        self.assertIsNone(keyword_score(bolts, 'G1 銹蝕'))          # 必要的不是鋼筋外露，銹蝕不可單獨成立

    def test_condition_words_inside_keywords_are_not_conditions(self):
        note = synthesize_note({'任一關鍵字': '限高、高度限制'})
        self.assertEqual(condition({'note': note}, {}, 'G1 限高 (4m)'), (True, False))

    def test_height_limit_sign_counts_sides(self):
        """限高牌：公尺是通行高度，數量是括號後的倍數（單向 1、雙向 2）；其他以處計價的規則不受影響。"""
        fields = {'任一關鍵字': '限高', '備註範本': '{位置} {樣態}。(m)*1'}
        rule = {'component': '主梁', 'pattern': '梁下通車高度限制', 'method': '梁下增設限高牌', 'unit': '處', 'price': '2500',
                'deterioration': '其他損傷', 'rule_id': '13-85', 'note': synthesize_note(fields), 'structured': fields}
        for remark, amount in (('G1 梁下通車高度限制。(4m)*1', '1'), ('G1 梁下通車高度限制。(4.2m)*2', '2'), ('G1 梁下通車高度限制。(4m)', '1')):
            with self.subTest(remark):
                got = automatic_plan({'deterioration': '其他損傷', 'remark': remark, 'method': '', 'unit': '', 'price': '', 'amount': '',
                                      'd_location': ''}, '主梁', [], [rule], {})
                self.assertFalse(got.review, got.reason)
                self.assertEqual((got.fields['amount'], got.fields['unit'], got.fields['price']), (amount, '處', '2500'))
        plain = dict(rule, structured={**fields, '備註範本': '{位置} {樣態}。(1處)'})
        self.assertFalse(counted_by_sides(plain))
        self.assertTrue(counted_by_sides(rule))

    def test_guardrail_range(self):
        note = synthesize_note({'條件欄位': '護欄高度', '最小值': 0.6, '最大值': 0.85, '條件單位': 'm'})
        self.assertEqual(condition({'note': note}, {'護欄高度(m)': '0.7'}), (True, False))
        self.assertEqual(condition({'note': note}, {'護欄高度(m)': '0.85'})[0], False)

    def test_guardrail_boundaries(self):
        expected = {'0.10': '2-55', '0.29': '2-55', '0.30': '2-42', '0.59': '2-42', '0.60': '2-41', '0.84': '2-41',
                    '0.85': '2-40', '1.09': '2-40', '1.10': None}
        for height, rule_id in expected.items():
            chosen = [k for k, note in GUARD_NOTES.items() if condition({'note': note}, {'護欄高度(m)': height})[0]]
            self.assertEqual(chosen, [rule_id] if rule_id else [], height)
        for note in GUARD_NOTES.values():
            self.assertEqual(condition({'note': note}, {}), (None, True))                 # 讀不到高度轉人工

    def test_no_guardrail_does_not_collide_with_2_28(self):
        self.assertIsNone(keyword_score('有關鍵字[未設置]即可使用', 'S1-L 無設置護欄。(10m)'))
        self.assertIsNone(keyword_score('有關鍵字[無設置護欄]或[未設置護欄]或[無護欄]即可使用', 'S1-L 護欄未設置。(10m)'))


if __name__ == '__main__':
    unittest.main()
