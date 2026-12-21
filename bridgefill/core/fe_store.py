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
IMPORT_GUIDE = (
    '資料下載「匯入 Excel」格式說明',
    '・第一列（或最前面幾列中的一列）放標題，下面一列一座橋。',
    '・至少要有「二代系統ID」或「橋梁名稱」其中一欄；兩欄都有時以二代系統ID 為準（同名橋不會混淆）。',
    '・可接受的標題寫法：二代系統ID／系統ID／二代ID／橋梁ID／ID；橋梁名稱／橋樑名稱／橋名／名稱。'
    '標題可含換行、空白或括號說明（例：「二代系統ID（必填）」）。',
    '・二代系統ID 只能是數字（例：92960）；寫成 92960.0 也可以。不是數字的列只用橋名查詢。',
    '・可以有其他欄（鄉鎮、備註…），程式不讀；空白列略過，重複的橋只加一次。',
    '・整份檔案都沒有上述標題時，改讀每個工作表的第一欄（數字當 ID，其他當橋名）。',
    '・多個工作表都會讀；檔案在 Excel 開著時請先關閉。',
)


def _head_kind(text):
    """標題儲存格 → 'id'／'name'／''（容許換行、空白、括號說明、樑／梁）。"""
    head = re.sub(r'[\s:：*＊]', '', str(text if text is not None else '')).replace('樑', '梁')
    head = re.sub(r'[（(\[【].*?[）)\]】]', '', head).upper()
    if head in ID_HEADS or head in ('橋梁ID', '橋ID') or (head.endswith('系統ID') and len(head) <= 8):
        return 'id'
    if head in NAME_HEADS or head in ('名稱', '橋梁名', '橋梁名稱(中文)'):
        return 'name'
    return ''


def read_bridge_excel(path: str | Path) -> list[dict]:
    """讀 Excel 內的橋（格式見 IMPORT_GUIDE）。回傳 [{'id': …, 'name': …}]（去重複，保留順序）。"""
    return read_bridge_excel_report(path)[0]


def read_bridge_excel_report(path: str | Path) -> tuple[list[dict], list[str]]:
    """同 read_bridge_excel，另回傳讀取說明（各工作表用了哪一欄、略過幾列），讓自建表單的人知道讀到什麼。"""
    from openpyxl import load_workbook
    from openpyxl.utils import get_column_letter

    def value(v):
        if isinstance(v, float) and v.is_integer():
            v = int(v)
        return str(v if v is not None else '').strip()

    book = load_workbook(str(path), read_only=True, data_only=True)
    found, plain, notes = [], [], []
    try:
        for sheet in book.worksheets:
            id_col = name_col = None
            count = bad_id = 0
            for row in sheet.iter_rows(values_only=True):
                if id_col is None and name_col is None:
                    kinds = [_head_kind(c) for c in row]
                    id_col = kinds.index('id') if 'id' in kinds else None
                    name_col = kinds.index('name') if 'name' in kinds else None
                    if id_col is not None or name_col is not None:
                        continue
                    first = next((value(c) for c in row if value(c)), '')
                    if first:
                        plain.append({'id': first, 'name': ''} if re.fullmatch(r'\d{3,}', first) else {'id': '', 'name': first})
                    continue
                ident = value(row[id_col]) if id_col is not None and id_col < len(row) else ''
                name = value(row[name_col]) if name_col is not None and name_col < len(row) else ''
                if ident and not re.fullmatch(r'\d{3,}', ident):
                    bad_id += 1
                    ident = ''
                if ident or name:
                    found.append({'id': ident, 'name': name})
                    count += 1
            if id_col is not None or name_col is not None:
                cols = '、'.join(f'{label}（{get_column_letter(col + 1)} 欄）' for label, col in
                                (('二代系統ID', id_col), ('橋梁名稱', name_col)) if col is not None)
                notes.append(f'工作表「{sheet.title}」：讀 {cols}，{count} 座'
                             + (f'；{bad_id} 列的 ID 不是數字，改用橋名' if bad_id else ''))
    finally:
        book.close()
    if not found and plain:
        notes.append('沒有找到「二代系統ID」或「橋梁名稱」標題，改讀各工作表第一欄')
    out, seen = [], set()
    for item in (found or plain):
        key = item['id'] or item['name']
        if key not in seen:
            seen.add(key)
            out.append(item)
    if len(out) < len(found or plain):
        notes.append(f'重複的 {len(found or plain) - len(out)} 列只加一次')
    return out, notes


def write_import_template(path: str | Path) -> Path:
    """匯入範本：「橋梁清單」工作表（二代系統ID、橋梁名稱、備註）＋「格式說明」工作表。"""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    book = Workbook()
    sheet = book.active
    sheet.title = '橋梁清單'
    sheet.append(['二代系統ID', '橋梁名稱', '備註（程式不讀）'])
    sheet.append([92960, '王測試橋', '範例列，可刪除'])
    sheet.append([None, '只有橋名也可以', '沒有 ID 時用橋名查詢'])
    for cell in sheet[1]:
        cell.font = Font(bold=True)
        cell.fill = PatternFill('solid', fgColor='DDEBF7')
    for col, width in zip('ABC', (14, 24, 28)):
        sheet.column_dimensions[col].width = width
    sheet.column_dimensions['A'].number_format = '0'
    guide = book.create_sheet('格式說明')
    for line in IMPORT_GUIDE:
        guide.append([line])
        guide.cell(guide.max_row, 1).alignment = Alignment(wrap_text=True, vertical='top')
    guide['A1'].font = Font(bold=True, size=12)
    guide.column_dimensions['A'].width = 100
    path = Path(path)
    book.save(path)
    return path
