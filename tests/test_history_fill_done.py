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
        self.assertEqual(index['by_id'], {'111': '2026-11-25', '222': 'manual'})    # 免檢不算；手填（工作進度算已填寫）→ 人工
        self.assertEqual(fill_done.match_done(item('改名了', inv='111'), index), '2026-11-25')   # 先比二代 ID
        self.assertEqual(fill_done.match_done(item('無ID橋', town='02.虎尾'), index), '2026-12-01')
        self.assertEqual(fill_done.match_done(item('無ID橋', town='01.斗六'), index), '')      # 鄉鎮不同不配
        self.assertEqual(fill_done.match_done(item('手填橋', inv='222'), index), fill_done.MANUAL)
        self.assertEqual(fill_done.match_done(item('手填橋', date='2027-01-01', inv='222'), index), fill_done.MANUAL)
        self.assertEqual(fill_done.match_done(item('王測試橋', date='2026-11-30', inv='111'), index), '')  # 填寫早於檢測：前一期
        self.assertEqual(fill_done.match_done(item('王測試橋'), {}), '')

    def test_same_logic_as_dashboard(self):
        """8.1.002：與工作進度同一套判斷：手填但網站尚無本期檢測紀錄不算；有檢測紀錄的手填算人工填寫完成。"""
        rows = [dict(BRIDGES[1], name='手填無檢測', inventory_id='501'),
                dict(BRIDGES[1], name='手填有檢測', inventory_id='502'),
                {'sheet': '01.斗六', 'name': '拆除橋', 'inventory_id': '503', 'done_kind': 'manual',
                 'special_note': '已拆除'},
                {'sheet': '01.斗六', 'name': '程式無日期', 'inventory_id': '504', 'done_kind': 'program'}]
        cache = {'records': {'502': {'inventory_id': '502', 'name': '手填有檢測', 'inspect_date': '2026-10-01'}}}
        index = fill_done.build_index(rows, cache)
        self.assertNotIn('501', index['by_id'])
        self.assertEqual(index['by_id']['502'], fill_done.MANUAL)
        self.assertNotIn('503', index['by_id'])
        self.assertEqual(index['by_id']['504'], fill_done.MANUAL)               # 程式填寫但沒日期：不顯示日期

    def test_serial_index(self):
        """8.1.002：歷史紀錄單一鄉鎮顯示總表序號（全部橋都收，不限已填寫）。"""
        rows = [dict(BRIDGES[0], serial='12'), dict(BRIDGES[1], serial=3.0), dict(BRIDGES[2], serial='5.0')]
        index = fill_done.build_index(rows)
        self.assertEqual(fill_done.match_serial(item('改名了', inv='111'), index), '12')
        self.assertEqual(fill_done.match_serial(item('手填橋', inv='222'), index), '3')
        self.assertEqual(fill_done.match_serial(item('無ID橋', town='02.虎尾'), index), '5')
        self.assertEqual(fill_done.match_serial(item('沒這橋'), index), '')
        self.assertEqual(fill_done.match_serial(item('王測試橋'), {}), '')

    def test_save_load_record(self):
        with tempfile.TemporaryDirectory() as td:
            fill_done.save_index(td, '總表/A', BRIDGES)
            self.assertEqual(fill_done.load_index(td, '總表/A')['by_id'], {'111': '2026-11-25', '222': 'manual'})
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
        return [panel.table.item(r, 2).text() for r in range(panel.table.rowCount())]

    def test_state_uses_symbol_and_text(self):
        self.assertEqual(state_of(item('a')), ('ready', '◐ 已核對，未完成'))
        self.assertEqual(state_of(dict(item('a'), pending=2)), ('todo', '● 待處理 2 筆'))
        self.assertEqual(state_of(dict(item('a'), pending=None)), ('new', '○ 未開始'))
        self.assertEqual(state_of(dict(item('a'), pending=2, fill_done='2026-11-25')), ('done', '✓ 已填寫'))
        self.assertIn('已審查、已填寫（系統填寫完成 2026-11-25）', history_text(dict(item('a'), fill_done='2026-11-25')))
        self.assertEqual(state_of(dict(item('a'), fill_done='manual')), ('done', '✓ 人工填寫完成'))
        self.assertIn('人工填寫完成', history_text(dict(item('a'), fill_done='manual')))

    def test_exempt_not_counted(self):
        """總表標示免檢／異動（例：其他檢測特殊情形寫「重複建檔」）：歷史紀錄顯示原因，不算進鄉鎮進度、不列在未完成。"""
        rows = [dict(BRIDGES[0], serial='1'),
                {'sheet': '01.斗六', 'township': '斗六', 'name': '重複橋', 'inventory_id': '444', 'special_note': '重複建檔'},
                {'sheet': '01.斗六', 'township': '斗六', 'name': '拆橋', 'inventory_id': '', 'special_note': '資料標示已拆除'}]
        index = fill_done.build_index(rows)
        self.assertEqual(fill_done.match_exempt(item('改名', inv='444'), index), '重複建檔')
        self.assertEqual(fill_done.match_exempt(item('拆橋'), index), '已拆除')
        self.assertEqual(fill_done.match_exempt(item('王測試橋', inv='111'), index), '')
        self.assertEqual(state_of(dict(item('重複橋'), exempt='重複建檔')), ('exempt', '⊘ 免檢／異動（重複建檔）'))
        self.assertIn('不列入進度', history_text(dict(item('重複橋'), exempt='重複建檔')))
        panel = self.panel()
        sessions = [dict(s) for s in panel.sessions]
        sessions.append(dict(item('斗六9號橋', town='01.斗六'), book='甲表', exempt='重複建檔'))
        panel.load(sessions, '甲表')
        self.assertEqual([panel.towns.item(i).data(256) for i in range(2)],
                         [('全部鄉鎮', 1, 3, 0), ('01.斗六', 1, 1, 0)])                # 免檢不算分母
        self.assertIn('斗六9號橋', self.names(panel))                          # 「全部」仍列出（灰色）
        self.assertIn('另 1 筆免檢／異動或較早紀錄', panel.count.text())
        panel.set_mode('open')
        self.assertNotIn('斗六9號橋', self.names(panel))                       # 不列在未完成

    def test_town_total_from_list(self):
        """鄉鎮分母＝總表橋數扣免檢（同工作進度），另標「尚未掃描 N 座」；總表有但完全沒掃過的鄉鎮也列出。"""
        rows = [BRIDGES[0], {'sheet': '01.斗六', 'township': '斗六', 'name': '斗六1號橋', 'inventory_id': ''},
                {'sheet': '01.斗六', 'township': '斗六', 'name': '沒掃橋', 'inventory_id': '555'},
                {'sheet': '01.斗六', 'township': '斗六', 'name': '重複橋', 'inventory_id': '444', 'special_note': '重複建檔'},
                {'sheet': '04.土庫', 'township': '土庫', 'name': '土庫橋', 'inventory_id': '666'},
                {'sheet': '03.虎尾', 'township': '虎尾', 'name': '虎尾2號橋', 'inventory_id': '777'}]
        index = fill_done.build_index(rows)
        panel = self.panel()
        items = [i for i in panel.sessions if i.get('book') == '甲表']
        totals = fill_done.unscanned_by_town(items, index)
        self.assertEqual(totals, {'斗六': (3, 2), '土庫': (1, 1), '虎尾': (1, 0)})
        panel.load([dict(s) for s in panel.sessions], '甲表', totals={'甲表': totals})
        data = [panel.towns.item(i).data(256) for i in range(panel.towns.count())]
        self.assertEqual(data, [('全部鄉鎮', 1, 5, 3), ('01.斗六', 1, 3, 2), ('03.虎尾', 0, 1, 0), ('土庫', 0, 1, 1)])
        self.assertIn('2 座還沒有掃描紀錄', panel.towns.item(1).toolTip())
        panel.towns.setCurrentRow(3)
        self.assertEqual(self.names(panel), [])
        self.assertIn('還沒有掃描紀錄', panel.hint.text())

    def test_unscanned_bridges_listed(self):
        """8.6：總表有、還沒掃描的橋也列在清單（狀態「未掃描」），含改建後換橋名與 ID 的新橋；點開改為詢問是否掃描。"""
        rows = [{'sheet': '03.虎尾', 'name': '虎尾2號橋', 'inventory_id': '777', 'serial': '1'},
                {'sheet': '03.虎尾', 'name': '虎尾10號橋', 'inventory_id': '', 'serial': '2'},
                {'sheet': '03.虎尾', 'name': '舊橋', 'inventory_id': '801', 'serial': '3', 'special_note': '已改建\n新橋802'},
                {'sheet': '03.虎尾', 'name': '新橋', 'inventory_id': '802', 'serial': '3', 'inspect_date': '2026-12-02'},
                {'sheet': '03.虎尾', 'name': '同事填的橋', 'inventory_id': '803', 'serial': '4', 'done_manual': True,
                 'inspect_date': '2026-12-03'},
                {'sheet': '04.土庫', 'name': '土庫橋', 'inventory_id': '666', 'serial': '1'}]
        index = fill_done.build_index(rows)
        panel = self.panel(on_clear=lambda items: None)
        sessions = [fill_done.mark(dict(s), index) for s in panel.sessions]
        items = [i for i in sessions if i.get('book') == '甲表']
        missing = fill_done.unscanned_items(items, index, '甲表')
        self.assertEqual([i['bridge'] for i in missing], ['舊橋', '新橋', '同事填的橋', '土庫橋'])
        panel.load(sessions, '甲表', totals={'甲表': fill_done.unscanned_by_town(items, index)}, unscanned=missing)
        town = next(i for i in range(panel.towns.count()) if panel.towns.item(i).text() == '03.虎尾')
        panel.towns.setCurrentRow(town)
        table = [[panel.table.item(r, c).text() for c in (0, 1, 2, 4, 5, 6, 7)] for r in range(panel.table.rowCount())]
        self.assertEqual(table[2:], [['3', '802', '新橋', '2026-12-02', '✕ 未掃描', '—', '—'],      # 同序號依橋名
                                     ['3', '801', '舊橋', '—', '⊘ 免檢／異動（已改建）', '—', '—'],
                                     ['4', '803', '同事填的橋', '2026-12-03', '✓ 人工填寫完成（未掃描）', '—', '—']])
        self.assertEqual(panel.towns.item(town).data(256), ('03.虎尾', 1, 4, 2))
        self.assertTrue(any(panel.towns.item(i).text() == '04.土庫' for i in range(panel.towns.count())))
        panel.table.selectRow(2)
        self.assertEqual((panel.open_button.text(), panel.clear_button.isEnabled()), ('掃描這座橋', False))
        panel.table.selectRow(0)
        self.assertEqual((panel.open_button.text(), panel.clear_button.isEnabled()), ('開啟', True))
        panel.set_mode('open')
        self.assertIn('新橋', self.names(panel))
        self.assertNotIn('舊橋', self.names(panel))
        panel.search.setText('802')
        self.assertEqual(self.names(panel), ['新橋'])
        panel.set_mode('recent')
        self.assertNotIn('新橋', self.names(panel))
        old = {k: v for k, v in index.items() if k != 'bridges'}                # 更新前存的索引：免檢以外的也列得出來
        self.assertEqual({i['bridge'] for i in fill_done.unscanned_items(items, old)}, {'新橋', '同事填的橋', '土庫橋'})

    def test_done_date_column(self):
        panel = self.panel()
        panel.search.setText('斗六1號橋')
        self.assertEqual(panel.table.item(0, 6).text(), '2026-11-25')             # 總表系統填寫完成日期

    def test_same_bridge_counted_once(self):
        """同一座橋同年兩筆本期（例：2026-02-10 與 2026-12-14）：只算最新那筆，較早的灰色標「較早紀錄」。"""
        panel = self.panel()
        sessions = [dict(s) for s in panel.sessions]
        sessions.append(dict(item('虎尾2號橋', date='2026-02-10', town='03.虎尾', inv='777'), book='甲表', path='/x/old'))
        panel.load(sessions, '甲表')
        self.assertEqual([panel.towns.item(i).data(256) for i in range(3)],
                         [('全部鄉鎮', 1, 3, 0), ('01.斗六', 1, 1, 0), ('03.虎尾', 0, 2, 0)])
        old = next(i for i in panel.sessions if i['path'] == '/x/old')
        self.assertEqual(state_of(old), ('exempt', '↺ 較早紀錄（已有 2026-11-20）'))
        panel.set_mode('open')
        self.assertEqual(self.names(panel).count('虎尾2號橋'), 1)

    def test_pick_by_town_filter_search_recent(self):
        panel = self.panel()
        self.assertEqual(panel.book, '甲表')                                   # 目前同步的總表優先
        self.assertEqual(self.names(panel), ['斗六1號橋', '虎尾2號橋', '虎尾10號橋'])   # 2 號在 10 號前
        self.assertEqual([panel.towns.item(i).data(256) for i in range(3)],
                         [('全部鄉鎮', 1, 3, 0), ('01.斗六', 1, 1, 0), ('03.虎尾', 0, 2, 0)])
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

    def test_town_view_shows_serial_not_township(self):
        panel = self.panel()
        for row in panel.sessions:
            row['serial'] = {'虎尾10號橋': '2', '虎尾2號橋': '11'}.get(row['bridge'], '')
        panel.load(panel.sessions, '甲表')
        self.assertTrue(panel.table.isColumnHidden(0))                        # 全部鄉鎮：顯示鄉鎮、不顯示序號
        self.assertFalse(panel.table.isColumnHidden(3))
        panel.towns.setCurrentRow(2)
        self.assertFalse(panel.table.isColumnHidden(0))                       # 單一鄉鎮：序號在橋名前、鄉鎮隱藏
        self.assertTrue(panel.table.isColumnHidden(3))
        self.assertEqual(self.names(panel), ['虎尾10號橋', '虎尾2號橋'])          # 依序號排序（2 在 11 前）
        self.assertEqual(panel.table.item(0, 0).text(), '2')
        panel.table.selectRow(0)
        panel.open_selected()
        self.assertEqual(self.opened[0]['path'], '/x/虎尾10號橋')
        panel.towns.setCurrentRow(0)
        self.assertTrue(panel.table.isColumnHidden(0))
        self.assertEqual(self.names(panel), ['斗六1號橋', '虎尾2號橋', '虎尾10號橋'])   # 回到依橋名

    def test_open_after_sort_and_keep_place_on_reload(self):
        panel = self.panel()
        panel.table.sortItems(2, Qt.SortOrder.DescendingOrder)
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
