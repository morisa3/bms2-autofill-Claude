"""工作月報計算：逐日列、彙計、當月成果說明與產出前檢查。

人工改過的格子放在 manual（{(日期, 欄位): 值}），程式只計算其餘格子；預定進度與累計日曆天會從人工值接著往下算。"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import date, timedelta

from . import monthly_dispatch, paper_records
from .monthly_profile import (
    COUNT, DURATION, TOWNS, WORKDAY, contract_begin, contract_end, duration_of, full_town, missing_settings, parse_day, short_town, walk_log,
)
from .progress_tracker import is_workday

FIELDS = ('am', 'pm', 'cal', 'work', 'abnormal', 'action', 'plan', 'actual', 'remark', 'base')          # 派工格式另有 p1、p2…
SUMMARY = 'summary'
HOURS = 4                                                  # 上午、下午各 4 小時


@dataclass
class Day:
    day: date
    off: bool
    auto: dict = field(default_factory=dict)               # 程式算出的值
    value: dict = field(default_factory=dict)              # 實際採用的值（人工優先）
    manual: set = field(default_factory=set)
    done: int = 0                                          # 當天、累計完成的車行橋
    total_done: int = 0
    walk_done: int = 0                                     # 累計完成的人行橋
    share: float | None = None                             # 實際進度裡的檢測進度；不是依完成座數計算時沒有
    records: list = field(default_factory=list)            # 當天檢測的橋
    fills: list = field(default_factory=list)              # 當天填寫系統的橋所在鄉鎮（每座一筆）


@dataclass
class MonthReport:
    year: int
    month: int
    days: list[Day]
    people: tuple[int, int]                                # 本頁合計（上午、下午）
    people_total: tuple[int, int]                          # 彙計
    records: list[dict]
    walk_done: int = 0
    summary: str = ''
    summary_auto: str = ''
    done: int = 0
    total_done: int = 0

    @property
    def summary_manual(self) -> bool:
        return self.summary != self.summary_auto


def percent(value, decimals=2) -> str:
    if not isinstance(value, (int, float)):
        return '' if value is None else str(value)
    text = f'{value * 100:.{decimals}f}'
    return (text.rstrip('0').rstrip('.') if '.' in text else text) + '%'


def town_of(profile: dict, record: dict) -> str:
    return full_town(profile['county'], record.get('township') or record.get('sheet') or '')


def town_order(county: str, counts) -> list[str]:
    known = TOWNS.get(county, [])
    return [t for t in known if t in counts] + sorted(t for t in counts if t not in known)


def bridge_total(profile: dict, data: dict) -> int:
    """應檢車行橋總座數：合約設定有填就用填的，否則用各鄉鎮應檢車行加總。"""
    return int(profile.get('total') or 0) or sum(row[0] for row in required(profile, data).values())


def walk_total(profile: dict, data: dict) -> int:
    """應檢人行橋總座數：和車行橋分開填，合計後才是進度的分母。"""
    return int(profile.get('walk_total') or 0) or sum(row[1] for row in required(profile, data).values())


def _by_day(profile: dict, data: dict) -> dict[date, list[dict]]:
    """合約期間內各日完成的橋。"""
    begin, end = contract_begin(profile), contract_end(profile)
    return {day: rows for day, rows in paper_records.first_by_day(data['records'], begin).items() if end is None or day <= end}


def _walk_done(profile: dict) -> dict[date, int]:
    try:
        return walk_log(profile.get('walk_log'))
    except ValueError:                                     # 設定視窗會擋；手改壞的設定檔不影響其他計算
        return {}


def required(profile: dict, data: dict) -> dict[str, tuple[int, int, str]]:
    """各鄉鎮（應檢車行, 應檢人行, 異動簡述）：合約設定有填的優先，沒填的取總表座數。"""
    county, sheet_totals, feet = profile['county'], Counter(), Counter()
    for sheet, count in (data.get('townships') or {}).items():
        sheet_totals[full_town(county, sheet)] += int(count)
    for sheet, count in (data.get('walk_towns') or {}).items():
        feet[full_town(county, sheet)] += int(count)
    names = list(TOWNS.get(county, [])) + sorted(t for t in sheet_totals if t not in TOWNS.get(county, []))
    rows = {}
    for town in names:
        saved = profile['towns'].get(town) or {}
        car, walk = saved.get('car'), saved.get('walk')
        rows[town] = (int(car) if car not in (None, '') else sheet_totals[town], int(walk) if walk not in (None, '') else feet[town],
                      str(saved.get('note') or ''))
    return rows


def _with_towns(profile: dict, template: str, counts: Counter) -> str:
    """把範本的鄉鎮代號換成鄉鎮；座數多的排前面。"""
    order = town_order(profile['county'], counts)
    towns = sorted(order, key=lambda t: (-counts[t], order.index(t)))
    joined = towns[0] if len(towns) == 1 else '、'.join(towns[:-1]) + '及' + towns[-1]
    return template.replace('{鄉鎮簡稱}', '、'.join(short_town(t) for t in towns)).replace('{鄉鎮全稱}', joined)


def inspect_line(profile: dict, records: list[dict]) -> str:
    return _with_towns(profile, profile['work_text'], Counter(town_of(profile, r) for r in records)) if records else ''


def fill_line(profile: dict, fills: list[str]) -> str:
    return _with_towns(profile, profile['fill_text'], Counter(fills)) if fills else ''


def _work_text(profile: dict, records: list[dict], fills: list[str]) -> str:
    """有檢測寫檢測、有填寫系統寫填寫。檢測範本裡同一種填寫文字（苗栗）改用實際填寫的鄉鎮，不重複寫。"""
    head = profile['fill_text'].split('{')[0]
    template = profile['work_text']
    if fills and head:
        template = '\n'.join(line for line in template.split('\n') if not line.startswith(head))
    lines = (inspect_line({**profile, 'work_text': template}, records), fill_line(profile, fills))
    return '\n'.join(line for line in lines if line)


def _day_text(profile: dict, row: Day) -> str:
    """休假日先寫休假日文字，當天有檢測或填寫時接著寫在下面。"""
    lines = (profile['holiday_word'] if row.off else '', _work_text(profile, row.records, row.fills))
    return '\n'.join(line for line in lines if line)


def _people(profile: dict, records: list[dict]) -> int:
    """自行檢測一個人名是一組（預設 2 人），委外人員一個人名算 1 人；不少於設定的工作日人數。"""
    names = {name for r in records for name in paper_records.people_of(r.get('inspectors', ''))}
    outside = names & set(profile['outsource'])
    return max(int(profile['people']), len(names - outside) * int(profile['team_size']) + len(outside))


def compute_days(profile: dict, data: dict, manual: dict, year: int, today: date) -> dict[date, Day]:
    """從合約開始逐日算到該年 12/31；today 之後只排日期、休假日、累計日曆天與預定進度。"""
    begin, start, end = contract_begin(profile), parse_day(profile.get('start_date')), contract_end(profile) or date.max
    done_by_day = _by_day(profile, data)
    total, by_hand = bridge_total(profile, data) + walk_total(profile, data), _walk_done(profile)
    step = float(profile['plan_step']) / 100
    days: dict[date, Day] = {}
    cal = plan = None
    count, level, fixed = profile['actual_mode'] == COUNT, float(profile['base']) / 100, False    # level：目前的基本進度
    finished = walked = filled = 0                                  # 累計：外業檢測（已上傳）、系統填寫完成
    field_share, duration = float(profile['field_share']) / 100, duration_of(profile) if profile['plan_mode'] == DURATION else 0
    dispatch = (monthly_dispatch.Tracker(profile, {t: car for t, (car, _walk, _n) in required(profile, data).items()}, bridge_total(profile, data))
                if monthly_dispatch.by_dispatch(profile) else None)
    fields = (*FIELDS, *monthly_dispatch.used(profile))
    day = min(begin, date(year, 1, 1)) if begin else date(year, 1, 1)
    while day <= date(year, 12, 31):
        row = Day(day, off=not is_workday(day))
        auto = dict.fromkeys(fields)
        records = done_by_day.get(day, [])
        cars, extra = [r for r in records if not r.get('walk')], by_hand.get(day, 0)
        finished += len(cars)
        walked += len(records) - len(cars) + extra
        row.done, row.total_done, row.walk_done, row.records = len(cars), finished, walked, records
        row.fills = [full_town(profile['county'], town) for town in (data.get('fills') or {}).get(day.isoformat(), [])]
        walk_fills = [full_town(profile['county'], town) for town in (data.get('walk_fills') or {}).get(day.isoformat(), [])]
        past = day <= today
        if (begin is None or day >= begin) and day <= end:
            filled += len(row.fills) + len(walk_fills) + extra + sum(1 for r in records if r.get('hand_filled'))
        if begin and begin <= day <= end:
            if records:
                auto['am'] = auto['pm'] = _people(profile, records)
                auto['work'] = _day_text(profile, row)
            elif row.off:
                auto['am'] = auto['pm'] = int(profile['holiday_people'])
                auto['work'] = _day_text(profile, row) if past else profile['holiday_word']
            elif past:
                auto['am'] = auto['pm'] = int(profile['people'])
                auto['work'] = fill_line(profile, row.fills) or profile['idle_text']
        if dispatch and begin and begin <= day <= end and past:
            lines = dispatch.step(day, [town_of(profile, r) for r in cars], row.fills)
            auto['work'] = monthly_dispatch.number_lines(lines or [profile['holiday_word'] if row.off else profile['idle_text']])
            auto.update(dispatch.values())
        if start and start <= day <= end:
            auto['cal'] = 1 if cal is None else cal + 1
            if duration:                                     # 日曆天改過（停工）就用改過的天數
                shown = manual.get((day, 'cal'), auto['cal'])
                auto['plan'] = min(1.0, (shown if isinstance(shown, int) else auto['cal']) / duration)
            elif plan is None:
                auto['plan'] = float(profile['plan_first']) / 100
            else:
                auto['plan'] = min(1.0, plan + (0 if row.off and profile['plan_mode'] == WORKDAY else step))
            auto['plan'] = round(auto['plan'], 6)
        if count and start and start <= day <= end and past:
            auto['base'] = round(level, 6)
            done = (finished + walked) * field_share + min(filled, total) * (1 - field_share)
            row.share = round(min(1.0, done / total) * float(profile['weight']) / 100, 6) if total else 0.0
        for name in fields:
            if (day, name) in manual:
                row.manual.add(name)
                row.value[name] = manual[day, name]
            else:
                row.value[name] = auto[name]
        if dispatch:
            dispatch.settle(row.value)
        if isinstance(row.value['cal'], int):
            cal = row.value['cal']
        if isinstance(row.value['plan'], (int, float)):
            plan = float(row.value['plan'])
        if start and start <= day <= end and past:
            if count:                                        # 還沒開始檢測前跟著預定進度走，最多到基本值
                if 'base' in row.manual and isinstance(row.value['base'], (int, float)):
                    level, fixed = float(row.value['base']), True     # 改過基本進度：從這天起沿用
                auto['actual'] = min(1.0, level + row.share) if fixed or row.share else min(plan or 0.0, level)
            else:
                auto['actual'] = plan
            if auto['actual'] is not None:
                auto['actual'] = round(auto['actual'], 6)
            if 'actual' not in row.manual:
                row.value['actual'] = auto['actual']
        row.auto = auto
        days[day] = row
        day += timedelta(days=1)
    return days


def _number(value) -> int:
    return int(value) if isinstance(value, (int, float)) else 0


def town_counts(profile: dict, records: list[dict]) -> dict[str, int]:
    counts = Counter(town_of(profile, r) for r in records)
    return {town: counts[town] for town in town_order(profile['county'], counts)}


def _summary(profile: dict, report: MonthReport, today: date) -> str:
    past = [d for d in report.days if d.day <= today and d.value['work']]
    if not past:
        return ''
    counts, last = town_counts(profile, report.records), past[-1]
    if not counts and '{本月}' in profile['summary']:
        return profile['summary_idle']
    parts = {'{年}': report.year - 1911, '{月}': report.month, '{本月}': report.done, '{累計}': report.total_done,
             '{預定}': percent(last.value['plan'], profile['decimals']), '{實際}': percent(last.value['actual'], profile['decimals']),
             '{內業}': '內業亦同' if profile['indoor_same'] else f'內業共計完成{sum(len(d.fills) for d in report.days)}座',
             '{鄉鎮及}': '、'.join(list(counts)[:-1]) + '及' + list(counts)[-1] if len(counts) > 1 else ''.join(counts),
             '{鄉鎮座數}': '、'.join(f'{t}{n}座' for t, n in counts.items()),
             '{鄉鎮座數括號}': '、'.join(f'{t}({n}座)' for t, n in counts.items())}
    text = profile['summary']
    for key, value in parts.items():
        text = text.replace(key, str(value))
    return text


def month_reports(profile: dict, data: dict, manual: dict, year: int, today: date, known_years=()) -> dict[int, MonthReport]:
    """一整年 12 個月。known_years：有年度報表的年份；沒有報表的前一年度人數不列入彙計（改用設定裡的前期人數）。"""
    days = compute_days(profile, data, manual, year, today)
    begin = contract_begin(profile)
    by_day = _by_day(profile, data)
    carried = [int(profile['carry_people'])] * 2
    for day, row in days.items():
        if day.year < year and day.year in known_years and (begin is None or day >= begin):
            carried = [carried[0] + _number(row.value['am']), carried[1] + _number(row.value['pm'])]
    reports = {}
    for month in range(1, 13):
        rows = [row for day, row in days.items() if (day.year, day.month) == (year, month)]
        counted = [r for r in rows if begin is None or r.day >= begin]     # 合約開始前（前一份合約）不列入
        page = (sum(_number(r.value['am']) for r in counted), sum(_number(r.value['pm']) for r in counted))
        carried = [carried[0] + page[0], carried[1] + page[1]]
        report = MonthReport(year, month, rows, page, tuple(carried), [r for row in rows for r in by_day.get(row.day, []) if not r.get('walk')],
                             done=sum(r.done for r in rows), total_done=rows[-1].total_done, walk_done=rows[-1].walk_done)
        report.summary_auto = _summary(profile, report, today)
        report.summary = manual.get((date(year, month, 1), SUMMARY), report.summary_auto) or ''
        reports[month] = report
    return reports


def checks(profile: dict, data: dict, report: MonthReport, today: date, known_years=()) -> list[tuple[str, str]]:
    """產出前檢查：[(red／warn／ok, 說明)]。"""
    found = []
    missing = missing_settings(profile)
    if missing:
        found.append(('red', '合約設定還沒填：' + '、'.join(missing)))
    if profile['actual_mode'] == COUNT and not bridge_total(profile, data) + walk_total(profile, data):
        found.append(('red', '應檢座數是 0，實際進度停在基本進度：請先在「工作進度」計算一次檢測進度，或在合約設定填應檢座數'))
    if profile['plan_mode'] == DURATION and not duration_of(profile) and not monthly_dispatch.by_dispatch(profile):
        found.append(('red', f'合約設定還沒填工期（日曆天），預定進度暫用每天增加 {profile["plan_step"]:g}%'))
    if monthly_dispatch.by_dispatch(profile):
        plans = monthly_dispatch.used(profile)
        if not plans:
            found.append(('red', '還沒有設定派工，請到「合約設定」的「派工」填寫'))
        elif not bridge_total(profile, data) and any(p['mode'] == monthly_dispatch.BY_COUNT and not p.get('total') for p in plans.values()):
            found.append(('red', '派工的應檢座數是 0，進度算不出來：請在「合約設定」的「派工」填應檢座數'))
    begin = contract_begin(profile)
    first, last = date(report.year, report.month, 1), report.days[-1].day
    if begin and last < begin:
        return found + [('warn', '這個月在合約開始之前，沒有內容')]
    if (contract_end(profile) or first) < first:
        return found + [('warn', '這個月在合約結束之後，沒有內容')]
    if begin and begin.year < report.year and report.year - 1 not in known_years and not profile['carry_people']:
        found.append(('red', f'沒有 {report.year - 1912} 年度報表，彙計人數與預定進度無法接續：請先切到該年度匯入舊月報，或在合約設定填前期人數'))
    scanned = str(data.get('scanned_to') or '')
    need = min(last, today)
    if not data['records']:
        found.append(('red', '沒有檢測紀錄，請先更新檢測進度'))
    elif scanned < need.isoformat() and first <= today:
        found.append(('warn', f'檢測資料只更新到 {scanned or "—"}，之後的檢測還沒算進來'))
    if any(not r.get('inspectors') for r in report.records):
        found.append(('warn', '有橋梁沒有檢測人員，人數可能偏少：請按「更新檢測進度」補齊'))
    zero = [d for d in report.days if d.done and not _number(d.value['am']) + _number(d.value['pm'])]
    if zero:
        found.append(('red', '有檢測橋梁但人數是 0：' + '、'.join(f'{d.day.day}日' for d in zero)))
    jump = [d for a, d in zip(report.days, report.days[1:])
            if isinstance(a.value['cal'], int) and isinstance(d.value['cal'], int) and d.value['cal'] != a.value['cal'] + 1]
    if jump:
        found.append(('warn', '累計日曆天不連續：' + '、'.join(f'{d.day.day}日' for d in jump)))
    back = [d for a, d in zip(report.days, report.days[1:]) for n in ('plan', 'actual')
            if all(isinstance(x.value[n], (int, float)) for x in (a, d)) and d.value[n] < a.value[n] - 1e-5]
    if back:
        found.append(('red', '進度比前一天低：' + '、'.join(dict.fromkeys(f'{d.day.day}日' for d in back))))
    totals = Counter(town_of(profile, r) for day, rows in _by_day(profile, data).items() if day <= last
                     for r in rows if not r.get('walk'))
    over = [f'{t}（應檢 {car}、完成 {totals[t]}）' for t, (car, _walk, note) in required(profile, data).items()
            if data.get('townships') and totals[t] > car and not note]
    if over:
        found.append(('warn', '完成座數多於應檢，請確認應檢數或填異動簡述：' + '、'.join(over)))
    if report.summary_manual:
        found.append(('warn', '當月成果說明是人工內容，資料更新後不會自動改數字'))
    counts = town_counts(profile, report.records)
    if counts and sum(counts.values()) == report.done:
        found.append(('ok', f'各鄉鎮加總＝本月完成 {report.done} 座'))
    if data.get('exempt'):
        names = data['exempt']
        found.append(('ok', f'總表標示免檢、已拆除或重複建檔的 {len(names)} 座不列入：' + '、'.join(names[:6]) + ('…' if len(names) > 6 else '')))
    return found
