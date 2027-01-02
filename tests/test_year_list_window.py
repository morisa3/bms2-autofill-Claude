"""建立新年度總表的視窗：在本機模擬網站走完六個步驟（不連線到真正的網站）。"""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_main_window as base
from openpyxl import load_workbook
from test_scan_window import MockSite
from test_year_list import old_list

from bridgefill.core import bridge_list, prior_choice, year_list as yl
from bridgefill.ui import year_list

SEARCH = """<div id="maincontent"><form method="get" action="/bms3/inspect/inspect/result/"><table>
<tr><td>檢測日期</td><td><input type="text" name="d1"><input type="text" name="d2"></td></tr></table>
<input id="bridge_name" name="bridge_name"><input type="submit" value="開始查詢"></form></div>"""


def basic_page(cycle):
    return ('<input id="total_length" value="20"><input id="width_max" value="8"><table>'
            f'<tr><th>定期檢測週期</th><td>{cycle}(月/次)</td></tr><tr><th>所在區鄉</th><td>鹿谷</td></tr></table>')


class YearListWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.host = base.MainWindowTests('test_steps_and_other_functions_menu')
        base.MainWindowTests.setUpClass()

    @classmethod
    def tearDownClass(cls):
        base.MainWindowTests.tearDownClass()

    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        saved = dict(MockSite.pages)
        self.addCleanup(setattr, MockSite, 'pages', saved)
        mine = {
            r'^/bms3/inspect/inspect/search/$': SEARCH,
            r'result/\?d1=2024-01-01&d2=2024-12-31': base.search_results(('8', '7', '2024-12-05', '測試橋')),
            r'result/\?d1=2025-01-01&d2=2025-12-31': base.search_results(('28', '77', '2025-04-01', '每年橋'), ('38', '78', '2025-05-01', '兩年橋')),
            r'inventory/edit/8/': basic_page(24), r'inventory/edit/28/': basic_page(12), r'inventory/edit/38/': basic_page(24)}
        MockSite.pages = {**mine, **{k: v for k, v in saved.items() if k not in mine}}      # 先比對到的先用
        self.win = self.host.open_window(str(self.folder))
        self.win.schedule_dir = self.folder / 'schedule'
        self.addCleanup(self.host.close, self.win)
        self.told = []
        for patch in (mock.patch.object(year_list, 'EXPORTED_LISTS_DIR', self.folder / 'lists'),
                      mock.patch.object(year_list.YearListDialog, 'tell', lambda _self, text: bool(self.told.append(text)))):
            patch.start()
            self.addCleanup(patch.stop)

    def open(self, **settings):
        state = yl.new_state(115)                          # 模擬網站的本期是 2026 年
        state['settings'].update(settings)
        dialog = year_list.YearListDialog(self.win, state)
        self.win._year_list = dialog
        dialog.show()
        return dialog

    def test_whole_flow(self):
        old = old_list(self.folder / '113年舊總表.xlsx', {'01.鹿谷': [
            {'二代系統ID': 8, '橋梁名稱': '測試橋', '下橋路徑': 'D', '大梁高度': 1.5}, {'二代系統ID': 99, '橋梁名稱': '舊橋', '其他檢測特殊情形': '已拆除'}]})
        dialog = self.open(old_path=str(old))
        MockSite.requests.clear()
        dialog.next()                                      # 第1步 → 直接開始查詢
        self.assertEqual(self.told, [])
        self.assertEqual(dialog.stack.currentIndex(), 1)
        self.assertEqual(list(yl.site_bridges(dialog.state)), ['8', '28'])           # 加查那年的兩年橋不加入
        self.assertFalse(self.win.busy)
        dialog.next()
        self.assertEqual(dialog.stack.currentIndex(), 2)
        self.assertEqual([p['key'] for p in dialog.pages[2].shown], ['01.鹿谷!3'])
        dialog.next()
        page = dialog.pages[3]
        page.list.selectRow(0)
        page.rule.setCurrentIndex(page.rule.findData('2024'))
        page.set_rule()
        self.assertIn('已指定', page.list.item(0, 5).text())
        dialog.next()
        self.assertIn('2 座', dialog.pages[4].head.text())
        dialog.next()                                      # 產生總表
        self.assertEqual((self.told, dialog.stack.currentIndex()), ([], 5))
        path = Path(dialog.state['output'])
        self.assertIn('115年', path.name)
        self.assertEqual(self.win.list_path(), path)
        self.assertFalse(self.win.list_is_google())
        self.assertEqual(prior_choice.load(self.win._active_schedule_dir(), 2026), {'8': '2024'})
        self.assertIn('第6步', year_list.resume_text(self.win))
        seen = []
        real = self.win.batch_prior_only
        with mock.patch.object(self.win, 'batch_prior_only', lambda *a, **k: (seen.append(self.win.this_year()), real(*a, **k))[1]):
            self.win.remember_setting('work_year', '2020')     # 手動設定的作業年度不影響建檔
            dialog.next()
        self.assertEqual((seen, self.win.this_year()), (['2026'], '2020'))
        book = load_workbook(path)
        self.assertEqual(book.sheetnames[1:], ['01.鹿谷', yl.STRONG])
        sheet = book['01.鹿谷']
        heads = {bridge_list.key(c.value): c.column for c in sheet[1] if c.value}
        value = lambda name: sheet.cell(2, heads[bridge_list.key(bridge_list.COLUMNS[name])]).value          # noqa: E731
        self.assertEqual((value('id'), value('path'), value('length')), (8, 'D', 20))
        self.assertIn('橋台河道淤積(113年)', str(value('prior3')) + str(value('prior2')))
        self.assertTrue(bridge_list.serial_done(sheet, 2, heads))
        self.assertIn('每年橋', dialog.state['failed'])                                  # 模擬網站沒有它的歷史頁
        self.assertFalse(any('delete' in p or 'update' in p or '_submit' in p for p in MockSite.requests))
        dialog.close()
        again = year_list.open_dialog(self.win, resume=True)
        self.assertEqual(again.stack.currentIndex(), 5)
        again.close()

    def test_login_expired_keeps_progress(self):
        dialog = self.open(extra=False)
        with mock.patch.object(self.win.fetcher, 'get', side_effect=year_list.SessionExpiredError('逾時')):
            dialog.next()
        self.assertIn('重新登入', self.told[0])
        self.assertEqual((dialog.job, self.win.busy, dialog.forward.text()), ('', False, '開始查詢'))
        dialog.next()
        self.assertEqual(list(dialog.state['records']), ['8'])
        dialog.close()

    def test_missing_cycle_must_be_confirmed(self):
        MockSite.pages[r'inventory/edit/8/'] = basic_page('')
        dialog = self.open(extra=False)
        dialog.next()
        page = dialog.pages[1]
        self.assertFalse(page.list.isHidden())
        dialog.next()
        self.assertEqual((dialog.stack.currentIndex(), len(self.told)), (1, 1))
        page.list.cellWidget(0, 4).setCurrentIndex(2)
        dialog.next()
        self.assertEqual(dialog.stack.currentIndex(), 3)                                # 沒有舊總表：略過第3步
        self.assertEqual(dialog.items()[0]['sheet'], yl.STRONG)
        dialog.close()

    def test_incomplete_search_is_not_used(self):
        key = r'result/\?d1=2024-01-01&d2=2024-12-31'
        MockSite.pages[key] = '<p>搜尋結果：15筆</p>' + MockSite.pages[key]
        dialog = self.open(extra=False)
        with mock.patch.object(year_list.QMessageBox, 'question', return_value=year_list.QMessageBox.StandardButton.No):
            dialog.next()
        self.assertEqual((dialog.state['records'], dialog.state['searched']), ({}, []))
        self.assertIn('1／15', self.told[0])
        dialog.close()

    def test_settings_change_restarts_search(self):
        dialog = self.open()
        one = {'name': '測試橋', 'town': '鹿谷', 'dates': []}
        dialog.state.update(records={'8': {**one, 'id': '8', 'extra': False}, '28': {**one, 'id': '28', 'extra': True}}, searched=['main', 'extra'])
        settings = dict(dialog.state['settings'])
        self.assertTrue(dialog.change_settings({**settings, 'extra': False}))
        self.assertEqual((list(dialog.state['records']), dialog.state['searched']), (['8'], ['main']))
        dialog.change_settings({**settings, 'start': '2024-02-01'})
        self.assertEqual(dialog.state['records'], {})
        dialog.close()

    def test_menu(self):
        actions = self.win.menu_actions
        self.win.refresh_list_tools()
        self.assertFalse(actions['list_resume'].isVisible())
        self.assertEqual([a.text().split('\t')[0] for a in self.win.progress_dashboard.list_tools_menu.actions() if a.text()],
                         ['1. 年度總表建立', '建立新年度總表…', '接續上次未完成的建立…', '單獨執行某一步', '2. 目前總表修正', '新橋建置…',
                          '人工填寫校正…', '單筆資料修正…', '批次同步已掃描的橋…', '依總表歸類檢測資料…', '本機 Excel 導入 Google 試算表…'])


if __name__ == '__main__':
    unittest.main()
