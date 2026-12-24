"""程式健康檢查：拆檔後沒有未定義名稱；檔案不再長回千行以上。"""
import ast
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


def test_single_shot_closures_are_bound():
    """singleShot 用 lambda／區域函式時要傳入 self：視窗關閉後才不會再執行（方法本身 Qt 會自動取消）。"""
    loose = []
    for path in (ROOT / 'bridgefill').rglob('*.py'):
        for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
            if isinstance(node, ast.Call) and getattr(node.func, 'attr', '') == 'singleShot' and len(node.args) == 2 \
                    and not isinstance(node.args[1], ast.Attribute):
                loose.append(f'{path.name}:{node.lineno}')
    assert loose == []
