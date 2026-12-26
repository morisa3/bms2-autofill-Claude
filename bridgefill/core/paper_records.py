"""檢測紀錄（含檢測人員）：掃描網站檢測日期時另存一份，工作月報使用。

存放位置：workspace\\paper\\{縣市政府}\\{總表名稱}.json。含人名，只留在使用者電腦，不進版控也不寫回總表。"""
from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from . import fill_done
from .dashboard_metrics import bridge_exempt
from .monthly_profile import TOWNS, full_town, is_footbridge
from .progress_tracker import match_search_records_to_bridges
from .storage import atomic_write_json, read_json_for_update, resolve_county, safe_segment


def paper_path(paper_dir: str | Path, government: str, book: str) -> Path:
    return Path(paper_dir) / safe_segment(government) / f'{safe_segment(book) or "未命名總表"}.json'


def collect(records, index) -> list[dict]:
    """網站一頁查詢結果 → 屬於這份總表的檢測紀錄。同一座橋的每次檢測都保留。"""
    found = []
    for record in records or []:
        hits, _unmatched = match_search_records_to_bridges([record], index)
        for key, item in hits.items():
            found.append({**item, 'key': key, 'inspectors': str(getattr(record, 'inspectors', '') or '').strip(),
                          'inspect_time': str(getattr(record, 'inspect_time', '') or '').strip(),
                          'town': str(getattr(record, 'township', '') or '').strip(),       # 網站的所在區鄉
                          'place': str(getattr(record, 'place', '') or '').strip(),
                          'agency': str(getattr(record, 'agency', '') or getattr(record, 'place', '') or '').strip()})
    return found


def county_of(records: list[dict], book: str = '') -> str:
    """這份總表屬於哪個縣市政府：取檢測紀錄裡最多的管理機關（鄉鎮公所管理的看所在縣市）；沒有紀錄時看總表名稱。"""
    found = [resolve_county(r.get('agency', '')) for r in records]
    names = Counter(name if name.endswith('政府') else resolve_county(r.get('place', '')) for name, r in zip(found, records))
    names.pop('未分縣市', None)
    if names:
        return names.most_common(1)[0][0]
    found = re.search(r'[\u4e00-\u9fff]{2}[縣市](?!場)', book)
    return resolve_county(found[0] if found else '')


def township_totals(bridges: list[dict]) -> dict[str, int]:
    """總表各工作表的應檢座數（不含免檢與異動橋）。"""
    totals: Counter = Counter()
    for bridge in bridges or []:
        if str(bridge.get('name') or '').strip() and not bridge_exempt(bridge):
            totals[str(bridge.get('sheet') or '未分類').strip()] += 1
    return dict(totals)


def load(path: str | Path) -> dict:
    try:
        raw = json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        raw = None
    return _normalized(raw)


def _normalized(raw) -> dict:
    empty = {'records': [], 'townships': {}, 'scanned_from': '', 'scanned_to': '', 'updated_at': ''}
    if not isinstance(raw, dict):
        return empty
    data = {key: raw.get(key, value) if isinstance(raw.get(key), type(value)) else value for key, value in empty.items()}
    data['records'] = [r for r in data['records'] if isinstance(r, dict)]
    return data


def save_scan(paper_dir: str | Path, book: str, found: list[dict], bridges: list[dict], *, scanned_to: str,
              replace_from: str = '', scanned_from: str = '', government: str = '') -> Path | None:
    """合併這次掃描。replace_from 有值（完整掃描沒有中途停止）時，該日以後的舊紀錄全部換成這次的。
    原本的檔案讀不到時拋出 OSError，不會用這次的結果蓋掉舊紀錄。"""
    known = bool(government)
    government = government or county_of(found, book)
    path = paper_path(paper_dir, government, book)
    data = _normalized(read_json_for_update(path))
    kept = [r for r in data['records'] if not (replace_from and str(r.get('inspect_date', '')) >= replace_from)]
    merged = {}
    for record in kept + found:
        merged[record.get('inspect_id') or (record.get('key'), record.get('inspect_date'))] = record
    if not merged and not path.is_file() and not known:
        return None
    if scanned_to and scanned_from:                        # 連續掃過的區間；和上次的區間接不上時只算這次的
        joined = data['scanned_from'] and scanned_from <= data['scanned_to']
        data['scanned_from'] = min(data['scanned_from'], scanned_from) if joined else scanned_from
    data.update(records=sorted(merged.values(), key=lambda r: (str(r.get('inspect_date', '')), str(r.get('sheet', '')))),
                townships=township_totals(bridges), scanned_to=max(str(scanned_to)[:10], data['scanned_to']),
                updated_at=datetime.now().strftime('%Y-%m-%d %H:%M'))
    path.parent.mkdir(parents=True, exist_ok=True)
    return atomic_write_json(path, data)


@dataclass
class ScanJob:
    """工作月報的更新：一次掃描，同時補齊這個縣市採用的每份總表。"""
    government: str
    books: list[str]
    since: str = ''                                        # 至少從這一天開始掃
    bridges: dict = field(default_factory=dict)            # {總表名稱: 橋梁清單}


def scan_job(paper_dir: str | Path, schedule_dir: str | Path, government: str, books: list[str], begin: date | None) -> ScanJob:
    """沒有從合約開始掃過檢測人員的總表，這次從合約開始掃；掃過的接著上次的日期。"""
    job, starts = ScanJob(government, list(books)), []
    for book in books:
        paper = load(paper_path(paper_dir, government, book))
        job.bridges[book] = fill_done.load_index(schedule_dir, book).get('bridges') or []
        if begin:
            covered = paper['scanned_from'] and paper['scanned_from'] <= begin.isoformat()
            starts.append(paper['scanned_to'] if covered else begin.isoformat())
    job.since = min(starts, default='')
    return job


def _schedules(schedule_dir: str | Path) -> dict[str, dict]:
    """工作進度的檢測日期快取：{總表名稱: 內容}。"""
    found = {}
    for path in sorted(Path(schedule_dir).glob('*.json')):
        try:
            raw = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if isinstance(raw, dict) and isinstance(raw.get('records'), dict) and raw.get('book_name'):
            found[safe_segment(raw['book_name'])] = raw
    return found


def books_of(paper_dir: str | Path, schedule_dir: str | Path, government: str) -> list[str]:
    """這個縣市有哪些總表的檢測資料可用。"""
    names = {p.stem for p in (Path(paper_dir) / safe_segment(government)).glob('*.json')}
    county = government[:2]
    return sorted(names | {name for name in _schedules(schedule_dir) if county in name.replace('台', '臺')}, reverse=True)


def default_books(names: list[str], begin: date | None) -> list[str]:
    """沒有指定總表時：名稱有合約年度的優先，其次全部。"""
    year = str(begin.year - 1911) if begin else ''
    return [n for n in names if year and year in n] or list(names)


def load_county(paper_dir: str | Path, schedule_dir: str | Path, government: str, books: list[str]) -> dict:
    """合併數份總表的檢測紀錄；還沒重新掃描、只有檢測日期快取的橋也列入（沒有檢測人員）。"""
    data = {'records': [], 'townships': {}, 'scanned_to': '', 'updated_at': '', 'fills': {}}
    schedules, scanned, papers = _schedules(schedule_dir), [], []
    indexes = [fill_done.load_index(schedule_dir, book) for book in books]
    for book, index in zip(books, indexes):
        paper = load(paper_path(paper_dir, government, book))
        papers.append(paper)
        known = {r.get('key') for r in paper['records']}
        cache = schedules.get(book, {})
        extra = [{**r, 'key': key} for key, r in (cache.get('records') or {}).items() if isinstance(r, dict) and key not in known]
        data['records'] += paper['records'] + extra
        scanned.append(paper['scanned_to'] or str(cache.get('last_scan_date') or '')[:10])
        data['updated_at'] = max(data['updated_at'], paper['updated_at'])
    data['scanned_to'] = min(scanned, default='')          # 以最舊的一份為準
    _add_towns(data, government[:2], papers, indexes)
    return data


def _add_towns(data: dict, county: str, papers: list[dict], indexes: list[dict]):
    """補上鄉鎮、應檢座數與填寫紀錄；總表標示免檢、已拆除、重複建檔的橋不列入；人行橋標上 walk，座數分開算。

    工作表不是鄉鎮（例：加強檢測）時，依二代系統 ID 找出橋的鄉鎮；同一座橋列在好幾張工作表或總表時只算一座。"""
    def is_town(text):
        return full_town(county, text) in TOWNS.get(county, ())
    listed = [(town, str(inv or ''), key.partition('|')[2]) for index in indexes
              for town, rows in (index.get('town_bridges') or {}).items() for inv, key in rows]
    active = {inv for _town, inv, _name in listed if inv}
    kept, out, by_hand = [], {}, _undated(indexes)
    for r in data['records']:
        inv, name = str(r.get('inventory_id') or ''), str(r.get('name') or '')
        item = {'inventory_id': inv, 'township': r.get('sheet') or r.get('township') or '', 'bridge': name}
        if inv not in active and any(fill_done.match_exempt(item, index) for index in indexes):
            out[r.get('key')] = name
        else:
            town = fill_done.display_township(str(item['township']))
            kept.append({**r, 'hand_filled': inv in by_hand if inv else (town, name) in by_hand, 'walk': is_footbridge(name, r.get('sheet', ''))})
    data.update(records=kept, exempt=list(out.values()), walk_fills={})
    places = {str(r.get('inventory_id') or ''): r['town'] for r in data['records'] if is_town(r.get('town', ''))}
    places.update({inv: town for town, inv, _name in listed if is_town(town)})
    places.pop('', None)

    def place(town, inv):
        return town if is_town(town) else places.get(inv, town)
    data['records'] = [{**r, 'township': place(r.get('township') or r.get('sheet') or '', str(r.get('inventory_id') or ''))}
                       for r in data['records']]
    unique = {inv or (full_town(county, town), name): place(town, inv) for town, inv, name in listed}
    feet = {key for key, name, town in ((inv or (full_town(county, town), name), name, town) for town, inv, name in listed)
            if is_footbridge(name, town)}
    data['walk_towns'] = dict(Counter(town for key, town in unique.items() if key in feet))
    totals = Counter(town for key, town in unique.items() if key not in feet)
    for paper, index in zip(papers, indexes):
        if not index.get('town_bridges'):                  # 還沒有總表索引：用掃描時記下的座數
            totals.update(paper['townships'])
    data['townships'] = dict(totals)
    for index in indexes:
        for day, rows in fill_done.filled_by_day(index).items():
            for town, inv, name in rows:
                kind = 'walk_fills' if is_footbridge(name, town) else 'fills'
                data[kind].setdefault(day, {})[inv or (full_town(county, town), name)] = place(town, inv)
    for kind in ('fills', 'walk_fills'):
        data[kind] = {day: list(filled.values()) for day, filled in data[kind].items()}


def _undated(indexes: list[dict]) -> set:
    """總表已手填完成、沒有「系統填寫完成」日期的橋：進度改以檢測當天算。"""
    found = set()
    for index in indexes:
        found |= {inv for inv, when in (index.get('by_id') or {}).items() if when == fill_done.MANUAL}
        found |= {(key.partition('|')[0], key.partition('|')[2]) for key, when in (index.get('by_name') or {}).items() if when == fill_done.MANUAL}
    return found


def people_of(text: str) -> list[str]:
    parts = [p.strip() for p in re.split(r'[、,，;；/\r\n\t]+', str(text or '')) if p.strip()]
    if len(parts) == 1:
        words = parts[0].split()
        parts = words if len(words) > 1 and all(len(w) >= 2 for w in words) else parts
    return parts


def first_by_day(records: list[dict], begin: date | None) -> dict[date, list[dict]]:
    """各日完成的橋；同一座橋檢測多次時只算合約期間內的第一次，座數不重複。"""
    first: dict[str, tuple[date, dict]] = {}
    for record in records:
        try:
            day = date.fromisoformat(str(record.get('inspect_date') or '')[:10])
        except ValueError:
            continue
        key = str(record.get('key') or record.get('inventory_id') or record.get('name'))
        if (begin is None or day >= begin) and (key not in first or day < first[key][0]):
            first[key] = (day, record)
    days: dict[date, list[dict]] = {}
    for day, record in first.values():
        days.setdefault(day, []).append(record)
    return days
