"""③ 檢測員意見是否已寫入網站：比對草稿與網站內容（先前只看網站有沒有意見，改了沒送出也被當成完成）。"""
import re

from .fill import DONE

KEY = '檢測員意見'
MISSING = '③ 檢測員意見尚未寫入網站'
UNSENT = '③ 檢測員意見的草稿和網站內容不同，尚未寫入網站'


def _same(a, b):
    return re.sub(r'\s+', '', str(a or '')) == re.sub(r'\s+', '', str(b or ''))


def draft_differs(site, entry, draft):
    """有草稿，且和網站內容（掃描值、上次寫入值）都不同。entry：填寫紀錄的意見項目；draft：review.opinion。
    draft['same']：原本和網站相同的草稿，因新版用語轉換而重組後的文字，不算使用者修改。"""
    text = str((draft or {}).get('text') or '')
    if not text.strip() or _same(text, site):
        return False
    if (entry or {}).get('status') == DONE and _same(text, (entry.get('target') or {}).get(KEY)):
        return False
    return not (draft.get('same') and _same(text, draft['same']))


def opinion_left(site, entry, draft):
    """③ 還沒完成的原因；完成回傳空白。沒開過 ③（沒有草稿）而網站已有意見：算完成。"""
    if (entry or {}).get('status') != DONE and not str(site or '').strip():
        return MISSING
    return UNSENT if draft_differs(site, entry, draft) else ''
