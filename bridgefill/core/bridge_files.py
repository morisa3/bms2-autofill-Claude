"""同名橋的檔案歸屬，以及 Excel 的安全存檔與備份保留。

檔名平常是 {日期}-{橋名}-….json（或 {橋名}-….json）。同一個位置已有另一座同名橋（二代系統ID 不同）的檔案時，
改用 {日期}-{二代系統ID}-{橋名}-….json，兩座橋的掃描、核對、填寫與下橋路徑不會互相覆蓋。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import uuid
from datetime import datetime
from pathlib import Path

OWNER_KEY = '_二代系統ID'              # 內容沒有 ID 欄位的檔案（下橋路徑、自訂項目、照片安排）記錄屬於哪座橋
KEEP_BACKUPS = 30
_DATE = re.compile(r'^(\d{4}-\d{2}-\d{2}-)(.*)$')


def ident_of(value) -> str:
    return str(value if value is not None else '').strip()


def scan_inventory(data) -> str:
    """掃描檔的二代系統ID：缺失列的 inventory_id，沒有就看表頭；都沒有回傳空白。"""
    if not isinstance(data, dict):
        return ''
    rows = data.get('rows') if isinstance(data.get('rows'), list) else []
    for row in rows:
        found = ident_of((row.get('keys') or {}).get('inventory_id')) if isinstance(row, dict) else ''
        if found:
            return found
    header = data.get('header')
    return ident_of(header.get('二代系統ID')) if isinstance(header, dict) else ''


def owner_of(path) -> str:
    """檔案屬於哪座橋（二代系統ID）；讀不到或沒記錄回傳空白。"""
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return ''
    if not isinstance(data, dict):
        return ''
    return ident_of(data.get(OWNER_KEY) or data.get('inventory_id')) or scan_inventory(data)


def with_ident(path, inventory) -> Path:
    """檔名加上二代系統ID 的位置。"""
    path = Path(path)
    match = _DATE.match(path.name)
    head, rest = match.groups() if match else ('', path.name)
    return path.with_name(f'{head}{ident_of(inventory)}-{rest}')


def own_path(path, inventory) -> Path:
    """這座橋在這個位置的檔案（讀、寫都用這個）：已有加 ID 的檔案就用它；一般檔名屬於另一座橋時改用加 ID 的檔名。
    不知道 ID、或舊檔沒有記錄屬於誰時，沿用一般檔名。"""
    path, inventory = Path(path), ident_of(inventory)
    if not inventory:
        return path
    named = with_ident(path, inventory)
    if named.exists():
        return named
    if path.exists():
        owner = owner_of(path)
        if owner and owner != inventory:
            return named
    return path


def file_label(path, bridge, inventory) -> str:
    """依本期檔的檔名，核對、填寫、完成檔要用的橋名：檔名有加 ID 時同樣加上 ID。"""
    inventory = ident_of(inventory)
    match = _DATE.match(Path(path).name)
    return f'{inventory}-{bridge}' if inventory and match and match[2].startswith(f'{inventory}-') else bridge


def pick_prior(paths, inventory) -> tuple[Path | None, dict]:
    """同名的前期檔中屬於這座橋、日期最新的一份：ID 相符優先，沒有才用沒記錄 ID 的；記錄為別座橋的不用。"""
    inventory, spare = ident_of(inventory), (None, {})
    for path in sorted((Path(p) for p in paths), key=lambda p: p.name[:10], reverse=True):
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        found = scan_inventory(data)
        if not inventory or found == inventory:
            return path, data
        if not found and spare[0] is None:
            spare = path, data
    return spare


# ---------------------------------------------------------------- Excel 存檔與備份

def save_workbook(workbook, path) -> Path:
    """先完整寫到同資料夾的暫存檔再替換：存到一半斷電或當機，原本的檔案仍完整。檔案被 Excel 開著時丟出 PermissionError。"""
    path = Path(path)
    temporary = path.with_name(f'.{path.stem}.{uuid.uuid4().hex[:8]}.tmp')
    try:
        workbook.save(temporary)
        os.replace(temporary, path)
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
    return path


def backup_copy(path, backup_dir, keep: int = KEEP_BACKUPS) -> Path:
    """備份成 {檔名}-{年月日-時分秒}，同一個檔案只保留最近 keep 份（其他檔案、其他命名的備份不動）。"""
    path, folder = Path(path), Path(backup_dir)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f'{path.stem}-{datetime.now():%Y%m%d-%H%M%S}{path.suffix}'
    shutil.copy2(path, target)
    pattern = re.compile(re.escape(path.stem) + r'-\d{8}-\d{6}' + re.escape(path.suffix))
    for old in sorted((p for p in folder.iterdir() if pattern.fullmatch(p.name)), key=lambda p: p.name, reverse=True)[keep:]:
        try:
            old.unlink()
        except OSError:
            continue
    return target
