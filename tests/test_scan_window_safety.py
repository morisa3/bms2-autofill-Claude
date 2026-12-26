"""更新檢測進度：跨年、中途停止、紀錄檔讀不到時，檢測紀錄都不可短少。"""
import json
from datetime import date
from pathlib import Path
from unittest.mock import patch

import pytest

from bridgefill.core import paper_records, progress_tracker as pt


def _record(day, key='id:1'):
    return {'key': key, 'inspect_id': key + day, 'inspect_date': day, 'agency': '測試縣政府'}


def test_window_continues_from_last_scan_across_new_year():
    cache = {'last_scan_date': '2026-12-26', 'records': {}}
    assert pt.next_scan_window(cache, today=date(2027, 1, 4), work_year=2026) == ('2026-12-26', '2027-01-04')
    assert pt.next_scan_window(cache, today=date(2027, 1, 4)) == ('2026-12-26', '2027-01-04')


def test_full_and_first_scan_start_from_work_year():
    today = date(2027, 1, 4)
    assert pt.next_scan_window(None, today=today, work_year=2026) == ('2026-01-01', '2027-01-04')
    assert pt.next_scan_window({'last_scan_date': '2026-12-26'}, today=today, full_rescan=True, work_year='2026')[0] == '2026-01-01'
    assert pt.next_scan_window(None, today=today, work_year=2028)[0] == '2027-01-01'      # 作業年度設成未來：不可查到反向區間
    assert pt.next_scan_window({'last_scan_date': '2027-02-01'}, today=today)[0] == '2027-01-01'


def test_incomplete_scan_keeps_last_scan_date():
    cache = {'last_scan_date': '2026-12-01', 'records': {}}
    merged, changed = pt.merge_schedule_records(cache, {'id:1': _record('2026-12-20')}, scan_date='2026-12-26', complete=False)
    assert changed == 1 and merged['last_scan_date'] == '2026-12-01'
    first, _ = pt.merge_schedule_records({}, {'id:1': _record('2026-12-20')}, scan_date='2026-12-26', complete=False)
    assert first['last_scan_date'] == ''                                              # 第一次就沒掃完：下次仍是完整掃描
    assert pt.merge_schedule_records(cache, {}, scan_date='2026-12-26')[0]['last_scan_date'] == '2026-12-26'


@pytest.mark.parametrize('result,stop,early,expected', [
    ({'pages_scanned': 5, 'total_pages': 5}, False, False, True),
    ({'pages_scanned': 3, 'total_pages': 5}, False, False, False),                     # 換頁失敗
    ({'pages_scanned': 3, 'total_pages': 5}, False, True, True),                       # 已早於開工第一天，本來就不必再翻
    ({'pages_scanned': 5, 'total_pages': 5}, True, False, False),
    ({}, False, False, True),
])
def test_scan_complete(result, stop, early, expected):
    assert pt.scan_complete(result, stop_requested=stop, reached_first_day=early) is expected


def test_locked_paper_record_is_not_overwritten(tmp_path):
    bridges = [{'name': '甲橋', 'sheet': '甲鎮'}]
    path = paper_records.save_scan(tmp_path, '測試總表', [_record('2026-11-01')], bridges, scanned_to='2026-11-01')
    before = path.read_bytes()
    real = Path.read_text

    def locked(self, *args, **kwargs):
        if self == path:
            raise PermissionError('被其他程式使用中')
        return real(self, *args, **kwargs)

    with patch.object(Path, 'read_text', locked), patch('time.sleep'), pytest.raises(PermissionError):
        paper_records.save_scan(tmp_path, '測試總表', [_record('2026-12-01', 'id:2')], bridges, scanned_to='2026-12-01')
    assert path.read_bytes() == before


def test_broken_files_are_kept_aside(tmp_path):
    path = paper_records.save_scan(tmp_path, '測試總表', [_record('2026-11-01')], [], scanned_to='2026-11-01')
    path.write_text('{"records": [', encoding='utf-8')
    paper_records.save_scan(tmp_path, '測試總表', [_record('2026-12-01', 'id:2')], [], scanned_to='2026-12-01')
    aside = [p for p in path.parent.iterdir() if '損壞' in p.name]
    assert len(aside) == 1 and aside[0].read_text(encoding='utf-8') == '{"records": [' and aside[0].suffix != '.json'
    assert len(json.loads(path.read_text(encoding='utf-8'))['records']) == 1


def test_schedule_cache_for_update_reports_unreadable_file(tmp_path):
    pt.save_schedule_cache(tmp_path, '測試總表', {'records': {'id:1': _record('2026-11-01')}, 'last_scan_date': '2026-11-01'})
    with patch.object(Path, 'read_text', side_effect=PermissionError('使用中')), patch('time.sleep'):
        assert pt.load_schedule_cache(tmp_path, '測試總表')['records'] == {}           # 只顯示進度：照舊不中斷
        with pytest.raises(PermissionError):
            pt.load_schedule_cache(tmp_path, '測試總表', for_update=True)
    assert pt.load_schedule_cache(tmp_path, '測試總表', for_update=True)['records']
