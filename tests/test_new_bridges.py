"""9.2：總表新增／更換 ID 的橋（例：改建新橋）偵測、提示列與選橋掃描。"""
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from openpyxl import Workbook, load_workbook
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QStatusBar, QWidget

from bridgefill.core import bridge_list, fill_done, new_bridges
from bridgefill.core.google_sync import GoogleSheetClient, GoogleSyncError
from bridgefill.ui import new_bridges as ui
from bridgefill.ui.fetcher import SessionExpiredError
from bridgefill.ui.list_batch_mixin import ListBatchMixin


def bridge(ident, name, sheet='01.甲鎮', spans='2', **more):
    return {'inventory_id': ident, 'name': name, 'sheet': sheet, 'township': sheet, 'spans': spans, **more}


BASE = [bridge('100', '甲橋'), bridge('101', '乙橋'), bridge('', '丙橋')]


class DetectTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = temp.name
        self.look(BASE)

    def look(self, rows, book='總表'):
        return new_bridges.refresh(self.folder, book, fill_done.save_index(self.folder, book, rows))

    def test_first_look_is_only_the_baseline(self):
        self.assertEqual(self.look(BASE), ([], []))

    def test_added_bridge_stays_until_handled(self):
        rows = BASE + [bridge('200', '甲一橋', spans='')]
        found, fresh = self.look(rows)
        self.assertEqual([(r['id'], r['reason']) for r in found], [('200', new_bridges.ADDED)])
        self.assertEqual(fresh, found)
        self.assertEqual(self.look(rows), (found, []))                       # 還沒處理：繼續列出，但不重複跳提示
        new_bridges.mark_handled(self.folder, '總表', found, '已建置')
        self.assertEqual(self.look(rows), ([], []))

    def test_changed_id_and_rebuilt_bridge(self):
        found, _ = self.look([bridge('300', '甲橋')] + BASE[1:])
        self.assertIn('原 100', found[0]['reason'])
        old = bridge('101', '乙橋', special_note='已改建換新ID')
        found, _ = self.look([BASE[0], old, BASE[2], bridge('301', '乙橋')])  # 舊橋保留在總表、標示改建
        self.assertEqual([r['id'] for r in found], ['301'])
        self.assertIn('原 101', found[0]['reason'])

    def test_new_bridge_without_id_then_filled_in(self):
        found, _ = self.look(BASE + [bridge('', '丁橋')])
        self.assertEqual((found[0]['id'], found[0]['name']), ('', '丁橋'))
        found, fresh = self.look(BASE + [bridge('400', '丁橋')])
        self.assertEqual(([r['id'] for r in found], fresh), (['400'], []))
        self.assertEqual(self.look(BASE[:2] + [bridge('102', '丙橋'), bridge('400', '丁橋')])[0], found)   # 舊橋補 ID 不算新橋

    def test_blank_basic_data_found_even_on_first_look(self):
        rows = BASE + [bridge('200', '甲一橋', spans='')]
        self.assertEqual([r['reason'] for r in self.look(rows, '另一份')[0]], [new_bridges.BLANK])
        many = [bridge(str(n), f'第{n}橋', spans='') for n in range(60)]
        self.assertEqual(self.look(many, '建置中的總表'), ([], []))
        self.assertEqual(self.look([bridge('1', '甲橋', spans=''), bridge('2', '乙橋', spans='')], '沒有跨數欄'), ([], []))

    def test_exempt_and_filled_are_not_listed(self):
        rows = BASE + [bridge('200', '戊橋', exempt=True, exempt_reason='已拆除'),
                       bridge('201', '己橋', done=True, done_kind='program', done_date='2026-12-01')]
        self.assertEqual(self.look(rows)[0], [])

    def test_unreadable_state_is_not_reset(self):
        path = new_bridges.state_path(self.folder, '總表')
        before = path.read_bytes()
        index = fill_done.load_index(self.folder, '總表')
        real = Path.read_text

        def locked(self, *args, **kwargs):
            if self == path:
                raise PermissionError('使用中')
            return real(self, *args, **kwargs)
        with mock.patch.object(Path, 'read_text', locked):
            self.assertEqual(new_bridges.refresh(self.folder, '總表', index), ([], []))
        self.assertEqual(path.read_bytes(), before)


class FakeClient:
    url = 'u'

    def __init__(self, fail=()):
        self.sent, self.fail = [], fail

    def sync_bridge(self, sources, sheet='', id_only=False):
        if sources.inventory_id in self.fail:
            raise GoogleSyncError('找不到這座橋')
        self.sent.append((sources.inventory_id, sheet, id_only, sources.only_basic))
        return ['已寫入']


class Host(ListBatchMixin, QWidget):
    work_role = SimpleNamespace(is_lead=lambda: True)

    def __init__(self, folder, client=None, path=None):
        super().__init__()
        self.folder, self.client, self.path = Path(folder), client, path
        self.busy, self.stop_requested, self.logs, self.asked, self.bar = False, False, [], [], QStatusBar(self)
        self.list_sheet, self._sheet_book, self.site_name, self.expired = '09.原本', ('09.原本', '總表'), '', ()

    log = lambda self, text: self.logs.append(text)
    set_busy = lambda self, on: setattr(self, 'busy', on)
    list_is_google = lambda self: self.client is not None
    google_client = lambda self: self.client
    google_active = lambda self: '總表'
    list_ready = lambda self, ask: self.path
    _active_schedule_dir = lambda self: self.folder
    _active_book_name = lambda self: '總表'
    refresh_list_status = lambda self: None
    statusBar = lambda self: self.bar
    show_site = lambda self, on: None
    view = mock.Mock()

    def list_sources(self, ident, name, basic=False):
        self.asked.append((ident, self.list_sheet, basic))
        if ident in self.expired:
            raise SessionExpiredError('逾時')
        return bridge_list.Sources(ident, {'橋梁名稱': name}, {'spans': '3', 'bridge_name': self.site_name or name},
                                   new_bridge=True, only_basic=basic)


class ScanTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = temp.name
        fill_done.save_index(self.folder, '總表', BASE)

    def host(self, **kwargs):
        host = Host(self.folder, **kwargs)
        self.addCleanup(host.deleteLater)
        bar = ui.NewBridgeBar(host, host)
        bar.refresh()
        self.assertTrue(bar.isHidden())
        self.rows = BASE + [bridge('200', '甲一橋', '02.乙鎮', ''), bridge('201', '甲二橋', spans='')]
        fill_done.save_index(self.folder, '總表', self.rows)
        with mock.patch.object(ui.theme, 'show_toast') as toast:
            bar.refresh()
        self.assertEqual(toast.call_count, 1)
        self.assertFalse(bar.isHidden())
        self.assertIn('2 座新橋', bar.label.text())
        return host, bar

    def run_dialog(self, bar, act):
        """開啟選橋視窗並由 act 操作後，回傳結果訊息。"""
        def execute(dialog):
            act(dialog)
            return dialog.result()
        with mock.patch.object(ui.NewBridgeDialog, 'exec', execute), \
                mock.patch.object(ui.QMessageBox, 'information') as info:
            bar.open_dialog()
        return info.call_args.args[2] if info.call_args else ''

    def test_google_scan_writes_only_by_id_and_clears_hint(self):
        host, bar = self.host(client=FakeClient(fail=('201',)))
        text = self.run_dialog(bar, lambda d: d.run.click())
        self.assertEqual(host.client.sent, [('200', '02.乙鎮', True, False)])
        self.assertEqual(host.asked, [('200', '02.乙鎮', False), ('201', '01.甲鎮', False)])
        self.assertIn('完成 1／2 座', text)
        self.assertIn('找不到這座橋', text)
        self.assertEqual([r['id'] for r in bar.rows], ['201'])               # 失敗的繼續提示
        self.assertEqual((host.list_sheet, host._sheet_book), ('09.原本', ('09.原本', '總表')))
        self.assertFalse(host.busy)

    def test_expired_login_stops_the_rest(self):
        host, bar = self.host(client=FakeClient())
        host.expired = ('200',)
        text = self.run_dialog(bar, lambda d: d.run.click())
        self.assertEqual(host.client.sent, [])
        self.assertIn('登入已逾時', text)
        self.assertEqual(len(bar.rows), 2)

    def test_demolished_site_name_is_not_written(self):
        host, bar = self.host(client=FakeClient())
        host.site_name = '甲一橋(已拆除)'
        self.assertIn('確認總表的二代系統ID', self.run_dialog(bar, lambda d: d.run.click()))
        self.assertEqual(host.client.sent, [])

    def test_ignore_and_no_id(self):
        host, bar = self.host(client=FakeClient())
        self.run_dialog(bar, lambda d: d.skip.click())
        self.assertTrue(bar.isHidden())
        self.assertEqual(host.client.sent, [])

        def choose(dialog):
            self.assertFalse(dialog.run.isEnabled())                         # 都沒勾
            rows = {r['name']: n for n, r in enumerate(dialog.rows)}
            dialog.search.setText('丙橋')
            self.assertFalse(dialog.table.isRowHidden(rows['丙橋']))
            self.assertTrue(dialog.table.isRowHidden(rows['甲橋']))
            dialog.table.item(rows['丙橋'], 0).setCheckState(Qt.CheckState.Checked)
            self.assertFalse(dialog.run.isEnabled())                         # 缺 ID 不能掃描
            dialog.table.item(rows['甲橋'], 0).setCheckState(Qt.CheckState.Checked)
            dialog.run.click()
        self.run_dialog(bar, choose)                                         # 不是新橋也能直接選橋掃描
        self.assertEqual([s[0] for s in host.client.sent], ['100'])

    def test_filled_bridge_only_checks_basic_data(self):
        client = FakeClient()
        host = Host(self.folder, client)
        self.addCleanup(host.deleteLater)
        row = {'id': '100', 'name': '甲橋', 'sheet': '01.甲鎮', 'reason': ''}
        ui.build_bridges(host, [row], False, {'by_id': {'100': '2026-12-01'}})
        self.assertEqual(client.sent, [('100', '01.甲鎮', True, True)])

    def test_local_excel(self):
        path = Path(self.folder) / '總表.xlsx'
        book = Workbook()
        for sheet, rows in (('01.甲鎮', [(100, '甲橋'), (201, '甲二橋')]), ('02.乙鎮', [(None, '甲一橋')])):
            ws = book.create_sheet(sheet)
            ws.append(['序號', '二代系統ID', '橋梁編號', '橋梁名稱', '跨數'])
            for n, (ident, name) in enumerate(rows, 1):
                ws.append([n, ident, None, name, None])
        del book['Sheet']
        book.save(path)
        host, bar = self.host(path=path)
        with mock.patch('bridgefill.ui.list_batch_mixin.BACKUP_DIR', Path(self.folder) / 'backup'):
            text = self.run_dialog(bar, lambda d: d.run.click())
        self.assertIn('完成 1／2 座', text)
        self.assertIn('找不到這個二代系統ID', text)                             # 乙鎮那列缺 ID：不可用橋名寫進去
        saved = load_workbook(path)
        self.assertEqual(saved['01.甲鎮']['E3'].value, 3)
        self.assertIsNone(saved['01.甲鎮']['E2'].value)
        self.assertIsNone(saved['02.乙鎮']['E2'].value)
        saved.close()

    def test_id_only_payload(self):
        client = GoogleSheetClient('https://example.invalid', 't')
        sources = bridge_list.Sources('200', {'橋梁名稱': '甲橋', '橋梁編號': 'C1'}, {'spans': '3'}, new_bridge=True)
        with mock.patch.object(client, '_call', return_value={'report': ['ok']}) as call:
            client.sync_bridge(sources, sheet='01.甲鎮', id_only=True)
            client.sync_bridge(sources)
        only, normal = (c.args[0] for c in call.call_args_list)
        self.assertEqual((only['inventory_id'], only['code'], only['name'], only['sheet']), ('200', '', '', '01.甲鎮'))
        self.assertEqual(only['system']['name'], '甲橋')
        self.assertEqual(only['values']['prior2'], bridge_list.NEW_BRIDGE_TEXT)
        self.assertEqual((normal['code'], normal['name']), ('C1', '甲橋'))


if __name__ == '__main__':
    unittest.main()
