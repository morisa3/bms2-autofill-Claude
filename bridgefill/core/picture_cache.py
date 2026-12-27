"""前期缺失照片暫存：workspace\\picture\\{縣市政府}\\{總表名稱}\\{表中鄉鎮市}\\[檢測日期]橋名-劣化照片\\{der_id}\\。

照片只是輸出前期缺失照片檔用的暫存，可隨時刪除（下次需要時再從網站唯讀下載）。
與 scan、temp 同樣依總表分類；超過保留天數沒有用到的照片自動清除，避免資料夾持續變大。
"""
from __future__ import annotations

import os
import shutil
import time
from pathlib import Path

PICTURE_FOLDER = 'picture'
MONTHLY_FOLDER = '工作月報護欄照片'
PHOTO_DIR_SUFFIX = '-劣化照片'
DEFAULT_KEEP_DAYS = 3
SETTING_KEY = 'picture_keep_days'


def picture_root(store_dir: str | Path) -> Path:
    """照片暫存根目錄：與 scan（store_dir）同層的 picture。"""
    return Path(store_dir).parent / PICTURE_FOLDER


def monthly_photo_root(store_dir: str | Path) -> Path:
    """工作月報護欄附件下載的照片。"""
    return picture_root(store_dir) / MONTHLY_FOLDER


def mirror_folder(store_dir: str | Path, scan_folder: str | Path) -> Path | None:
    """scan 內的分類資料夾（…\\{鄉鎮}\\pre-brigdedata）對應到 picture 內同樣分類的資料夾；不在 scan 底下回傳 None。"""
    from .storage import PRIOR_FOLDER, REPAIR_FOLDER
    try:
        rel = Path(scan_folder).resolve().relative_to(Path(store_dir).resolve())
    except ValueError:
        return None
    parts = [p for p in rel.parts if p not in (PRIOR_FOLDER, REPAIR_FOLDER)]
    return picture_root(store_dir).joinpath(*parts)


def migrate_scan_photos(store_dir: str | Path) -> int:
    """舊版放在 scan\\…\\pre-brigdedata 內的「*-劣化照片」資料夾搬到 picture（同分類）；回傳搬移的資料夾數。"""
    store = Path(store_dir)
    if not store.is_dir():
        return 0
    moved = 0
    for folder in sorted(store.rglob(f'*{PHOTO_DIR_SUFFIX}')):
        if not folder.is_dir():
            continue
        target_parent = mirror_folder(store, folder.parent)
        if target_parent is None:
            continue
        target = target_parent / folder.name
        try:
            if target.exists():
                _merge(folder, target)
            else:
                target_parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(folder), str(target))
            moved += 1
        except OSError:
            continue
    return moved


def _merge(src: Path, dst: Path) -> None:
    for item in list(src.iterdir()):
        target = dst / item.name
        if item.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            _merge(item, target)
        elif not target.exists():
            shutil.move(str(item), str(target))
    shutil.rmtree(src, ignore_errors=True)


def touch(path: str | Path) -> None:
    """照片被沿用時更新修改時間，常用的照片不會被自動清除。"""
    try:
        os.utime(path, None)
    except OSError:
        pass


def stats(root: str | Path) -> tuple[int, int]:
    """(照片數, 總位元組)。"""
    root = Path(root)
    count = size = 0
    if root.is_dir():
        for p in root.rglob('*'):
            if p.is_file():
                try:
                    size += p.stat().st_size
                    count += 1
                except OSError:
                    continue
    return count, size


def clean(root: str | Path, older_than_days: float | None = None, now: float | None = None) -> tuple[int, int]:
    """刪除照片暫存：older_than_days=None 全部刪除，否則只刪超過天數沒有更新的檔案；順手移除空資料夾。
    回傳 (刪除檔案數, 釋放位元組)。只動 picture 資料夾（或其中的月報護欄照片）內的東西。"""
    root = Path(root)
    ours = root.name == PICTURE_FOLDER or (root.name == MONTHLY_FOLDER and root.parent.name == PICTURE_FOLDER)
    if not root.is_dir() or not ours:
        return 0, 0
    limit = None if older_than_days is None else (now or time.time()) - float(older_than_days) * 86400
    removed = freed = 0
    for p in list(root.rglob('*')):
        if not p.is_file():
            continue
        try:
            st = p.stat()
            if limit is not None and st.st_mtime >= limit:
                continue
            p.unlink()
            removed += 1
            freed += st.st_size
        except OSError:
            continue
    for d in sorted((d for d in root.rglob('*') if d.is_dir()), key=lambda d: len(d.parts), reverse=True):
        try:
            d.rmdir()                       # 只會移除空資料夾
        except OSError:
            pass
    return removed, freed


def human_size(n: int) -> str:
    for unit in ('B', 'KB', 'MB', 'GB'):
        if n < 1024 or unit == 'GB':
            return f'{n:.0f} {unit}' if unit == 'B' else f'{n:.1f} {unit}'
        n /= 1024
    return f'{n:.1f} GB'
