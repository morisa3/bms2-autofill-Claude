"""刪除模組頂層沒用到的 import（拆檔後清理用）。保留 __future__ 與標了 noqa 的行。

用法：python tools/prune_imports.py 檔案 ...
"""
from __future__ import annotations

import ast
import sys
import textwrap
from pathlib import Path


def used_names(tree):
    names = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Name):
            names.add(n.id)
        elif isinstance(n, ast.Attribute):
            root = n
            while isinstance(root, ast.Attribute):
                root = root.value
            if isinstance(root, ast.Name):
                names.add(root.id)
    # 字串型別註記（from __future__ import annotations）裡的名稱
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value.isidentifier():
            names.add(n.value)
    return names


def render(node, keep):
    names = ', '.join(f'{a.name} as {a.asname}' if a.asname else a.name for a in keep)
    if isinstance(node, ast.Import):
        return f'import {names}\n'
    mod = '.' * node.level + (node.module or '')
    line = f'from {mod} import {names}'
    if len(line) <= 120:
        return line + '\n'
    body = textwrap.fill(names, width=112, initial_indent='    ', subsequent_indent='    ')
    return f'from {mod} import (\n{body},\n)\n'


def prune(path: Path):
    raw = path.read_bytes().decode('utf-8')
    nl = '\r\n' if '\r\n' in raw else '\n'
    text = raw.replace('\r\n', '\n')
    lines = text.splitlines(keepends=True)
    tree = ast.parse(text)
    used = used_names(tree)
    edits = []
    header_end = next((n.lineno for n in tree.body if not isinstance(n, (ast.Import, ast.ImportFrom, ast.Expr))), 10 ** 9)
    for node in tree.body:
        if not isinstance(node, (ast.Import, ast.ImportFrom)):
            continue
        if node.lineno > header_end:          # 檔案中後段的 import 多半是刻意的轉出／避免循環，不動
            continue
        if isinstance(node, ast.ImportFrom) and node.module == '__future__':
            continue
        src = ''.join(lines[node.lineno - 1:node.end_lineno])
        if 'noqa' in src:
            continue
        keep = [a for a in node.names if (a.asname or a.name).split('.')[0] in used]
        if len(keep) == len(node.names):
            continue
        edits.append((node.lineno - 1, node.end_lineno, render(node, keep) if keep else ''))
    for start, end, new in reversed(edits):
        lines[start:end] = [new] if new else []
    out = ''.join(lines)
    while '\n\n\n\n' in out:
        out = out.replace('\n\n\n\n', '\n\n\n')
    compile(out, str(path), 'exec')
    path.write_bytes(out.replace('\n', nl).encode('utf-8'))
    print(f'{path.name}: {len(text.splitlines())} → {len(out.splitlines())} 行')


if __name__ == '__main__':
    for a in sys.argv[1:]:
        prune(Path(a))
