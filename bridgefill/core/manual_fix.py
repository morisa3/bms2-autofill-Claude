"""人工填寫校正：沒有用程式填寫的橋，依網站本期資料產生標準寫法，與總表三格「本期新增劣化」的原內容模糊匹配。

- 新內容一律由網站的前期／本期比對產生；同事寫的文字只用來核對，不拿來改寫。
- 網站找不到、或前期就有的，不預先勾選，由使用者決定要不要取代。
- 這裡只計算，不讀網站、不寫總表。
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from . import list_fields as lf
from .bridge_list import FIX_FILL, FIX_TAG      # 附註開頭與淺黃底（橋名的亮黃是「只填了下橋路徑」）
from .matching import defects_from_scan, match, match_fuzzy, pattern_similarity
from .opinion import locations, pattern_of
from .scheduler import EMPTY_MARKERS

COLS = ('new1', 'new2', 'new3')
LABELS = {'new1': 'U=1', 'new2': 'U=2', 'new3': 'U≧3'}
ACCEPT = 0.5

SAME, MATCHED, NOTHING, BLANK, MISSED, EXTRA, REVIEWED, SKIPPED = (
    '已是標準寫法', '內容相符', '沒有新增劣化', '原本空白', '同事漏寫', '網站對不上', '已檢查過', '略過')
READY = (MATCHED, NOTHING, BLANK)          # 預先勾選
CHOICE = (MISSED, EXTRA, REVIEWED)         # 可以寫入，但由使用者自己勾

PARTS = ('引道路堤', '橋面板', '橫隔梁', '主梁', '橋台', '橋墩', '墩柱', '帽梁', '翼牆', '護欄', '護岸', '河道', '伸縮縫', '支承',
         '防落', '排水', '緣石', '人行道', '基礎', '鋪面', '頂板', '底板', '側牆', '護床')


@dataclass
class Item:
    """同事寫的一筆。"""
    col: str
    raw: str
    words: str
    codes: set


@dataclass
class Fix:
    status: str
    values: dict = field(default_factory=dict)      # {'new1': 新內容, ...}
    old: dict = field(default_factory=dict)
    notes: list = field(default_factory=list)

    @property
    def writable(self):
        return self.status in READY + CHOICE

    @property
    def ready(self):
        return self.status in READY


def _text(value) -> str:
    return unicodedata.normalize('NFKC', str(value if value is not None else '')).strip()


def is_empty(value) -> bool:
    return _text(value) in EMPTY_MARKERS or lf.NO_NEW_DEFECT_TEXT in _text(value)


def codes_of(text) -> set:
    """位置代碼（A1、P2、S1~S3）；沒寫或寫整體的是空集合。S1-L、S1-R 都算 S1，1G2（主梁）算 S1。"""
    text, found = _text(text).upper(), set()
    for kind, first, last in re.findall(r'(?<![A-Z0-9])([SPA])0*(\d+)\s*[~～]\s*[SPA]?0*(\d+)', text):
        found |= {f'{kind}{n}' for n in range(int(first), min(int(last), int(first) + 200) + 1)}
    for girder, kind, number in re.findall(r'(?<![A-Z0-9])(?:S?0*(\d+)[GD]\d+|([SPA])0*(\d+))', text):
        found.add(f'S{girder}' if girder else f'{kind}{number}')
    return found


def words_of(text) -> str:
    """只留敘述的中文：去掉年份、括號內的尺寸、位置代碼與方位。"""
    text = re.sub(r'\([^()]*\)', '', _text(text))
    text = re.sub(r'整體|全橋|上游|下游|上部|下部|左側|右側|兩側|左岸|右岸', '', text)
    return ''.join(re.findall(r'[\u4e00-\u9fff]|AC', text))


def split_items(text, col) -> list[Item]:
    if is_empty(text):
        return []
    found = []
    for line in re.split(r'[\n;；]+|(?<=[\u4e00-\u9fff)）。])\s*(?=\d+\s*[.、．]\s*[A-Za-z\u4e00-\u9fff])', _text(text)):
        line = re.sub(r'^\s*\d+\s*[.、．)]\s*(?=\D)', '', line).strip()
        if line and not is_empty(line):
            found.append(Item(col, line, words_of(line), codes_of(line)))
    return found


def _pairs(text):
    text = re.sub(r'混凝土|構件|劣化', '', text)
    return {text[i:i + 2] for i in range(len(text) - 1)} or ({text} if text else set())


def similarity(words, target) -> float:
    a, b = _pairs(words), _pairs(target)
    if not a or not b:
        return 1.0 if words and words == target else 0.0
    shared = len(a & b)
    grams = (shared / min(len(a), len(b)) + shared / len(a | b)) / 2
    whole = pattern_similarity(words, target) or 0
    return max(grams, whole if shared else 0)


def _score(item, entry) -> float:
    """同事寫的一筆與網站一筆的相近程度；位置或構件明顯不同時為 0。"""
    here = codes_of(' '.join(locations(entry)))
    if item.codes and here and not item.codes & here:
        return 0.0
    pattern = pattern_of(entry)
    said = {p for p in PARTS if p in item.words}
    own = {p for p in PARTS if p in entry.component + pattern}
    if said and own and not said & own:
        return 0.0
    line = lf.member_lines([entry])[0] if entry.remark else pattern
    return max(similarity(item.words, words_of(t)) for t in (pattern, entry.component + pattern, line,
                                                              entry.fields.get('deterioration', '')) if t)


def _found(item, entries):
    return [e for e in entries if _score(item, e) >= ACCEPT]


def _name(entry) -> str:
    return lf.member_lines([entry])[0]


def compare(prior_scan, current_scan, old, rules=(), reviewed=False) -> Fix:
    """一座橋：前期掃描、本期掃描、總表三格原內容 {'new1': …} → Fix。reviewed：這三格寫入過、使用者已清掉黃底。"""
    old = {c: str(old.get(c) or '') for c in COLS}
    head = current_scan.get('header') or {}
    if not str(head.get('檢測員意見') or '').strip():
        return Fix(SKIPPED, old=old, notes=['網站的檢測員意見還沒填'])
    if prior_scan is None:
        return Fix(SKIPPED, old=old, notes=['找不到前期資料，無法判斷哪些是新增'])
    year = lf.roc_year(head.get('檢測日期'))
    before, now = defects_from_scan(prior_scan, '前期'), defects_from_scan(current_scan, '本期')
    strict = match(before, now).pairs
    loose = {id(p.current) for p in match_fuzzy(before, now).pairs if p.current is not None and p.prior is None}
    entry = {id(d): lf.corrected(d, rules) for d in now}
    items = [i for c in COLS for i in split_items(old[c], c)]

    new, unsure, known = [], [], [lf.corrected(d, rules) for d in before]      # known：前期就有的
    for pair in strict:
        if pair.current is None:
            continue
        e = entry[id(pair.current)]
        if pair.prior is None and (id(pair.current) in loose or any(_score(i, e) >= ACCEPT for i in items)):
            new.append((e, year))
        elif pair.prior is None:                      # 放寬比對後像前期的某一筆，同事也沒寫成新增：不當新增，提醒確認
            unsure.append(e)
            known.append(e)
        else:
            e = lf.described(e, pair.prior)
            note = lf.u_upgrade_note(lf.entry_of(pair.prior).u, e.u)
            new.append((e, year, note)) if note else known.append(e)
    lines = lf.defect_lines(new)
    values = {f'new{b}': lf.NO_NEW_DEFECT_TEXT if lines[b] in ('', '無') else lines[b] for b in (1, 2, 3)}
    fix = Fix('', values, old)

    fresh = [n[0] for n in new]
    covered, extra = set(), 0
    for item in items:
        hits = _found(item, fresh)
        covered |= {id(e) for e in hits}
        if hits:
            real = {f'new{lf.u_bucket(e.u)}' for e in hits}
            if item.col not in real:
                fix.notes.append(f'「{item.raw}」寫在 {LABELS[item.col]}，網站是 {"、".join(LABELS[c] for c in sorted(real))}')
        else:
            extra += 1
            fix.notes.append(f'「{item.raw}」' + ('前期就有，不算本期新增' if _found(item, known) else '在網站本期資料找不到'))
    missed = [e for e in fresh if id(e) not in covered]
    if items or any(old[c].strip() for c in COLS):
        fix.notes += [f'網站有、總表沒寫：{_name(e)}' for e in missed]
    fix.notes += [f'「{_name(e)}」可能與前期是同一筆，沒有列入新增' for e in unsure]

    if all(_text(old[c]) == _text(values[c]) for c in COLS):
        fix.status = SAME
    elif reviewed:
        fix.status = REVIEWED
    elif extra:
        fix.status = EXTRA
    elif not any(old[c].strip() for c in COLS):
        fix.status = MISSED if unsure else BLANK
    elif missed or unsure:
        fix.status = MISSED
    else:
        fix.status = MATCHED if fresh else NOTHING
    return fix


def candidates(bridges, cells) -> list[dict]:
    """要列出的橋：網站已有本期檢測、不是程式填寫完成、總表已經有人動過（下橋路徑、淨高或三格任一有內容）。
    cells：{(工作表, 二代系統ID): {'values': {...}, 'reviewed': bool, 'pending': bool}}。"""
    found = []
    for b in bridges or []:
        ident = str(b.get('inventory_id') or '').strip()
        if not ident or b.get('exempt') or b.get('done_kind') == 'program' or not str(b.get('inspect_date') or '').strip():
            continue
        cell = cells.get((str(b.get('sheet') or ''), ident))
        if cell is None:
            continue
        touched = b.get('done_kind') == 'manual' or str(b.get('access_path') or '').strip() \
            or any(str(v or '').strip() for v in cell['values'].values())
        if touched:
            found.append({**{k: b.get(k) for k in ('sheet', 'township', 'serial', 'name', 'spans', 'inspect_date')},
                          'inventory_id': ident, **cell})
    return found


def cell_state(values, notes, fills) -> dict:
    """三格的內容、附註、底色 → candidates 用的一筆。寫入過且仍有淺黃底：待檢查；底色清掉了：已檢查過。"""
    tagged = [n for n in range(3) if FIX_TAG in str(notes[n] or '')]
    yellow = [n for n in tagged if str(fills[n] or '').lower().lstrip('#')[-6:] == FIX_FILL[1:]]
    return {'values': {c: str(v if v is not None else '') for c, v in zip(COLS, values)},
            'pending': bool(yellow), 'reviewed': bool(tagged) and not yellow}
