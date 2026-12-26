"""人工填寫校正的操作流程：選橋 → 下載比對 → 預覽 → 寫入；停止、逾時與寫入中斷都不會誤寫（資料皆為虛構）。"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parent))

from PySide6.QtWidgets import QApplication, QWidget

from bridgefill.core import manual_fix as mf
from bridgefill.core.google_sync import GoogleSyncError
from bridgefill.ui import manual_fix as ui
from bridgefill.ui.fetcher import SessionExpiredError
from test_manual_fix import LOW, PRIOR, defect, now, old

app = QApplication.instance() or QApplication([])


def bridge(ident, values, **kw):
    return {'sheet': '01.甲鄉', 'serial': ident, 'name': f'範例{ident}橋', 'inventory_id': ident, 'inspect_date': '2026-05-01',
            'values': values, 'pending': False, 'reviewed': False, **kw}


class Window(QWidget):
    """只提供流程用到的介面，不連網站、不開總表。"""

    def __init__(self, folder):
        super().__init__()
        self.scan_dir = self.review_dir = Path(folder)
        self.rules, self.busy, self.stop_requested, self.logs, self.reread = [], False, False, [], []
        self.list_sheet, self._sheet_book, self.agency, self.place = '99.原鄉', '原總表', '原機關', '原地'
        self._batch_state, self.view = {}, SimpleNamespace(open=lambda url: self.logs.append(url))
        self.scans = {}

    log = lambda self, text: self.logs.append(text)
    is_this_period = lambda self, date: str(date)[:4] >= '2026'
    set_busy = lambda self, busy: setattr(self, 'busy', busy)
    show_site = _begin_batch_progress = _update_batch_progress = _finish_batch_progress = lambda self, *a, **k: None
    prior_for_current = lambda self, path, current=None: PRIOR
    google_active = lambda self: '範例'
    _auto_add = lambda self, names: self.reread.extend(names)

    def find_bridge(self, name, unattended=False, inventory_id='', township=''):
        return SimpleNamespace(inventory_id=inventory_id, agency='機關', place='地')

    def process_bridge(self, found, show=True, sheet=None):
        what = self.scans.get(found.inventory_id)
        if isinstance(what, Exception):
            raise what
        if what is None:
            return 'prebuilt'
        (self.scan_dir / f'{found.inventory_id}.json').write_text(json.dumps(what, ensure_ascii=False), encoding='utf-8')
        return 'scanned'


class FlowTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.win = Window(folder.name)
        self.addCleanup(self.win.deleteLater)
        sessions = lambda *_a: [{'inventory_id': p.stem, 'date': '2026-05-01', 'path': p} for p in Path(folder.name).glob('*.json')]
        boxes = []
        self.boxes = boxes
        for target in (mock.patch.object(ui, 'saved_sessions', sessions),
                       mock.patch.object(ui, 'run_with_progress', lambda _p, _t, _m, fn, *a, **k: fn(*a)),
                       mock.patch.object(ui.QMessageBox, 'information', lambda _w, _t, text: boxes.append(text))):
            target.start()
            self.addCleanup(target.stop)
        self.flow = ui.ManualFix(self.win)

    def test_compare_and_preview(self):
        self.win.scans = {'1': now(defect(LOW)), '2': now(defect(LOW)), '3': now(opinion='')}
        rows = [bridge('1', old(u2='S1-L,R 高度不足(12.2m)')), bridge('2', old()), bridge('3', old()), bridge('4', old())]
        fixes = self.flow.compare(rows)
        self.assertEqual([f.status for _b, f in fixes], [mf.MATCHED, mf.MISSED, mf.SKIPPED, mf.SKIPPED])
        self.assertIn('還沒有本期檢測', fixes[3][1].notes[0])
        self.assertEqual((self.win.list_sheet, self.win._sheet_book, self.win.agency), ('99.原鄉', '原總表', '原機關'))
        dialog = ui.PreviewDialog(self.win, fixes)
        self.assertEqual([b['inventory_id'] for b, _f in dialog.list.checked()], ['1'])      # 只預先勾選相符的
        dialog.list.check_visible(True)
        self.assertEqual(len(dialog.list.checked()), 2)                                      # 略過的不能勾
        self.assertEqual(dialog.run.text(), '寫入總表（2 座）')
        self.assertIn('護欄高度不足', dialog.detail.item(1, 2).text())

    def test_session_expired_stops_the_rest(self):
        self.win.scans = {'1': now(), '2': SessionExpiredError('逾時'), '3': now()}
        fixes = self.flow.compare([bridge(n, old()) for n in '123'])
        self.assertEqual([f.status for _b, f in fixes], [mf.NOTHING, mf.SKIPPED, mf.SKIPPED])
        self.assertIn('重新登入', fixes[2][1].notes[0])

    def test_local_scan_is_used_without_download(self):
        (self.win.scan_dir / '1.json').write_text(json.dumps(now(), ensure_ascii=False), encoding='utf-8')
        self.win.process_bridge = lambda *_a, **_k: self.fail('不應下載')
        self.assertEqual(self.flow.compare([bridge('1', old())], download=False)[0][1].status, mf.NOTHING)

    def test_unclear_write_is_not_resent(self):
        calls = []

        def write(_client, part):
            calls.append(len(part))
            if len(calls) == 2:
                raise GoogleSyncError('雲端可能已經寫入')
            return [''] * len(part)
        picked = [(bridge(str(n), old()), mf.Fix(mf.NOTHING, old(), old())) for n in range(45)]
        with mock.patch.object(ui.store, 'write_google', write):
            self.flow.write(picked, SimpleNamespace(url='u'), None)
        self.assertEqual(calls, [20, 20])                      # 第二批不明：不重送，第三批也不寫
        self.assertIn('已寫入 20／45 座', self.boxes[-1])
        self.assertIn('其餘 25 座沒有確認寫入', self.boxes[-1])
        self.assertEqual((self.win.reread, self.win.busy), (['範例'], False))

    def test_select_dialog(self):
        dialog = ui.SelectDialog(self.win, '範例總表', [bridge('1', old()), bridge('2', old(), reviewed=True),
                                                    bridge('3', old(), sheet='02.乙鄉')])
        self.assertEqual([r['inventory_id'] for r in dialog.list.checked()], ['1', '3'])
        dialog.town.setCurrentIndex(1)
        dialog.list.check_visible(False)
        self.assertEqual([r['inventory_id'] for r in dialog.list.checked()], ['3'])
        dialog.list.check_visible(True)
        self.assertEqual(len(dialog.list.checked()), 3)


if __name__ == '__main__':
    unittest.main()
