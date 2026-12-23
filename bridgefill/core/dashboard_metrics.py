"""工作進度儀表板指標計算（compute_dashboard_metrics）。

（由 progress_tracker.py 拆出。）
"""
from __future__ import annotations

import math
from datetime import date, timedelta
from .scheduler import find_exempt_reason, is_demolished
from .progress_tracker import (
    DashboardMetrics,
    _add_workdays,
    _clean_id,
    _clean_name,
    _clean_township,
    _extract_custom_spec,
    _is_ab_access,
    _parse_iso_date,
    _parse_spans,
    _rates,
    _week_calendar_days,
    evaluate_bridge_completeness,
)


def exempt_reason(b) -> str:
    """免檢／異動的原因（例：重複建檔、已拆除、刪除線異動）；不是免檢回傳空白。判斷與 bridge_exempt 相同。"""
    bname = str(b.get('name') or '').strip()
    reason = find_exempt_reason(b.get('special_note') or '', bname, str(b.get('serial') or '').strip(),
                                name_strike=bool(b.get('name_strike')))
    if reason:
        return reason
    if is_demolished(bname):
        return '已拆除'
    if b.get('exempt') or str(b.get('done_kind') or '').strip() == 'exempt':
        return str(b.get('exempt_reason') or '').strip() or '免檢'
    return ''


def bridge_exempt(b) -> bool:
    """免檢／已拆除／異動的橋（不列入進度分母）。"""
    bname = str(b.get('name') or '').strip()
    return (
        bool(b.get('exempt'))
        or str(b.get('done_kind') or '').strip() == 'exempt'
        or is_demolished(bname)
        or bool(find_exempt_reason(b.get('special_note') or '', bname, str(b.get('serial') or '').strip(),
                                   name_strike=bool(b.get('name_strike'))))
    )


def schedule_index(schedule_cache):
    """排程快取 → (依二代ID, 依(橋名, 鄉鎮), 原始紀錄)。"""
    cache = schedule_cache if isinstance(schedule_cache, dict) else {}
    records = cache.get('records') if isinstance(cache.get('records'), dict) else {}
    by_id, by_nt = {}, {}
    for rec in records.values():
        if not isinstance(rec, dict):
            continue
        rid = _clean_id(rec.get('inventory_id'))
        rname = _clean_name(rec.get('name'))
        rtown = _clean_township(rec.get('sheet') or rec.get('township'))
        if rid:
            by_id[rid] = rec
        if rname and rtown and not (rid and (rname, rtown) in by_nt):   # 同名多筆：保留沒有 ID 的那筆供橋名比對
            by_nt[(rname, rtown)] = rec
    return by_id, by_nt, records


def has_inspect_source(records, list_bridges) -> bool:
    """有檢測日期來源（排程快取有紀錄，或總表「系統檢測完成日期」欄有任何日期）。"""
    return bool(records) or any(
        isinstance(b, dict) and _parse_iso_date(str(b.get('inspect_date') or '').strip()[:10])
        for b in (list_bridges or [])
    )


def bridge_fill_state(b, sched_by_id, sched_by_nt, has_inspect_info) -> dict:
    """一座橋的系統填寫判斷（工作進度與歷史紀錄共用）：
    program：「系統填寫完成」有日期（程式填寫）；manual：沒日期但總表已手填（同事手填）；
    manual_no_system：手填了但網站還沒有本期檢測紀錄（不算完成，只提示）。"""
    bname = str(b.get('name') or '').strip()
    sheet = str(b.get('sheet') or '未分類').strip()
    done_kind = str(b.get('done_kind') or '').strip()
    bid = _clean_id(b.get('id') or b.get('inventory_id'))
    # 找尋該橋的檢測日期（優先取總表末欄 inspect_date，次取 schedule cache，取較新者）
    srec = sched_by_id.get(bid) if bid else None
    if srec is None:                                   # 同名橋（例：原址改建換新 ID）：兩邊都有 ID 且不同就不是同一座
        srec = sched_by_nt.get((_clean_name(bname), _clean_township(sheet)))
        if srec and bid and _clean_id(srec.get('inventory_id')):
            srec = None
    sheet_idate = str(b.get('inspect_date') or '').strip()[:10]
    cache_idate = str(srec.get('inspect_date') or '').strip()[:10] if srec else ''
    inspect_date = max([d for d in (sheet_idate, cache_idate) if _parse_iso_date(d)], default='')
    # 判斷系統填寫完成（程式填寫完成日期 or 同事手填）
    done_date_raw = str(b.get('done_date') or '').strip()[:10]
    done_date = done_date_raw if _parse_iso_date(done_date_raw) else ''
    is_done_prog = bool(b.get('done_program')) or done_kind == 'program' or bool(done_date)
    is_done_man = (not is_done_prog) and (bool(b.get('done_manual')) or done_kind == 'manual' or bool(b.get('done')))
    # 總表手填了內容（新增劣化、淨高、橋名綠底），但網站還沒有本期檢測紀錄 → 仍列尚未檢測，只加提示
    manual_no_system = is_done_man and has_inspect_info and not inspect_date
    if manual_no_system:
        is_done_man = False
    return {'srec': srec, 'inspect_date': inspect_date, 'done_date': done_date, 'program': is_done_prog,
            'manual': is_done_man, 'manual_no_system': manual_no_system}


def bridge_fill_states(list_bridges, schedule_cache=None):
    """歷史紀錄用：總表各橋（免檢除外）→ [(橋, 判斷結果)]，判斷與工作進度完全相同。"""
    by_id, by_nt, records = schedule_index(schedule_cache)
    info = has_inspect_source(records, list_bridges)
    return [(b, bridge_fill_state(b, by_id, by_nt, info)) for b in list_bridges or []
            if isinstance(b, dict) and str(b.get('name') or '').strip() and not bridge_exempt(b)]


def compute_dashboard_metrics(
    list_bridges: list[dict],
    schedule_cache: dict | None = None,
    *,
    today: date | None = None,
    schema=None,
) -> DashboardMetrics:
    """整合總表橋梁清單與 user_data\\schedule\\ 檢測日期紀錄，產出工作進度溫度計完整統計與完工預估。"""
    today_d = today or date.today()
    cache = schedule_cache if isinstance(schedule_cache, dict) else {}
    custom_spec, flag_spec = _extract_custom_spec(schema)
    # 雙索引查找快取內的檢測日期
    sched_by_id, sched_by_nt, sched_records = schedule_index(cache)
    # 有檢測日期來源時，「系統檢測完成日期」空白就代表網站尚無本期檢測：手填內容不算完成（見 manual_no_system）
    has_inspect_info = has_inspect_source(sched_records, list_bridges)

    metrics = DashboardMetrics(
        last_scan_date=str(cache.get('last_scan_date') or ''),
    )
    by_sheet_map: dict[str, dict] = {}
    week_buckets: dict[tuple[int, int], dict] = {}
    all_inspect_dates: list[date] = []
    backlog_items: list[dict] = []
    uninspected_items: list[dict] = []
    filled_items: list[dict] = []
    any_full_comp = False
    # 月份統計用逐橋正規化紀錄（用於組裝各月總覽、該月各鄉鎮完成數量與截至月底累計）
    bridge_month_rows: list[dict] = []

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
        is_exempt = bridge_exempt(b)
        if is_exempt:
            slot['exempt'] += 1
            metrics.exempt += 1
            continue

        slot['active_total'] += 1
        metrics.active_total += 1

        bid = _clean_id(b.get('id') or b.get('inventory_id'))
        if not bid:
            metrics.missing_id_count += 1

        state = bridge_fill_state(b, sched_by_id, sched_by_nt, has_inspect_info)   # 與歷史紀錄共用同一套判斷
        srec, inspect_date, done_date = state['srec'], state['inspect_date'], state['done_date']
        is_done_prog, is_done_man, manual_no_system = state['program'], state['manual'], state['manual_no_system']
        spans = _parse_spans(b.get('spans')) or (_parse_spans(srec.get('spans')) if srec else 0) or 1
        is_filled = is_done_prog or is_done_man

        # 若已經填寫完成但尚未掃到檢測日期，仍視為外業已完成（以完成日作為日期後援避免完成率倒掛）
        is_inspected = bool(inspect_date) or is_filled
        eff_inspect_date = inspect_date or (done_date if is_filled else '')
        eff_fill_date = done_date or (inspect_date if is_filled else '')

        bridge_month_rows.append({
            'sheet': sheet,
            'name': bname,
            'inventory_id': bid,
            'spans': spans,
            'inspect_date': eff_inspect_date,
            'inspect_month': eff_inspect_date[:7] if eff_inspect_date else '',
            'fill_date': eff_fill_date,
            'fill_month': eff_fill_date[:7] if (is_filled and eff_fill_date) else '',
            'is_inspected': is_inspected,
            'is_filled': is_filled,
            'is_done_prog': is_done_prog,
            'is_done_man': is_done_man,
            'is_backlog': bool(inspect_date) and (not is_filled),
        })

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
            is_ab = _is_ab_access(apath)
            if is_ab:
                metrics.ab_remaining_count += 1
            uninspected_items.append({
                'sheet': sheet,
                'serial': serial_txt,
                'name': bname,
                'inventory_id': bid,
                'spans': spans,
                'access_path': apath,
                'is_ab': is_ab,
                'missing_id': not bool(bid),
                'manual_hint': (str(b.get('done_reason') or '').strip() or '手填') if manual_no_system else '',
            })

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
            comp = evaluate_bridge_completeness(b, custom_spec=custom_spec, flag_spec=flag_spec)
            if comp['has_full']:
                any_full_comp = True
            filled_items.append({
                'sheet': sheet,
                'serial': serial_txt,
                'name': bname,
                'inventory_id': bid,
                'spans': spans,
                'done_kind': 'program' if is_done_prog else 'manual',
                'done_date': done_date,
                'inspect_date': inspect_date,
                'access_path': apath,
                'height_now': str(b.get('height_now') or '').strip(),
                'non_water': comp['non_water'],
                'complete': comp['complete'],
                'issue_codes': comp['issue_codes'],
                'issue_tags': comp['issue_tags'],
                'summary': comp['summary'],
                'tooltip': comp['tooltip'],
                'missing_custom_names': comp['missing_custom_names'],
                'missing_flag_names': comp['missing_flag_names'],
                'photos_no': comp['photos_no'],
            })
        elif inspect_date:
            # 外業已檢測上傳，但尚未完成系統填寫 → 待填寫落差！
            slot['backlog'] += 1
            metrics.backlog_bridges += 1
            d_obj = _parse_iso_date(inspect_date)
            days_wait = max(0, (today_d - d_obj).days) if d_obj else 0
            backlog_items.append({
                'sheet': sheet,
                'serial': serial_txt,
                'name': bname,
                'inventory_id': bid,
                'spans': spans,
                'inspect_date': inspect_date,
                'days_waiting': days_wait,
                'access_path': apath,
            })

        # 依實際檢測日期統計每週橋孔數（ISO 週次）
        idate_obj = _parse_iso_date(inspect_date)
        if idate_obj is not None:
            all_inspect_dates.append(idate_obj)
            iso_y, iso_w, _ = idate_obj.isocalendar()
            wk = week_buckets.setdefault((iso_y, iso_w), {'year': iso_y, 'week': iso_w, 'spans': 0, 'bridges': 0})
            wk['spans'] += spans
            wk['bridges'] += 1
            wk.setdefault('days', {})
            wk['days'][idate_obj] = wk['days'].get(idate_obj, 0) + spans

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
            'work_days': len(wk.get('days') or {}),
            'calendar_days': _week_calendar_days(mon, today_d),
        })
    metrics.weekly_spans = weekly_list

    # 待填寫積壓清單：依等待天數由久到近排序；未檢測與已填寫清單維持總表鄉鎮與原列順序
    backlog_items.sort(key=lambda x: (-x['days_waiting'], x['inspect_date'], x['sheet'], x['name']))
    metrics.backlog_list = backlog_items
    metrics.uninspected_list = uninspected_items
    metrics.filled_list = filled_items
    metrics.complete_bridges = sum(1 for item in filled_items if item['complete'])
    metrics.incomplete_bridges = len(filled_items) - metrics.complete_bridges
    metrics.completeness_available = any_full_comp or (len(filled_items) == 0)

    # 月份統計（依 inspect_month 與 fill_month 彙整各月份總數與各鄉鎮單月完成數量）
    month_set: set[str] = set()
    for br in bridge_month_rows:
        if br['inspect_month']:
            month_set.add(br['inspect_month'])
        if br['fill_month']:
            month_set.add(br['fill_month'])
    sorted_months_asc = sorted(month_set)
    metrics.available_months = list(reversed(sorted_months_asc))   # 最新月份排最前

    sheet_order = list(by_sheet_map.keys())
    by_month_map: dict[str, dict] = {}
    monthly_summary: list[dict] = []
    cum_m_spans = 0
    for ym in sorted_months_asc:
        y_str, m_str = ym.split('-', 1)
        m_label = f'{int(y_str)}年{int(m_str):02d}月'
        m_sheets = {
            sn: {
                'sheet': sn,
                'active_total': by_sheet_map[sn]['active_total'],
                'total_spans': by_sheet_map[sn]['total_spans'],
                'inspected': 0,
                'inspected_spans': 0,
                'filled': 0,
                'filled_program': 0,
                'filled_manual': 0,
                'filled_spans': 0,
                'backlog': 0,
                'cum_inspected': 0,
                'cum_inspected_spans': 0,
                'cum_filled': 0,
            }
            for sn in sheet_order
        }
        m_insp = m_insp_sp = m_fill = m_prog = m_man = m_fill_sp = m_gap = 0
        m_work_days: set[str] = set()
        for br in bridge_month_rows:
            s_slot = m_sheets[br['sheet']]
            if br['inspect_month'] == ym:
                m_insp += 1
                m_insp_sp += br['spans']
                s_slot['inspected'] += 1
                s_slot['inspected_spans'] += br['spans']
                if br['inspect_date']:
                    m_work_days.add(br['inspect_date'])
                if br['is_backlog']:
                    m_gap += 1
                    s_slot['backlog'] += 1
            if br['fill_month'] == ym:
                m_fill += 1
                m_fill_sp += br['spans']
                s_slot['filled'] += 1
                s_slot['filled_spans'] += br['spans']
                if br['is_done_prog']:
                    m_prog += 1
                    s_slot['filled_program'] += 1
                else:
                    m_man += 1
                    s_slot['filled_manual'] += 1
            if br['inspect_month'] and br['inspect_month'] <= ym:
                s_slot['cum_inspected'] += 1
                s_slot['cum_inspected_spans'] += br['spans']
            if br['fill_month'] and br['fill_month'] <= ym:
                s_slot['cum_filled'] += 1

        cum_m_spans += m_insp_sp
        cum_m_pct = (cum_m_spans / metrics.total_spans * 100.0) if metrics.total_spans else 0.0
        wd_cnt = len(m_work_days)
        m_backlog = [item for item in backlog_items if str(item.get('inspect_date') or '')[:7] == ym]
        entry = {
            'month': ym,
            'label': m_label,
            'inspected': m_insp,
            'inspected_spans': m_insp_sp,
            'filled': m_fill,
            'filled_program': m_prog,
            'filled_manual': m_man,
            'filled_spans': m_fill_sp,
            'backlog': m_gap,
            'work_days': wd_cnt,
            'spans_per_workday': round(m_insp_sp / wd_cnt, 1) if wd_cnt else 0.0,
            'cumulative_spans': cum_m_spans,
            'cumulative_pct': round(cum_m_pct, 1),
            'by_sheet': [m_sheets[sn] for sn in sheet_order],
            'backlog_list': m_backlog,
        }
        by_month_map[ym] = entry
        monthly_summary.append({
            'month': ym,
            'label': m_label,
            'inspected': m_insp,
            'inspected_spans': m_insp_sp,
            'filled': m_fill,
            'backlog': m_gap,
            'work_days': wd_cnt,
            'spans_per_workday': entry['spans_per_workday'],
            'cumulative_spans': cum_m_spans,
            'cumulative_pct': entry['cumulative_pct'],
        })
    metrics.by_month = by_month_map
    metrics.monthly_summary = list(reversed(monthly_summary))   # 最新月份排最上方便檢視

    if all_inspect_dates:
        first_d = min(all_inspect_dates)
        last_d = max(all_inspect_dates)
        metrics.first_inspect_date = first_d.strftime('%Y-%m-%d')
        metrics.last_inspect_date = last_d.strftime('%Y-%m-%d')
    else:
        metrics.first_inspect_date = str(cache.get('first_inspect_date') or '')
        metrics.last_inspect_date = str(cache.get('last_inspect_date') or '')

    # 預估檢測完成時間：只計有檢測紀錄的週（空白週不列入平均）
    #   出勤日速率＝橋孔 ÷ 實際有檢測紀錄的天數（同一基準比較兩種排班方式）：
    #   - 日曆天版（每日工作不休假）：需出勤天數直接連續加日曆天（一週 7 天皆工作，必快於或等於工作日版）
    #   - 工作日版（週休二日＋扣台灣國定假日）：同樣的需出勤天數跳過週末與國定假日推算完工日
    #   另保留「自然日曆天均速（孔／日曆天）」供參考週均產能（空白週不計，本週算到今天）
    forecast = {
        'recent_4w_spans_per_week': 0.0,     # 近 4 個有效週：自然週均橋孔（日曆天速度 × 7）
        'latest_week_spans': 0,
        'overall_spans_per_week': 0.0,       # 全部有效週：自然週均橋孔（日曆天速度 × 7）
        'recent_calendar_rate': 0.0,         # 孔／自然日曆天（近 4 個有效週，供週產能參考）
        'recent_workday_rate': 0.0,          # 孔／實際出勤日（近 4 個有效週，用於雙版本完工推估）
        'overall_calendar_rate': 0.0,
        'overall_workday_rate': 0.0,
        'active_weeks': len(weekly_list),
        'work_days': sum(w['work_days'] for w in weekly_list),
        'remaining_spans': metrics.remaining_spans,
        'estimated_weeks': None,
        'estimated_days': None,              # 日曆天版：每日工作不休假所需天數
        'estimated_finish_date': '',         # 日曆天版預計完成日（每日工作）
        'estimated_workdays': None,          # 工作日版：所需工作日數（不含週末與國定假日）
        'workday_calendar_days': None,       # 工作日版：實際橫跨之日曆總天數（含週末與國定假日）
        'estimated_finish_date_workday': '', # 工作日版預計完成日（扣除週末與台灣國定假日）
        'workday_holidays_skipped': 0,       # 預估期間扣除之週間國定假日天數
        'status_text': '',
    }
    if metrics.remaining_spans <= 0 and metrics.active_total > 0:
        forecast['status_text'] = '全案橋梁外業檢測已全部完成！'
        forecast['estimated_weeks'] = 0.0
        forecast['estimated_days'] = 0
        forecast['estimated_workdays'] = 0
        forecast['workday_calendar_days'] = 0
        forecast['estimated_finish_date'] = metrics.last_inspect_date or today_d.strftime('%Y-%m-%d')
        forecast['estimated_finish_date_workday'] = forecast['estimated_finish_date']
    elif weekly_list:
        recent = weekly_list[-4:]
        r_cal, r_work = _rates(recent)
        o_cal, o_work = _rates(weekly_list)
        forecast.update(
            recent_4w_spans_per_week=round(r_cal * 7, 1), latest_week_spans=int(weekly_list[-1]['spans']),
            overall_spans_per_week=round(o_cal * 7, 1), recent_calendar_rate=round(r_cal, 1),
            recent_workday_rate=round(r_work, 1), overall_calendar_rate=round(o_cal, 1), overall_workday_rate=round(o_work, 1),
        )
        # 雙版本皆以「實際出勤日均速（孔／出勤日）」計算所需工作天數，確保一週 7 天都工作（日曆天版）永遠快於或等於週休二日＋國定假（工作日版）
        daily_rate = r_work or o_work or r_cal or o_cal
        if daily_rate > 0:
            need_days = int(math.ceil(metrics.remaining_spans / daily_rate))
            cal_finish = today_d + timedelta(days=need_days)
            w_finish, h_skip = _add_workdays(today_d, need_days)
            w_span_days = max(need_days, (w_finish - today_d).days)
            forecast.update(
                estimated_days=need_days,
                estimated_weeks=round(need_days / 7.0, 1),
                estimated_finish_date=cal_finish.strftime('%Y-%m-%d'),
                estimated_workdays=need_days,
                workday_calendar_days=w_span_days,
                estimated_finish_date_workday=w_finish.strftime('%Y-%m-%d'),
                workday_holidays_skipped=h_skip,
            )
        if forecast['estimated_finish_date']:
            hol_txt = f'、含扣國定假日 {forecast["workday_holidays_skipped"]} 天' if forecast['workday_holidays_skipped'] else ''
            rate_disp = r_work or o_work or r_cal or o_cal
            forecast['status_text'] = (
                f'工作日版（扣例假與國定假日{hol_txt}）：{forecast["estimated_finish_date_workday"]}'
                f'（需 {forecast["estimated_workdays"]} 工作日、跨 {forecast["workday_calendar_days"]} 天）｜'
                f'日曆天版（每日工作）：{forecast["estimated_finish_date"]}'
                f'（需 {forecast["estimated_days"]} 天／{forecast["estimated_weeks"]:.1f} 週，均速 {rate_disp:.1f} 孔／日）'
            )
    else:
        forecast['status_text'] = '尚未取得網站檢測日期（請先按「掃描網站檢測日期並更新總表」）'

    metrics.forecast = forecast
    return metrics
