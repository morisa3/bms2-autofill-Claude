"""工作月報表的版面數值：字級、字型、欄寬、列高與邊界，依各縣市既有月報表。

欄寬由既有月報表的列印檔換算，同樣字級印出來的比例才會一致。"""
from __future__ import annotations

from dataclasses import dataclass

KAI, ROMAN = '標楷體', 'Times New Roman'


@dataclass(frozen=True)
class Style:
    widths: tuple                                          # A～L 欄寬
    progress_width: float
    remark_width: float
    head: int = 14                                         # 標題列、年月、地點
    title: int = 12                                        # 工程名稱
    term: int = 14                                         # 工程期限
    day: int = 14                                          # 日期
    people: int = 14                                       # 人數、時數、累計日曆天
    work: int = 12                                         # 主要工作項目
    side: tuple = (12, 12)                                 # 異常狀況、因應對策
    progress: int = 14
    remark: int = 12
    page_label: int = 10                                   # 本頁合計
    total_label: int = 12                                  # 彙計
    totals: int = 14
    note: int = 14
    bold: bool = False                                     # 工作月報表四字
    day_font: str = KAI
    number_font: str = KAI                                 # 人數、進度與合計
    top_rows: tuple = (28, 20, 20, 20, 20, 28)             # 第 1～6 列高
    row: float = 40                                        # 每日列高（內容多時自動加高）
    total_rows: tuple = (40, 40)
    note_rows: tuple = (20, 108)
    margins: tuple = (0.5, 0.5, 0.4, 0.4)                  # 左右上下（英吋）


STYLES = {
    '雲林': Style((5.4, 8.9, 8.7, 8.6, 8.7, 8.9, 13.7, 14.6, 15.6, 14.7, 12.3, 12.3), 12.3, 31.1, day=12, progress=12, totals=12,
                margins=(0.7, 0.7, 0.27, 0.4)),
    '苗栗': Style((5.3, 8.4, 8.3, 8.2, 8.3, 8.5, 13.1, 14, 14.9, 12.3, 11.8, 11.8), 11.8, 26.8, day_font=ROMAN,
                top_rows=(30,) * 6, row=37, total_rows=(30, 30), note_rows=(40, 60), margins=(0.24, 0.24, 0.2, 0.2)),
    '南投': Style((5.3, 7.2, 7.2, 8.5, 8.4, 7.6, 9.4, 12.2, 13.7, 14.2, 8.4, 8.4), 9.5, 36.5, term=10, side=(14, 14), bold=True,
                day_font=ROMAN, top_rows=(28, 20, 20, 30, 30, 20), row=25, total_rows=(25, 28), note_rows=(20, 102), margins=(0.39, 0.39, 0.47, 0.47)),
    '臺中': Style((11, 7.9, 9.3, 9.4, 9.5, 10.9, 10.7, 13.4, 20.7, 47.6, 14.2, 14.1), 14.2, 11, head=16, title=16, term=16, people=16, work=16,
                side=(14, 12), remark=14, page_label=14, total_label=14, note=16, bold=True, day_font=ROMAN, number_font=ROMAN,
                top_rows=(28, 28, 34, 34, 34, 21), total_rows=(30, 30), note_rows=(20, 158), margins=(0.16, 0.16, 0.55, 0.16)),
}


def style_of(profile: dict) -> Style:
    return STYLES.get(profile.get('county'), STYLES['雲林'])


def _chars(width: float, size: int) -> float:
    """這個欄寬一行放得下幾個中文字（預設字型每單位 7 像素、96 dpi）。"""
    return max(1.0, (width * 7 - 5) / (size * 4 / 3))


def _length(text: str) -> float:
    return sum(1 if ord(char) > 0x2E7F else 0.55 for char in text)


def row_height(style: Style, values: dict) -> float:
    """依當天內容最多行的欄位決定列高。"""
    best = style.row
    for name, width, size in (('work', sum(style.widths[6:10]), style.work), ('abnormal', style.widths[10], style.side[0]),
                              ('action', style.widths[11], style.side[1]), ('remark', style.remark_width, style.remark)):
        text = str(values.get(name) or '')
        if text:
            lines = sum(max(1, -int(-_length(part) // _chars(width, size))) for part in text.split('\n'))
            best = max(best, lines * size * 1.36 + 5)
    return min(409, best)
