"""共用的「可預期錯誤」分類，取代過寬的 except Exception。

原則：
- 網站讀取、檔案存取、網頁／試算表格式不符造成的錯誤 → 記錄並繼續（單筆失敗不中斷整批）。
- 程式本身的錯誤（NameError、ImportError、AssertionError、語法錯誤…）不在其中，會直接顯示出來，不再被吞掉。
"""
from __future__ import annotations

import traceback

# 讀取網站：FetchError／SessionExpiredError（RuntimeError 子類）、逾時與連線（OSError）
NETWORK_ERRORS = (RuntimeError, OSError)

# 解析網頁或資料格式不符：缺欄位（LookupError）、None.xxx（AttributeError）、型別或數值轉換失敗
PARSE_ERRORS = (ValueError, LookupError, AttributeError, TypeError, ArithmeticError)

# 套用規則表（Excel 內容可能有錯）：資料不符、規則邏輯錯誤、Excel 裡寫錯的正規表示式（re.error 直接繼承 Exception）
import re as _re
RULE_ERRORS = PARSE_ERRORS + (RuntimeError, _re.error)

# 讀取＋解析（掃描單列、讀基本資料等）
READ_ERRORS = NETWORK_ERRORS + PARSE_ERRORS

# 讀寫本機檔案（Excel、JSON、Word）：檔案被占用、格式錯誤、內容不符；
# 壞掉的 .xlsx 會丟 zipfile.BadZipFile 與 openpyxl 的 InvalidFileException（兩者都直接繼承 Exception）
from zipfile import BadZipFile

try:
    from openpyxl.utils.exceptions import InvalidFileException
except ImportError:                       # pragma: no cover - openpyxl 為必要套件
    class InvalidFileException(Exception):
        pass

FILE_ERRORS = (OSError, ValueError, LookupError, TypeError, AttributeError, RuntimeError, BadZipFile, InvalidFileException)

# 讀照片放進 Word：PIL 的過大圖片與 python-docx 的無法辨識圖片都直接繼承 Exception
_IMAGE_EXTRA = []
try:
    from PIL.Image import DecompressionBombError
    _IMAGE_EXTRA.append(DecompressionBombError)
except ImportError:                       # pragma: no cover
    pass
try:
    from docx.image.exceptions import UnrecognizedImageError
    _IMAGE_EXTRA.append(UnrecognizedImageError)
except ImportError:                       # pragma: no cover
    pass
IMAGE_ERRORS = FILE_ERRORS + tuple(_IMAGE_EXTRA)

# 批次作業的單筆防護：單座橋失敗記錄後繼續下一座（不含 KeyboardInterrupt／SystemExit）
BATCH_ITEM_ERRORS = (Exception,)


class BackgroundInterrupted(RuntimeError):
    """背景作業還沒完成，程式就關閉了（run_bg 的等待提早結束）：沒有結果可用，不可當成成功。"""

    normal_on_exit = True          # 關閉程式時的正常情形：全域錯誤處理不寫入錯誤紀錄


def brief_trace(error: BaseException, limit: int = 3) -> str:
    """錯誤的最後幾層呼叫位置（寫進紀錄方便追查，不印整段堆疊）。"""
    frames = traceback.extract_tb(error.__traceback__)[-limit:]
    where = ' ← '.join(f'{f.filename.rsplit("/", 1)[-1].rsplit(chr(92), 1)[-1]}:{f.lineno} {f.name}' for f in reversed(frames))
    return f'{type(error).__name__}: {error}' + (f'（{where}）' if where else '')
