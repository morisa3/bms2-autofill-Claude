"""把大類別的一組方法原封不動搬到新模組的父類別（拆千行巨檔用，行為不變）。

用法：
    python tools/split_class.py 原檔.py 類別名 新模組名 新父類別名 "說明" 方法1 方法2 ...

做法：
- 新模組沿用原檔的 import 區塊（未用到的 import 由 ruff/人工之後清理）；
- 原類別改為繼承新父類別（放在原本的父類別最前面），方法名稱與呼叫方式都不變；
- 被搬的方法若用到原檔「模組層級」自己定義的函式／常數，會停止並列出，避免循環 import。
"""
from __future__ import annotations

import ast
import builtins
import sys
from pathlib import Path


def module_level_names(tree):
    names = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                for n in ast.walk(t):
                    if isinstance(n, ast.Name):
                        names.add(n.id)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
    return names


def import_block(src_lines, tree):
    """原檔所有頂層 import（含 try/except 包住的），照原文字。"""
    out = []
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)) or (
                isinstance(node, ast.Try) and all(isinstance(b, (ast.Import, ast.ImportFrom)) for b in node.body)):
            out.append(''.join(src_lines[node.lineno - 1:node.end_lineno]))
    return out


def main(argv):
    src_path, cls_name, new_mod, new_cls, doc, *methods = argv
    src_path = Path(src_path)
    raw = src_path.read_bytes().decode('utf-8')
    nl = '\r\n' if '\r\n' in raw else '\n'
    text = raw.replace('\r\n', '\n')
    lines = text.splitlines(keepends=True)
    tree = ast.parse(text)
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == cls_name)
    funcs = {n.name: n for n in cls.body if isinstance(n, ast.FunctionDef)}
    missing = [m for m in methods if m not in funcs]
    if missing:
        sys.exit(f'找不到方法：{missing}')
    local = module_level_names(tree) - {cls_name}
    used = set()
    for m in methods:
        for n in ast.walk(funcs[m]):
            if isinstance(n, ast.Name) and n.id in local:
                used.add(n.id)
    if used:
        sys.exit(f'被搬的方法用到原檔模組層級名稱（會循環 import），請先處理：{sorted(used)}')
    risky = []
    for m in methods:
        nested_cls = {id(x) for c in ast.walk(funcs[m]) if isinstance(c, ast.ClassDef) for x in ast.walk(c)}
        for n in ast.walk(funcs[m]):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == 'super' \
                    and id(n) not in nested_cls:        # 方法內自訂小類別的 super() 不受影響
                risky.append(f'{m} 用到 super()')
            if isinstance(n, ast.Attribute) and n.attr.startswith('__') and not n.attr.endswith('__'):
                risky.append(f'{m} 用到私有名稱 {n.attr}（換類別會改名）')
    if risky:
        sys.exit('不能直接搬：' + '；'.join(sorted(set(risky))))
    # 方法區段（含前面的裝飾器與緊鄰註解）
    spans = []
    for m in methods:
        f = funcs[m]
        start = min([f.lineno] + [d.lineno for d in f.decorator_list]) - 1
        while start > 0 and lines[start - 1].strip().startswith('#'):
            start -= 1
        spans.append((start, f.end_lineno))
    spans.sort()
    body = []
    for start, end in spans:
        chunk = lines[start:end]
        while chunk and not chunk[-1].strip():
            chunk.pop()
        body.append(''.join(chunk))
    future = 'from __future__ import annotations\n\n' if 'from __future__ import annotations' in text else ''
    imports = [b for b in import_block(lines, tree) if '__future__' not in b]
    new_text = (f'"""{doc}\n\n（由 {src_path.name} 拆出；{cls_name} 繼承本類別，方法名稱與用法不變。）\n"""\n'
                f'{future}' + ''.join(imports) + f'\n\nclass {new_cls}:\n' + '\n'.join(body) + '\n')
    new_path = src_path.with_name(f'{new_mod}.py')
    if new_path.exists():
        sys.exit(f'{new_path} 已存在')
    # 從原檔刪除（由後往前），並讓原類別繼承新父類別
    for start, end in reversed(spans):
        del lines[start:end]
        while start < len(lines) and start > 0 and not lines[start - 1].strip() and not lines[start].strip():
            del lines[start]
    out = ''.join(lines)
    header = lines[cls.lineno - 1]
    if f'class {cls_name}(' in header:
        new_header = header.replace(f'class {cls_name}(', f'class {cls_name}({new_cls}, ', 1)
    else:
        new_header = header.replace(f'class {cls_name}:', f'class {cls_name}({new_cls}):', 1)
    out = out.replace(header, new_header, 1)
    # 加 import：放在第一個相對 import 之前
    first_rel = out.find('\nfrom .')
    out = out[:first_rel + 1] + f'from .{new_mod} import {new_cls}\n' + out[first_rel + 1:]
    compile(out, str(src_path), 'exec')
    compile(new_text, str(new_path), 'exec')
    src_path.write_bytes(out.replace('\n', nl).encode('utf-8'))
    new_path.write_bytes(new_text.replace('\n', nl).encode('utf-8'))
    print(f'{src_path.name}: {len(text.splitlines())} → {len(out.splitlines())} 行；{new_path.name}: {len(new_text.splitlines())} 行')


if __name__ == '__main__':
    main(sys.argv[1:])
