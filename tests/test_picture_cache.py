"""照片暫存 workspace\\picture：分類對應、舊版照片搬移、依天數清除。"""
import os
import time
from pathlib import Path

from bridgefill.core import picture_cache as pc


def _write(path: Path, data=b'jpg', age_days=0.0):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    if age_days:
        t = time.time() - age_days * 86400
        os.utime(path, (t, t))
    return path


def test_mirror_folder_keeps_county_book_township(tmp_path):
    store = tmp_path / 'workspace' / 'scan'
    scan_folder = store / '雲林縣政府' / '115年總表' / '13.莿桐' / 'pre-brigdedata'
    scan_folder.mkdir(parents=True)
    assert pc.picture_root(store) == tmp_path / 'workspace' / 'picture'
    assert pc.mirror_folder(store, scan_folder) == tmp_path / 'workspace' / 'picture' / '雲林縣政府' / '115年總表' / '13.莿桐'
    assert pc.mirror_folder(store, tmp_path / 'elsewhere') is None


def test_migrate_moves_old_photo_folders_out_of_scan(tmp_path):
    store = tmp_path / 'workspace' / 'scan'
    base = store / '雲林縣政府' / '總表' / '13.莿桐' / 'pre-brigdedata'
    _write(base / '2025-05-01-測試橋-前期.json', b'{}')
    _write(base / '[2025-05-01]測試橋-劣化照片' / '55' / 'a.jpg')
    assert pc.migrate_scan_photos(store) == 1
    assert not (base / '[2025-05-01]測試橋-劣化照片').exists()
    assert (base / '2025-05-01-測試橋-前期.json').is_file()              # 前期檔不動
    moved = tmp_path / 'workspace' / 'picture' / '雲林縣政府' / '總表' / '13.莿桐' / '[2025-05-01]測試橋-劣化照片' / '55' / 'a.jpg'
    assert moved.read_bytes() == b'jpg'
    assert pc.migrate_scan_photos(store) == 0                           # 冪等


def test_clean_by_age_and_all(tmp_path):
    root = tmp_path / 'picture'
    old = _write(root / 'A' / 'old.jpg', b'x' * 10, age_days=5)
    new = _write(root / 'B' / 'new.jpg', b'y' * 20, age_days=1)
    assert pc.stats(root) == (2, 30)
    assert pc.clean(root, older_than_days=3) == (1, 10)
    assert not old.exists() and new.exists()
    assert not (root / 'A').exists()                                    # 空資料夾一併移除
    pc.touch(new)
    assert pc.clean(root) == (1, 20)
    assert pc.stats(root) == (0, 0)
    assert root.is_dir()                                                # 根目錄保留


def test_clean_refuses_other_folders(tmp_path):
    other = tmp_path / 'scan'
    keep = _write(other / 'a.jpg', age_days=30)
    assert pc.clean(other) == (0, 0)
    assert keep.exists()


def test_human_size():
    assert pc.human_size(500) == '500 B'
    assert pc.human_size(2048) == '2.0 KB'
    assert pc.human_size(5 * 1024 * 1024) == '5.0 MB'
