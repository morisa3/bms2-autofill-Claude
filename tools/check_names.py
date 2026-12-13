"""找出模組用到、但沒有定義也沒有 import 的名稱（拆檔後檢查用；不需安裝 pyflakes）。

用法：python tools/check_names.py 檔案或資料夾 ...
"""
from __future__ import annotations

import ast
import builtins
import sys
from pathlib import Path

BUILTINS = set(dir(builtins)) | {'__file__', '__name__', '__doc__', '__spec__', '__package__', '__builtins__'}


def bound_names(tree):
    names = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(n.name)
        elif isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)):
            names.add(n.id)
        elif isinstance(n, ast.arg):
            names.add(n.arg)
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            for a in n.names:
                names.add((a.asname or a.name).split('.')[0])
        elif isinstance(n, ast.ExceptHandler) and n.name:
            names.add(n.name)
        elif isinstance(n, (ast.Global, ast.Nonlocal)):
            names.update(n.names)
        elif isinstance(n, ast.MatchAs) and n.name:
            names.add(n.name)
    return names


def undefined(path: Path):
    tree = ast.parse(path.read_text(encoding='utf-8'))
    bound = bound_names(tree) | BUILTINS
    out = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id not in bound:
            out.append((n.lineno, n.id))
    return sorted(set(out))


def main(args):
    paths = []
    for a in args:
        p = Path(a)
        paths += sorted(p.rglob('*.py')) if p.is_dir() else [p]
    bad = 0
    for p in paths:
        for line, name in undefined(p):
            print(f'{p}:{line}: 未定義 {name}')
            bad += 1
    print(f'檢查 {len(paths)} 個檔案，{bad} 個未定義名稱')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
