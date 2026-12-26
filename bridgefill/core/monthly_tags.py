"""工作月報的快速標籤：依欄位、縣市與當天資料列出可直接點選的內容。

標籤文字可用代號 {年}{月}{日}（該列日期）、{公司}{機關}（發文字號）；「|」是填入後游標停的位置（例：文號）。"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from datetime import date

from .monthly_dispatch import by_dispatch, number_lines
from .monthly_calc import Day, fill_line, inspect_line, town_of

PEOPLE = (0, 2, 4, 6, 8, 10, 12)
OFF_WORDS = ('國定假日', '春節', '颱風假')
CURSOR, UNKNOWN = '|', '字第'
USUAL = 6                                                  # 常用內容最多幾個


@dataclass(frozen=True)
class Tag:
    label: str
    text: str
    cursor: int = -1                                       # 填入後要接著輸入的位置；-1 不用
    ask: bool = False                                      # 還不知道本公司發文字號，點選時先問


def lines_of(value, numbered: bool = False) -> list[str]:
    """numbered：去掉行首的「1.」（臺中的工作項目有編號）。"""
    lines = [line.strip() for line in str(value or '').split('\n') if line.strip()]
    return [re.sub(r'^\d{1,2}\.(?!\d)\s*', '', line) for line in lines] if numbered else lines


def toggle(value, text: str, replace: bool = False, numbered: bool = False) -> str | None:
    """點一次加一行，再點一次拿掉那一行。replace：目前只是預設文字，直接換掉。"""
    lines, added = lines_of(value, numbered), lines_of(text)
    if added and all(line in lines for line in added):
        lines = [line for line in lines if line not in added]
    else:
        lines = ([] if replace else lines) + [line for line in added if replace or line not in lines]
    return (number_lines(lines) if numbered else '\n'.join(lines)) or None


def doc_words(profile: dict, manual: dict) -> tuple[str, str]:
    """（本公司、機關）發文字號：設定有填的優先；沒填時取以前備註裡最常用的。"""
    counts: Counter = Counter()
    for (_day, name), value in manual.items():
        if name == 'remark':
            counts.update(re.sub(r'^.*[年月日以及依據貴]', '', word) for word in re.findall(r'([\u4e00-\u9fff]{1,12}字第)\d', str(value or '')))
    agency = str(profile.get('agency_word') or '')
    learned = next((word for word, _n in counts.most_common() if word != agency and len(word) > 2), '')
    return str(profile.get('doc_word') or '') or learned or UNKNOWN, agency or UNKNOWN


def clean_word(text) -> str:
    """輸入的發文字號 → 只留字頭（測字第1150001號、測 → 測字第）；沒有內容回傳空白。"""
    word = re.sub(r'字?第?[\d\s]*號?$', '', str(text or '').strip())
    return f'{word}字第' if word else ''


def usual_lines(manual: dict, name: str) -> list[str]:
    """這份年度報表裡重複寫過的內容（不含數字與鄉鎮，才能用在別天）。"""
    counts = Counter(line for (_day, field), value in manual.items() if field == name for line in lines_of(value, True)
                     if len(line) <= 40 and not re.search(r'[\d：:]', line))
    return [line for line, times in counts.most_common() if times > 1][:USUAL]


def _tag(template: str, day: date, words: tuple[str, str], work: str = '') -> Tag:
    text = template
    for key, value in (('{年}', day.year - 1911), ('{月}', day.month), ('{日}', day.day), ('{公司}', words[0]), ('{機關}', words[1]), ('{工程}', work)):
        text = text.replace(key, str(value))
    cursor = text.find(CURSOR)
    label = text.replace(CURSOR, '…')
    text = text.replace(CURSOR, '', 1)
    return Tag(label, text, cursor, '{公司}' in template and words[0] == UNKNOWN)


def near_towns(profile: dict, days: list[Day], day: Day) -> tuple[list[dict], list[str]]:
    """當天的檢測與填寫；當天沒有檢測時用本月較早、最近一次檢測的鄉鎮。"""
    if day.records or day.fills:
        return day.records, day.fills
    before = [d for d in days if d.day < day.day and d.records]
    records = before[-1].records if before else []
    return records, sorted({town_of(profile, r) for r in records})


def tags_for(name: str, profile: dict, days: list[Day], day: Day, manual: dict) -> list[Tag]:
    if name in ('am', 'pm'):
        return [Tag(str(n), str(n)) for n in PEOPLE]
    if name not in ('work', 'remark', 'abnormal', 'action'):
        return []
    words, found = doc_words(profile, manual), []
    if name == 'work':
        if day.off:
            found += [Tag(word, word) for word in (profile['holiday_word'], *OFF_WORDS)]
        records, fills = near_towns(profile, days, day)
        if by_dispatch(profile):
            found += [Tag(line, line) for line in lines_of(day.auto.get('work'), True)]
            records, fills = [], []
        found += [Tag(line, line) for line in lines_of(inspect_line(profile, records)) + lines_of(fill_line(profile, fills))]
        found.append(Tag(profile['idle_text'], profile['idle_text']))
    found += [Tag(line, line) for line in usual_lines(manual, name)]
    found += [_tag(line, day.day, words, profile['title']) for line in lines_of(profile.get(f'{name}_tags'))]
    unique: dict[str, Tag] = {}
    for tag in found:
        if tag.text:
            unique.setdefault(tag.text, tag)
    return list(unique.values())
