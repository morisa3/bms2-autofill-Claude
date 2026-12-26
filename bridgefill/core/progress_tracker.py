"""v6.0 工作進度溫度計核心引擎與 user_data\\schedule\\ 可遷移掃描快取（純核心模組，不依賴 Qt）。

職責：
1. 管理 user_data\\schedule\\{總表名稱}.json：
   - 記錄每張總表的「第一天檢測日期（first_inspect_date）」、「最後掃描日期（last_scan_date）」與每座橋之最新檢測日期與橋孔數。
   - 再次掃描時自動計算增量查詢區間（例：上次掃到 11-30，今日 12-05 只需掃 11-30 ~ 12-05，大幅減少網站負擔）。
   - 支援「第一天自動判讀」：初次掃描若連續多頁早於已匹配總表最早日期且無新增命中，即自動提早停止並鎖定第一天。
2. 網站定期檢測列表（20 筆／頁）與橋梁總表精準比對：
   - 依「橋梁系統ID（二代系統ID）→ 橋梁名稱＋所在區鄉 → 唯一橋梁名稱」對回總表橋梁，產出待寫入末欄「系統檢測完成日期」之更新清單。
3. 計算主管級「工作進度溫度計」完整指標：
   - 總體與各鄉鎮市：外業檢測完成（座數／橋孔）、系統填寫完成（程式／同事）、待填落差（已檢未填）、免檢／異動、下橋路徑填寫率。
   - 週橋梁檢測進度（以橋孔數統計）：依 ISO 週次彙整每週檢測橋孔數、座數與累計完成率。
   - 完工時間預估：分「日曆天速度」（孔／日曆天，只計有檢測紀錄的週，空白週不計）與「工作天速率」（孔／有檢測紀錄的日期），
     以近 4 個有效週推估剩餘天數與預計檢測完成日（工作天以週一至週五計，不含國定假日）。
   - 主管輔助指標：待填寫積壓逾期清單（依檢測日由舊到新）、A/B 級特殊裝備橋剩餘待檢數、缺 ID 座數。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

from .list_fields import NO_NEW_DEFECT_TEXT, is_height_placeholder, key as header_key
from .scheduler import display_township
from .storage import atomic_write_json, read_json_for_update, safe_segment

INSPECT_DATE_HEADER = '系統檢測完成日期'
DEFAULT_EARLY_STOP_EMPTY_PAGES = 8   # 初次全掃：已有命中後連續 N 頁完全無本總表橋梁即認定已超過第一天


def _clean_id(val) -> str:
    if val is None:
        return ''
    if isinstance(val, float) and val.is_integer():
        return str(int(val))
    s = str(val).strip()
    m = re.fullmatch(r'(\d+)(?:\.0+)?', s)
    return m.group(1) if m else s


def _clean_name(val) -> str:
    return re.sub(r'\s+', '', str(val or '')).strip()


def _clean_township(val) -> str:
    s = display_township(str(val or '').strip())
    return re.sub(r'[鄉鎮市區]+$', '', s).strip()


def _parse_spans(val) -> int:
    if isinstance(val, int):
        return max(val, 0)
    if isinstance(val, float):
        return max(int(round(val)), 0)
    m = re.search(r'\d+', str(val or ''))
    return int(m.group(0)) if m else 0


def _parse_iso_date(text: str) -> date | None:
    s = str(text or '').strip()[:10]
    m = re.fullmatch(r'(\d{4})[-/](\d{1,2})[-/](\d{1,2})', s)
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def schedule_file_path(schedule_dir: str | Path, book_name: str) -> Path:
    safe = safe_segment(book_name or '未命名總表') or '未命名總表'
    return Path(schedule_dir) / f'{safe}-檢測排程進度.json'


def load_schedule_cache(schedule_dir: str | Path, book_name: str, *, for_update: bool = False) -> dict:
    """for_update：讀出來合併後要存回去時使用，檔案讀不到會拋出 OSError，避免用空資料蓋掉舊紀錄。"""
    path = schedule_file_path(schedule_dir, book_name)
    base = {
        'book_name': str(book_name or '').strip(),
        'first_inspect_date': '',
        'last_scan_date': '',
        'last_inspect_date': '',
        'updated_at': '',
        'records': {},    # bridge_key (inv_id or name|town) -> {inventory_id, name, township, sheet, inspect_date, spans, inspect_id}
    }
    if not path.is_file():
        return base
    try:
        raw = read_json_for_update(path) if for_update else json.loads(path.read_text(encoding='utf-8'))
        if isinstance(raw, dict):
            base.update({k: raw.get(k, base[k]) for k in base})
            if not isinstance(base['records'], dict):
                base['records'] = {}
    except (OSError, ValueError):
        if for_update:
            raise
    return base


def save_schedule_cache(schedule_dir: str | Path, book_name: str, cache: dict) -> Path:
    path = schedule_file_path(schedule_dir, book_name)
    payload = dict(cache or {})
    payload['book_name'] = str(book_name or '').strip()
    payload['updated_at'] = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    records = payload.get('records') or {}
    dates = sorted(
        str(r.get('inspect_date') or '')[:10]
        for r in records.values()
        if isinstance(r, dict) and _parse_iso_date(r.get('inspect_date', ''))
    )
    if dates:
        payload['first_inspect_date'] = dates[0]
        payload['last_inspect_date'] = dates[-1]
    return atomic_write_json(path, payload, indent=2, ensure_ascii=False)


def next_scan_window(cache: dict | None, *, today: date | None = None, full_rescan: bool = False,
                     work_year: int | str | None = None) -> tuple[str, str]:
    """計算本次應查詢的 BMS2 檢測日期區間 (start_date, end_date)。

    - 初次掃描或 full_rescan=True：{作業年度}-01-01 ~ {今天}（去年度的總表做到隔年時，仍從去年 1 月 1 日開始）。
    - 再次增量掃描：沿用上次 last_scan_date（往前重疊 0 天、含當日補上傳）~ {今天}，跨年也接著上次的日期。
    """
    today_d = today or date.today()
    end_str = today_d.strftime('%Y-%m-%d')
    year_start = f'{min(today_d.year, int(work_year or today_d.year))}-01-01'
    if full_rescan or not isinstance(cache, dict):
        return year_start, end_str
    last_scan = _parse_iso_date(str(cache.get('last_scan_date') or ''))
    if last_scan is None or last_scan > today_d:
        return year_start, end_str
    return last_scan.strftime('%Y-%m-%d'), end_str


def bridge_record_key(inventory_id: str, name: str, township: str = '') -> str:
    cid = _clean_id(inventory_id)
    if cid:
        return f'id:{cid}'
    return f'nt:{_clean_name(name)}|{_clean_township(township)}'


def build_bridge_index(list_bridges: list[dict]) -> dict:
    """為總表橋梁建立多層查詢索引：by_id、by_name_town、by_unique_name。"""
    by_id: dict[str, dict] = {}
    by_name_town: dict[tuple[str, str], dict] = {}
    name_buckets: dict[str, list[dict]] = {}
    for b in list_bridges or []:
        if not isinstance(b, dict):
            continue
        bid = _clean_id(b.get('id') or b.get('inventory_id'))
        bname = _clean_name(b.get('name'))
        btown = _clean_township(b.get('sheet') or b.get('township'))
        if bid:
            by_id[bid] = b
        if bname:
            if btown:
                by_name_town[(bname, btown)] = b
            name_buckets.setdefault(bname, []).append(b)
    by_unique_name = {k: v[0] for k, v in name_buckets.items() if len(v) == 1}
    return {'by_id': by_id, 'by_name_town': by_name_town, 'by_unique_name': by_unique_name}


def match_search_records_to_bridges(search_records: list, list_bridges_or_index) -> tuple[dict[str, dict], list[dict]]:
    """將網站定期檢測列表紀錄與總表橋梁比對（優先順序：二代系統ID → 橋名＋所在區鄉 → 唯一橋名；兩邊都有 ID 時只比 ID）。

    list_bridges_or_index 可傳入橋梁清單 list[dict] 或預先建好的 build_bridge_index() 字典。
    回傳 (matched_map, unmatched_list)：
    - matched_map: {bridge_record_key: {inventory_id, code, name, sheet, township, inspect_date, spans, inspect_id}}
      若同一座橋有多筆紀錄，保留最新檢測日期。
    """
    if isinstance(list_bridges_or_index, dict) and 'by_id' in list_bridges_or_index:
        index = list_bridges_or_index
    else:
        index = build_bridge_index(list_bridges_or_index)
    matched: dict[str, dict] = {}
    unmatched: list[dict] = []
    for rec in search_records or []:
        if isinstance(rec, dict):
            rid = _clean_id(rec.get('inventory_id'))
            rname = str(rec.get('bridge') or rec.get('name') or '').strip()
            rtown = str(rec.get('township') or rec.get('place') or '').strip()
            rdate = str(rec.get('date') or rec.get('inspect_date') or '').strip()[:10]
            rspans = _parse_spans(rec.get('spans'))
            riid = str(rec.get('inspect_id') or '').strip()
        else:
            rid = _clean_id(getattr(rec, 'inventory_id', ''))
            rname = str(getattr(rec, 'bridge', '') or '').strip()
            rtown = str(getattr(rec, 'township', '') or getattr(rec, 'place', '') or '').strip()
            rdate = str(getattr(rec, 'date', '') or '').strip()[:10]
            rspans = _parse_spans(getattr(rec, 'spans', 0))
            riid = str(getattr(rec, 'inspect_id', '') or '').strip()
        if not _parse_iso_date(rdate):
            continue

        target = None
        if rid and rid in index['by_id']:
            target = index['by_id'][rid]
        if target is None and rname:
            cname, ctown = _clean_name(rname), _clean_township(rtown)
            if ctown and (cname, ctown) in index['by_name_town']:
                target = index['by_name_town'][(cname, ctown)]
            elif cname in index['by_unique_name']:
                target = index['by_unique_name'][cname]
            if target is not None and rid and _clean_id(target.get('id') or target.get('inventory_id')):
                target = None                          # 兩邊都有 ID 且不同：同名的另一座橋（例：原址改建前的舊橋）

        if target is None:
            unmatched.append({'inventory_id': rid, 'name': rname, 'township': rtown, 'inspect_date': rdate})
            continue

        tid = _clean_id(target.get('id') or target.get('inventory_id')) or rid
        tname = str(target.get('name') or rname).strip()
        tsheet = str(target.get('sheet') or '').strip()
        ttown = display_township(tsheet) or _clean_township(rtown)
        tspans = _parse_spans(target.get('spans')) or rspans or 1
        key = bridge_record_key(tid, tname, tsheet or ttown)
        prev = matched.get(key)
        if prev is None or rdate > prev['inspect_date']:
            matched[key] = {
                'inventory_id': tid,
                'code': str(target.get('code') or '').strip(),
                'name': tname,
                'sheet': tsheet,
                'township': ttown,
                'inspect_date': rdate,
                'spans': tspans,
                'inspect_id': riid,
            }
    return matched, unmatched


def scan_complete(result: dict, *, stop_requested: bool, reached_first_day: bool) -> bool:
    """這次的日期區間有沒有全部讀完：手動停止、換頁失敗都算沒讀完；已早於開工第一天而提早結束算讀完。"""
    if stop_requested:
        return False
    return reached_first_day or int(result.get('pages_scanned') or 0) >= int(result.get('total_pages') or 0)


def merge_schedule_records(cache: dict, new_matches: dict[str, dict], *, scan_date: str,
                           complete: bool = True) -> tuple[dict, int]:
    """將本次掃描匹配結果合併進 schedule cache，回傳 (updated_cache, newly_added_or_updated_count)。
    complete=False（沒掃完）：讀到的紀錄照存，但不更新最後掃描日期，下次從同一天重新掃，不會漏掉沒讀到的頁。"""
    updated = dict(cache or {})
    records = dict(updated.get('records') or {})
    changed_cnt = 0
    for key, rec in (new_matches or {}).items():
        prev = records.get(key)
        if prev is None or str(rec.get('inspect_date') or '') > str(prev.get('inspect_date') or ''):
            records[key] = dict(rec)
            changed_cnt += 1
        elif not prev.get('spans') and rec.get('spans'):
            prev = dict(prev)
            prev['spans'] = rec['spans']
            records[key] = prev
    updated['records'] = records
    if complete:
        updated['last_scan_date'] = str(scan_date or date.today().strftime('%Y-%m-%d'))[:10]
    else:
        updated.setdefault('last_scan_date', '')
    dates = sorted(
        str(r.get('inspect_date') or '')[:10]
        for r in records.values()
        if isinstance(r, dict) and _parse_iso_date(r.get('inspect_date', ''))
    )
    if dates:
        updated['first_inspect_date'] = dates[0]
        updated['last_inspect_date'] = dates[-1]
    return updated, changed_cnt


@dataclass
class DashboardMetrics:
    total: int = 0
    active_total: int = 0
    exempt: int = 0
    inspected_bridges: int = 0
    filled_bridges: int = 0
    filled_program: int = 0
    filled_manual: int = 0
    backlog_bridges: int = 0
    remaining_bridges: int = 0
    with_path: int = 0
    total_spans: int = 0
    inspected_spans: int = 0
    filled_spans: int = 0
    remaining_spans: int = 0
    missing_id_count: int = 0
    ab_remaining_count: int = 0
    first_inspect_date: str = ''
    last_inspect_date: str = ''
    last_scan_date: str = ''
    by_sheet: list[dict] = field(default_factory=list)
    weekly_spans: list[dict] = field(default_factory=list)
    available_months: list[str] = field(default_factory=list)
    by_month: dict[str, dict] = field(default_factory=dict)
    monthly_summary: list[dict] = field(default_factory=list)
    forecast: dict = field(default_factory=dict)
    backlog_list: list[dict] = field(default_factory=list)
    uninspected_list: list[dict] = field(default_factory=list)
    filled_list: list[dict] = field(default_factory=list)
    complete_bridges: int = 0
    incomplete_bridges: int = 0
    completeness_available: bool = True


_NON_WATER_NAME_RE = re.compile(r'(?:陸橋|高架橋|立交橋|天橋)')
_WATER_CROSS_RE = re.compile(r'(?:溪|河|川|圳|溝|排|渠|水|湖|港|塘|埤|灣|海|溪流|野溪|灌溉)')
_ROAD_RAIL_CROSS_RE = re.compile(r'(?:道路|鐵路|高鐵|省道|縣道|鄉道|農路|國道|快速道路|平交道|街|路|巷|步道|自行車道)')


def is_non_water_bridge(name: str, crossover: str = '') -> bool:
    """判讀是否為非跨水橋（免填梁下淨高）：橋名含陸橋／高架橋／立交橋，或跨越物體為道路／鐵路且非水系。"""
    if _NON_WATER_NAME_RE.search(str(name or '')):
        return True
    cross = str(crossover or '').strip()
    if cross and _ROAD_RAIL_CROSS_RE.search(cross) and not _WATER_CROSS_RE.search(cross):
        return True
    return False


def _has_real_new2(text: str) -> bool:
    s = str(text or '').strip()
    if not s or s in ('無', '-', '—', '－', 'N/A', 'n/a', '無新增'):
        return False
    return True


def _extract_custom_spec(schema) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """從 SheetSchema 擷取 (自訂欄位清單 [(header_key, 顯示名)], 四項系統檢核 [(bridge_key, 顯示名)])。"""
    if schema is None:
        return [], [('guard', '護欄高度不足'), ('waste', '橋下堆積物'), ('salt', '疑似鹽害橋梁'), ('photos', '六張基本照片')]
    custom_spec = []
    for cf in getattr(schema, 'custom_fields', ()) or ():
        head = str(cf.get('header') or cf.get('label') or '').strip()
        label = str(cf.get('label') or head.replace('\n', '')).strip()
        hk = header_key(head)
        if hk and label:
            custom_spec.append((hk, label))
    flag_spec = []
    if getattr(schema, 'include_guard', True):
        flag_spec.append(('guard', '護欄高度不足'))
    if getattr(schema, 'include_waste', True):
        flag_spec.append(('waste', '橋下堆積物'))
    if getattr(schema, 'include_salt', True):
        flag_spec.append(('salt', '疑似鹽害橋梁'))
    if getattr(schema, 'include_photos', True):
        flag_spec.append(('photos', '六張基本照片'))
    return custom_spec, flag_spec


def evaluate_bridge_completeness(
    bridge: dict,
    *,
    custom_spec: list[tuple[str, str]] = (),
    flag_spec: list[tuple[str, str]] = (),
) -> dict:
    """檢核單座已填寫橋梁的表單完整性（下橋路徑／A、B 輔助設備／本期劣化 U=2／本期淨高／自訂項目／四項檢核／ID）。"""
    bname = str(bridge.get('name') or '').strip()
    bid = _clean_id(bridge.get('id') or bridge.get('inventory_id'))
    apath = str(bridge.get('access_path') or '').strip()
    aux = str(bridge.get('access_aux') or '').strip()
    crossover = str(bridge.get('crossover') or '').strip()
    new2 = str(bridge.get('new2') or '').strip()
    height_now = str(bridge.get('height_now') or '').strip()
    has_full = bool(bridge.get('has_completeness', False))
    row_values = bridge.get('row_values') if isinstance(bridge.get('row_values'), dict) else {}

    non_water = is_non_water_bridge(bname, crossover)
    issue_codes: list[str] = []
    issue_tags: list[str] = []
    checks: list[str] = []

    # 1) 下橋路徑與 A/B 輔助設備
    if not apath:
        issue_codes.append('path')
        issue_tags.append('缺下橋路徑')
        checks.append('✕ 下橋路徑：未填')
    elif _is_ab_access(apath) and not aux:
        issue_codes.append('aux')
        issue_tags.append('缺輔助設備')
        checks.append(f'✓ 下橋路徑：{apath}')
        checks.append('✕ 輔助設備(A/B)：A/B 級橋梁尚未填寫輔助設備')
    else:
        checks.append(f'✓ 下橋路徑：{apath}')

    if has_full:
        # 2) 本期劣化資料（鎖定新增劣化 U=2：有實際劣化或「本期無新增劣化」皆視為完整；U=3 不鎖定）
        if _has_real_new2(new2):
            tag = '本期無新增劣化' if NO_NEW_DEFECT_TEXT in new2 else '已填寫'
            checks.append(f'✓ 本期劣化(U=2)：{tag}')
        else:
            issue_codes.append('defect')
            issue_tags.append('缺本期劣化')
            checks.append('✕ 本期劣化(U=2)：空白或仍為「無」（核對無新增應寫入「本期無新增劣化」）')

        # 3) 本期淨高（非跨水橋自動免檢；跨水橋若空白或僅為 H=_m／P1=_m 佔位則標記缺漏）
        if non_water:
            checks.append('✓ 本期淨高：非跨水橋（免填）')
        elif height_now and not is_height_placeholder(height_now):
            checks.append(f'✓ 本期淨高：{height_now}')
        else:
            issue_codes.append('height')
            issue_tags.append('缺本期淨高')
            checks.append('✕ 本期淨高：尚未填寫實測數值')

        # 4) 自訂資料（逐欄檢查目前作用表單之 custom_fields，ToolTip 條列缺少項目）
        missing_custom: list[str] = []
        if custom_spec:
            for hk, label in custom_spec:
                val = str(row_values.get(hk) or '').strip()
                if not val:
                    missing_custom.append(label)
            if missing_custom:
                issue_codes.append('custom')
                issue_tags.append(f'缺自訂({len(missing_custom)})')
                checks.append('✕ 自訂資料缺少：' + '、'.join(missing_custom))
            else:
                checks.append(f'✓ 自訂資料：{len(custom_spec)} 項皆已填寫')

        # 5) 四項系統檢核（是/否）與六張照片提醒
        missing_flags: list[str] = []
        photos_no = False
        if flag_spec:
            for fk, flabel in flag_spec:
                fv = str(bridge.get(fk) or '').strip()
                if not fv:
                    missing_flags.append(flabel)
                elif fk == 'photos' and fv in ('否', '無', 'N', 'n'):
                    photos_no = True
            if missing_flags:
                issue_codes.append('flags')
                issue_tags.append(f'缺基本檢核({len(missing_flags)})')
                checks.append('✕ 基本檢核空白：' + '、'.join(missing_flags))
            else:
                checks.append('✓ 四項基本檢核：皆已填寫' + ('（⚠ 六張照片為「否」）' if photos_no else ''))
    else:
        missing_custom = []
        missing_flags = []
        photos_no = False
        checks.append('ℹ 雲端腳本尚未更新至 Code.gs v6.6.0，僅檢核下橋路徑與 ID')

    # 6) 二代系統 ID
    if not bid:
        issue_codes.append('id')
        issue_tags.append('缺ID')
        checks.append('✕ 二代系統ID：未填')
    else:
        checks.append(f'✓ 二代系統ID：{bid}')

    complete = len(issue_codes) == 0
    summary = '✓ 資料完整' if complete else '｜'.join(issue_tags)
    return {
        'complete': complete,
        'issue_codes': issue_codes,
        'issue_tags': issue_tags,
        'summary': summary,
        'tooltip': '\n'.join(checks),
        'non_water': non_water,
        'missing_custom_names': missing_custom,
        'missing_flag_names': missing_flags,
        'photos_no': photos_no,
        'has_full': has_full,
    }


def _is_ab_access(path_text: str) -> bool:
    s = str(path_text or '').strip().upper()
    return bool(re.match(r'^[AB](?:\s|$|級|[\(（])', s))


def _week_calendar_days(monday: date, today_d: date) -> int:
    """一個有效週的日曆天數：7 天；本週（含今天）只算到今天。"""
    if monday <= today_d < monday + timedelta(days=7):
        return (today_d - monday).days + 1
    return 7


def _rates(weeks: list[dict]) -> tuple[float, float]:
    """(孔／日曆天, 孔／工作天)：只計傳入的有效週（有檢測紀錄的週）。"""
    spans = sum(w['spans'] for w in weeks)
    cal = sum(w.get('calendar_days') or 7 for w in weeks)
    work = sum(w.get('work_days') or 0 for w in weeks)
    return (spans / cal if cal else 0.0), (spans / work if work else 0.0)


# 台灣國定假日與補假清單（2025～2028，依行政院人事行政總處辦公日曆表與紀念日及節日實施條例）
TAIWAN_NATIONAL_HOLIDAYS: frozenset[date] = frozenset({
    # 2025 (民國 114 年)
    date(2025, 1, 1),
    date(2025, 1, 27), date(2025, 1, 28), date(2025, 1, 29), date(2025, 1, 30), date(2025, 1, 31),
    date(2025, 2, 28),
    date(2025, 4, 3), date(2025, 4, 4),
    date(2025, 5, 1),
    date(2025, 5, 30), date(2025, 5, 31),
    date(2025, 9, 28), date(2025, 9, 29),
    date(2025, 10, 6), date(2025, 10, 10),
    date(2025, 10, 24), date(2025, 10, 25),
    date(2025, 12, 25),
    # 2026 (民國 115 年)
    date(2026, 1, 1),
    date(2026, 2, 15), date(2026, 2, 16), date(2026, 2, 17), date(2026, 2, 18), date(2026, 2, 19), date(2026, 2, 20),
    date(2026, 2, 27), date(2026, 2, 28),
    date(2026, 4, 3), date(2026, 4, 4), date(2026, 4, 5), date(2026, 4, 6),
    date(2026, 5, 1),
    date(2026, 6, 19),
    date(2026, 9, 25), date(2026, 9, 28),
    date(2026, 10, 9), date(2026, 10, 10),
    date(2026, 10, 25), date(2026, 10, 26),
    date(2026, 12, 25),
    # 2027 (民國 116 年)
    date(2027, 1, 1),
    date(2027, 2, 4), date(2027, 2, 5), date(2027, 2, 6), date(2027, 2, 7), date(2027, 2, 8), date(2027, 2, 9), date(2027, 2, 10),
    date(2027, 2, 28), date(2027, 3, 1),
    date(2027, 4, 4), date(2027, 4, 5), date(2027, 4, 6),
    date(2027, 4, 30), date(2027, 5, 1),
    date(2027, 6, 9),
    date(2027, 9, 15), date(2027, 9, 28),
    date(2027, 10, 10), date(2027, 10, 11),
    date(2027, 10, 25),
    date(2027, 12, 24), date(2027, 12, 25),
    # 2028 (民國 117 年)
    date(2028, 1, 1), date(2028, 1, 3),
    date(2028, 1, 24), date(2028, 1, 25), date(2028, 1, 26), date(2028, 1, 27), date(2028, 1, 28),
    date(2028, 2, 28),
    date(2028, 4, 3), date(2028, 4, 4),
    date(2028, 5, 1),
    date(2028, 5, 28), date(2028, 5, 29),
    date(2028, 9, 28), date(2028, 10, 3),
    date(2028, 10, 10), date(2028, 10, 25),
    date(2028, 12, 25),
})


def is_workday(d: date, extra_holidays: set[date] | frozenset[date] | None = None) -> bool:
    """判斷是否為台灣工作日（週一至週五且非國定假日／補假）。"""
    if d.weekday() >= 5:
        return False
    if d in TAIWAN_NATIONAL_HOLIDAYS:
        return False
    if extra_holidays and d in extra_holidays:
        return False
    return True


def _add_workdays(start: date, days: int, extra_holidays: set[date] | frozenset[date] | None = None) -> tuple[date, int]:
    """從 start 起算 days 個台灣工作日（扣除週末與國定假日）後的日期，回傳 (完工日, 期間跳過之週間國定假日天數)。"""
    current, left = start, max(0, int(days))
    holidays_skipped = 0
    while left > 0:
        current += timedelta(days=1)
        if current.weekday() < 5:
            if (current in TAIWAN_NATIONAL_HOLIDAYS) or (extra_holidays and current in extra_holidays):
                holidays_skipped += 1
            else:
                left -= 1
    return current, holidays_skipped
