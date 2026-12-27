"""並排檢核 A 左右雙表／B 合併差異表。"""
import os
import types
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtWidgets import QApplication, QWidget

from bridgefill.core.side_compare import AlignedCompareRow, CompareRow, CompareSection, SideCompareModel
from bridgefill.core.side_compare_merged import changes_of, render_merged_html, result_of
from bridgefill.ui.side_compare_dialog import VIEW_KEY, SideCompareWidget

app = QApplication.instance() or QApplication([])


def model():
    left = CompareRow('橋頭(A1)', '2', '1', '1', '1', '剝落', '修補', '1', '處', '<舊備註>', diff_status='changed',
                      diff_fields={'u', 'amount'}, u_delta=1, damage_url='https://example.invalid/1')
    right = CompareRow('橋頭(A1)', '2', '1', '1', '2', '剝落', '修補', '3', '處', '<舊備註>', diff_status='changed',
                       diff_fields={'u', 'amount'}, u_delta=1, damage_url='https://example.invalid/2')
    new = CompareRow('P1', '2', '1', '1', '1', '龜裂', '灌注', '2', 'm', '新缺失', diff_status='added')
    gone = CompareRow('P2', '2', '1', '1', '1', '滲水', '', '', '', '前期才有', diff_status='repaired')
    same = CompareRow('P3', '2', '1', '1', '1', '蜂窩', '', '', '', '沒有變')
    rows = [AlignedCompareRow(left, right), AlignedCompareRow(None, new), AlignedCompareRow(gone, None), AlignedCompareRow(same, same)]
    return SideCompareModel('甲橋', '1', '2024-01-01', '2026-01-01',
                            [CompareSection('橋台', '橋台', [left, gone, same], [right, new, same], rows)], {})


class Window(QWidget):
    def __init__(self, saved=None):
        super().__init__()
        self.saved = dict(saved or {})

    def layout_ratios(self):
        return dict(self.saved)

    def remember_setting(self, key, value):
        self.saved[key] = value


class MergedTests(unittest.TestCase):
    def test_rows_show_only_what_changed(self):
        rows = model().sections[0].aligned_rows
        self.assertEqual([result_of(r)[0] for r in rows], ['變動', '新增', '已維修', '相同'])
        self.assertEqual(changes_of(rows[0]), [('數量', '1', '3')])
        self.assertEqual(changes_of(rows[3]), [])
        html = render_merged_html(model())
        self.assertIn('2112 ▲', html)
        self.assertIn('&lt;舊備註&gt;', html)                       # 沒改的備註仍列出，且有跳脫
        self.assertNotIn('<舊備註>', html)
        for text in ('新缺失', '前期才有', '[前期照片]', '[本期照片]', 'name="comp-0"'):
            self.assertIn(text, html)

    def test_filters(self):
        self.assertNotIn('沒有變', render_merged_html(model(), only_diff=True))
        found = render_merged_html(model(), search='龜裂')
        self.assertIn('新缺失', found)
        self.assertNotIn('前期才有', found)
        self.assertIn('沒有符合目前篩選條件', render_merged_html(model(), search='找不到的字'))

    def test_switch_defaults_to_two_tables_and_is_remembered(self):
        window = Window()
        view = SideCompareWidget(window, model())
        self.assertEqual(view.view_switch.current_index(), 0)
        self.assertIn('前期檢測紀錄', view.browser.toPlainText())
        view.view_switch.set_index(1, emit=True)
        self.assertEqual(window.saved[VIEW_KEY], 'B')
        self.assertIn('改變了什麼', view.browser.toPlainText())
        self.assertEqual(SideCompareWidget(window, model()).view_switch.current_index(), 1)


if __name__ == '__main__':
    unittest.main()
