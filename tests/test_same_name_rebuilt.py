"""原址改建：總表同鄉鎮、同名、同序號兩列（舊 ID 刪除線、新 ID 待檢）。兩邊都有二代系統ID 時只比 ID，不拿同名橋的資料。"""
import tempfile
import unittest
from datetime import date
from pathlib import Path

from openpyxl import Workbook

from bridgefill.core import dashboard_metrics as dm, fill_done, prior_access, progress_tracker as pt
from bridgefill.core.list_loader import load_list_bridges

TOWN, NAME, OLD, NEW = '07.測試', '甲橋', '90001', '90002'


def row(ident, **values):
    return {'sheet': TOWN, 'township': TOWN, 'serial': '18', 'inventory_id': ident, 'name': NAME, 'done_kind': '', **values}


def rows():
    return [row(OLD, name_strike=True, exempt=True, exempt_reason='刪除線異動', done_kind='exempt', spans='2',
                done_date='2026-12-21', inspect_date='2026-12-08'), row(NEW)]


def item(ident):
    return {'inventory_id': ident, 'bridge': NAME, 'township': TOWN, 'date': '2026-12-15'}


def site(ident, when='2026-12-08'):
    return {'inventory_id': ident, 'bridge': NAME, 'township': '測試鄉', 'date': when, 'spans': 2}


class RebuiltSameNameTests(unittest.TestCase):
    def dates(self, bridges, records):
        cache = {'records': pt.match_search_records_to_bridges(records, bridges)[0]}
        metrics = dm.compute_dashboard_metrics(bridges, cache, today=date(2026, 12, 23))
        return [s['inspect_date'] for _, s in dm.bridge_fill_states(bridges, cache)], metrics

    def test_progress_does_not_borrow_old_date(self):
        found, metrics = self.dates(rows(), [site(OLD)])
        self.assertEqual((found, metrics.active_total, metrics.inspected_bridges, metrics.backlog_bridges), ([''], 1, 0, 0))
        self.assertEqual(self.dates(rows(), [site(OLD), site(NEW, '2026-12-15')])[0], ['2026-12-15'])
        self.assertEqual(self.dates([row(NEW)], [site(OLD)])[0], [''])          # 舊橋那列已從總表刪掉
        self.assertEqual(self.dates([row('')], [site(OLD)])[0], ['2026-12-08'])  # 總表缺 ID：仍用鄉鎮＋橋名
        self.assertEqual(self.dates([row(NEW)], [site('')])[0], ['2026-12-08'])  # 網站紀錄缺 ID：同上

    def test_history_exempt_done_and_unscanned(self):
        index = fill_done.build_index(rows())
        self.assertEqual([fill_done.match_exempt(item(i), index) for i in (OLD, NEW)], ['刪除線異動', ''])
        self.assertEqual([fill_done.match_serial(item(i), index) for i in (OLD, NEW)], ['18', '18'])
        self.assertEqual(fill_done.unscanned_by_town([item(OLD)], index), {'測試': (1, 1)})
        self.assertEqual(fill_done.unscanned_by_town([item(OLD), item(NEW)], index), {'測試': (1, 0)})
        done = rows()
        done[1].update(done_kind='program', done_program=True, done_date='2026-12-22')
        index = fill_done.build_index(done)
        self.assertEqual([fill_done.match_done(item(i), index) for i in (OLD, NEW)], ['', '2026-12-22'])

    def test_name_still_used_without_id(self):
        index = fill_done.build_index([row('', exempt=True, exempt_reason='已拆除', done_kind='exempt')])
        self.assertEqual(fill_done.match_exempt(item(OLD), index), '已拆除')      # 總表缺 ID
        index = fill_done.build_index([rows()[0]])
        self.assertEqual(fill_done.match_exempt(item(''), index), '刪除線異動')    # 舊歷史紀錄缺 ID
        self.assertEqual(fill_done.unscanned_by_town([item('')], fill_done.build_index([row(NEW)])), {'測試': (1, 0)})
        self.assertEqual(fill_done.match_exempt(item(''), fill_done.build_index(rows())), '')   # 分不出是哪一座：不標免檢

    def test_record_done_keeps_ids_apart(self):
        with tempfile.TemporaryDirectory() as folder:
            fill_done.save_index(folder, '總表', rows())
            fill_done.record_done(folder, '總表', NEW, TOWN, NAME, '2026-12-22')
            index = fill_done.load_index(folder, '總表')
        self.assertEqual([fill_done.match_done(item(i), index) for i in (OLD, NEW)], ['', '2026-12-22'])

    def test_blank_spans_not_filled_from_same_name(self):
        class Client:
            def list_bridges(self, *a, **k):
                return [{'sheet': TOWN, 'row': n, 'inventory_id': i, 'name': NAME} for n, i in ((2, OLD), (3, NEW))]

            def export_all(self):
                return {'sheets': [{'name': TOWN, 'headers': ['二代系統ID', '橋梁名稱', '跨數'],
                                    'rows': [[OLD, NAME, '2'], [NEW, NAME, '']]}]}
        found = load_list_bridges(google_client=Client())['bridges']
        self.assertEqual([(b['inventory_id'], b['spans']) for b in found], [(OLD, '2'), (NEW, '')])

    def test_access_path_not_taken_from_same_name(self):
        with tempfile.TemporaryDirectory() as folder:
            book = Workbook()
            book.active.title = TOWN
            for values in (['二代系統ID', '橋梁編號', '橋梁名稱', '下橋路徑(ABCD)', '輔助設備(A/B)'],
                           [OLD, 'A1', NAME, '舊橋的路徑', 'A'], [NEW, 'A2', NAME, '', '']):
                book.active.append(values)
            path = Path(folder) / '總表.xlsx'
            book.save(path)
            lookup = prior_access.load_access_lookup_from_excel(path)
        scan = lambda ident: {'header': {'橋梁名稱': NAME}, 'rows': [{'keys': {'inventory_id': ident}}]}
        self.assertEqual(prior_access.lookup_access_for_scan(lookup, scan(OLD)), ('舊橋的路徑', 'A'))
        self.assertEqual(prior_access.lookup_access_for_scan(lookup, scan(NEW)), ('', ''))
        self.assertEqual(prior_access.lookup_access_for_scan(lookup, scan('')), ('舊橋的路徑', 'A'))


if __name__ == '__main__':
    unittest.main()
