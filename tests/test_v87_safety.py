"""8.7：作業年度、同名橋檔案不覆蓋、總表安全存檔與備份保留、操作紀錄存檔。"""
import json
import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace as Obj
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from openpyxl import Workbook, load_workbook

from bridgefill.core import access, bridge_files, bridge_list, custom_schema, storage
from bridgefill.core.day_log import DayLog
from bridgefill.core.review import saved_sessions, session_files, work_year_of
from bridgefill.ui import scan_pipeline_mixin as pipeline
from bridgefill.ui.access_path_mixin import AccessPathMixin
from bridgefill.ui.scan_pipeline_mixin import ScanPipelineMixin


class WorkYearTests(unittest.TestCase):
    def test_year_from_list_name(self):
        for name, today, want in (('115年度北雲林待檢核橋梁總表', 2026, 2026), ('115年度北雲林待檢核橋梁總表', 2027, 2026),
                                  ('116年度總表', 2027, 2027), ('2026 年總表', 2027, 2026), ('橋梁總表', 2027, 2027),
                                  ('110年度舊總表', 2027, 2027), ('', 2027, 2027)):
            self.assertEqual(work_year_of(name, today), want, (name, today))

    def window(self, book, settings=None):
        class Win(ScanPipelineMixin):
            def __init__(self):
                self.logs = []
                self.stop_requested, self.summary = False, Obj(setText=lambda _t: None)
                self.fetcher = Obj(get=lambda _u: '')

            layout_ratios = lambda self: settings or {}
            _active_book_name = lambda self: book
            set_busy = lambda self, _on: None
            log = lambda self, text: self.logs.append(text)
            prebuild_prior = lambda self, _b, history: self.logs.append(f'前期 {history[0].date}')
        return Win()

    def process(self, win, date):
        history = [Obj(date=date, inspect_id='2', edit_url='', unit=''), Obj(date='2024-11-02', inspect_id='1', edit_url='', unit='')]
        fake = mock.Mock(wraps=datetime)
        fake.now.return_value = datetime(2027, 1, 5)
        with mock.patch.object(pipeline, 'datetime', fake), mock.patch.object(pipeline, 'parse_history', lambda _h: history):
            win.process_bridge(Obj(name='甲橋', inventory_id='1', records=[]), show=False, sheet='')
        return [line for line in win.logs if line.startswith('前期')]

    def test_december_inspection_stays_current_after_new_year(self):
        self.assertEqual(self.process(self.window('115年度總表'), '2026-12-20'), [])
        self.assertEqual(self.process(self.window('115年度總表'), '2027-01-04'), [])      # 去年度的總表做到隔年 1 月
        self.assertEqual(self.process(self.window('116年度總表'), '2026-12-20'), ['前期 2026-12-20'])
        self.assertEqual(self.process(self.window('橋梁總表', {'work_year': '2026'}), '2026-12-20'), [])


class SameNameTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.root = Path(self.tmp.name)

        class Win(ScanPipelineMixin):
            list_sheet, login_agency, _sheet_book = '01.甲鄉', '', ('01.甲鄉', '總表')
            scan_dir, temp_dir, store_dir = self.root / 'temp' / 'scan', self.root / 'temp', self.root / 'store'
            log = lambda self, _t: None
            _active_schedule_dir = lambda self: self.root
            this_year = lambda self: '2026'
            safe_name = staticmethod(storage.safe_segment)
        Win.root = self.root
        self.win = Win()

    def tearDown(self):
        self.tmp.cleanup()

    def scan(self, ident, date='2026-12-01', town='01.甲鄉'):
        return {'header': {'橋梁名稱': '同名橋', '檢測日期': date, '管理機關': '雲林縣政府', '總表鄉鎮': town, '總表名稱': '總表'},
                'rows': [{'keys': {'inventory_id': ident}, 'component': ident, 'columns': {}}]}

    def save(self, kind, ident, **kw):
        data = self.scan(ident, **kw)
        return self.win.save_json(dict(data['header']), kind, data)

    def test_same_day_scans_do_not_overwrite(self):
        for kind in ('本期', '前期'):
            first, second = self.save(kind, '100'), self.save(kind, '200')
            self.assertEqual(first.name, f'2026-12-01-同名橋-{kind}.json')
            self.assertEqual(second.name, f'2026-12-01-200-同名橋-{kind}.json')
            self.assertEqual((self.save(kind, '100'), self.save(kind, '200')), (first, second))      # 重掃寫回各自的檔
            self.assertEqual([bridge_files.owner_of(p) for p in (first, second)], ['100', '200'])
        first.unlink()
        self.assertEqual(self.save('前期', '200'), second)                    # 對方的檔不在了也維持同一個檔名

    def test_sessions_and_prior_follow_the_same_bridge(self):
        first, second = self.save('本期', '100'), self.save('本期', '200')
        self.save('前期', '100', date='2024-01-01')
        self.save('前期', '200', date='2023-01-01')
        for path, ident, prior in ((first, '100', '2024-01-01'), (second, '200', '2023-01-01')):
            self.assertEqual(self.win.prior_for_current(path)['header']['檢測日期'], prior)
            head = self.scan(ident)['header']
            label = self.win.session_file_bridge(head, ident)
            check = storage.check_file_path(self.win.temp_dir, '雲林縣政府', '01.甲鄉', '2026-12-01', label, '總表')
            self.assertEqual(storage.sibling_check_for_current(path, '同名橋', '2026-12-01'), check)
            storage.atomic_write_json(check, {'decisions': {'a': {'status': '待確認'}} if ident == '200' else {}})
        found = {s['inventory_id']: s for s in saved_sessions(self.win.scan_dir, self.root / 'review')}
        self.assertEqual({k: v['pending'] for k, v in found.items()}, {'100': 0, '200': 1})
        removed = session_files(found['200'], self.win.scan_dir, self.root / 'review', list(found.values()))
        self.assertIn(second, removed)
        self.assertFalse([p for p in removed if '-200-' not in p.name])         # 清除一座不會刪到另一座

    def test_prior_in_other_township_is_not_used(self):
        current = self.save('本期', '100')
        self.win._sheet_book = ('02.乙鄉', '總表')
        self.save('前期', '999', date='2025-06-01', town='02.乙鄉')
        self.assertIsNone(self.win.prior_for_current(current))
        self.win._sheet_book = ('01.甲鄉', '總表')
        self.save('前期', '100', date='2024-01-01')
        self.assertEqual(self.win.prior_for_current(current)['header']['檢測日期'], '2024-01-01')

    def test_chosen_prior_is_used_when_reopening(self):
        """指定過前期的橋：接續時用指定的那一期，不拿日期較新的。"""
        from bridgefill.core import prior_choice
        current = self.save('本期', '100')
        for date in ('2024-01-01', '2025-06-01'):
            self.save('前期', '100', date=date)
        self.assertEqual(self.win.prior_for_current(current)['header']['檢測日期'], '2025-06-01')
        prior_choice.save(self.root, 2026, {'100': '2024'}, ['100'])
        self.assertEqual(self.win.prior_for_current(current)['header']['檢測日期'], '2024-01-01')

    def test_prebuilt_prior_finds_named_file(self):
        self.save('前期', '100')
        self.save('前期', '200')
        for ident in ('100', '200'):
            with mock.patch.object(pipeline, 'validate_prior_scan', lambda d, expected_inventory_id='':
                                   (bridge_files.scan_inventory(d) == expected_inventory_id, '二代系統ID不符')):
                got = self.win.prebuilt_prior(Obj(date='2026-12-01', inventory_id=ident, agency='雲林縣政府'), '同名橋')
            self.assertEqual(bridge_files.scan_inventory(got), ident)

    def test_access_and_custom_values(self):
        folder = self.root / 'review'
        for ident in ('100', '200'):
            access.save(folder, '同名橋', '', access.Access(), f'路徑{ident}', '', inventory=ident)
            custom_schema.save_custom_values(folder, '同名橋', '', {'k': ident}, ident)
        for ident in ('100', '200'):
            self.assertEqual(access.saved_texts(folder, '同名橋', '', ident)[0], f'路徑{ident}')
            self.assertEqual(custom_schema.load_custom_values(folder, '同名橋', '', ident), {'k': ident})
        old = access.access_path(folder, '舊檔橋')                              # 舊檔沒記錄 ID：照常讀取
        old.write_text(json.dumps({'path': '舊路徑', 'aux': ''}), encoding='utf-8')
        self.assertEqual(access.saved_texts(folder, '舊檔橋', '', '300')[0], '舊路徑')

    def test_list_access_prefers_id(self):
        rows = {'bridges': [{'id': '999', 'name': '同名橋', 'access_path': '別座'}, {'id': '100', 'name': '同名橋', 'access_path': '本座'}]}
        self.assertEqual(AccessPathMixin._access_in_list(rows, '100', '', '同名橋')[0], '本座')
        self.assertIsNone(AccessPathMixin._access_in_list({'bridges': rows['bridges'][:1]}, '100', '', '同名橋'))
        self.assertEqual(AccessPathMixin._access_in_list(rows, '', '', '同名橋')[0], '別座')


class WorkbookTests(unittest.TestCase):
    def test_failed_save_keeps_the_original(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / '總表.xlsx'
            book = Workbook()
            book.active['A1'] = '原本'
            bridge_files.save_workbook(book, path)
            book.active['A1'] = '新的'

            def half(target):
                Path(target).write_bytes(b'half')
                raise OSError('斷電')
            with mock.patch.object(book, 'save', half), self.assertRaises(OSError):
                bridge_files.save_workbook(book, path)
            self.assertEqual(load_workbook(path).active['A1'].value, '原本')
            self.assertEqual([p.name for p in Path(tmp).iterdir()], ['總表.xlsx'])       # 不留暫存檔
            with mock.patch('os.replace', side_effect=PermissionError), self.assertRaises(bridge_list.ListError):
                bridge_list.save_book(book, path)                                         # Excel 開著：清楚說明
            self.assertEqual(load_workbook(path).active['A1'].value, '原本')

    def test_backups_keep_latest_per_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path, folder = Path(tmp) / '總表.xlsx', Path(tmp) / 'backup'
            path.write_bytes(b'x')
            folder.mkdir()
            for n in range(35):
                (folder / f'總表-20260101-0000{n:02d}.xlsx').write_bytes(b'x')
            others = [folder / '別的總表-20250101-000000.xlsx', folder / '總表-人工備份.xlsx']
            for other in others:
                other.write_bytes(b'x')
            newest = bridge_files.backup_copy(path, folder)
            mine = [p for p in folder.iterdir() if p not in others]
            self.assertEqual(len(mine), 30)
            self.assertIn(newest, mine)
            self.assertFalse((folder / '總表-20260101-000000.xlsx').exists())
            self.assertTrue(all(p.exists() for p in others))


class DayLogTests(unittest.TestCase):
    def test_daily_files_and_cleanup(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / 'log'
            folder.mkdir()
            keep = [folder / '操作紀錄-2026-12-20.txt', folder / '錯誤紀錄.txt', folder / '操作紀錄-備註.txt']
            old = folder / '操作紀錄-2026-12-01.txt'
            for path in (*keep, old):
                path.write_text('x', encoding='utf-8')
            log = DayLog(folder)
            log.write('第一行', datetime(2026, 12, 31, 23, 59))
            log.write('第二行', datetime(2027, 1, 1, 0, 1))
            self.assertEqual((folder / '操作紀錄-2026-12-31.txt').read_text(encoding='utf-8'), '第一行\n')
            self.assertEqual((folder / '操作紀錄-2027-01-01.txt').read_text(encoding='utf-8'), '第二行\n')
            self.assertFalse(old.exists())
            self.assertTrue(all(p.exists() for p in keep))
            DayLog(folder / '錯誤紀錄.txt').write('寫不進去也不影響')


if __name__ == '__main__':
    unittest.main()
