"""本期資料填了沒有（意見空白、只有淨高、委外一句話、漏填、漏檢）與歷史紀錄「待補資料」「進度同步」。"""
import json
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from PySide6.QtWidgets import QApplication, QWidget

from bridgefill.core import fill_check as fc
from bridgefill.core import fill_done
from bridgefill.core.batch_report import gaps_text
from bridgefill.ui import progress_sync
from bridgefill.ui.history_panel import NAME_COL, SITE_COL, HistoryPanel

FULL = dict(deterioration='其他損傷', d_location='A1', method='混凝土修復', amount='2', unit='處', price='500',
            remark='A1 混凝土剝落。(2處)', d='2', e='2', r='1', u='2')


def scan(opinion='', defects=(), unchecked=0):
    rows = [{'component': '橋台', 'defects': [{'status': '缺失', 'method_id': str(n), 'deru': '2212', 'fields': f}
                                             for n, f in enumerate(defects, 1)]}]
    return {'header': {'橋梁名稱': '甲橋', '檢測日期': '2026-11-01', '檢測員意見': opinion},
            'rows': rows + [{'component': '大梁', 'uninspected': True}] * unchecked}


class OpinionTests(unittest.TestCase):
    def test_kinds(self):
        for text, want in (
                ('', ('blank', False)), (' \n ', ('blank', False)), ('1.', ('blank', False)),
                ('橋下淨高：\nP1=3.2m、P2=4.5m', ('height', True)), ('梁下淨高:H=2.35m', ('height', True)),
                ('1. 梁下/橋下淨高：3.5m', ('height', True)), ('橋下淨高：P1=m\nP2=m', ('height', False)),
                ('梁下淨高：H=【H＿m】', ('height', False)), ('P1=3.2m\nP2=2.8m', ('height', True)),
                ('依橋檢表辦理修繕。', ('outsourced', False)), ('1.依檢測結果維修', ('outsourced', False)),
                ('A1橋台混凝土裂縫，建議持續追蹤。', ('full', False)),
                ('1.P2帽梁剝落，建議維修\n2.橋下淨高:P1=4.2m、P2=4.6m', ('full', True)),
                ('A1橋台裂縫，建議追蹤。橋下淨高：H=3m', ('full', True)),
                ('依前期意見持續追蹤。\n梁下淨高：H=3m', ('full', True))):
            self.assertEqual(fc.opinion_kind(text), want, text)

    def test_gaps(self):
        text = lambda *a, done=None, **k: fc.gaps(fc.summarize(scan(*a, **k)), done)['text']
        self.assertEqual(text('', [FULL]), '意見空白')
        self.assertEqual(text('橋下淨高：H=3m', [FULL, dict(FULL, price='', remark='')], unchecked=2), '意見只有淨高、漏填 1 筆、漏檢 2 個')
        self.assertEqual(text('依橋檢表辦理', [FULL]), '✓ 委外，沒有淨高')
        self.assertFalse(fc.gaps(fc.summarize(scan('依橋檢表辦理', [FULL])))['need'])
        self.assertEqual(text('依橋檢表辦理', [dict(FULL, unit='')]), '漏填 1 筆')       # 委外也檢查缺失欄位
        self.assertEqual(text('A1裂縫建議追蹤', [{}]), '✓ 都有資料')                     # 讀不到欄位不算漏填
        self.assertEqual(text('A1裂縫建議追蹤', [dict(FULL, d='')]), '✓ 都有資料')       # 第一級有 DERU
        self.assertEqual(fc.gaps(None), {})
        empty = scan('')
        empty['rows'] = [{'uninspected': True}] * 3
        self.assertEqual(fc.gaps(fc.summarize(empty))['text'], '構件都還沒檢測、意見空白')

    def test_written_by_program_counts_as_filled(self):
        from bridgefill.core.opinion_state import KEY
        self.assertEqual(fc.OPINION_KEY, KEY)
        done = fc.done_by_program({'檢測員意見': {'status': '已完成'}, '本期:2': {'status': '已完成'}, '本期:1': {'status': '待確認'}})
        data = scan('', [dict(FULL, unit=''), dict(FULL, unit='')])
        self.assertEqual(fc.gaps(fc.summarize(data), done)['text'], '漏填 1 筆')

    def test_batch_text(self):
        self.assertEqual(gaps_text([]), '')
        self.assertIn('待補 20 座', gaps_text([('橋', '意見空白')] * 20))
        self.assertIn('另 5 座', gaps_text([('橋', '意見空白')] * 20))


class PanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_saved_sessions_and_filter(self):
        from bridgefill.core.review import saved_sessions
        with tempfile.TemporaryDirectory() as folder:
            scans, reviews = Path(folder, 'scan'), Path(folder, 'review')
            scans.mkdir()
            reviews.mkdir()
            for name, opinion in (('甲橋', ''), ('乙橋', '依橋檢表辦理'), ('丙橋', 'P1=3m'), ('丁橋', '')):
                data = scan(opinion, [FULL])
                data['header']['橋梁名稱'] = name
                (scans / f'2026-11-01-{name}-檢測.json').write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
            (reviews / '2026-11-01-甲橋-審查.json').write_text('{}', encoding='utf-8')
            (reviews / '2026-11-01-甲橋-填寫.json').write_text(
                json.dumps({'entries': {'檢測員意見': {'status': '已完成'}}}, ensure_ascii=False), encoding='utf-8')
            items = saved_sessions(scans, reviews)
            by = {i['bridge']: i for i in items}
            self.assertEqual({n: i['site_gaps']['text'] for n, i in by.items()},
                             {'甲橋': '✓ 都有資料', '乙橋': '✓ 委外，沒有淨高', '丙橋': '意見只有淨高', '丁橋': '意見空白'})
            by['丁橋']['fill_done'] = '2026-11-05'                       # 總表已填寫完成：不列
            panel = HistoryPanel(None, lambda item: None)
            self.addCleanup(panel.close)
            panel.load(items)
            panel.set_mode('need')
            self.assertEqual([panel.table.item(r, NAME_COL).text() for r in range(panel.table.rowCount())], ['丙橋'])
            self.assertEqual(panel.table.item(0, SITE_COL).text(), '意見只有淨高')
            self.assertIn('掃描當時', panel.hint.text())


class Window(QWidget):
    def __init__(self, folder):
        super().__init__()
        self.folder, self.logs, self.refreshed = Path(folder), [], 0

    google_profiles = lambda self: {'甲表': {'url': 'https://example.invalid/a', 'token': ''},
                                    '乙表': {'url': 'https://example.invalid/b', 'token': ''}}
    google_active = lambda self: '甲表'
    list_is_google = lambda self: True
    _active_schedule_dir = lambda self: self.folder
    log = lambda self, text: self.logs.append(text)

    def refresh_history_view(self):
        self.refreshed += 1


class FinishTests(unittest.TestCase):
    def test_finished_bridge_rereads_the_list_once(self):
        """①②③ 都完成並寫入總表：先記到索引，再請背景重讀一次總表；還沒完成的不重讀。"""
        from bridgefill.ui.bridge_list_mixin import BridgeListMixin
        with tempfile.TemporaryDirectory() as folder:
            asked, google = [], [True]
            win = SimpleNamespace(
                review=SimpleNamespace(list_sync=None), review_file=None, inventory='1', list_sheet='01.甲鄉',
                current_header={'橋梁名稱': '甲橋'}, _active_schedule_dir=lambda: Path(folder), _active_book_name=lambda: '甲表',
                list_is_google=lambda: google[0], google_active=lambda: '甲表', _auto_add=asked.append)
            BridgeListMixin.remember_list_sync(win, ['③ 尚未完成'])
            self.assertEqual((asked, fill_done.load_index(folder, '甲表')), ([], {}))
            BridgeListMixin.remember_list_sync(win, [])
            self.assertEqual((asked, list(fill_done.load_index(folder, '甲表')['by_id'])), ([['甲表']], ['1']))
            google[0] = False
            BridgeListMixin.remember_list_sync(win, [])
            self.assertEqual(len(asked), 1)


class SyncTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def sync(self, load, book='乙表'):
        with tempfile.TemporaryDirectory() as folder:
            win, got = Window(folder), []
            with mock.patch.object(progress_sync, 'load_list_bridges', load):
                progress_sync.ProgressSync(win).run(book, lambda text, ok: got.append((text, ok)))
                end = time.time() + 5
                while not got and time.time() < end:
                    self.app.processEvents()
                    time.sleep(.01)
            return win, got, fill_done.load_index(folder, '乙表'), fill_done.load_index(folder, '甲表')

    BRIDGE = dict(sheet='01.甲鄉', township='甲鄉', serial='1', name='甲橋', inventory_id='1', done=True, done_kind='program',
                  done_date='2026-11-06')

    def test_reads_the_book_on_screen(self):
        urls = []

        def load(google_client):
            urls.append(google_client.url)
            return {'bridges': [self.BRIDGE]}
        win, got, second, first = self.sync(load)
        self.assertEqual(urls, ['https://example.invalid/b'])                # 只讀一次、讀歷史紀錄正在看的那份
        self.assertTrue(got[0][1] and '乙表' in got[0][0])
        self.assertEqual((second['by_id'], first, win.refreshed), ({'1': '2026-11-06'}, {}, 1))

    def test_failure_and_empty_keep_old_data(self):
        from bridgefill.core.google_sync import GoogleSyncError
        win, got, second, _first = self.sync(mock.Mock(side_effect=GoogleSyncError('逾時')))
        self.assertEqual((got[0][1], second, win.refreshed), (False, {}, 0))
        self.assertIn('逾時', got[0][0])
        _win, got, second, _first = self.sync(lambda google_client: {'bridges': []})
        self.assertEqual((got[0][1], second), (False, {}))

    def test_local_excel(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, '本機總表.xlsx')
            path.write_bytes(b'')
            win = SimpleNamespace(google_profiles=lambda: {}, list_is_google=lambda: False, list_path=lambda: path)
            self.assertEqual(progress_sync.ProgressSync.source(SimpleNamespace(win=win), '別份'), ('本機總表', {'local_path': path}, ''))
            win.list_path = lambda: None
            self.assertIsNone(progress_sync.ProgressSync.source(SimpleNamespace(win=win), '別份'))


if __name__ == '__main__':
    unittest.main()
