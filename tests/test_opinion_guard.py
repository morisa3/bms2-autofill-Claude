"""8.5.001：護欄高度不足標準文字與總表「護欄高度不足」欄同一判斷。
例：本期護欄「高度不足」那筆檢測員記 U=1（前期 U=2），意見原本只看 U≧2 而漏掉。"""
import unittest

from bridgefill.core.opinion import Entry, standard_items

HEADER = {'道路等級': '鄉道', '檢測日期': '2026-12-04'}


def guard(remark, u):
    return Entry('k', '橋護欄', {'remark': remark, 'deterioration': '其他損傷'}, 2, 4, u)


def scan(height):
    return {'header': HEADER, 'rows': [{'component': '橋護欄', 'columns': {'橋護欄高度': height}, 'defects': []}]}


class GuardOpinionTests(unittest.TestCase):
    def first(self, entries, everything, current_scan=None):
        return standard_items(entries, HEADER, everything, current_scan=current_scan)[0]

    def test_u1_height_note_counts(self):
        low = guard('S1-All 高度不足(9m)＊2', 1)
        item = self.first([], [low])                                   # U=1 不在 U≧2 清單，但仍要帶入
        self.assertTrue(item.checked)
        self.assertIn('本橋道路等級屬鄉道', item.text)

    def test_low_railing_height_without_note(self):
        self.assertTrue(self.first([], [], scan('0.7')).checked)        # 2026 年起低於 110cm
        self.assertFalse(self.first([], [], scan('1.2')).checked)
        old = {'header': {'檢測日期': '2024-09-23'}, 'rows': scan('0.9')['rows']}
        self.assertFalse(standard_items([], {'檢測日期': '2024-09-23'}, [], current_scan=old)[0].checked)   # 之前標準 80cm

    def test_no_guard(self):
        self.assertFalse(self.first([], [guard('S1 積土植生', 2)]).checked)


if __name__ == '__main__':
    unittest.main()
