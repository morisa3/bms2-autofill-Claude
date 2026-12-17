"""7.9：歷史紀錄依總表「系統填寫完成」日期（檢測進度計算比對）標示已審查、已填寫（綠色）。"""
import tempfile
import unittest
from datetime import datetime

from PySide6.QtWidgets import QApplication, QMenu, QWidgetAction

from bridgefill.core import fill_done
from bridgefill.ui.dialogs_mixin import add_history_action, count_text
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


class HistoryMenuTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_done_item_is_green_action(self):
        done = dict(item('王測試橋'), fill_done='2026-11-25')
        plain = item('別的橋')
        self.assertIn('已審查、已填寫（系統填寫完成 2026-11-25）', history_text(done))
        self.assertTrue(history_text(done).startswith('✅'))
        self.assertNotIn('已填寫（系統', history_text(plain))
        self.assertEqual(count_text([done, plain]), '2 座，✅ 已填寫 1')
        self.assertEqual(count_text([plain]), '1 座')
        menu = QMenu()
        hits = []
        a = add_history_action(menu, done, lambda: hits.append('done'))
        b = add_history_action(menu, plain, lambda: hits.append('plain'))
        self.assertIsInstance(a, QWidgetAction)
        self.assertNotIsInstance(b, QWidgetAction)
        self.assertIn('color', a.defaultWidget().styleSheet())
        a.trigger()
        b.trigger()
        self.assertEqual(hits, ['done', 'plain'])

    def test_green_item_opens_its_own_path(self):
        """7.9.002：綠色項目點選要開啟該筆紀錄（之前 triggered 的 checked=False 蓋掉預設參數，開不了）。"""
        got = []
        menu = QMenu()
        for it in (dict(item('王測試橋'), fill_done='2026-11-25'), item('別的橋')):
            add_history_action(menu, it, lambda p=it['path']: got.append(p)).trigger()
        self.assertEqual(got, ['/x/王測試橋', '/x/別的橋'])


if __name__ == '__main__':
    unittest.main()
