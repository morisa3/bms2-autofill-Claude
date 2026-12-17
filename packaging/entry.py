"""單一執行檔的進入點（PyInstaller）。

- 第一次執行：把內附的規則表複製到執行檔旁的 data\\（規則表會自動新增規則，必須放在可寫入的位置）。
- 啟動失敗：錯誤寫到執行檔旁的 log\\錯誤紀錄.txt，並跳出視窗說明（不會無聲閃退）。
- --self-test：只確認內嵌瀏覽器能啟動並載入頁面（建置時自動測試用），成功回傳 0。
"""
import faulthandler
import os
import shutil
import sys
import threading
import traceback
from datetime import datetime
from pathlib import Path

_CRASH_LOG_HANDLE = None
_PREV_QT_HANDLER = None


def app_dir():
    return Path(sys.executable).resolve().parent if getattr(sys, 'frozen', False) else Path(__file__).resolve().parents[1]


def write_error(text, filename='錯誤紀錄.txt'):
    folder = app_dir() / 'user_data' / 'log'
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with open(folder / filename, 'a', encoding='utf-8') as handle:
            handle.write(f'\n===== {datetime.now():%Y-%m-%d %H:%M:%S} =====\n{text}\n')
    except OSError:
        pass
    return folder / filename


def install_crash_handlers():
    """掛載全層級錯誤與 C/C++ 底層崩潰黑盒子（faulthandler + 背景執行緒 + unraisable）。"""
    global _CRASH_LOG_HANDLE
    folder = app_dir() / 'user_data' / 'log'
    try:
        folder.mkdir(parents=True, exist_ok=True)
        crash_path = folder / '崩潰紀錄.txt'
        if _CRASH_LOG_HANDLE is None:
            _CRASH_LOG_HANDLE = open(crash_path, 'a', encoding='utf-8', buffering=1)
        faulthandler.enable(file=_CRASH_LOG_HANDLE, all_threads=True)
    except Exception:
        pass

    def thread_hook(args):
        if args.exc_type is SystemExit:
            return
        detail = ''.join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback))
        tname = getattr(args.thread, 'name', 'unknown')
        write_error(f'[背景執行緒 {tname} 未捕捉例外]\n{detail}')

    def unraisable_hook(args):
        detail = ''.join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback))
        write_error(f'[Unraisable 例外：{getattr(args, "err_msg", "")} ({args.object!r})]\n{detail}')

    threading.excepthook = thread_hook
    sys.unraisablehook = unraisable_hook


def install_qt_crash_handler():
    """記錄 Qt Critical / Fatal 訊息至崩潰紀錄.txt，避免 QtWebEngine / Shiboken 致命錯誤無聲閃退。"""
    global _PREV_QT_HANDLER
    try:
        from PySide6.QtCore import QtMsgType, qInstallMessageHandler
    except Exception:
        return

    def qt_handler(mode, context, message):
        if mode in (QtMsgType.QtCriticalMsg, QtMsgType.QtFatalMsg):
            loc = f'{context.file}:{context.line}' if context and context.file else ''
            write_error(f'[Qt {mode.name}] {loc}\n{message}', filename='崩潰紀錄.txt')
        if _PREV_QT_HANDLER is not None:
            try:
                _PREV_QT_HANDLER(mode, context, message)
            except Exception:
                pass

    _PREV_QT_HANDLER = qInstallMessageHandler(qt_handler)


def show_error(text):
    path = write_error(text)
    message = f'程式啟動發生錯誤，詳細內容已寫入：\n{path}\n\n請把這個檔案傳給維護人員。\n\n{text[-1500:]}'
    try:
        from PySide6.QtWidgets import QApplication, QMessageBox
        app = QApplication.instance() or QApplication(sys.argv[:1])
        QMessageBox.critical(None, '公路橋梁填報助手', message)
    except Exception:
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, message, '公路橋梁填報助手', 0x10)
        except Exception:
            pass


def install_data():
    """先自動無痛遷移舊版散落資料夾至四大分區，再將內附規則表複製到 templates\\rules\\（已存在不覆蓋）。"""
    try:
        from bridgefill.core.local_files import ensure_directories, migrate_legacy_layout
        migrate_legacy_layout(app_dir())
        ensure_directories(app_dir())
    except Exception:
        pass
    meipass = Path(getattr(sys, '_MEIPASS', app_dir()))
    bundled = meipass / 'templates' / 'rules'
    if not bundled.is_dir():
        bundled = meipass / 'data'
    target = app_dir() / 'templates' / 'rules'
    target.mkdir(parents=True, exist_ok=True)
    if bundled.resolve() == target.resolve() or not bundled.is_dir():
        return
    for source in bundled.glob('*'):
        if source.is_file() and not (target / source.name).exists():
            shutil.copy2(source, target / source.name)


def self_test():
    """建置後自動測試：內嵌瀏覽器能啟動、載入頁面，且主視窗能建立。"""
    from PySide6.QtCore import QTimer, QUrl
    from PySide6.QtWebEngineWidgets import QWebEngineView      # 必須在建立 QApplication 之前匯入
    from PySide6.QtWidgets import QApplication
    import bridgefill.ui.main_window  # noqa: F401  確認所有模組都已打包
    app = QApplication.instance() or QApplication(sys.argv[:1])
    from bridgefill.ui.app_icon import apply_app_icon
    if not apply_app_icon(app):                                 # 程式圖示沒打包進去：建置失敗，免得發佈沒有圖示的版本
        print('self-test failed: app icon missing', flush=True)
        return 1
    view = QWebEngineView()
    result = {'ok': False}

    def finished(ok):
        result['ok'] = ok
        app.quit()
    view.loadFinished.connect(finished)
    QTimer.singleShot(0, lambda: view.setHtml('<html><body>self-test</body></html>', QUrl('about:blank')))
    QTimer.singleShot(60000, app.quit)
    app.exec()
    print('self-test', 'ok' if result['ok'] else 'failed', flush=True)
    return 0 if result['ok'] else 1


def main():
    install_crash_handlers()
    def hook(kind, value, trace):
        if getattr(kind, 'normal_on_exit', False):     # 關閉程式時中斷背景作業：正常情形，不記為錯誤
            return
        write_error(''.join(traceback.format_exception(kind, value, trace)))
        sys.__excepthook__(kind, value, trace)
    sys.excepthook = hook                      # 執行中未處理的錯誤也記錄下來
    if not getattr(sys, 'frozen', False) and str(app_dir()) not in sys.path:
        sys.path.insert(0, str(app_dir()))      # 直接以 python packaging/entry.py 執行時
    if '--self-test' in sys.argv:              # 建置測試：不跳視窗（無人可按），錯誤印出並回傳失敗
        try:
            return self_test()
        except BaseException:
            text = traceback.format_exc()
            write_error(text)
            print(text, flush=True)
            return 1
    try:
        install_data()
        os.chdir(app_dir())
        install_qt_crash_handler()
        from bridgefill.ui.main_window import main as run
        return run([a for a in sys.argv[1:] if a != '--self-test'])
    except SystemExit:
        raise
    except ModuleNotFoundError as error:         # 原始碼版：Python 環境沒有裝好套件（多半是第一次安裝失敗或 Python 版本不對）
        show_error(traceback.format_exc() + missing_package_help(error))
        return 1
    except BaseException:
        show_error(traceback.format_exc())
        return 1


def missing_package_help(error):
    version = '.'.join(map(str, sys.version_info[:3]))
    return (f'\n\n【原始碼版缺少套件 {error.name}】目前使用的 Python 是 {version}（{sys.executable}）。\n'
            '請改雙擊「填報助手.bat」，畫面會顯示套件安裝的錯誤訊息。\n'
            '常見原因：Python 不是 3.12（例如 3.13／3.14 沒有對應的套件版本），或第一次安裝時網路中斷。\n'
            '處理方式：安裝 Python 3.12（勾選 Add to PATH）→ 刪除程式資料夾內的「.venv」資料夾 → 再雙擊「填報助手.bat」重新建立。\n'
            '不想安裝 Python 的話，請改用封裝好的 exe。')


if __name__ == '__main__':
    sys.exit(main())
