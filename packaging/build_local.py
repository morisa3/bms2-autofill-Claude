"""在自己的 Windows 電腦上封裝（雙擊 本地封裝.bat）；內容與 GitHub 的「建置 Windows 單一執行檔」相同，不用雲端額度。

用專用的 .venv-build 執行，不動平常開程式的 .venv。步驟：裝套件（版本沒變就略過）→ 可選核心測試 → PyInstaller →
自我測試（內嵌瀏覽器能啟動）→ 整理發佈資料夾 → 壓縮。完成後在 release\\。
只放 TEMPLATES 列出的檔案：templates\\sheets 裡自己的總表、金鑰、掃描資料都不會被包進去。
"""
from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = '公路橋梁填報助手'
PYINSTALLER = 'pyinstaller==6.22.3'
RULES = 'templates/rules/劣化說明與維修單價v3.xlsx'
SHEET = 'templates/sheets/預設標準總表-115年橋梁總表.xlsx'
# 發佈資料夾 templates 的內容（glob；依原路徑放）。雲端封裝 build-windows.yml 要一起改，tests/test_build_local.py 會比對
TEMPLATES = (
    RULES, SHEET,
    'templates/scripts/Code.gs', 'templates/scripts/RulesCode.gs', 'templates/scripts/ReviewCode.gs',
    'templates/scripts/橋梁劣化新規則管理表範本.xlsx',
    'templates/docs/版本紀錄.md', 'templates/docs/操作說明*.md', 'templates/docs/操作說明*.pdf', 'templates/docs/images/*',
    'templates/docs/Google試算表同步設定.md', 'templates/docs/規則表雲端同步設定.md', 'templates/docs/核對紀錄共用設定.md',
)
EMPTY_DIRS = ('user_data/keys', 'user_data/schedule')
BUNDLED = ((RULES, 'templates/rules'), ('bridgefill/ui/app_icon.png', 'bridgefill/ui'))
SLOW_TESTS = ('main_window', 'browser_behavior', 'filler', 'login_window', 'scan_window', 'dialog_smoke')   # 要開畫面的，用 完整測試.bat 跑
NEED_GB = 3


class BuildError(Exception):
    pass


def version():
    values = {}
    exec((ROOT / 'bridgefill' / 'version.py').read_text(encoding='utf-8'), values)
    return values['VERSION']


def run(args, what, **kwargs):
    if subprocess.run([str(a) for a in args], cwd=ROOT, **kwargs).returncode:
        raise BuildError(f'{what}失敗，請看上面的訊息。')


def install():
    """套件清單沒變就不重裝，沒有網路也能封裝。"""
    files = (ROOT / 'requirements.txt', ROOT / 'requirements-dev.txt')
    wanted = hashlib.sha256(b''.join(f.read_bytes() for f in files) + PYINSTALLER.encode()).hexdigest()
    stamp = Path(sys.prefix) / 'build-packages.txt'
    if stamp.is_file() and stamp.read_text() == wanted:
        print('套件沒有變動，略過安裝')
        return
    run([sys.executable, '-m', 'pip', 'install', '-q', '--disable-pip-version-check', '-r', files[1], PYINSTALLER], '安裝套件')
    stamp.write_text(wanted)


def core_tests():
    skip = [f'--ignore=tests/test_{name}.py' for name in SLOW_TESTS]
    run([sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider', *skip], '核心測試')


def clear(folder):
    """清掉上次的結果；只清 build、dist、release 底下。"""
    if not folder.exists():
        return
    if folder.resolve().parent not in {(ROOT / n).resolve() for n in ('build', 'dist', 'release')}:
        raise BuildError(f'不清除這個位置：{folder}')
    try:
        shutil.rmtree(folder)
    except OSError as error:
        raise BuildError(f'無法清除上次的 {folder}，請先關閉正在執行的「{APP}」與開著該資料夾的視窗。\n{error}') from error


def pyinstaller_args(name):
    data = [part for source, target in BUNDLED for part in ('--add-data', f'{ROOT / source}{os.pathsep}{target}')]
    return ['--noconfirm', '--clean', '--onedir', '--noupx', '--windowed', '--name', name,
            '--version-file', ROOT / 'packaging/version_info.txt', '--icon', ROOT / 'packaging/app.ico', '--paths', ROOT, *data,
            '--collect-submodules', 'bridgefill', '--collect-data', 'docx',
            '--distpath', ROOT / 'dist', '--workpath', ROOT / 'build', '--specpath', ROOT / 'build', ROOT / 'packaging/entry.py']


def self_test(built, name):
    exe = built / (name + ('.exe' if sys.platform == 'win32' else ''))
    try:
        code = subprocess.run([str(exe), '--self-test'], timeout=180).returncode
    except subprocess.TimeoutExpired:
        code = '超過 3 分鐘沒有結束'
    if code:
        log = built / 'user_data' / 'log' / '錯誤紀錄.txt'
        detail = log.read_text(encoding='utf-8', errors='replace')[-3000:] if log.is_file() else ''
        raise BuildError(f'自我測試失敗（{code}），這份不能發佈。\n{detail}')


def assemble(built, target, root=ROOT):
    """整理成發佈資料夾：執行檔＋_internal、指定的範本與文件、空的 user_data。"""
    shutil.copytree(built, target, ignore=lambda folder, names: [
        n for n in names if Path(folder) == Path(built) and n in ('user_data', 'workspace', 'output', 'templates')])
    for folder in EMPTY_DIRS:
        (target / folder).mkdir(parents=True)
    for pattern in TEMPLATES:
        found = sorted(p for p in root.glob(pattern) if p.is_file())
        if not found:
            raise BuildError(f'找不到要放進封裝的檔案：{pattern}')
        for source in found:
            place = target / source.relative_to(root)
            place.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, place)


def make_zip(folder):
    """最外層是「公路橋梁填報助手-v版本號」資料夾；空資料夾也保留。先寫暫存檔，完成才換成正式檔名。"""
    target = folder.with_name(folder.name + '.zip')
    part = target.with_suffix('.part')
    with zipfile.ZipFile(part, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as pack:
        for path in sorted(folder.rglob('*')):
            pack.write(path, path.relative_to(folder.parent))
    try:
        part.replace(target)
    except OSError as error:
        raise BuildError(f'無法覆蓋 {target.name}，請先關閉開著它的程式。\n{error}') from error
    return target


def changed_files():
    """提醒用：總表範本若被改過，可能含有真實資料。沒有 git 就不檢查。"""
    try:
        found = subprocess.run(['git', 'status', '--porcelain', '--', SHEET], cwd=ROOT, capture_output=True)
    except OSError:
        return False
    return found.returncode == 0 and bool(found.stdout.strip())


def build(tests=False, pack=True):
    begin, name = time.time(), f'{APP}-v{version()}'
    print(f'== 本地封裝 {name} ==')
    if shutil.disk_usage(ROOT).free < NEED_GB * 1024 ** 3:
        raise BuildError(f'磁碟空間不足，封裝需要約 {NEED_GB} GB。')
    if changed_files():
        raise BuildError(f'總表範本 {SHEET} 被修改過，可能含有真實資料，先不封裝。\n請還原這個檔案，或確認內容沒問題後先提交。')
    print('[1/5] 檢查套件（第一次要下載，會比較久）', flush=True)
    install()
    if tests:
        print('[2/5] 核心測試', flush=True)
        core_tests()
    else:
        print('[2/5] 略過測試')
    print('[3/5] 打包', flush=True)
    built, target = ROOT / 'dist' / name, ROOT / 'release' / name
    clear(built)
    clear(target)
    run([sys.executable, ROOT / 'packaging' / 'make_version_info.py'], '產生版本資訊')
    run([sys.executable, '-m', 'PyInstaller', '--log-level', 'WARN', *pyinstaller_args(name)], '打包')
    print('[4/5] 自我測試', flush=True)
    self_test(built, name)
    print('[5/5] 整理發佈檔案', flush=True)
    assemble(built, target)
    result = make_zip(target) if pack else target
    minutes = (time.time() - begin) / 60
    size = f'（{result.stat().st_size / 1_000_000:.0f} MB）' if result.is_file() else ''
    print(f'\n完成，花了 {minutes:.1f} 分鐘：\n{result}{size}')
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description='本地封裝')
    parser.add_argument('--tests', action='store_true', help='打包前先跑核心測試')
    parser.add_argument('--no-zip', action='store_true', help='只產生資料夾，不壓縮')
    options = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding='utf-8', errors='replace')
    os.environ['PYTHONUTF8'] = '1'
    try:
        result = build(options.tests, not options.no_zip)
    except BuildError as error:
        print(f'\n封裝沒有完成：{error}')
        return 1
    if sys.platform == 'win32':
        os.startfile(result.parent)                    # 打開 release 資料夾
    return 0


if __name__ == '__main__':
    sys.exit(main())
