"""程式健康檢查：拆檔後沒有未定義名稱；檔案不再長回千行以上。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import check_names  # noqa: E402

MAX_LINES = 1000
# 暫時例外（附原因）：目前沒有
OVERSIZE_ALLOWED = set()


def test_no_undefined_names():
    problems = [(str(p), line, name) for p in (ROOT / 'bridgefill').rglob('*.py')
                for line, name in check_names.undefined(p)]
    assert problems == []


def test_no_file_over_limit():
    big = {p.name: n for p in (ROOT / 'bridgefill').rglob('*.py')
           if (n := len(p.read_text(encoding='utf-8').splitlines())) > MAX_LINES}
    assert set(big) <= OVERSIZE_ALLOWED, f'超過 {MAX_LINES} 行，請拆檔：{big}'
