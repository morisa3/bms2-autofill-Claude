"""版本號同步：把 bridgefill/version.py 的版本號寫進所有帶版本字串的檔案。

用法（在專案根目錄執行）：
    python tools/bump_version.py                       # 依 version.py 目前版本，同步其餘檔案
    python tools/bump_version.py 6.10.006.0 --type 修正 --note "**…**：…"
                                                       # 改版：寫入 version.py、同步檔案，並在版本紀錄最上方加一列
    python tools/bump_version.py --check               # 只檢查，不寫檔；有不一致就列出並回傳 1

同步的檔案：
- bridgefill/version.py               VERSION = 'x.y.zzz.0'
- packaging/version_info.txt          filevers／prodvers 元組、FileVersion／ProductVersion、OriginalFilename
- templates/docs/操作說明*.md          「適用版本：6.x.yyy.0 起」
- README.md                           標題「（vX.y）」與「版本紀錄（目前 `vX.y.zzz.0`）」
- templates/docs/版本紀錄.md           最上面一列的版本（只在改版且給了 --note 時新增；不會改既有列）
"""
import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION_RE = re.compile(r'^\d+\.\d+\.\d{3}\.0$')   # 7.0 起主版號不限 6


def _read(path):
    """原樣讀檔（保留 CRLF／LF，寫回時不改換行）。"""
    return path.read_bytes().decode('utf-8')


def current_version(root=ROOT):
    text = _read(root / 'bridgefill' / 'version.py')
    return re.search(r"^VERSION = '([^']+)'", text, re.M)[1]


def _parts(version):
    major, minor, fix, build = version.split('.')
    return int(major), int(minor), int(fix), int(build)


def _rules(version, root=ROOT):
    """（相對路徑, 正規式, 取代字串）；每條規則至少要比對到一次。"""
    a, b, c, d = _parts(version)
    numeric = f'{a}.{b}.{c}.{d}'                    # Windows 檔案內容用的數字版號：6.10.5.0
    rules = [
        ('bridgefill/version.py', r"^VERSION = '[^']*'", f"VERSION = '{version}'"),
        ('packaging/version_info.txt', r'filevers=\([^)]*\)', f'filevers=({a}, {b}, {c}, {d})'),
        ('packaging/version_info.txt', r'prodvers=\([^)]*\)', f'prodvers=({a}, {b}, {c}, {d})'),
        ('packaging/version_info.txt', r"StringStruct\('FileVersion', '[^']*'\)", f"StringStruct('FileVersion', '{numeric}')"),
        ('packaging/version_info.txt', r"StringStruct\('ProductVersion', '[^']*'\)", f"StringStruct('ProductVersion', '{numeric}')"),
        ('packaging/version_info.txt', r"(StringStruct\('OriginalFilename', '[^']*-v)[^']*(\.exe'\))", rf'\g<1>{version}\g<2>'),
        ('README.md', r'^(# .*（v)\d+\.\d+(）)', rf'\g<1>{a}.{b}\g<2>'),
        ('README.md', r'(版本紀錄（目前 `v)[^`]*(`）)', rf'\g<1>{version}\g<2>'),
    ]
    for guide in sorted((root / 'templates' / 'docs').glob('操作說明*.md')):
        rules.append((f'templates/docs/{guide.name}', r'(適用版本：)\d+\.\d+\.\d{3}\.0', rf'\g<1>{version}'))
    return rules


def sync(version, root=ROOT, write=True):
    """把各檔案的版本字串改成 version；回傳 [(檔案, 說明)] 不一致清單（write=False 時只檢查）。"""
    if not VERSION_RE.match(version):
        raise ValueError(f'版本號格式應為 6.x.yyy.0：{version}')
    problems, texts = [], {}
    for rel, pattern, repl in _rules(version, root):
        path = root / rel
        text = texts.get(rel)
        if text is None:
            text = _read(path)
        new, count = re.subn(pattern, repl, text, flags=re.M)
        if count == 0:
            problems.append((rel, f'找不到版本字串（{pattern}）'))
        elif new != text:
            problems.append((rel, '版本字串不是 ' + version))
        texts[rel] = new
    if write:
        for rel, text in texts.items():
            path = root / rel
            if _read(path) != text:
                path.write_bytes(text.encode('utf-8'))
    log = _read(root / 'templates' / 'docs' / '版本紀錄.md')
    top = re.search(r'^\| (\d+\.\d+\.\d{3}\.0) \|', log, re.M)
    if not top or top[1] != version:
        problems.append(('templates/docs/版本紀錄.md', f'最上面一列是 {top[1] if top else "（無）"}，不是 {version}'))
    return problems


def add_log_row(version, kind, note, root=ROOT):
    path = root / 'templates' / 'docs' / '版本紀錄.md'
    text = _read(path)
    header = re.search(r'^\|---\|---\|---\|\r?\n', text, re.M)
    if not header:
        raise ValueError('版本紀錄.md 找不到表格標題列')
    if re.search(rf'^\| {re.escape(version)} \|', text, re.M):
        return False
    newline = '\r\n' if header.group().endswith('\r\n') else '\n'
    row = f'| {version} | {kind} | {note.strip()} |{newline}'
    path.write_bytes((text[:header.end()] + row + text[header.end():]).encode('utf-8'))
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(description='同步各檔案的版本號')
    parser.add_argument('version', nargs='?', help='新版本號（6.x.yyy.0）；省略則沿用 version.py')
    parser.add_argument('--type', default='修正', help='版本紀錄的類型欄（修正／新增）')
    parser.add_argument('--note', help='版本紀錄的內容欄；給了才會新增一列')
    parser.add_argument('--check', action='store_true', help='只檢查，不寫檔')
    args = parser.parse_args(argv)
    version = args.version or current_version()
    if args.check:
        problems = sync(version, write=False)
    else:
        if args.note:
            add_log_row(version, args.type, args.note)
        problems = sync(version, write=True)
        problems = [p for p in problems if p[0] == 'templates/docs/版本紀錄.md' or '找不到' in p[1]]
    for rel, why in problems:
        print(f'[不一致] {rel}：{why}')
    if not problems:
        print(f'[OK] 所有檔案的版本號都是 {version}')
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
