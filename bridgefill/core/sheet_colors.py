"""總表「橋梁名稱」儲存格的底色：歷史紀錄用與 Google 試算表相同的顏色標示每座橋的填寫進度。

總表回傳實際底色時直接採用（同事手動改的顏色也一致）；舊版 Code.gs 沒有回傳、或本機 Excel 沒有填色時，
依 Code.gs computeBridgeNameColor 的同一套規則判斷。"""
import re

from .bridge_list import key as header_key
from .list_fields import CORE_ONLY_FILL, CUSTOM_ONLY_FILL, DONE_FILL, MAIN_DONE_FILL, PATH_ONLY_FILL
from .progress_tracker import is_non_water_bridge
from .scheduler import has_meaningful_value

EXEMPT_COLOR = '#f4cccc'
BLANK_HEIGHT = re.compile(r'[=_：:]\s*[_＿]+\s*m?|【.*】', re.IGNORECASE)      # 還沒填的淨高範本文字


def hex_color(value) -> str:
    """'FF93C47D'、'#93C47D' → '#93c47d'；空白、白色與看不懂的 → ''。"""
    text = str(value or '').strip().lstrip('#').lower()
    text = text[2:] if len(text) == 8 else text
    return f'#{text}' if re.fullmatch(r'[0-9a-f]{6}', text) and text not in ('ffffff', '000000') else ''


DONE, MAIN, CORE, PATH, CUSTOM = (hex_color(c) for c in (DONE_FILL, MAIN_DONE_FILL, CORE_ONLY_FILL, PATH_ONLY_FILL, CUSTOM_ONLY_FILL))
MEANING = {
    DONE: '飽滿綠：下橋路徑、新增劣化＆淨高、橋名牌＆限重牌都已填', MAIN: '淺薄荷綠：只缺橋名牌／限重牌',
    CORE: '淺藍：新增劣化＆淨高已填，缺下橋路徑', PATH: '亮黃：只填了下橋路徑',
    CUSTOM: '淺灰：只填了橋名牌／限重牌', EXEMPT_COLOR: '淡紅：免檢／異動'}
TEXT = {DONE: '#14532d', MAIN: '#1b5e20', CORE: '#0b5394', PATH: '#7f6000', CUSTOM: '#475569', EXEMPT_COLOR: '#9f1239'}


def name_color(bridge) -> str:
    """總表一座橋（load_list_bridges 的一筆）→ 橋名底色 '#rrggbb'；沒有底色回傳空白。免檢由呼叫端處理。"""
    actual = bridge.get('name_bg')
    if actual is not None:                             # None：總表沒有提供（舊版 Code.gs、本機 Excel 沒有填色）
        return hex_color(actual)
    has_path = bool(str(bridge.get('access_path') or '').strip())
    new2 = bridge.get('new2')
    has_new = (has_meaningful_value(new2) or '無新增劣化' in str(new2 or '')           # 「本期無新增劣化」也算已填 or bool(bridge.get('done_date'))
               or '新增劣化' in str(bridge.get('done_reason') or ''))
    height = str(bridge.get('height_now') or '').strip()
    has_height = is_non_water_bridge(bridge.get('name') or '', bridge.get('crossover') or '') or (
        has_meaningful_value(height) and not BLANK_HEIGHT.search(height))
    if has_new and has_height:
        if not has_path:
            return CORE
        return DONE if _custom_filled(bridge.get('row_values')) else MAIN
    if has_path:
        return PATH
    return CUSTOM if _custom_filled(bridge.get('row_values')) else ''


def _custom_filled(values) -> bool:
    """橋名牌與限重牌兩欄都有填。"""
    filled = [header_key(k) for k, v in (values or {}).items() if str(v or '').strip()]
    return all(any(word in k for k in filled) for word in ('橋名牌', '限重牌'))
