"""把巨型方法裡連續的幾段敘述原封不動搬成新模組父類別的方法（拆巨型版面建構函式用，行為不變）。

用法：
    python tools/extract_blocks.py 原檔.py 類別名 方法名 新模組名 新父類別名 "說明" 起行-迄行:新方法名 ...

做法：
- 每一段必須是該方法第一層、首尾對齊敘述邊界的連續行（段內的註解一起搬）；
- 段內讀到、在方法其他地方綁定的區域變數改成參數傳入；
- 段內綁定、方法其他地方會讀到的區域變數由新方法 return，原位置以同名變數接回；
- 段內有 return／yield／跳出段外迴圈的 break／continue、del 區域變數、nonlocal／global，
  或段內的 lambda／內部函式讀到「段外之後還會重新綁定」的變數（延遲綁定會不同）時，不搬；
- 搬完比對新方法本體與原段落的 AST（忽略行號），不一致就停止、不寫檔。
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from split_class import import_block, module_level_names  # noqa: E402
from lift_closures import MAX_LINE, strip_pos  # noqa: E402

SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)


def own_nodes(node):
    """node 底下、不進入更深 def／lambda／class 的所有節點（comprehension 照常進入）。"""
    for child in ast.iter_child_nodes(node):
        yield child
        if not isinstance(child, SCOPES):
            yield from own_nodes(child)


def bound_names(stmts):
    """這些敘述在本層綁定的名稱（含 def／class 名、import、except as、for／with 目標、walrus）。"""
    out = set()
    for st in stmts:
        for n in [st, *own_nodes(st)]:
            if isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)):
                out.add(n.id)
            elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                out.add(n.name)
            elif isinstance(n, (ast.Import, ast.ImportFrom)):
                out |= {al.asname or al.name.split('.')[0] for al in n.names}
            elif isinstance(n, ast.ExceptHandler) and n.name:
                out.add(n.name)
    return out


def comp_locals(node):
    out = set()
    for n in ast.walk(node):
        if isinstance(n, ast.comprehension):
            out |= {x.id for x in ast.walk(n.target) if isinstance(x, ast.Name)}
    return out


def loaded_names(stmts):
    """本層讀到的名稱，與更深 scope（lambda／def）讀到的名稱（粗估：扣掉該 scope 自己的參數與綁定）。"""
    direct, nested = set(), set()
    for st in stmts:
        for n in [st, *own_nodes(st)]:
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load):
                direct.add(n.id)
            if isinstance(n, SCOPES):
                own = set()
                if not isinstance(n, ast.ClassDef):
                    a = n.args
                    own |= {x.arg for x in a.posonlyargs + a.args + a.kwonlyargs}
                    own |= {x.arg for x in (a.vararg, a.kwarg) if x}
                body = n.body if isinstance(n.body, list) else [n.body]
                own |= bound_names(body) | comp_locals(n)
                for m in ast.walk(n):
                    if isinstance(m, ast.Name) and isinstance(m.ctx, ast.Load) and m.id not in own:
                        nested.add(m.id)
    return direct, nested


def bad_flow(stmts):
    why = []

    def visit(node, in_loop):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, SCOPES):
                continue
            if isinstance(child, (ast.Return, ast.Yield, ast.YieldFrom, ast.Await)):
                why.append(f'第 {child.lineno} 行有 {type(child).__name__}')
            if isinstance(child, (ast.Break, ast.Continue)) and not in_loop:
                why.append(f'第 {child.lineno} 行跳出段外迴圈')
            if isinstance(child, (ast.Nonlocal, ast.Global)):
                why.append(f'第 {child.lineno} 行 nonlocal／global')
            if isinstance(child, ast.Delete):
                why.append(f'第 {child.lineno} 行 del')
            loop = in_loop or isinstance(child, (ast.For, ast.While, ast.AsyncFor))
            visit(child, loop)
    for st in stmts:
        if isinstance(st, (ast.Return, ast.Break, ast.Continue, ast.Delete, ast.Nonlocal, ast.Global)):
            why.append(f'第 {st.lineno} 行 {type(st).__name__}')
        visit(st, isinstance(st, (ast.For, ast.While, ast.AsyncFor)))
    return why


def main(argv):
    src_path, cls_name, meth_name, new_mod, new_cls, doc, *specs = argv
    src_path = Path(src_path)
    raw = src_path.read_bytes().decode('utf-8')
    nl = '\r\n' if '\r\n' in raw else '\n'
    text = raw.replace('\r\n', '\n')
    lines = text.splitlines(keepends=True)
    tree = ast.parse(text)
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == cls_name)
    fn = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == meth_name)
    self_name = (fn.args.posonlyargs + fn.args.args)[0].arg
    params = {a.arg for a in fn.args.posonlyargs + fn.args.args + fn.args.kwonlyargs}
    params |= {a.arg for a in (fn.args.vararg, fn.args.kwarg) if a}
    mod_names = module_level_names(tree) - {cls_name}
    pkg_text = '\n'.join(p.read_text(encoding='utf-8') for p in src_path.parent.parent.rglob('*.py'))
    body = fn.body
    if isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], 'value', None), ast.Constant):
        body = body[1:]

    plans, errors = [], []
    for spec in specs:
        rng, new_name = spec.split(':')
        a, b = (int(x) for x in rng.split('-'))
        block = [s for s in body if s.lineno >= a and s.end_lineno <= b]
        cross = [s for s in body if (s.lineno < a <= s.end_lineno) or (s.lineno <= b < s.end_lineno)]
        if not block or cross:
            errors.append(f'{spec}：段落沒有對齊第一層敘述邊界')
            continue
        idx0, idx1 = body.index(block[0]), body.index(block[-1])
        before, after = body[:idx0], body[idx1 + 1:]
        why = bad_flow(block)
        bound_in = bound_names(block)
        direct, nested = loaded_names(block)
        outside_bound = bound_names(before + after) | params
        outside_direct, outside_nested = loaded_names(before + after)
        used_mod = sorted((direct | nested) & mod_names - (bound_in | outside_bound))
        if used_mod:
            why.append(f'用到原檔模組層級名稱 {used_mod}')
        late = sorted(nested & bound_names(after))
        if late:
            why.append(f'段內 lambda／內部函式讀到段後會重新綁定的變數 {late}')
        if any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == 'super'
               for st in block for n in ast.walk(st)):
            why.append('用到 super()')
        meth = f'_{meth_name.lstrip("_")}_{new_name}' if not new_name.startswith('_') else new_name
        if f'def {meth}(' in pkg_text:
            why.append(f'方法名稱 {meth} 已存在')
        if why:
            errors.append(f'{spec}：' + '；'.join(why))
            continue
        inputs = sorted(((direct | nested) & outside_bound) - {self_name})
        outputs = sorted(bound_in & (outside_direct | outside_nested) - {self_name})
        start = a - 1
        end = block[-1].end_lineno
        plans.append((start, end, block, meth, inputs, outputs))
    if errors:
        sys.exit('不能搬：\n  ' + '\n  '.join(errors))

    methods = []
    for start, end, block, meth, inputs, outputs in plans:
        col = block[0].col_offset
        shift = col - 8
        seg = lines[start:end]
        out_body = [ln[min(shift, len(ln) - len(ln.lstrip(' '))):] if ln.strip() else ln.lstrip(' ') for ln in seg]
        while out_body and not out_body[-1].strip():
            out_body.pop()
        sig = [self_name] + inputs
        head = f'    def {meth}({", ".join(sig)}):\n'
        if len(head) > MAX_LINE:
            head = f'    def {meth}(\n' + ''.join(f'        {s},\n' for s in sig) + '    ):\n'
        ret = ''
        if outputs:
            ret = f'        return {", ".join(outputs)}\n'
            if len(ret) > MAX_LINE:
                ret = '        return (\n' + ''.join(f'            {o},\n' for o in outputs) + '        )\n'
        methods.append(head + ''.join(out_body) + ret)

    for start, end, block, meth, inputs, outputs in reversed(plans):
        ind = ' ' * block[0].col_offset
        call = f'{self_name}.{meth}({", ".join(inputs)})'
        if len(ind) + len(call) > MAX_LINE:
            call = f'{self_name}.{meth}(\n' + ''.join(f'{ind}    {x},\n' for x in inputs) + f'{ind})'
        if outputs:
            lhs = ', '.join(outputs) + (',' if len(outputs) == 1 else '')
            stmt = f'{ind}{lhs} = {call}\n'
            if len(stmt) > MAX_LINE and '\n' not in call:
                stmt = f'{ind}(\n' + ''.join(f'{ind}    {o},\n' for o in outputs) + f'{ind}) = {call}\n'
        else:
            stmt = f'{ind}{call}\n'
        lines[start:end] = [stmt]

    future = 'from __future__ import annotations\n\n' if 'from __future__ import annotations' in text else ''
    imps = [b for b in import_block(lines, tree) if '__future__' not in b]
    new_text = (f'"""{doc}\n\n（由 {src_path.name} 的 {cls_name}.{meth_name} 拆出：連續段落搬成方法，'
                f'原位置改為呼叫，行為不變。）\n"""\n{future}' + ''.join(imps)
                + f'\n\nclass {new_cls}:\n' + '\n'.join(methods))
    out = ''.join(lines)
    header_line = next(ln for ln in out.splitlines(keepends=True) if ln.startswith(f'class {cls_name}'))
    if f'class {cls_name}(' in header_line:
        new_header = header_line.replace(f'class {cls_name}(', f'class {cls_name}({new_cls}, ', 1)
    else:
        new_header = header_line.replace(f'class {cls_name}:', f'class {cls_name}({new_cls}):', 1)
    out = out.replace(header_line, new_header, 1)
    first_rel = out.find('\nfrom .')
    out = out[:first_rel + 1] + f'from .{new_mod} import {new_cls}\n' + out[first_rel + 1:]

    got = {n.name: n for n in next(n for n in ast.parse(new_text).body if isinstance(n, ast.ClassDef)).body}
    for _s, _e, block, meth, _i, outputs in plans:
        nb = got[meth].body[:-1] if outputs else got[meth].body
        if strip_pos(ast.Module(body=nb, type_ignores=[])) != strip_pos(ast.Module(body=block, type_ignores=[])):
            sys.exit(f'{meth} 搬移後本體不一致，停止（未寫檔）')
    compile(out, str(src_path), 'exec')
    new_path = src_path.with_name(f'{new_mod}.py')
    if new_path.exists():
        sys.exit(f'{new_path} 已存在')
    src_path.write_bytes(out.replace('\n', nl).encode('utf-8'))
    new_path.write_bytes(new_text.replace('\n', nl).encode('utf-8'))
    print(f'{src_path.name}: {len(text.splitlines())} → {len(out.splitlines())} 行；{new_path.name}: '
          f'{len(new_text.splitlines())} 行')
    for _s, _e, _b, meth, inputs, outputs in plans:
        print(f'  {meth}({", ".join(inputs)}) → {", ".join(outputs) or "—"}')


if __name__ == '__main__':
    main(sys.argv[1:])
