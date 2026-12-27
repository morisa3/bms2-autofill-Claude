"""照片核對（委外掃描檔）資料夾：多個捷徑根資料夾、依橋名／編號／二代系統ID 定位本橋資料夾、列舉圖片（不依賴 Qt）。

只讀取：列目錄、解析 .lnk 捷徑目標；不建立、改名、移動或刪除任何檔案。
"""
from __future__ import annotations

import os
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from .county import COUNTIES, county_of_path
from .lnk import LnkError, parse_lnk

IMAGE_EXT = ('.jpg', '.jpeg', '.png', '.bmp', '.gif', '.webp', '.tif', '.tiff')
SETTINGS_KEY = 'own_photo_roots'
PERIODS_KEY = 'own_photo_root_periods'   # {根資料夾: '本期'／'前期'}；沒有記錄＝不分期
COUNTIES_KEY = 'own_photo_root_counties'  # {根資料夾: 縣市；'' ＝各縣市共用}；沒有記錄＝依路徑判斷
PERIODS = ('本期', '前期')
MAX_DEPTH = 2                      # 自根資料夾往下找本橋資料夾的層數（根 → 鄉鎮／分組 → 橋梁）
MAX_ENTRIES = 4000                 # 單一資料夾最多讀取的項目數（避免誤設到整顆磁碟時卡住）


def norm(text) -> str:
    """比對用：全形轉半形、去空白、轉小寫。"""
    return re.sub(r'\s+', '', unicodedata.normalize('NFKC', str(text or ''))).lower()


def natural_key(name: str):
    """自然排序：IMG_2 排在 IMG_10 之前。"""
    return [(0, int(part), '') if part.isdigit() else (1, 0, part.lower())
            for part in re.split(r'(\d+)', str(name)) if part != '']


def clean_roots(roots) -> list[str]:
    """設定值 → 不重複、非空的根資料夾清單（保留順序）。"""
    out = []
    for r in roots or []:
        s = str(r or '').strip().strip('"')
        if s and s not in out:
            out.append(s)
    return out


def load_roots(settings: dict) -> list[str]:
    return clean_roots((settings or {}).get(SETTINGS_KEY) or [])


def store_roots(settings: dict, roots) -> dict:
    out = dict(settings or {})
    out[SETTINGS_KEY] = clean_roots(roots)
    return out


def clean_periods(periods, roots=None) -> dict:
    """只留「本期／前期」且（給 roots 時）仍在根資料夾清單內的標記。"""
    keep = set(clean_roots(roots)) if roots is not None else None
    return {str(k).strip().strip('"'): v for k, v in dict(periods or {}).items()
            if v in PERIODS and (keep is None or str(k).strip().strip('"') in keep)}


def load_periods(settings: dict) -> dict:
    return clean_periods((settings or {}).get(PERIODS_KEY) or {})


def period_rank(period: str) -> int:
    """本期在前、前期其次、不分期最後。"""
    return PERIODS.index(period) if period in PERIODS else len(PERIODS)


def clean_counties(counties, roots) -> dict:
    """使用者指定的縣市（'' ＝各縣市共用）；只留仍在根資料夾清單內的。"""
    keep = set(clean_roots(roots))
    return {k: v for k, v in dict(counties or {}).items() if k in keep and (v == '' or v in COUNTIES)}


def load_counties(settings: dict) -> dict:
    return clean_counties((settings or {}).get(COUNTIES_KEY), load_roots(settings))


def county_of_root(root, counties=None) -> str:
    """根資料夾的縣市：有指定用指定，沒有就看路徑；'' ＝各縣市共用。"""
    counties = counties or {}
    return counties[root] if root in counties else county_of_path(root)


def roots_for(roots, counties, county) -> list[str]:
    """這個縣市要看的根資料夾：該縣市的＋共用的；county 空白＝全部。"""
    return [r for r in clean_roots(roots) if not county or county_of_root(r, counties) in ('', county)]


def year_of(root: str, trail: str = '') -> int:
    """資料夾的民國年度：先看資料夾名稱，再看底下的路徑（要有「年」），最後看上層資料夾；西元會換算，沒有年度回傳 -1。"""
    path = Path(str(root or ''))
    names = [path.name or str(root or ''), *reversed([p for p in path.parent.parts])]
    number = r'(?<!\d)(1\d{2}|20\d{2})'
    found = (re.search(number + r'\s*年', names[0]) or re.search(number + r'(?!\d)', names[0])
             or re.search(number + r'\s*年', str(trail or ''))
             or next((m for n in names[1:] if (m := re.search(number + r'\s*年', n))), None))
    year = int(found[1]) if found else -1
    return year - 1911 if year > 1911 else year


def prior_number(root: str, trail: str = '') -> int:
    """前期資料夾的年度（113 年排在 111 年之前）；沒有年度時用名稱裡的數字，都沒有回傳 -1。"""
    year = year_of(root, trail)
    if year > 0:
        return year
    m = re.search(r'\d+', Path(str(root or '')).name)
    return int(m.group(0)) if m else -1


def root_order(root, period='', county=''):
    """根資料夾的顯示順序：縣市（共用最後）→ 本期、前期、不分期 → 年度新到舊。相同時維持加入的順序。"""
    return (COUNTIES.index(county) if county in COUNTIES else len(COUNTIES), period_rank(period),
            -(prior_number(root) if period == '前期' else year_of(root)))


def sort_roots(roots, periods=None, counties=None) -> list[str]:
    periods = periods or {}
    return sorted(clean_roots(roots), key=lambda r: root_order(r, periods.get(r, ''), county_of_root(r, counties)))


def is_image(path) -> bool:
    return Path(path).suffix.lower() in IMAGE_EXT


def resolve(path) -> Path | None:
    """資料夾 → 本身；.lnk 捷徑 → 指向的資料夾（目標不存在或不是資料夾時回 None）。"""
    p = Path(path)
    if p.suffix.lower() == '.lnk':
        try:
            target = parse_lnk(p).target
        except (LnkError, OSError, ValueError, IndexError):
            return None
        if not target:
            return None
        t = Path(target)
        try:
            return t if t.is_dir() else None
        except OSError:
            return None
    try:
        return p if p.is_dir() else None
    except OSError:
        return None


@dataclass
class Entry:
    name: str                      # 顯示名稱（捷徑去掉 .lnk）
    path: Path                     # 實際資料夾
    via_link: bool = False         # 是否經由捷徑


def _scandir(folder: Path):
    try:
        with os.scandir(folder) as it:
            for n, e in enumerate(it):
                if n >= MAX_ENTRIES:
                    break
                yield e
    except OSError:
        return


def subfolders(folder) -> list[Entry]:
    """資料夾內的子資料夾與指向資料夾的捷徑（自然排序；隱藏與系統資料夾略過）。"""
    out = []
    for e in _scandir(Path(folder)):
        name = e.name
        if name.startswith(('.', '$', '~$')):
            continue
        try:
            if e.is_dir():
                out.append(Entry(name, Path(e.path)))
            elif name.lower().endswith('.lnk'):
                target = resolve(e.path)
                if target is not None:
                    out.append(Entry(name[:-4], target, True))
        except OSError:
            continue
    out.sort(key=lambda x: natural_key(x.name))
    return out


def list_images(folder) -> list[Path]:
    """資料夾內的圖片（不含子資料夾；自然排序）。"""
    out = []
    for e in _scandir(Path(folder)):
        try:
            if e.is_file() and is_image(e.name):
                out.append(Path(e.path))
        except OSError:
            continue
    out.sort(key=lambda p: natural_key(p.name))
    return out


@dataclass
class Match:
    root: str
    entry: Entry
    trail: str                     # 根資料夾以下的顯示路徑（例：北港 › 14. 98-065 葵例橋）
    score: int
    period: str = ''               # 根資料夾標記的期別（本期／前期／''＝不分）


def _score(name: str, keys: dict) -> int:
    """資料夾名稱與本橋關鍵字的符合分數（0＝不符合）。系統ID、編號為精準條件，橋名需完整包含。"""
    n = norm(name)
    if not n:
        return 0
    score = 0
    inv = keys.get('inventory')
    if inv and re.search(rf'(?<!\d){re.escape(inv)}(?!\d)', n):
        score += 100
    code = keys.get('code')
    if code and code in n:
        score += 60
    bname = keys.get('name')
    if bname and bname in n:
        score += 40 + min(len(bname), 10)
    return score


def find_bridge_folders(roots, *, name='', code='', inventory='', depth=MAX_DEPTH, periods=None) -> list[Match]:
    """在所有根資料夾往下 depth 層內，找名稱含本橋橋名／橋梁編號／二代系統ID 的資料夾或捷徑。
    排序：本期根資料夾 → 前期 → 不分期；同期別內年度新的在前，再來是分數高的。"""
    periods = clean_periods(periods)
    keys = {'name': norm(name), 'code': norm(code), 'inventory': norm(inventory)}
    if not any(keys.values()):
        return []
    found: list[Match] = []
    seen: set[str] = set()
    for root in clean_roots(roots):
        base = resolve(root)
        if base is None:
            continue
        frontier = [(base, '')]
        for _level in range(max(1, depth)):
            nxt = []
            for folder, trail in frontier:
                for entry in subfolders(folder):
                    label = f'{trail} › {entry.name}' if trail else entry.name
                    s = _score(entry.name, keys)
                    if s:
                        key = os.path.normcase(str(entry.path))
                        if key not in seen:
                            seen.add(key)
                            found.append(Match(root, entry, label, s, periods.get(root, '')))
                        continue                      # 已找到本橋資料夾就不再往下（底下是本橋的分類子資料夾）
                    if not entry.via_link:            # 捷徑只作為終點，不沿著捷徑往下展開（避免繞到別處）
                        nxt.append((entry.path, label))
            frontier = nxt
    found.sort(key=lambda m: (
        period_rank(m.period),
        -(prior_number(m.root, m.trail) if m.period == '前期' else year_of(m.root, m.trail)),
        -m.score,
        natural_key(m.trail),
    ))
    return found
