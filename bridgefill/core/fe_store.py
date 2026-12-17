"""資料下載（FE_data）的存放位置與照片清理。

workspace\\FE_data\\{縣市政府}\\{橋梁編號 橋梁名稱 檢測日期}\\
    brigdeFEdata  基本資料（網站「輸出Word檔案」的原始檔）
    brigdedata    檢測資料（掃描結果 JSON）
    basicPic      六張基本照片          ← 超過保留天數自動清理
    brigdePic     缺失照片              ← 超過保留天數自動清理
資料夾名稱依使用者指定，不改拼法。
"""
from __future__ import annotations

import re
import time
from pathlib import Path

from .storage import safe_segment

FE_FOLDER = 'FE_data'
BASIC_DIR, INSPECT_DIR = 'brigdeFEdata', 'brigdedata'
BASIC_PIC_DIR, DEFECT_PIC_DIR = 'basicPic', 'brigdePic'
PHOTO_DIRS = (BASIC_PIC_DIR, DEFECT_PIC_DIR)
DEFAULT_KEEP_DAYS = 2
SETTING_KEY = 'fe_photo_keep_days'


def fe_root(store_dir: str | Path) -> Path:
    """FE_data 根目錄：與 scan（store_dir）同層。"""
    return Path(store_dir).parent / FE_FOLDER


def bridge_label(code: str, name: str, date: str, inventory_id: str = '') -> str:
    """「橋梁編號 橋梁名稱 檢測日期」；沒有橋梁編號時改用二代系統ID。"""
    parts = [str(code or '').strip() or str(inventory_id or '').strip(), str(name or '').strip(), str(date or '').strip()]
    text = re.sub(r'\s+', ' ', safe_segment(' '.join(p for p in parts if p))).strip(' .')
    return text or '未命名橋梁'


def bridge_folder(root: str | Path, county: str, code: str, name: str, date: str, inventory_id: str = '') -> Path:
    return Path(root) / (safe_segment(county) or '未分縣市') / bridge_label(code, name, date, inventory_id)


def _photo_files(root: Path):
    """只列出 FE_data\\{縣市}\\{橋}\\{basicPic|brigdePic} 內的檔案；其他位置一律不碰。"""
    if root.name != FE_FOLDER or not root.is_dir():
        return
    for name in PHOTO_DIRS:
        for folder in root.glob(f'*/*/{name}'):
            if folder.is_dir():
                yield from (p for p in folder.rglob('*') if p.is_file())


def photo_stats(root: str | Path) -> tuple[int, int]:
    """(照片數, 總位元組)。"""
    count = size = 0
    for p in _photo_files(Path(root)):
        try:
            size += p.stat().st_size
            count += 1
        except OSError:
            continue
    return count, size


def clean_photos(root: str | Path, older_than_days: float | None = None, now: float | None = None) -> tuple[int, int]:
    """清理兩個照片資料夾（older_than_days=None 全部清除）；基本資料與檢測資料不會被刪除。回傳 (檔案數, 釋放位元組)。"""
    root = Path(root)
    limit = None if older_than_days is None else (now or time.time()) - float(older_than_days) * 86400
    removed = freed = 0
    for p in list(_photo_files(root)):
        try:
            st = p.stat()
            if limit is not None and st.st_mtime >= limit:
                continue
            p.unlink()
            removed += 1
            freed += st.st_size
        except OSError:
            continue
    return removed, freed


def parse_tokens(text: str) -> list[str]:
    """輸入框文字 → 橋名或二代系統ID 清單：換行、逗號、頓號、分號、Tab 分隔；去重複並保留順序。"""
    out = []
    for part in re.split(r'[\r\n\t,，、;；]+', str(text or '')):
        token = part.strip()
        if token and token not in out:
            out.append(token)
    return out


ID_HEADS = ('二代系統ID', '橋梁系統ID', '系統ID', '二代ID', 'ID')
NAME_HEADS = ('橋梁名稱', '橋名')


def read_bridge_excel(path: str | Path) -> list[dict]:
    """讀 Excel 內的橋：找有「二代系統ID」或「橋梁名稱」欄的工作表；都沒有標題時取每個工作表第一欄。
    回傳 [{'id': …, 'name': …}]（去重複，保留順序）。"""
    from openpyxl import load_workbook
    norm = lambda v: re.sub(r'\s+', '', str(v if v is not None else ''))

    def value(v):
        if isinstance(v, float) and v.is_integer():
            v = int(v)
        return str(v if v is not None else '').strip()

    book = load_workbook(str(path), read_only=True, data_only=True)
    found, plain = [], []
    try:
        for sheet in book.worksheets:
            id_col = name_col = None
            for n, row in enumerate(sheet.iter_rows(values_only=True)):
                if id_col is None and name_col is None:
                    heads = [norm(c) for c in row]
                    id_col = next((heads.index(h) for h in ID_HEADS if h in heads), None)
                    name_col = next((heads.index(h) for h in NAME_HEADS if h in heads), None)
                    if id_col is not None or name_col is not None:
                        continue
                    first = next((value(c) for c in row if value(c)), '')
                    if first:
                        plain.append({'id': first, 'name': ''} if re.fullmatch(r'\d{3,}', first) else {'id': '', 'name': first})
                    continue
                ident = value(row[id_col]) if id_col is not None and id_col < len(row) else ''
                name = value(row[name_col]) if name_col is not None and name_col < len(row) else ''
                if not re.fullmatch(r'\d{3,}', ident):
                    ident = ''
                if ident or name:
                    found.append({'id': ident, 'name': name})
    finally:
        book.close()
    out, seen = [], set()
    for item in (found or plain):
        key = item['id'] or item['name']
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out
