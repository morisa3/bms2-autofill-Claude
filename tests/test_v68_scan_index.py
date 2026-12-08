"""v6.8.000.0 測試：增量檔案索引引擎（user_data\\cache\\scan_index.json）、消除 500+ 座前期檔 O(N²) 卡頓與延遲載入。"""
import json
import tempfile
import time
import unittest
from pathlib import Path

from bridgefill.core.review import Review, saved_sessions
from bridgefill.core.scan_index import ScanIndex
from bridgefill.ui.prior_sheet_mixin import PriorSheetMixin


class V68ScanIndexTest(unittest.TestCase):
    def test_550_bridges_cold_warm_incremental_and_lazy_load(self):
        """建立 550 座前期檔＋550 座基本資料檔＋50 份完成檔（共 1,150 檔），驗證冷啟動、熱命中、增量異動與延遲載入。"""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            store_dir = root / 'scan'
            temp_dir = root / 'temp'
            cache_file = root / 'cache' / 'scan_index.json'

            townships = [f'{10 + i}.鄉鎮{i}' for i in range(10)]
            total_bridges = 550
            for idx in range(total_bridges):
                town = townships[idx % len(townships)]
                bname = f'測試橋{idx:04d}'
                inv = str(50000 + idx)
                pre_dir = store_dir / '雲林縣政府' / '115年總表' / town / 'pre-brigdedata'
                basic_dir = store_dir / '雲林縣政府' / '115年總表' / town / 'pre-brigdeFEdata'
                pre_dir.mkdir(parents=True, exist_ok=True)
                basic_dir.mkdir(parents=True, exist_ok=True)
                prior_payload = {
                    'header': {'橋梁名稱': bname, '檢測日期': '2024-05-01', '橋梁編號': f'C-{idx:04d}', '所在地': f'雲林縣{town.split(".")[1]}'},
                    'rows': [
                        {
                            'component': '主梁',
                            'keys': {'inventory_id': inv},
                            'columns': {'橋孔編號': 'S1'},
                            'defects': [{'status': '缺失', 'deterioration': '混凝土裂縫'}],
                        }
                    ],
                }
                (pre_dir / f'2024-05-01-{bname}-前期.json').write_text(
                    json.dumps(prior_payload, ensure_ascii=False), encoding='utf-8'
                )
                spans = 3 if idx % 3 == 0 else 1
                basic_payload = {'values': {'bridge_name': bname, 'spans': str(spans), 'inventory_id': inv}}
                (basic_dir / f'2024-05-01-{bname}-基本資料.json').write_text(
                    json.dumps(basic_payload, ensure_ascii=False), encoding='utf-8'
                )
                if idx < 50:
                    out_dir = temp_dir / '雲林縣政府' / '115年總表' / town / 'now-output'
                    out_dir.mkdir(parents=True, exist_ok=True)
                    comp_payload = {
                        'bridge': bname,
                        'current_date': '2026-12-01',
                        'access': {'access_path': f'D\n徒步下橋#{idx}', 'access_aux': ''},
                    }
                    (out_dir / f'2026-12-01-{bname}-完成.json').write_text(
                        json.dumps(comp_payload, ensure_ascii=False), encoding='utf-8'
                    )

            # 1) 冷啟動：單次建立持久化索引並確認清單不預載全文 JSON（scan=None, basic=None）
            idx1 = ScanIndex(cache_path=cache_file)
            entries1 = idx1.discover_priors(store_dir, root / 'temp_scan', temp_dir, None, latest_only=True)
            self.assertEqual(len(entries1), total_bridges)
            self.assertEqual(idx1.last_stats['parsed'], total_bridges * 2 + 50)
            self.assertEqual(idx1.last_stats['hits'], 0)
            self.assertTrue(cache_file.is_file())

            by_name = {e['bridge']: e for e in entries1}
            self.assertIsNone(by_name['測試橋0000']['scan'])
            self.assertIsNone(by_name['測試橋0000']['basic'])
            self.assertTrue(by_name['測試橋0000']['has_file'])
            self.assertEqual(by_name['測試橋0000']['span_count'], 3)
            self.assertTrue(by_name['測試橋0000']['is_multi'])
            self.assertEqual(by_name['測試橋0001']['span_count'], 1)
            self.assertFalse(by_name['測試橋0001']['is_multi'])
            self.assertIn('徒步下橋#0', by_name['測試橋0000']['access_path'])

            # 2) 熱啟動（模擬重開程式載入磁碟索引）：0 筆重讀、全部命中快取且極速完成
            t0 = time.perf_counter()
            idx2 = ScanIndex(cache_path=cache_file)
            entries2 = idx2.discover_priors(store_dir, root / 'temp_scan', temp_dir, None, latest_only=True)
            warm_elapsed = time.perf_counter() - t0
            self.assertEqual(len(entries2), total_bridges)
            self.assertEqual(idx2.last_stats['parsed'], 0)
            self.assertEqual(idx2.last_stats['hits'], total_bridges * 2 + 50)
            self.assertLess(warm_elapsed, 2.5, f'熱啟動讀取 550 座不應超過 2.5s，實測 {warm_elapsed:.3f}s')

            # 3) 增量異動：修改 1 檔、新增 1 座、刪除 1 座 → 僅重新解析變動的檔案
            mod_path = by_name['測試橋0001']['path']
            mod_data = json.loads(mod_path.read_text(encoding='utf-8'))
            mod_data['rows'][0]['defects'].append({'status': '缺失', 'deterioration': '鋼筋外露'})
            mod_path.write_text(json.dumps(mod_data, ensure_ascii=False), encoding='utf-8')

            del_path = by_name['測試橋0002']['path']
            del_path.unlink()

            new_dir = store_dir / '雲林縣政府' / '115年總表' / townships[0] / 'pre-brigdedata'
            new_prior = {
                'header': {'橋梁名稱': '新加入測試橋', '檢測日期': '2024-06-15'},
                'rows': [{'component': '橋台', 'keys': {'inventory_id': '99999'}, 'columns': {}, 'defects': []}],
            }
            (new_dir / '2024-06-15-新加入測試橋-前期.json').write_text(
                json.dumps(new_prior, ensure_ascii=False), encoding='utf-8'
            )

            entries3 = idx2.discover_priors(store_dir, root / 'temp_scan', temp_dir, None, latest_only=True, force_sync=True)
            self.assertEqual(len(entries3), total_bridges)  # -1 deleted + 1 added
            self.assertEqual(idx2.last_stats['parsed'], 2)  # 只解析修改檔與新增檔
            self.assertEqual(idx2.last_stats['pruned'], 1)  # 清除已刪檔
            by_name3 = {e['bridge']: e for e in entries3}
            self.assertEqual(by_name3['測試橋0001']['defects'], 2)
            self.assertNotIn('測試橋0002', by_name3)
            self.assertIn('新加入測試橋', by_name3)

            # 4) 延遲載入驗證：透過 PriorSheetMixin._load_entry_full_data 只載入單一被選橋的全文
            class _DummyHost(PriorSheetMixin):
                def __init__(self):
                    self.store_dir = store_dir
                    self.scan_dir = root / 'temp_scan'
                    self.temp_dir = temp_dir
                    self.review_dir = root / 'review'

                def log(self, _m):
                    pass

            host = _DummyHost()
            picked = by_name3['測試橋0000']
            host._load_entry_full_data(picked)
            self.assertIsNotNone(picked['scan'])
            self.assertEqual(picked['scan']['header']['橋梁名稱'], '測試橋0000')
            self.assertEqual(picked['basic']['spans'], '3')
            # 未被選中的橋維持延遲狀態（未佔記憶體）
            self.assertIsNone(by_name3['測試橋0001']['scan'])

            # 5) O(1) 檔名查找（stored_files 取代 rglob）
            hits = idx2.find_stored_files('*-測試橋0010-前期.json', store_dir, agency='雲林縣政府')
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0].name, '2024-05-01-測試橋0010-前期.json')

    def test_saved_sessions_indexed_cache_consistency(self):
        """saved_sessions 改用增量索引後，核對／填寫進度與異動後立即更新仍完全一致。"""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            temp_root = root / 'temp'
            scan_dir = temp_root / 'scan'
            review_dir = root / 'review'
            now_dir = temp_root / '雲林縣政府' / '115年總表' / '13.莿桐' / 'now-brigdedata'
            chk_dir = temp_root / '雲林縣政府' / '115年總表' / '13.莿桐' / 'now-check'
            now_dir.mkdir(parents=True)
            chk_dir.mkdir(parents=True)

            cur_file = now_dir / '2026-12-01-仁愛橋-本期.json'
            cur_file.write_text(json.dumps({
                'header': {'橋梁名稱': '仁愛橋', '檢測日期': '2026-12-01', '管理機關': '雲林縣政府'},
                'rows': [],
            }, ensure_ascii=False), encoding='utf-8')

            rev_file = chk_dir / '2026-12-01-仁愛橋-核對.json'
            rev = Review(bridge='仁愛橋', current_date='2026-12-01')
            rev.save(rev_file)

            fill_file = chk_dir / '2026-12-01-仁愛橋-填寫.json'
            fill_file.write_text(json.dumps({
                'entries': {
                    'a': {'status': '已完成'},
                    'b': {'status': '待確認'},
                }
            }, ensure_ascii=False), encoding='utf-8')

            s1 = saved_sessions(scan_dir, review_dir)
            self.assertEqual(len(s1), 1)
            self.assertEqual(s1[0]['bridge'], '仁愛橋')
            self.assertEqual(s1[0]['filled'], 1)
            self.assertEqual(s1[0]['unsure'], 1)
            self.assertEqual(s1[0]['book'], '115年總表')

            # 修改填寫進度後立即反映（不讀到舊快取）
            fill_file.write_text(json.dumps({
                'entries': {
                    'a': {'status': '已完成'},
                    'b': {'status': '已完成'},
                }
            }, ensure_ascii=False), encoding='utf-8')
            s2 = saved_sessions(scan_dir, review_dir)
            self.assertEqual(s2[0]['filled'], 2)
            self.assertEqual(s2[0]['unsure'], 0)

    def test_prompt_unorganized_store_runs_in_background_without_name_error(self):
        """v6.8.001.0 回歸測試：list_batch_mixin.prompt_unorganized_store 需正確匯入 run_bg 且可安全執行。"""
        from bridgefill.ui.list_batch_mixin import ListBatchMixin

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            class _DummyBatch(ListBatchMixin):
                def __init__(self):
                    self.busy = False
                    self.store_dir = root / 'scan'
                    self.scan_dir = root / 'temp' / 'scan'
                    self.review_dir = root / 'review'
                def isVisible(self):
                    return True
                def layout_ratios(self):
                    return {}
                def list_book_name(self):
                    return ''

            self.assertFalse(_DummyBatch().prompt_unorganized_store(force=True))


if __name__ == '__main__':
    unittest.main()
