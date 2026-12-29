"""歷史紀錄：近期檢測、依日期分組、記住排序。"""
import os
import unittest
from datetime import date, datetime

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from bridgefill.core import recent_dates as R
from bridgefill.ui.history_panel import DATE_COL, NAME_COL, SERIAL_COL, STATE_COL, HistoryPanel

TODAY = date.today().isoformat()


def item(name, day, town='01.甲鄉', **more):
    return {'bridge': name, 'date': day, 'path': f'/x/{name}{day}', 'pending': 0, 'edits': 0, 'inventory_id': '', 'county': '',
            'township': town, 'book': '甲表', 'completed': False, 'filled': None, 'unsure': None,
            'updated': datetime(2026, 1, 5, 9, 0), **more}


ROWS = [item('甲1號橋', '2025-03-02', serial='1'), item('甲2號橋', '2025-03-05', serial='2'),
        item('甲10號橋', '2025-03-05', serial='10', fill_done='2025-03-06'), item('乙橋', '2025-03-05', '02.乙鎮', serial='1'),
        item('丙橋', '2025-02-01', '02.乙鎮', serial='2'), item('無日期橋', '', '02.乙鎮')]


class PickTests(unittest.TestCase):
    def test_ranges(self):
        today = date(2025, 3, 6)
        names = lambda choice, rows=ROWS, **k: [(d.isoformat(), [i['bridge'] for i in g]) for d, g in R.pick(rows, choice, today, **k)]
        self.assertEqual(names(R.LATEST), [('2025-03-05', ['甲2號橋', '甲10號橋', '乙橋'])])
        self.assertEqual([d for d, _ in names(R.DAYS_3)], ['2025-03-05'])                 # 3/4～3/6
        self.assertEqual([d for d, _ in names(R.DAYS_7)], ['2025-03-05', '2025-03-02'])
        self.assertEqual(names('2025-02-01'), [('2025-02-01', ['丙橋'])])
        future = [*ROWS, item('日期填錯橋', '2035-01-01')]
        self.assertEqual(names(R.LATEST, future)[0][0], '2025-03-05')
        self.assertEqual(names(R.LATEST, counts=lambda i: i['date'] < '2025-03-05')[0][0], '2025-03-02')

    def test_date_formats(self):
        for text in ('2025-03-05', '2025/3/5', '114/03/05', '2025-03-05 10:20'):
            self.assertEqual(R.day_of({'date': text}), date(2025, 3, 5), text)
        for text in ('', None, '—', '2025-13-40', '未檢測'):
            self.assertIsNone(R.day_of({'date': text}), text)
        self.assertEqual(R.day_text(date(2025, 3, 5)), '2025-03-05（三）')


class PanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def panel(self, rows=ROWS):
        self.opened = []
        panel = HistoryPanel(None, self.opened.append, lambda items: None)
        self.addCleanup(panel.deleteLater)
        panel.load([dict(r) for r in rows], '甲表')
        panel.show()
        return panel

    @staticmethod
    def rows(panel):
        """日期標題列回傳標題文字，其他列回傳橋名。"""
        table = panel.table
        first = 1 if table.isColumnHidden(SERIAL_COL) else 0
        return [(panel._item_at(r) or {}).get('bridge') or table.item(r, first).text() for r in range(table.rowCount())]

    @staticmethod
    def click(panel, col):
        head = panel.table.horizontalHeader()
        QTest.mouseClick(head.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(head.sectionViewportPosition(col) + 12, head.height() // 2))

    def choose(self, panel, key):
        index = panel.day_box.findData(key)
        panel.day_box.setCurrentIndex(index)
        panel.day_box.activated.emit(index)

    def test_latest_day_across_towns(self):
        panel = self.panel()
        self.assertFalse(panel.day_row.isVisible())
        panel.towns.setCurrentRow(1)
        panel.filter_buttons['dates'].click()
        self.assertTrue(panel.day_row.isVisible())
        self.assertEqual((panel.town, panel.towns.currentRow()), ('', 0))                  # 先看全部鄉鎮
        self.assertEqual(self.rows(panel), ['2025-03-05（三）　3 座，未完成 2 座', '甲2號橋', '甲10號橋', '乙橋'])
        self.assertIn('近期檢測（全部鄉鎮）：3 座', panel.count.text())
        panel.towns.setCurrentRow(1)                                                      # 左邊縮小到一個鄉鎮
        self.assertEqual(self.rows(panel), ['2025-03-05（三）　2 座，未完成 1 座', '甲2號橋', '甲10號橋'])
        panel.search.setText('丙')                                                        # 搜尋不受日期限制
        self.assertEqual(self.rows(panel), ['丙橋'])
        self.assertFalse(panel.day_row.isVisible())

    def test_choose_day_and_empty_range(self):
        panel = self.panel()
        panel.set_mode('dates')
        self.assertEqual([panel.day_box.itemText(i) for i in range(4, panel.day_box.count())],
                         ['2025-03-05（三）　3 座', '2025-03-02（日）　1 座', '2025-02-01（六）　1 座'])
        self.choose(panel, '2025-02-01')
        self.assertEqual(self.rows(panel), ['2025-02-01（六）　1 座，未完成 1 座', '丙橋'])
        self.choose(panel, R.DAYS_7)
        self.assertEqual(self.rows(panel), [])
        self.assertIn('最近一次檢測是 2025-03-05（三）', panel.hint.text())
        panel.load([*map(dict, ROWS), item('今天的橋', TODAY, unscanned=True, path='', updated=None)], '甲表')   # 重新整理後保留選擇
        self.assertEqual(self.rows(panel)[1:], ['今天的橋'])
        self.assertEqual(panel.day_box.currentData(), R.DAYS_7)

    def test_day_heading_is_not_a_bridge(self):
        panel = self.panel()
        panel.set_mode('dates')
        panel.table.selectAll()
        self.assertEqual(len(panel.selected()), 3)
        panel.table.clearSelection()
        panel.table.selectRow(0)
        panel.open_selected()
        self.assertEqual(self.opened, [])
        QTest.keyClick(panel.search, Qt.Key.Key_Return)                                  # Enter 開第一座橋，不是標題列
        self.assertEqual(self.opened[0]['bridge'], '甲2號橋')
        panel.keep_place(lambda: panel.load([dict(r) for r in ROWS], '甲表'))              # 背景更新後仍選同一座
        self.assertEqual([i['bridge'] for i in panel.selected()], ['甲2號橋'])
        panel.set_mode('all')                                                            # 標題列的合併儲存格不留到其他清單
        self.assertEqual(panel.table.columnSpan(0, 1), 1)
        self.assertEqual(panel.table.rowCount(), len(ROWS))

    def test_sort_inside_days(self):
        panel = self.panel()
        panel.set_mode('dates')
        self.choose(panel, '2025-03-05')
        self.click(panel, NAME_COL)
        self.assertEqual(self.rows(panel)[1:], ['乙橋', '甲2號橋', '甲10號橋'])
        self.click(panel, NAME_COL)
        self.assertEqual(self.rows(panel)[1:], ['甲10號橋', '甲2號橋', '乙橋'])
        self.assertIn('3 座', self.rows(panel)[0])                                        # 標題列留在最上面
        panel.set_mode('all')
        self.assertEqual(panel.sorts.get('list'), None)                                  # 兩種清單的排序分開記

    def test_sort_is_remembered(self):
        saved = []
        panel = self.panel()
        panel.keep_sort(None, saved.append)
        self.click(panel, DATE_COL)
        self.assertEqual(self.rows(panel)[-1], '無日期橋')                                 # 第一次點就是新的在前
        self.assertEqual(saved, [[DATE_COL, True]])
        panel.towns.setCurrentRow(1)
        self.assertEqual(self.rows(panel)[-1], '甲1號橋')                                  # 換鄉鎮不跳回序號
        panel.set_mode('open')
        self.assertEqual(self.rows(panel), ['甲2號橋', '甲1號橋'])
        panel.set_mode('all')
        self.click(panel, SERIAL_COL)                                                    # 點回預設排序：不再記
        self.assertEqual((panel.sorts, saved[-1]), ({}, None))
        panel.towns.setCurrentRow(0)
        self.assertEqual(self.rows(panel)[0], '丙橋')

    def test_saved_sort_restored(self):
        panel = self.panel()
        panel.keep_sort([DATE_COL, True], lambda sort: None)
        panel.fill()
        self.assertEqual(panel.table.item(0, DATE_COL).text(), '2025-03-05')
        for bad in (['x', 1], [99, True], 'abc', None, 5):
            other = self.panel()
            other.keep_sort(bad, None)
            self.assertEqual(other.sorts, {}, bad)
        panel.keep_sort([3, False], lambda sort: None)                                   # 依鄉鎮排序；看單一鄉鎮時該欄隱藏，改依序號
        panel.towns.setCurrentRow(1)
        self.assertEqual(self.rows(panel), ['甲1號橋', '甲2號橋', '甲10號橋'])
        self.assertEqual(panel.table.item(0, STATE_COL).text(), '◐ 已核對，未完成')


if __name__ == '__main__':
    unittest.main()
