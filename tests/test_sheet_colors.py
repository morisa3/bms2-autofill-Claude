"""9.9：歷史紀錄橋名與總表同色、選橋視窗切換總表。"""
import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtWidgets import QCheckBox, QApplication, QComboBox, QDialog, QTableWidget, QWidget

from bridgefill.core import fill_done, sheet_colors as sc
from bridgefill.core.list_loader import load_list_bridges
from bridgefill.ui import list_source
from bridgefill.ui.history_panel import NAME_COL, STATE_COL, HistoryPanel
from bridgefill.ui.list_picker_mixin import ListPickerMixin

BOTH = {'橋名牌損壞、遺失或內容錯誤': '無', '是否有限重牌': '是'}


class ColorTests(unittest.TestCase):
    def test_rules_match_code_gs(self):
        full = {'name': '甲橋', 'access_path': 'A', 'new2': '本期無新增劣化', 'height_now': '3.2', 'row_values': BOTH}
        for change, color in (({}, sc.DONE), ({'row_values': {}}, sc.MAIN), ({'row_values': {'是否有限重牌': '是'}}, sc.MAIN),
                              ({'access_path': ''}, sc.CORE), ({'height_now': 'S1=__m'}, sc.PATH),
                              ({'height_now': '', 'name': '甲陸橋'}, sc.DONE), ({'new2': '', 'height_now': ''}, sc.PATH),
                              ({'new2': '', 'height_now': '', 'access_path': ''}, sc.CUSTOM),
                              ({'new2': '', 'done_reason': '本期淨高、新增劣化'}, sc.DONE),
                              ({'new2': '', 'height_now': '', 'access_path': '', 'row_values': {}}, '')):
            self.assertEqual(sc.name_color(dict(full, **change)), color, change)
        self.assertEqual(sc.name_color(dict(full, name_bg='#92D050')), '#92d050')     # 總表實際顏色優先
        self.assertEqual(sc.name_color(dict(full, name_bg='#ffffff')), '')

    def test_google_color_reaches_history(self):
        rows = [{'sheet': '01.甲鄉', 'id': '1', 'name': '甲橋', 'name_bg': '#93c47d', 'spans': '1', 'done_kind': ''},
                {'sheet': '01.甲鄉', 'id': '2', 'name': '乙橋', 'name_bg': '#ffffff', 'spans': '1', 'done_kind': ''},
                {'sheet': '01.甲鄉', 'id': '3', 'name': '丙橋', 'name_bg': '', 'spans': '1', 'done_kind': 'exempt', 'exempt': True},
                {'sheet': '01.甲鄉', 'id': '4', 'name': '丁橋', 'spans': '1', 'done_kind': '', 'access_path': 'A'}]
        client = SimpleNamespace(list_bridges=lambda: {'sheets': ['01.甲鄉'], 'bridges': rows})
        index = fill_done.build_index(load_list_bridges(google_client=client)['bridges'])
        self.assertEqual(index['color_by_id'], {'1': sc.DONE, '3': sc.EXEMPT_COLOR, '4': sc.PATH})
        app = ColorTests.app = QApplication.instance() or QApplication([])
        item = lambda n, name: {'bridge': name, 'date': '2026-05-01', 'inventory_id': n, 'township': '01.甲鄉', 'pending': 0, 'edits': 0,
                                'filled': 0, 'unsure': 0, 'updated': datetime(2026, 6, 1), 'path': name, 'book': '總表'}
        items = [fill_done.mark(item(r['id'], r['name']), index) for r in rows]
        parent = QWidget()
        panel = HistoryPanel(parent, lambda *_: None, lambda *_: None, lambda *_: None)
        panel.load(items, '總表')
        found = {}
        for y in range(panel.table.rowCount()):
            cell = panel.table.item(y, NAME_COL)
            found[cell.text()] = (cell.background().color().name() if cell.background().style().value else '', cell.font().strikeOut())
            self.assertFalse(panel.table.item(y, STATE_COL).background().style().value)      # 狀態欄不再有另一套底色
        self.assertEqual(found, {'甲橋': (sc.DONE, False), '乙橋': ('', False), '丙橋': (sc.EXEMPT_COLOR, True), '丁橋': (sc.PATH, False)})
        panel.deleteLater()
        parent.deleteLater()
        app.processEvents()


class Host(ListPickerMixin, QWidget):
    """兩個 Google 試算表連線的主視窗。"""
    def __init__(self, bridges):
        super().__init__()
        self.settings, self.bridges, self.active, self.reads = {}, bridges, '甲總表', []
        self.list_mode_google = SimpleNamespace(isChecked=lambda: True)

    google_profiles = lambda self: {n: {'url': f'https://x/{n}', 'token': 't'} for n in self.bridges}
    google_active = lambda self: self.active
    google_client = lambda self: list_source.GoogleSheetClient(f'https://x/{self.active}', 't')
    use_google_profile = lambda self, name: setattr(self, 'active', name)
    remember_setting = lambda self, k, v: self.settings.__setitem__(k, v)
    refresh_list_status = lambda self: None
    list_path = lambda self: None

    def _read_bridge_catalog(self, google, client, path, force_refresh=False, parent=None):
        name = client.url.rsplit('/', 1)[1] if google else Path(path).name
        self.reads.append(name)
        return {'sheets': ['01.甲鄉'], 'bridges': self.bridges.get(name, [])}


def row(name, ident):
    return {'sheet': '01.甲鄉', 'township': '甲鄉', 'name': name, 'inventory_id': ident, 'spans': '1', 'serial': '1', 'done': False}


class SwitchListTests(unittest.TestCase):
    def setUp(self):
        self.app = SwitchListTests.keep = QApplication.instance() or QApplication([])
        self.host = Host({'甲總表': [row('甲橋', '1')], '乙總表': [row('乙橋', '2')], '空總表': []})
        self.warned = []

    def tearDown(self):
        self.host.deleteLater()
        self.app.processEvents()

    def pick(self, target, accept=True, **kwargs):
        """開啟選橋視窗、切換到 target、勾第一座橋後按確定或取消。"""
        def run(dialog):
            box = next(b for b in dialog.findChildren(QComboBox) if b.accessibleName() == '總表來源')
            self.shown = [box.itemText(n) for n in range(box.count())]
            number = next(n for n in range(box.count()) if target in box.itemText(n))
            box.setCurrentIndex(number)
            box.activated.emit(number)
            self.now = box.currentText()
            dialog.findChild(QTableWidget).cellClicked.emit(0, 3)
            return QDialog.DialogCode.Accepted if accept else QDialog.DialogCode.Rejected
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(list_source, 'SHEETS_DIR', Path(folder)), \
                mock.patch.object(QDialog, 'exec', run), \
                mock.patch('bridgefill.ui.list_source.QMessageBox.warning', lambda *a: self.warned.append(a[2])):
            (Path(folder) / '本機總表.xlsx').write_bytes(b'')
            return [e['name'] for e in self.host.pick_from_bridge_list(self.host, **kwargs)]

    def test_switch_only_for_this_pick(self):
        self.assertEqual(self.pick('乙總表', keep_list=True), ['乙橋'])
        self.assertIn('乙總表', self.now)
        self.assertEqual(len(self.shown), 4)                                  # 三個 Google 連線＋一份本機 Excel
        self.assertEqual((self.host.active, self.host.settings), ('甲總表', {}))

    def test_switch_applies_after_accept(self):
        self.assertEqual(self.pick('乙總表', accept=False), [])
        self.assertEqual(self.host.active, '甲總表')                         # 取消：維持原本的總表
        self.assertEqual(self.pick('乙總表'), ['乙橋'])
        self.assertEqual((self.host.active, self.host.settings['list_mode']), ('乙總表', 'google'))

    def test_exempt_bridges_can_be_hidden(self):
        """「排除異動橋梁」預設勾選；取消後才列出，再勾選時一併取消已勾的異動橋。"""
        self.host.bridges['甲總表'].append({**row('丁橋', '4'), 'exempt': True, 'exempt_reason': '已拆除'})
        seen = []

        def run(dialog):
            check = next(c for c in dialog.findChildren(QCheckBox) if c.text() == '排除異動橋梁')
            table = dialog.findChild(QTableWidget)
            seen.append((check.isChecked(), table.rowCount()))
            check.setChecked(False)
            seen.append(table.rowCount())
            for line in (0, 1):
                table.cellClicked.emit(line, 3)
            check.setChecked(True)
            return QDialog.DialogCode.Accepted
        with mock.patch.object(QDialog, 'exec', run):
            picked = self.host.pick_from_bridge_list(self.host)
        self.assertEqual((seen, [e['name'] for e in picked]), ([(True, 1), 2], ['甲橋']))
        self.assertEqual(self.host.settings['skip_exempt'], True)

    def test_empty_list_keeps_current(self):
        self.assertEqual(self.pick('空總表'), ['甲橋'])
        self.assertIn('甲總表', self.now)
        self.assertEqual(len(self.warned), 1)


if __name__ == '__main__':
    unittest.main()
