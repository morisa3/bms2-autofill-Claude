"""批次、監看、排程掃描會暫時換掉「目前處理的總表與鄉鎮」：做完還原成畫面上開著的那座橋，之後的核對與完成檔才會存回原本的位置。"""
from contextlib import contextmanager
from types import SimpleNamespace

STATE = ('list_sheet', '_sheet_book', 'agency', 'place')


@contextmanager
def keep_open_bridge(win):
    """離開時還原；已改開新的橋時把 state.loaded 設成 True，就不還原。"""
    before, state = {name: getattr(win, name, None) for name in STATE}, SimpleNamespace(loaded=False)
    try:
        yield state
    finally:
        if not state.loaded:
            for name, value in before.items():
                setattr(win, name, value if value is not None or name == '_sheet_book' else '')
