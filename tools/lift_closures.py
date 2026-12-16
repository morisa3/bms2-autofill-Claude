"""把巨型方法裡的內部函式（closure）原封不動搬成新模組父類別的方法（拆巨型對話框函式用，行為不變）。

用法：
    python tools/lift_closures.py 原檔.py 類別名 外層方法 新模組名 新父類別名 "說明" 內部函式1 內部函式2 ...
    （內部函式寫 --all：搬外層方法第一層所有可搬的內部函式，跳過不能搬的並列出原因）

做法：
- 內部函式本體一字不改搬到新父類別，成為方法 `_外層方法_內部函式`；
  它用到的外層變數（widgets、其他內部函式等）改成同名的關鍵字參數；
  外層方法裡的 `from … import …` 名稱改在新方法內重新 import（照樣延後載入）。
- 原位置留下同名、同參數（含預設值、裝飾器）的轉接函式：呼叫時才讀取外層變數，
  所以「先定義、後指定」的變數、Qt signal 連接、遞迴呼叫都跟原本一樣。
- 用到 nonlocal／global、super()、原檔模組層級名稱，或本體與 def 同一行者不搬。
- 搬完逐一比對新舊本體的 AST（忽略行號），不一致就停止、不寫檔。
"""
from __future__ import annotations

import ast
import re
import symtable
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from split_class import import_block, module_level_names  # noqa: E402

MAX_LINE = 120


def find_table(table, name, kind='function'):
    hits = [c for c in table.get_children() if c.get_name() == name and c.get_type() == kind]
    if len(hits) != 1:
        sys.exit(f'找不到或有多個 {kind} {name}（{len(hits)} 個）')
    return hits[0]


def outer_bindings(fn):
    """外層方法本身（不含更深的 def／lambda）綁定的名稱：(import 綁定 {name: 敘述}, 其他綁定 set)。"""
    imports, others = {}, set()
    for a in fn.args.posonlyargs + fn.args.args + fn.args.kwonlyargs:
        others.add(a.arg)
    for a in (fn.args.vararg, fn.args.kwarg):
        if a:
            others.add(a.arg)

    def walk(node):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                others.add(child.name)
                continue
            if isinstance(child, ast.Lambda):
                continue
            if isinstance(child, ast.Import):
                for al in child.names:
                    imports.setdefault(al.asname or al.name.split('.')[0], []).append((None, al.name, al.asname))
            elif isinstance(child, ast.ImportFrom):
                mod = '.' * child.level + (child.module or '')
                for al in child.names:
                    imports.setdefault(al.asname or al.name, []).append((mod, al.name, al.asname))
            elif isinstance(child, ast.Name) and isinstance(child.ctx, (ast.Store, ast.Del)):
                others.add(child.id)
            elif isinstance(child, ast.ExceptHandler) and child.name:
                others.add(child.name)
            walk(child)
    walk(fn)
    return imports, others


def render_imports(items):
    """[(module|None, name, asname)] → 依模組合併的 import 敘述。"""
    out, groups = [], {}
    for mod, name, asname in items:
        part = name + (f' as {asname}' if asname else '')
        if mod is None:
            out.append(f'import {part}')
        else:
            groups.setdefault(mod, []).append(part)
    for mod, parts in groups.items():
        line = f'from {mod} import {", ".join(parts)}'
        if len(line) + 8 > MAX_LINE:
            line = f'from {mod} import (\n' + ''.join(f'            {p},\n' for p in parts) + '        )'
        out.append(line)
    return out


def prune_outer_imports(text, cls_name, outer_name):
    """外層方法裡的區域 import，搬走後不再用到的名稱刪掉（整句都沒用就整句刪）。"""
    lines = text.splitlines(keepends=True)
    tree = ast.parse(text)
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == cls_name)
    outer = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == outer_name)
    used = {n.id for n in ast.walk(outer) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}
    used |= {n.value.id for n in ast.walk(outer) if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name)}
    stmts = [n for n in ast.walk(outer) if isinstance(n, (ast.Import, ast.ImportFrom))]
    for st in sorted(stmts, key=lambda n: -n.lineno):
        keep = [al for al in st.names if (al.asname or al.name.split('.')[0]) in used]
        if len(keep) == len(st.names):
            continue
        indent = ' ' * st.col_offset
        if keep:
            st.names = keep
            mod = '.' * st.level + (st.module or '') if isinstance(st, ast.ImportFrom) else None
            items = [(mod, al.name, al.asname) for al in keep]
            new = ''.join(indent + ln.replace('\n            ', '\n' + indent + '    ').replace('\n        )', '\n' + indent + ')') + '\n'
                          for ln in render_imports(items))
        else:
            new = ''
        lines[st.lineno - 1:st.end_lineno] = [new]
    return ''.join(lines)


def arg_names(args):
    pos = [a.arg for a in args.posonlyargs + args.args]
    kwo = [a.arg for a in args.kwonlyargs]
    return pos, args.vararg.arg if args.vararg else None, kwo, args.kwarg.arg if args.kwarg else None


def strip_pos(tree):
    for n in ast.walk(tree):
        for attr in ('lineno', 'col_offset', 'end_lineno', 'end_col_offset'):
            if hasattr(n, attr):
                setattr(n, attr, 0)
    return ast.dump(tree)


def main(argv):
    src_path, cls_name, outer_name, new_mod, new_cls, doc, *wanted = argv
    src_path = Path(src_path)
    raw = src_path.read_bytes().decode('utf-8')
    nl = '\r\n' if '\r\n' in raw else '\n'
    text = raw.replace('\r\n', '\n')
    lines = text.splitlines(keepends=True)
    tree = ast.parse(text)
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == cls_name)
    outer = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == outer_name)
    st_outer = find_table(find_table(symtable.symtable(text, str(src_path), 'exec'), cls_name, 'class'), outer_name)
    self_name = (outer.args.posonlyargs + outer.args.args)[0].arg
    imports, others = outer_bindings(outer)
    mod_names = module_level_names(tree) - {cls_name}
    closures = {n.name: n for n in outer.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    dup = [n.name for n in outer.body if isinstance(n, ast.FunctionDef)]
    names = [n for n in closures if dup.count(n) == 1] if wanted == ['--all'] else wanted
    pkg_text = '\n'.join(p.read_text(encoding='utf-8') for p in src_path.parent.parent.rglob('*.py'))

    plans, skipped = [], []
    for name in names:
        fn = closures.get(name)
        if fn is None:
            sys.exit(f'{outer_name} 第一層沒有內部函式 {name}')
        why = []
        if dup.count(name) != 1:
            why.append('同名內部函式不只一個')
        if fn.body[0].lineno == fn.lineno:
            why.append('本體與 def 同一行')
        for n in ast.walk(fn):
            if isinstance(n, (ast.Nonlocal, ast.Global)):
                why.append('用到 nonlocal／global')
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == 'super':
                why.append('用到 super()')
            if isinstance(n, ast.Name) and n.id in mod_names:
                why.append(f'用到原檔模組層級名稱 {n.id}')
            if isinstance(n, ast.Attribute) and n.attr.startswith('__') and not n.attr.endswith('__'):
                why.append(f'用到私有名稱 {n.attr}')
        meth = f'_{outer_name.lstrip("_")}_{name}'
        if re.search(rf'\bdef {re.escape(meth)}\b', pkg_text):
            why.append(f'方法名稱 {meth} 已存在')
        st_fn = find_table(st_outer, name)
        frees = sorted(set(st_fn.get_frees()) - {self_name})
        if '__class__' in frees:
            why.append('用到 __class__')
        if why:
            skipped.append((name, sorted(set(why))))
            continue
        re_import = [f for f in frees if f in imports and f not in others]
        passed = [f for f in frees if f not in re_import]
        plans.append((fn, meth, re_import, passed))
    if not plans:
        sys.exit('沒有可搬的內部函式：' + '；'.join(f'{n}（{"、".join(w)}）' for n, w in skipped))

    methods, edits = [], []
    for fn, meth, re_import, passed in plans:
        col = fn.col_offset
        body_start = fn.body[0].lineno - 1
        if isinstance(fn.body[0], ast.Expr) and isinstance(getattr(fn.body[0], 'value', None), ast.Constant) \
                and isinstance(fn.body[0].value.value, str):
            doc_stmt = True
        else:
            doc_stmt = False
        # 標頭（含裝飾器）：def 行到本體前一個非空、非註解行
        dec_start = min([fn.lineno] + [d.lineno for d in fn.decorator_list]) - 1
        hdr_end = body_start
        while hdr_end > fn.lineno and (not lines[hdr_end - 1].strip() or lines[hdr_end - 1].strip().startswith('#')):
            hdr_end -= 1
        header = ''.join(lines[dec_start:hdr_end])
        pre_body = ''.join(lines[hdr_end:body_start])          # 標頭與本體之間的註解
        body = lines[body_start:fn.end_lineno]
        shift = (col + 4) - 8
        out_body = []
        for ln in body:
            lead = len(ln) - len(ln.lstrip(' '))
            out_body.append(ln[min(shift, lead):] if ln.strip() else ln.lstrip(' '))
        pos, var, kwo, kwa = arg_names(fn.args)
        sig = [self_name] + pos + ([f'*{var}'] if var else (['*'] if kwo or passed else [])) + kwo + passed \
            + ([f'**{kwa}'] if kwa else [])
        head = f'    def {meth}({", ".join(sig)}):\n'
        if len(head) > MAX_LINE:
            head = f'    def {meth}(\n' + ''.join(f'        {s},\n' for s in sig) + '    ):\n'
        inner = ''
        if doc_stmt:
            ds = fn.body[0]
            inner += ''.join(out_body[:ds.end_lineno - ds.lineno + 1])
            out_body = out_body[ds.end_lineno - ds.lineno + 1:]
        inner += ''.join(f'        {s}\n' for s in render_imports([imports[n_][0] for n_ in re_import]))
        cm = ''.join(' ' * 8 + c.lstrip(' ') for c in pre_body.splitlines(keepends=True))
        methods.append(head + inner + cm + ''.join(out_body).rstrip('\n') + '\n')
        call_args = pos + ([f'*{var}'] if var else []) + [f'{k}={k}' for k in kwo + passed] + ([f'**{kwa}'] if kwa else [])
        ind = ' ' * (col + 4)
        call = f'{ind}return {self_name}.{meth}({", ".join(call_args)})\n'
        if len(call) > MAX_LINE:
            call = f'{ind}return {self_name}.{meth}(\n' + ''.join(f'{ind}    {a},\n' for a in call_args) + f'{ind})\n'
        edits.append((dec_start, fn.end_lineno, header + call, fn, meth))

    future = 'from __future__ import annotations\n\n' if 'from __future__ import annotations' in text else ''
    imps = [b for b in import_block(lines, tree) if '__future__' not in b]
    new_text = (f'"""{doc}\n\n（由 {src_path.name} 的 {cls_name}.{outer_name} 拆出：內部函式搬成方法，'
                f'原位置留同名轉接函式，行為不變。）\n"""\n{future}' + ''.join(imps)
                + f'\n\nclass {new_cls}:\n' + '\n'.join(methods))
    for start, end, repl, _fn, _m in reversed(edits):
        lines[start:end] = [repl]
    out = ''.join(lines)
    header_line = next(ln for ln in out.splitlines(keepends=True) if ln.startswith(f'class {cls_name}'))
    if f'class {cls_name}(' in header_line:
        new_header = header_line.replace(f'class {cls_name}(', f'class {cls_name}({new_cls}, ', 1)
    else:
        new_header = header_line.replace(f'class {cls_name}:', f'class {cls_name}({new_cls}):', 1)
    out = out.replace(header_line, new_header, 1)
    first_rel = out.find('\nfrom .')
    out = out[:first_rel + 1] + f'from .{new_mod} import {new_cls}\n' + out[first_rel + 1:]

    # 驗證：新方法本體（去掉補上的 import）與原內部函式本體 AST 完全相同
    new_tree = ast.parse(new_text)
    new_cls_node = next(n for n in new_tree.body if isinstance(n, ast.ClassDef))
    got = {n.name: n for n in new_cls_node.body if isinstance(n, ast.FunctionDef)}
    for _s, _e, _r, fn, meth in edits:
        n_imp = len(got[meth].body) - len(fn.body)
        body_new = got[meth].body[:]
        if n_imp:
            idx = 1 if isinstance(fn.body[0], ast.Expr) and isinstance(getattr(fn.body[0], 'value', None), ast.Constant) else 0
            body_new = body_new[:idx] + body_new[idx + n_imp:]
        if strip_pos(ast.Module(body=body_new, type_ignores=[])) != strip_pos(ast.Module(body=fn.body, type_ignores=[])):
            sys.exit(f'{fn.name} 搬移後本體不一致，停止（未寫檔）')
    out = prune_outer_imports(out, cls_name, outer_name)
    compile(out, str(src_path), 'exec')
    new_path = src_path.with_name(f'{new_mod}.py')
    if new_path.exists():
        sys.exit(f'{new_path} 已存在')
    src_path.write_bytes(out.replace('\n', nl).encode('utf-8'))
    new_path.write_bytes(new_text.replace('\n', nl).encode('utf-8'))
    print(f'{src_path.name}: {len(text.splitlines())} → {len(out.splitlines())} 行；{new_path.name}: '
          f'{len(new_text.splitlines())} 行；搬移 {[m for *_x, m in edits]}')
    for n, w in skipped:
        print(f'  略過 {n}：{"、".join(w)}')


if __name__ == '__main__':
    main(sys.argv[1:])
