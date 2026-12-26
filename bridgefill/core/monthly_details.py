"""月報附件需要的橋梁資料：從這台電腦掃描過的檔案（本期掃描、資料下載、前期建檔）讀出，不連網站。"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

from .bridge_files import own_path
from .deru import deru_records
from .errors import FILE_ERRORS
from .fill import DONE, FillLog, fill_log_path
from .monthly_rail import rail_info
from .scan_index import get_scan_index

STATIC = {'code': '橋梁編號', 'grade': '道路等級', 'length': '橋梁總長', 'spans': '總橋孔數', 'structure': '結構型式'}


def _read(path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _u(deru) -> int:
    numbers = deru_records(str(deru or '')) or ()
    return max((int(n[3]) for n in numbers if len(n) > 3 and str(n[3]).isdigit()), default=0)


def serious(scan: dict) -> int:
    """U≧3 的缺失筆數（已維修的不算）。"""
    count = 0
    for row in scan.get('rows') or []:
        defects = [d for d in row.get('defects') or [] if isinstance(d, dict)]
        count += sum(1 for d in defects if not d.get('repaired') and _u(d.get('deru')) >= 3)
        if not defects and _u(row.get('deru')) >= 3:
            count += 1
    return count


def written_opinion(review_dir, name: str, day: str, inventory: str, scan_path) -> str:
    """這座橋掃描之後由程式寫入網站的檢測員意見；沒有寫過、或寫入後重新掃描過，回傳空白。"""
    try:
        entry = FillLog(own_path(fill_log_path(review_dir, name, day), inventory)).get('檢測員意見')
        newer = datetime.fromisoformat(str(entry.get('at'))).timestamp() >= Path(scan_path).stat().st_mtime
    except FILE_ERRORS:
        return ''
    return str((entry.get('written') or {}).get('檢測員意見') or '').strip() if entry.get('status') == DONE and newer else ''


def load_details(records: list[dict], roots, review_dir='') -> dict[str, dict]:
    """{紀錄的 key: {code, grade, length, spans, structure, opinion, serious, rail}}。

    橋梁編號、道路等級等不會每期改變，沒有同一天的掃描時用這座橋較舊的檔案；檢測員意見、U≧3 與護欄只用同一天的掃描，沒有就是 None。
    掃描之後用程式寫過意見的，採用寫入網站的內容。"""
    roots = [Path(r) for r in roots if r and Path(r).is_dir()]
    index = get_scan_index(tuple(roots))
    index.sync_roots([(root, True) for root in roots])
    by_id, by_name = {}, {}
    for root in roots:
        for kind in ('current', 'prior'):
            for rec in index.records_under(root, kind):
                if not rec.get('ok') or rec.get('valid_prior') is False:
                    continue
                key = str(rec.get('inventory_id') or '')
                (by_id.setdefault(key, []) if key else by_name.setdefault((rec.get('bridge'), rec.get('date')), [])).append(rec)
    found = {}
    for record in records:
        day = str(record.get('inspect_date') or '')[:10]
        files = by_id.get(str(record.get('inventory_id') or '-'), []) + by_name.get((record.get('name'), day), [])
        files = sorted(files, key=lambda r: (str(r.get('date'))[:10] == day, str(r.get('date')), r.get('mtime_ns', 0)), reverse=True)
        detail = {**dict.fromkeys(STATIC, ''), 'opinion': None, 'serious': None, 'rail': None}
        for number, rec in enumerate(files):
            scan = _read(rec['path'])
            header = scan.get('header') or {}
            if number == 0 and str(rec.get('date'))[:10] == day:
                written = written_opinion(review_dir, str(header.get('橋梁名稱') or record.get('name') or ''), day,
                                          str(record.get('inventory_id') or ''), rec['path']) if review_dir else ''
                detail['opinion'], detail['serious'] = written or str(header.get('檢測員意見') or '').strip(), serious(scan)
                detail['rail'] = rail_info(scan, detail['opinion'])
            for name, label in STATIC.items():
                detail[name] = detail[name] or str(header.get(label) or '').strip()
            if all(detail[name] for name in STATIC):
                break
        detail['code'] = detail['code'] or str(record.get('code') or '')
        detail['spans'] = detail['spans'] or str(record.get('spans') or '')
        detail['length'] = re.sub(r'\s*(M|m|公尺)$', '', detail['length'])
        found[str(record.get('key'))] = detail
    return found
