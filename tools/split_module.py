"""把模組頂層的一組函式／類別／常數原封不動搬到新模組（拆千行巨檔用，行為不變）。

用法：
    python tools/split_module.py 原檔.py 新模組名 "說明" 名稱1 名稱2 ...

做法：
- 新模組沿用原檔的 import 區塊，另外從原檔匯入被搬程式碼用到的原檔頂層名稱（之後用 prune_imports.py 清掉沒用到的 import）；
- 原檔留下 __getattr__ 轉接：`from 原檔 import 被搬名稱` 的舊寫法照常可用，而且不會循環 import；
- 原檔剩下的程式碼若還直接用到被搬的名稱，會停止並列出（避免執行時找不到名稱）。
"""
from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from split_class import import_block, module_level_names  # noqa: E402

HOOK = '''

# ── 已拆到其他模組的名稱：舊的 from {mod} import … 寫法照常可用（延後載入，不循環 import） ──
_MOVED_TO = {{{entries}}}


def __getattr__(name):
    if name in _MOVED_TO:
        from importlib import import_module
        return getattr(import_module(f'.{{_MOVED_TO[name]}}', __package__), name)
    raise AttributeError(f'module {{__name__!r}} has no attribute {{name!r}}')
'''


def top_name(node):
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return {node.name}
    if isinstance(node, (ast.Assign, ast.AnnAssign)):
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        return {n.id for t in targets for n in ast.walk(t) if isinstance(n, ast.Name)}
    return set()


def names_used(nodes):
    return {n.id for node in nodes for n in ast.walk(node) if isinstance(n, ast.Name)} | {
        n.value for node in nodes for n in ast.walk(node)
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value.isidentifier()}


def main(argv):
    src_path, new_mod, doc, *wanted = argv
    src_path = Path(src_path)
    raw = src_path.read_bytes().decode('utf-8')
    nl = '\r\n' if '\r\n' in raw else '\n'
    text = raw.replace('\r\n', '\n')
    lines = text.splitlines(keepends=True)
    tree = ast.parse(text)
    moved = [n for n in tree.body if top_name(n) & set(wanted)]
    found = set().union(*(top_name(n) for n in moved)) if moved else set()
    if set(wanted) - found:
        sys.exit(f'找不到：{sorted(set(wanted) - found)}')
    kept = [n for n in tree.body if n not in moved]
    still = sorted(names_used(kept) & found)
    if still:
        sys.exit(f'原檔剩下的程式碼仍直接用到被搬的名稱，請一起搬或改寫：{still}')
    local = module_level_names(tree) - found
    need = sorted(names_used(moved) & local)
    spans = []
    for node in moved:
        start = min([node.lineno] + [d.lineno for d in getattr(node, 'decorator_list', [])]) - 1
        while start > 0 and lines[start - 1].strip().startswith('#'):
            start -= 1
        spans.append((start, node.end_lineno))
    spans.sort()
    body = []
    for start, end in spans:
        chunk = lines[start:end]
        while chunk and not chunk[-1].strip():
            chunk.pop()
        body.append(''.join(chunk))
    future = 'from __future__ import annotations\n\n' if 'from __future__ import annotations' in text else ''
    imports = [b for b in import_block(lines, tree) if '__future__' not in b]
    orig_mod = src_path.stem
    local_import = ''
    if need:
        local_import = f'from .{orig_mod} import (  # noqa: F401（原模組的共用函式與常數）\n' + ''.join(
            f'    {n},\n' for n in need) + ')\n'
    new_text = (f'"""{doc}\n\n（由 {src_path.name} 拆出；舊的 from .{orig_mod} import … 寫法照常可用。）\n"""\n'
                f'{future}' + ''.join(imports) + local_import + '\n\n' + '\n\n\n'.join(body) + '\n')
    new_path = src_path.with_name(f'{new_mod}.py')
    if new_path.exists():
        sys.exit(f'{new_path} 已存在')
    for start, end in reversed(spans):
        del lines[start:end]
        while start < len(lines) and start > 0 and not lines[start - 1].strip() and not lines[start].strip():
            del lines[start]
    out = ''.join(lines).rstrip('\n') + '\n'
    entries = ', '.join(f"'{n}': '{new_mod}'" for n in sorted(found))
    if '_MOVED_TO = {' in out:                       # 已有轉接表：加入新名稱
        out = re.sub(r'_MOVED_TO = \{', '_MOVED_TO = {' + entries + ', ', out, count=1)
    else:
        out += HOOK.format(mod=orig_mod, entries=entries)
    compile(out, str(src_path), 'exec')
    compile(new_text, str(new_path), 'exec')
    src_path.write_bytes(out.replace('\n', nl).encode('utf-8'))
    new_path.write_bytes(new_text.replace('\n', nl).encode('utf-8'))
    print(f'{src_path.name}: {len(text.splitlines())} → {len(out.splitlines())} 行；'
          f'{new_path.name}: {len(new_text.splitlines())} 行；搬移 {sorted(found)}')


if __name__ == '__main__':
    main(sys.argv[1:])
