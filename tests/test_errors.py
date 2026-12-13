"""錯誤分類：可預期錯誤記錄後繼續；程式錯誤不再被 except Exception 吞掉。"""
import re
import zipfile
from pathlib import Path

from bridgefill.core import errors

ROOT = Path(__file__).resolve().parents[1] / 'bridgefill'
# 刻意保留的寬攔截（需附理由）：檔名 → 允許數量
ALLOWED_BROAD = {'crash_guard.py': 1}


def test_no_new_broad_except():
    found = {}
    for path in ROOT.rglob('*.py'):
        text = path.read_text(encoding='utf-8')
        n = len(re.findall(r'^\s*except\s+Exception\b', text, flags=re.M)) + len(re.findall(r'^\s*except\s*:', text, flags=re.M))
        if n:
            found[path.name] = n
    assert found == ALLOWED_BROAD, f'請改用 bridgefill.core.errors 的錯誤分類：{found}'


def test_groups_cover_expected_and_skip_bugs():
    assert issubclass(zipfile.BadZipFile, errors.FILE_ERRORS)          # 壞掉的 xlsx
    assert issubclass(FileNotFoundError, errors.FILE_ERRORS)
    assert issubclass(KeyError, errors.READ_ERRORS)
    for bug in (NameError, ImportError, AssertionError, SyntaxError):
        assert not issubclass(bug, errors.READ_ERRORS + errors.FILE_ERRORS)


def test_brief_trace_names_location():
    try:
        {}['x']
    except KeyError as error:
        text = errors.brief_trace(error)
    assert text.startswith("KeyError: 'x'") and 'test_errors.py' in text
