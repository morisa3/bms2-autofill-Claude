"""從文字（帳號標籤、資料夾路徑、管理機關）判斷縣市（不依賴 Qt）。"""
from pathlib import PureWindowsPath

COUNTIES = ('基隆市', '臺北市', '新北市', '桃園市', '新竹市', '新竹縣', '苗栗縣', '臺中市', '彰化縣', '南投縣', '雲林縣',
            '嘉義市', '嘉義縣', '臺南市', '高雄市', '屏東縣', '宜蘭縣', '花蓮縣', '臺東縣', '澎湖縣', '金門縣', '連江縣')
_BASES = [c[:2] for c in COUNTIES]
_SHORT = {c[:2]: c for c in COUNTIES if _BASES.count(c[:2]) == 1}      # 新竹、嘉義有縣也有市：只寫兩個字時不猜


def county_in(text) -> str:
    """文字裡唯一的縣市；沒有、超過一個或分不出縣市時回傳空白。"""
    text = str(text or '').replace('台', '臺')
    found = {c for c in COUNTIES if c in text} or {c for short, c in _SHORT.items() if short in text}
    return found.pop() if len(found) == 1 else ''


def county_of_path(path) -> str:
    """資料夾路徑的縣市：從最裡面一層往外找，第一個判斷得出來的為準。"""
    text = str(path or '').replace('/', '\\')
    return next((c for part in reversed(PureWindowsPath(text).parts) if (c := county_in(part))), '')
