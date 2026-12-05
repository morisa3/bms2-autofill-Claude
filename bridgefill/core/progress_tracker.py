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
   - 完工時間預估：以近 4 週移動平均週橋孔產能（並附本週與開工以來全期均速對照）推估剩餘週數與預計檢測完成日。
   - 主管輔助指標：待填寫積壓逾期清單（依檢測日由舊到新）、A/B 級特殊裝備橋剩餘待檢數、缺 ID 座數。
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

from .scheduler import display_township, is_demolished
from .storage import atomic_write_json, safe_segment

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


def load_schedule_cache(schedule_dir: str | Path, book_name: str) -> dict:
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
        raw = json.loads(path.read_text(encoding='utf-8'))
        if isinstance(raw, dict):
            base.update({k: raw.get(k, base[k]) for k in base})
            if not isinstance(base['records'], dict):
                base['records'] = {}
    except (OSError, ValueError):
        pass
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


def next_scan_window(cache: dict | None, *, today: date | None = None, full_rescan: bool = False) -> tuple[str, str]:
    """計算本次應查詢的 BMS2 檢測日期區間 (start_date, end_date)。

    - 初次掃描或 full_rescan=True：{今年}-01-01 ~ {今天}。
    - 再次增量掃描：沿用上次 last_scan_date（往前重疊 0 天、含當日補上傳）~ {今天}。
    """
    today_d = today or date.today()
    end_str = today_d.strftime('%Y-%m-%d')
    year_start = f'{today_d.year}-01-01'
    if full_rescan or not isinstance(cache, dict):
        return year_start, end_str
    last_scan = _parse_iso_date(str(cache.get('last_scan_date') or ''))
    if last_scan is None or last_scan.year != today_d.year or last_scan > today_d:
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
    """將網站定期檢測列表紀錄與總表橋梁比對（優先順序：二代系統ID → 橋名＋所在區鄉 → 唯一橋名）。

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


def merge_schedule_records(cache: dict, new_matches: dict[str, dict], *, scan_date: str) -> tuple[dict, int]:
    """將本次掃描匹配結果合併進 schedule cache，回傳 (updated_cache, newly_added_or_updated_count)。"""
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
    updated['last_scan_date'] = str(scan_date or date.today().strftime('%Y-%m-%d'))[:10]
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
    forecast: dict = field(default_factory=dict)
    backlog_list: list[dict] = field(default_factory=list)


def _is_ab_access(path_text: str) -> bool:
    s = str(path_text or '').strip().upper()
    return bool(re.match(r'^[AB](?:\s|$|級|[\(（])', s))


def compute_dashboard_metrics(
    list_bridges: list[dict],
    schedule_cache: dict | None = None,
    *,
    today: date | None = None,
) -> DashboardMetrics:
    """整合總表橋梁清單與 user_data\\schedule\\ 檢測日期紀錄，產出工作進度溫度計完整統計與完工預估。"""
    today_d = today or date.today()
    cache = schedule_cache if isinstance(schedule_cache, dict) else {}
    sched_records = cache.get('records') if isinstance(cache.get('records'), dict) else {}

    # 雙索引查找快取內的檢測日期
    sched_by_id: dict[str, dict] = {}
    sched_by_nt: dict[tuple[str, str], dict] = {}
    for rec in sched_records.values():
        if not isinstance(rec, dict):
            continue
        rid = _clean_id(rec.get('inventory_id'))
        rname = _clean_name(rec.get('name'))
        rtown = _clean_township(rec.get('sheet') or rec.get('township'))
        if rid:
            sched_by_id[rid] = rec
        if rname and rtown:
            sched_by_nt[(rname, rtown)] = rec

    metrics = DashboardMetrics(
        last_scan_date=str(cache.get('last_scan_date') or ''),
    )
    by_sheet_map: dict[str, dict] = {}
    week_buckets: dict[tuple[int, int], dict] = {}
    all_inspect_dates: list[date] = []
    backlog_items: list[dict] = []

    for b in list_bridges or []:
        if not isinstance(b, dict):
            continue
        bname = str(b.get('name') or '').strip()
        if not bname:
            continue
        sheet = str(b.get('sheet') or '未分類').strip()
        slot = by_sheet_map.setdefault(sheet, {
            'sheet': sheet,
            'total': 0, 'active_total': 0, 'exempt': 0,
            'inspected': 0, 'inspected_spans': 0,
            'filled': 0, 'filled_program': 0, 'filled_manual': 0, 'filled_spans': 0,
            'backlog': 0, 'total_spans': 0, 'with_path': 0,
        })
        slot['total'] += 1
        metrics.total += 1

        serial_txt = str(b.get('serial') or '').strip()
        done_kind = str(b.get('done_kind') or '').strip()
        is_exempt = bool(b.get('exempt')) or done_kind == 'exempt' or is_demolished(bname) or ('解除管養' in serial_txt) or ('免檢' in serial_txt)
        if is_exempt:
            slot['exempt'] += 1
            metrics.exempt += 1
            continue

        slot['active_total'] += 1
        metrics.active_total += 1

        bid = _clean_id(b.get('id') or b.get('inventory_id'))
        if not bid:
            metrics.missing_id_count += 1

        # 找尋該橋的檢測日期（優先取總表末欄 inspect_date，次取 schedule cache，取較新者）
        srec = (sched_by_id.get(bid) if bid else None) or sched_by_nt.get((_clean_name(bname), _clean_township(sheet)))
        sheet_idate = str(b.get('inspect_date') or '').strip()[:10]
        cache_idate = str(srec.get('inspect_date') or '').strip()[:10] if srec else ''
        inspect_date = max(
            [d for d in (sheet_idate, cache_idate) if _parse_iso_date(d)],
            default='',
        )
        spans = _parse_spans(b.get('spans')) or (_parse_spans(srec.get('spans')) if srec else 0) or 1

        # 判斷系統填寫完成（程式填寫完成日期 or 同事手填）
        is_done_prog = bool(b.get('done_program')) or done_kind == 'program' or bool(str(b.get('done_date') or '').strip())
        is_done_man = (not is_done_prog) and (bool(b.get('done_manual')) or done_kind == 'manual' or bool(b.get('done')))
        is_filled = is_done_prog or is_done_man

        # 若已經填寫完成但尚未掃到檢測日期，仍視為外業已完成（以完成日作為日期後援避免完成率倒掛）
        is_inspected = bool(inspect_date) or is_filled

        slot['total_spans'] += spans
        metrics.total_spans += spans

        apath = str(b.get('access_path') or '').strip()
        if apath:
            slot['with_path'] += 1
            metrics.with_path += 1

        if is_inspected:
            slot['inspected'] += 1
            slot['inspected_spans'] += spans
            metrics.inspected_bridges += 1
            metrics.inspected_spans += spans
        else:
            if _is_ab_access(apath):
                metrics.ab_remaining_count += 1

        if is_filled:
            slot['filled'] += 1
            slot['filled_spans'] += spans
            metrics.filled_bridges += 1
            metrics.filled_spans += spans
            if is_done_prog:
                slot['filled_program'] += 1
                metrics.filled_program += 1
            else:
                slot['filled_manual'] += 1
                metrics.filled_manual += 1
        elif inspect_date:
            # 外業已檢測上傳，但尚未完成系統填寫 → 待填寫落差！
            slot['backlog'] += 1
            metrics.backlog_bridges += 1
            d_obj = _parse_iso_date(inspect_date)
            days_wait = max(0, (today_d - d_obj).days) if d_obj else 0
            backlog_items.append({
                'sheet': sheet,
                'name': bname,
                'inventory_id': bid,
                'spans': spans,
                'inspect_date': inspect_date,
                'days_waiting': days_wait,
            })

        # 依實際檢測日期統計每週橋孔數（ISO 週次）
        idate_obj = _parse_iso_date(inspect_date)
        if idate_obj is not None:
            all_inspect_dates.append(idate_obj)
            iso_y, iso_w, _ = idate_obj.isocalendar()
            wk = week_buckets.setdefault((iso_y, iso_w), {'year': iso_y, 'week': iso_w, 'spans': 0, 'bridges': 0})
            wk['spans'] += spans
            wk['bridges'] += 1

    metrics.remaining_bridges = max(metrics.active_total - metrics.inspected_bridges, 0)
    metrics.remaining_spans = max(metrics.total_spans - metrics.inspected_spans, 0)
    metrics.by_sheet = list(by_sheet_map.values())

    # 週橋梁檢測進度（依時間序排序並計算累計橋孔與累計完成率）
    weekly_list: list[dict] = []
    cum_spans = 0
    for (iy, iw) in sorted(week_buckets):
        wk = week_buckets[(iy, iw)]
        mon = date.fromisocalendar(iy, iw, 1)
        sun = mon + timedelta(days=6)
        cum_spans += wk['spans']
        cum_pct = (cum_spans / metrics.total_spans * 100.0) if metrics.total_spans else 0.0
        weekly_list.append({
            'year': iy,
            'week': iw,
            'week_label': f'{iy}-W{iw:02d}',
            'date_range': f'{mon:%m/%d}~{sun:%m/%d}',
            'spans': wk['spans'],
            'bridges': wk['bridges'],
            'cumulative_spans': cum_spans,
            'cumulative_pct': round(cum_pct, 1),
        })
    metrics.weekly_spans = weekly_list

    # 待填寫積壓清單：依等待天數由久到近排序
    backlog_items.sort(key=lambda x: (-x['days_waiting'], x['inspect_date'], x['sheet'], x['name']))
    metrics.backlog_list = backlog_items

    if all_inspect_dates:
        first_d = min(all_inspect_dates)
        last_d = max(all_inspect_dates)
        metrics.first_inspect_date = first_d.strftime('%Y-%m-%d')
        metrics.last_inspect_date = last_d.strftime('%Y-%m-%d')
    else:
        metrics.first_inspect_date = str(cache.get('first_inspect_date') or '')
        metrics.last_inspect_date = str(cache.get('last_inspect_date') or '')

    # 預估檢測完成時間（近 4 週均速、最近一週、全期均速）
    forecast = {
        'recent_4w_spans_per_week': 0.0,
        'latest_week_spans': 0,
        'overall_spans_per_week': 0.0,
        'remaining_spans': metrics.remaining_spans,
        'estimated_weeks': None,
        'estimated_finish_date': '',
        'status_text': '',
    }
    if metrics.remaining_spans <= 0 and metrics.active_total > 0:
        forecast['status_text'] = '全案橋梁外業檢測已全部完成！'
        forecast['estimated_weeks'] = 0.0
        forecast['estimated_finish_date'] = metrics.last_inspect_date or today_d.strftime('%Y-%m-%d')
    elif weekly_list:
        recent = weekly_list[-4:]
        recent_avg = sum(w['spans'] for w in recent) / len(recent)
        latest_sp = weekly_list[-1]['spans']
        elapsed_weeks = max(1.0, ((max(today_d, max(all_inspect_dates)) - min(all_inspect_dates)).days + 1) / 7.0)
        overall_avg = metrics.inspected_spans / elapsed_weeks

        forecast['recent_4w_spans_per_week'] = round(recent_avg, 1)
        forecast['latest_week_spans'] = int(latest_sp)
        forecast['overall_spans_per_week'] = round(overall_avg, 1)

        basis = recent_avg if recent_avg > 0 else overall_avg
        if basis > 0:
            est_wks = metrics.remaining_spans / basis
            est_days = int(math.ceil(est_wks * 7.0))
            est_date = today_d + timedelta(days=est_days)
            forecast['estimated_weeks'] = round(est_wks, 1)
            forecast['estimated_finish_date'] = est_date.strftime('%Y-%m-%d')
            forecast['status_text'] = (
                f'依近 {len(recent)} 週平均 {recent_avg:.1f} 孔／週推估，'
                f'剩餘 {metrics.remaining_spans} 孔約需 {est_wks:.1f} 週（預計 {est_date:%Y-%m-%d} 完成）'
            )
    else:
        forecast['status_text'] = '尚未取得網站檢測日期（請先按「掃描網站檢測日期並更新總表」）'

    metrics.forecast = forecast
    return metrics
