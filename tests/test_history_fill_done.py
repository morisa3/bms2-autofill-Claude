"""7.9：歷史紀錄面板依總表「系統填寫完成」日期（檢測進度計算比對）標示已審查、已填寫（綠色）。"""
import tempfile
import unittest
from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from bridgefill.core import fill_done
from bridgefill.ui.history_panel import HistoryPanel, remember_recent, state_of
from bridgefill.ui.ui_constants import history_text

BRIDGES = [
    {'sheet': '01.斗六', 'township': '斗六', 'name': '王測試橋', 'inventory_id': '111', 'done_program': True, 'done_date': '2026-11-25'},
    {'sheet': '01.斗六', 'township': '斗六', 'name': '手填橋', 'inventory_id': '222', 'done_manual': True, 'done_date': ''},
    {'sheet': '02.虎尾', 'township': '虎尾', 'name': '無ID橋', 'inventory_id': '', 'done_program': True, 'done_date': '2026-12-01'},
    {'sheet': '02.虎尾', 'township': '虎尾', 'name': '免檢橋', 'inventory_id': '333', 'done_program': True,
     'done_date': '2026-12-01', 'exempt': True},
]


def item(bridge, date='2026-11-20', inv='', town='01.斗六'):
    return {'bridge': bridge, 'date': date, 'inventory_id': inv, 'township': town, 'pending': 0, 'edits': 1,
            'filled': 2, 'unsure': 0, 'updated': datetime(2026, 11, 26, 9, 0), 'path': f'/x/{bridge}'}


class FillDoneIndexTests(unittest.TestCase):
    def test_build_and_match(self):
        index = fill_done.build_index(BRIDGES)
        self.assertEqual(set(index['by_id']), {'111'})                    # 手填、免檢、無日期不算
        self.assertEqual(fill_done.match_done(item('改名了', inv='111'), index), '2026-11-25')   # 先比二代 ID
        self.assertEqual(fill_done.match_done(item('無ID橋', town='02.虎尾'), index), '2026-12-01')
        self.assertEqual(fill_done.match_done(item('無ID橋', town='01.斗六'), index), '')      # 鄉鎮不同不配
        self.assertEqual(fill_done.match_done(item('手填橋', inv='222'), index), '')
        self.assertEqual(fill_done.match_done(item('王測試橋', date='2026-11-30', inv='111'), index), '')  # 填寫早於檢測：前一期
        self.assertEqual(fill_done.match_done(item('王測試橋'), {}), '')

    def test_save_load_record(self):
        with tempfile.TemporaryDirectory() as td:
            fill_done.save_index(td, '總表/A', BRIDGES)
            self.assertEqual(fill_done.load_index(td, '總表/A')['by_id'], {'111': '2026-11-25'})
            fill_done.record_done(td, '總表/A', '444', '03.西螺', '新橋', '2026-12-17')
            index = fill_done.load_index(td, '總表/A')
            self.assertEqual(index['by_id']['444'], '2026-12-17')
            self.assertEqual(index['by_name']['西螺|新橋'], '2026-12-17')
            self.assertEqual(fill_done.load_index(td, '不存在'), {})


class HistoryPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def panel(self, **kwargs):
        self.opened = []
        panel = HistoryPanel(None, self.opened.append, **kwargs)
        self.addCleanup(panel.deleteLater)
        rows = [dict(item('虎尾10號橋', town='03.虎尾'), book='甲表'), dict(item('虎尾2號橋', town='03.虎尾', inv='777'), book='甲表'),
                dict(item('斗六1號橋', town='01.斗六'), book='甲表', fill_done='2026-11-25'),
                dict(item('西螺1號橋', town='02.西螺'), book='乙表', pending=3)]
        panel.load(rows, '甲表', ['/x/西螺1號橋', '/x/虎尾2號橋'])
        return panel

    @staticmethod
    def names(panel):
        return [panel.table.item(r, 0).text() for r in range(panel.table.rowCount())]

    def test_state_uses_symbol_and_text(self):
        self.assertEqual(state_of(item('a')), ('ready', '◐ 已核對，未完成'))
        self.assertEqual(state_of(dict(item('a'), pending=2)), ('todo', '● 待處理 2 筆'))
        self.assertEqual(state_of(dict(item('a'), pending=None)), ('new', '○ 未開始'))
        self.assertEqual(state_of(dict(item('a'), pending=2, fill_done='2026-11-25')), ('done', '✓ 已填寫'))
        self.assertIn('已審查、已填寫（系統填寫完成 2026-11-25）', history_text(dict(item('a'), fill_done='2026-11-25')))

    def test_pick_by_town_filter_search_recent(self):
        panel = self.panel()
        self.assertEqual(panel.book, '甲表')                                   # 目前同步的總表優先
        self.assertEqual(self.names(panel), ['斗六1號橋', '虎尾2號橋', '虎尾10號橋'])   # 2 號在 10 號前
        self.assertEqual([panel.towns.item(i).data(256) for i in range(3)],
                         [('全部鄉鎮', 1, 3), ('01.斗六', 1, 1), ('03.虎尾', 0, 2)])
        panel.towns.setCurrentRow(2)
        self.assertEqual(self.names(panel), ['虎尾2號橋', '虎尾10號橋'])
        panel.set_mode('done')
        self.assertEqual(self.names(panel), [])
        panel.towns.setCurrentRow(0)
        self.assertEqual(self.names(panel), ['斗六1號橋'])
        panel.search.setText('西螺')                                          # 搜尋跨總表
        self.assertEqual(self.names(panel), ['西螺1號橋'])
        panel.search.setText('777')                                          # 二代系統ID
        self.assertEqual(self.names(panel), ['虎尾2號橋'])
        panel.set_mode('recent')                                             # 依開啟順序
        self.assertEqual(self.names(panel), ['西螺1號橋', '虎尾2號橋'])

    def test_open_after_sort_and_keep_place_on_reload(self):
        panel = self.panel()
        panel.table.sortItems(0, Qt.SortOrder.DescendingOrder)
        panel.table.selectRow(0)
        panel.open_selected()                                                # 排序後開的仍是點選的那座
        self.assertEqual(self.opened[0]['path'], '/x/虎尾10號橋')
        panel.towns.setCurrentRow(2)
        panel.load(panel.sessions, '甲表')
        self.assertEqual((panel.town, len(self.names(panel))), ('03.虎尾', 2))     # 重開面板保留上次的鄉鎮

    def test_clear_selected(self):
        cleared = []
        panel = self.panel(on_clear=cleared.extend)
        self.assertFalse(panel.clear_button.isEnabled())
        panel.table.selectAll()
        self.assertFalse(panel.open_button.isEnabled())                      # 多選不能開啟
        panel.clear_button.click()
        self.assertEqual(len(cleared), 3)

    def test_recent_list(self):
        paths = []
        for name in ('a', 'b', 'a'):
            paths = remember_recent(paths, name, limit=2)
        self.assertEqual(paths, ['a', 'b'])


if __name__ == '__main__':
    unittest.main()
