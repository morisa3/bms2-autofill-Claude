"""全層級錯誤與 C/C++ 底層崩潰黑盒子紀錄（faulthandler + 背景執行緒例外 + unraisable + Qt Fatal/Critical）。"""
import faulthandler
import sys
import threading
import traceback
from datetime import datetime
from pathlib import Path

_CRASH_LOG_HANDLE = None
_PREV_QT_HANDLER = None


def log_dir(base_dir=None):
    if base_dir is not None:
        return Path(base_dir) / 'user_data' / 'log'
    root = Path(sys.executable).resolve().parent if getattr(sys, 'frozen', False) else Path(__file__).resolve().parents[2]
    return root / 'user_data' / 'log'


def write_log(text, filename='錯誤紀錄.txt', base_dir=None):
    folder = log_dir(base_dir)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with open(folder / filename, 'a', encoding='utf-8') as handle:
            handle.write(f'\n===== {datetime.now():%Y-%m-%d %H:%M:%S} =====\n{text}\n')
    except OSError:
        pass
    return folder / filename


def install_crash_handlers(base_dir=None):
    """掛載 faulthandler（記錄 C/C++ 記憶體違規 0xC0000005／SIGABRT）與背景執行緒／unraisable 例外。"""
    global _CRASH_LOG_HANDLE
    folder = log_dir(base_dir)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        crash_path = folder / '崩潰紀錄.txt'
        if _CRASH_LOG_HANDLE is None or _CRASH_LOG_HANDLE.closed:
            _CRASH_LOG_HANDLE = open(crash_path, 'a', encoding='utf-8', buffering=1)
        faulthandler.enable(file=_CRASH_LOG_HANDLE, all_threads=True)
    except (OSError, ValueError, RuntimeError, AttributeError):
        pass

    def thread_hook(args):
        if args.exc_type is SystemExit:
            return
        detail = ''.join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback))
        tname = getattr(args.thread, 'name', 'unknown')
        write_log(f'[背景執行緒 {tname} 未捕捉例外]\n{detail}', base_dir=base_dir)

    def unraisable_hook(args):
        detail = ''.join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback))
        write_log(f'[Unraisable 例外：{getattr(args, "err_msg", "")} ({args.object!r})]\n{detail}', base_dir=base_dir)

    threading.excepthook = thread_hook
    sys.unraisablehook = unraisable_hook


def install_qt_crash_handler(base_dir=None):
    """記錄 Qt Critical / Fatal 訊息至崩潰紀錄.txt，避免 QtWebEngine / Shiboken 致命錯誤無聲閃退。"""
    global _PREV_QT_HANDLER
    try:
        from PySide6.QtCore import QtMsgType, qInstallMessageHandler
    except ImportError:
        return

    def qt_handler(mode, context, message):
        if mode in (QtMsgType.QtCriticalMsg, QtMsgType.QtFatalMsg):
            loc = f'{context.file}:{context.line}' if context and context.file else ''
            write_log(f'[Qt {mode.name}] {loc}\n{message}', filename='崩潰紀錄.txt', base_dir=base_dir)
        if _PREV_QT_HANDLER is not None:
            try:
                _PREV_QT_HANDLER(mode, context, message)
            except Exception:      # 刻意保留：Qt 訊息回呼內不可丟出例外，否則整個程式中止
                pass

    _PREV_QT_HANDLER = qInstallMessageHandler(qt_handler)
