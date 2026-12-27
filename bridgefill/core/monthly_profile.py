"""工作月報：各縣市的格式與合約設定。工程名稱、承包商、電話等只存在使用者電腦（user_data\\monthly），程式不內建。"""
from __future__ import annotations

import json
import re
from copy import deepcopy
from datetime import date
from pathlib import Path

from .storage import atomic_write_json

COUNTIES = ('雲林', '苗栗', '南投', '臺中')
TOWNS = {
    '雲林': '斗南鎮 大埤鄉 虎尾鎮 土庫鎮 褒忠鄉 東勢鄉 臺西鄉 崙背鄉 麥寮鄉 斗六市 林內鄉 古坑鄉 莿桐鄉 西螺鎮 二崙鄉 北港鎮 '
            '水林鄉 口湖鄉 四湖鄉 元長鄉'.split(),
    '苗栗': '苗栗市 頭份市 竹南鎮 後龍鎮 通霄鎮 苑裡鎮 卓蘭鎮 造橋鄉 西湖鄉 頭屋鄉 公館鄉 銅鑼鄉 三義鄉 大湖鄉 獅潭鄉 三灣鄉 南庄鄉 '
            '泰安鄉'.split(),
    '南投': '南投市 埔里鎮 草屯鎮 竹山鎮 集集鎮 名間鄉 鹿谷鄉 中寮鄉 魚池鄉 國姓鄉 水里鄉 信義鄉 仁愛鄉'.split(),
    '臺中': '中區 東區 南區 西區 北區 北屯區 西屯區 南屯區 太平區 大里區 霧峰區 烏日區 豐原區 后里區 石岡區 東勢區 和平區 新社區 '
            '潭子區 大雅區 神岡區 大肚區 沙鹿區 龍井區 梧棲區 清水區 大甲區 外埔區 大安區'.split(),
}
PEOPLE_FILE = '工作月報檢測人員設定'
DURATION, DAILY, WORKDAY = 'duration', 'daily', 'workday'  # 預定進度：累計日曆天 ÷ 工期／每日增加／只在工作日增加
RULES = 2                                                  # 設定檔的版次；較舊的檔案在讀取時換成新算法
SAME, COUNT = 'same', 'count'                             # 實際進度：同預定／依完成座數

_COMMON = {
    'books': [], 'title': '', 'sign_date': '', 'start_date': '', 'duration': 0, 'term_text': '', 'contractor': '', 'phone': '',
    'sign_label': '訂約日期', 'holiday_word': '休假日', 'people': 2, 'holiday_people': 0, 'carry_people': 0,
    'plan_mode': DURATION, 'plan_step': 0.5, 'plan_first': 0.0, 'actual_mode': SAME, 'base': 0.0, 'weight': 100.0, 'total': 0, 'walk_total': 0, 'walk_log': '', 'field_share': 50, 'rules': RULES,
    'decimals': 2, 'idle_text': '橋梁管理系統資料維護及修正', 'summary_idle': '本月無外業檢測。', 'towns': {},
    'team_size': 2, 'outsource': [], 'fill_text': '橋梁管理系統資料維護及修正：{鄉鎮簡稱}', 'doc_word': '', 'agency_word': '',
    'contract_name': '', 'sheet_title': '{年}.{月2}', 'end_date': '',
    'work_tags': '', 'remark_tags': '', 'layout': '', 'dispatch': {}, 'indoor_same': False, 'report_note': '',
}
# 快速標籤：每行一個。代號與「|」的意思見 monthly_tags
_WORK_TAGS = {
    '雲林': '''編撰工作計畫書及簽證計畫書
工作計畫書修正
工作計畫書同意核定
檢送工程預算書圖及監造計畫
檢送第三公正單位品質查證報告書
檢送派駐人員名冊及投保資料
檢送專業責任險及雇主意外責任險保險單
橋梁維修設計
期中報告撰寫
檢送期中成果報告書
期中成果報告書修正
期末報告撰寫
檢送期末報告書
特別檢測報告撰寫
橋梁評鑑資料輸入
縣市政府橋梁評鑑實橋複查
辦理橋梁維護管理教育訓練''',
    '苗栗': '''檢測前工具及資料準備
工作執行計畫書及簽證執行計畫書製作
檢送工作執行計畫書及簽證執行計畫書
工作執行計畫書及簽證執行計畫書審查中
期中成果報告書撰寫
提送期中成果報告書
期中成果報告書審查中
提送颱風過後特別檢測報告書
期末成果報告書編撰
檢送期末成果報告書
期末成果報告書審查中
期末成果報告修正
橋梁評鑑作業彙整''',
    '南投': '''檢測照片彙整及前期照片比對
缺失資料整理
檢測成果上傳
BMS資料檢核及成果回填
提送教育訓練計畫書
提送橋墩基礎深度檢測作業評估資料''',
    '臺中': '''工作準備安排每月橋梁檢測區域及數量
{公司}|號，檢送「{工程}」派工成果報告書。
{公司}|號，檢送「{工程}」派工成果報告書(修正版)。
{公司}|號，申報派工竣工。
橋梁錨座檢視及保養，已完成|處。
春節''',
}
_REMARK_TAGS = {
    '雲林': '''{公司}|號
{機關}|號
檢測後通報縣府''',
    '臺中': '''{公司}|號
{機關}|號''',
    '苗栗': '''{年}.{月}.{日}{公司}|號
{年}.{月}.{日}{機關}|號
召開期中報告審查會議
召開期末報告審查會議''',
    '南投': '''本公司於{年}年{月}月{日}日以{公司}|號函提送。
貴府{年}年{月}月{日}日{機關}|號函，同意備查。
貴府{年}年{月}月{日}日{機關}|號函，通知本公司派員。''',
}
_AGENCY_WORD = {'雲林': '雲交工養字第', '苗栗': '府工養字第', '南投': '府工土字第', '臺中': '中市建養工北字第'}
_BY_COUNTY = {
    '雲林': {'sign_label': '簽訂約日期', 'actual_mode': COUNT, 'base': 9.0, 'weight': 80.0,
             'work_text': '外業檢測及成果上傳管理系統：{鄉鎮簡稱}',
             'summary': '1.{年}年{月}月外業檢測車行橋梁累計完成{累計}座。預定進度{預定}，實際進度{實際}。詳附件(定期檢測進度)。'},
    '苗栗': {'holiday_word': '例假日', 'decimals': 1,
             'work_text': '外業檢測及成果上傳管理系統：{鄉鎮簡稱}\n橋梁管理系統資料維護及修正：{鄉鎮簡稱}',
             'summary': '完成{鄉鎮座數括號}合計{本月}座。'},
    '南投': {'sign_label': '開工日期', 'plan_step': 0.4, 'decimals': 1,
             'idle_text': '車行橋梁檢測成果內業整理', 'fill_text': '車行橋梁檢測成果內業整理', 'work_text': '{鄉鎮全稱}車行橋梁檢測',
             'summary': '1.辦理車行橋梁定期檢測作業，本月完成{鄉鎮座數}，合計{本月}座。'},
    '臺中': {'sign_label': '簽訂約日期', 'sheet_title': '{年}-{月}', 'layout': 'dispatch', 'dispatch': {'1': {'mode': 'count'}}, 'holiday_people': 2,
             'holiday_word': '橋管系統資料維護及整理', 'idle_text': '橋管系統資料維護及整理', 'work_text': '', 'fill_text': '',
             'summary': '1.本月外業{鄉鎮及}等地區之車行橋梁定期檢測，外業共計完成{本月}座橋梁，{內業}，橋梁明細表詳附錄一。',
             'summary_idle': '1.本月無車行橋梁外業檢測。'},
}


def default_profile(county: str) -> dict:
    return {**deepcopy(_COMMON), 'county': county, 'contract': '', 'work_tags': _WORK_TAGS.get(county, ''), 'remark_tags': _REMARK_TAGS.get(county, ''),
            'agency_word': _AGENCY_WORD.get(county, ''), **_BY_COUNTY.get(county, {})}


def government_name(county: str) -> str:
    return county if county.endswith('政府') else f'{county}市政府' if county == '臺中' else f'{county}縣政府'


def profile_path(folder: str | Path, county: str, contract: str = '') -> Path:
    """contract：同一縣市的第幾份合約；空白是第一份。"""
    return Path(folder) / (f'{county}-{contract}.json' if contract else f'{county}.json')


def _saved(folder: str | Path, county: str, contract: str = '') -> dict:
    try:
        saved = json.loads(profile_path(folder, county, contract).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return saved if isinstance(saved, dict) else {}


def contracts(folder: str | Path, county: str) -> list[tuple[str, str]]:
    """這個縣市的合約：[(編號, 名稱)]，第一份的編號是空白。"""
    found = sorted((path.stem[len(county) + 1:] for path in Path(folder).glob(f'{county}-*.json')), key=lambda n: (len(n), n))
    return [(number, str(_saved(folder, county, number).get('contract_name') or f'合約{number or 1}'))
            for number in ('', *(n for n in found if n.isdigit()))]


# 新合約要重新填的項目；承包商、文字、標籤與算法沿用原本的合約
_PER_CONTRACT = ('books', 'title', 'sign_date', 'start_date', 'end_date', 'duration', 'term_text', 'total', 'walk_total', 'walk_log', 'carry_people',
                 'towns', 'report_note')


def add_contract(folder: str | Path, profile: dict, name: str) -> str:
    """以目前合約為底新增一份，回傳編號。移除過的編號不再使用，年度報表裡舊合約的內容不會混進來。"""
    county = profile['county']
    used = [int(n) for n in (path.name.removeprefix(f'{county}-').split('.')[0] for path in Path(folder).glob(f'{county}-*')) if n.isdigit()]
    number, default = str(max([1, *used]) + 1), default_profile(county)
    base = load_profile(folder, county)['sheet_title']
    fresh = {**deepcopy(profile), **{key: default[key] for key in _PER_CONTRACT}, 'dispatch': {}, 'contract': number, 'contract_name': name,
             'sheet_title': f'{base}({name})'}
    save_profile(folder, fresh)
    return number


def remove_contract(folder: str | Path, county: str, contract: str) -> Path:
    """移除第二份以後的合約設定：改名保留，年度報表裡的工作表不動。"""
    if not contract:
        raise ValueError('第一份合約不能移除')
    path = profile_path(folder, county, contract)
    return path.replace(path.with_name(f'{path.stem}.已移除'))


def load_profile(folder: str | Path, county: str, contract: str = '') -> dict:
    profile, saved = default_profile(county), _saved(folder, county, contract)
    for key, value in saved.items():
        if key in profile and isinstance(value, (int, float) if isinstance(profile[key], (int, float)) else type(profile[key])):
            profile[key] = value
    if saved and saved.get('rules') != RULES:
        _renew(profile, default_profile(county))
    if not profile['doc_word']:                            # 本公司發文字號各縣市相同：在一個縣市填過就好
        profile['doc_word'] = next((str(word) for word in (_saved(folder, c).get('doc_word') for c in COUNTIES if c != county) if word), '')
    profile.update(county=county, contract=contract, rules=RULES)
    return profile


def _renew(profile: dict, default: dict):
    """9.7 以前的設定：預定進度改用累計日曆天 ÷ 工期；文號標籤不再帶年度；補上機關發文字號。"""
    profile['plan_mode'] = DURATION
    for key in ('work_tags', 'remark_tags'):
        profile[key] = re.sub(r'(\{公司\}|\{機關\})\{年\}\|', r'\1|', profile[key])
    for key in ('agency_word', 'remark_tags'):
        profile[key] = profile[key] or default[key]


def duration_of(profile: dict) -> int:
    """工期（日曆天）；沒有填時從工程期限文字讀（270日曆天）。"""
    found = re.search(r'(\d+)\s*日曆天', str(profile.get('term_text') or ''))
    return int(profile.get('duration') or 0) or (int(found[1]) if found else 0)


def walk_log(text) -> dict[date, int]:
    """人行橋完成紀錄：每行「日期 座數」（115.12.10 5）→ {日期: 座數}；寫錯的行拋出 ValueError。"""
    found: dict[date, int] = {}
    for line in str(text or '').splitlines():
        if not line.strip():
            continue
        parts = re.fullmatch(r'\s*(\d{2,4}\D\d{1,2}\D\d{1,2})日?[\s,，:：]+(\d+)\s*座?\s*', line)
        day = parse_day(parts[1]) if parts else None
        if day is None:
            raise ValueError(f'人行橋完成紀錄「{line.strip()}」請寫成「115.12.10 5」（日期 座數）')
        found[day] = found.get(day, 0) + int(parts[2])
    return found


def is_footbridge(name: str, sheet: str = '') -> bool:
    """整座供行人通行的橋（人行天橋、人行景觀橋），或列在人行橋工作表：不算進車行橋。"""
    return bool(re.search(r'人行(?!道)|行人|景觀橋|(?:空中|行人)走廊', str(name or '')) or re.search(r'人行(?!道)', str(sheet or '')))


def save_profile(folder: str | Path, profile: dict) -> Path:
    path = profile_path(folder, profile['county'], profile.get('contract', ''))
    path.parent.mkdir(parents=True, exist_ok=True)
    return atomic_write_json(path, profile)


def export_people(path: str | Path, profile: dict, people: list[str]) -> Path:
    """檢測人員設定（含人名）存成單獨的檔案，換電腦或給同事匯入。"""
    return atomic_write_json(Path(path), {'kind': PEOPLE_FILE, 'county': profile['county'], 'team_size': int(profile['team_size']),
                                          'outsource': list(profile['outsource']), 'people': list(people)})


def read_people(path: str | Path) -> dict:
    """讀取匯出的檢測人員設定；不是這種檔案或內容不對時拋出 ValueError。"""
    try:
        raw = json.loads(Path(path).read_text(encoding='utf-8-sig'))
    except ValueError:
        raw = None
    if not isinstance(raw, dict) or raw.get('kind') != PEOPLE_FILE:
        raise ValueError('這不是由「合約設定」匯出的檢測人員設定檔')
    size, names = raw.get('team_size'), {}
    if not isinstance(size, int) or isinstance(size, bool) or not 0 <= size <= 20:
        raise ValueError('檔案裡每個姓名的人數不正確')
    for key in ('outsource', 'people'):
        values = raw.get(key, [])
        if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
            raise ValueError('檔案裡的檢測人員名單不正確')
        names[key] = list(dict.fromkeys(v.strip() for v in values if v.strip()))
    return {'team_size': size, **names}


def parse_day(text) -> date | None:
    """接受 115.7.1、115/07/01、115年7月1日、2026-07-01。"""
    if isinstance(text, date):
        return date(text.year, text.month, text.day)
    found = re.search(r'(\d{2,4})\D+(\d{1,2})\D+(\d{1,2})', str(text or ''))
    if not found:
        return None
    year, month, day = map(int, found.groups())
    try:
        return date(year + 1911 if year < 1000 else year, month, day)
    except ValueError:
        return None


def roc_text(day: date | None) -> str:
    return f'{day.year - 1911}.{day.month}.{day.day}' if day else ''


def contract_begin(profile: dict) -> date | None:
    """月報從哪一天開始填：訂約日與起算日中較早的一天。"""
    days = [d for d in (parse_day(profile.get('sign_date')), parse_day(profile.get('start_date'))) if d]
    return min(days) if days else None


def contract_end(profile: dict) -> date | None:
    """合約結束日；之後的檢測不列入這份合約。空白是還沒結束。"""
    return parse_day(profile.get('end_date'))


def full_town(county: str, name: str) -> str:
    """鄉鎮簡稱或總表工作表名稱 → 全稱（西螺、14.西螺鎮 → 西螺鎮）；認不出來時原樣回傳。"""
    text = re.sub(r'^[\d\s.、_-]+', '', str(name or '')).strip().replace('台', '臺')
    return next((town for town in TOWNS.get(county, ()) if text == town[:-1] or text.startswith(town)), text)


def short_town(town: str) -> str:
    return town[:-1] if len(town) >= 3 and town[-1] in '鄉鎮市區' else town


def missing_settings(profile: dict) -> list[str]:
    names = {'title': '工程名稱', 'sign_date': profile['sign_label'], 'start_date': '日曆天起算日', 'contractor': '承包商'}
    return [label for key, label in names.items() if not str(profile.get(key) or '').strip()]
