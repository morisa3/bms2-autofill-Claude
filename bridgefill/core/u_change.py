"""U 值升降等：比較前期 U、網站本期 U 與將填寫的 U（純判斷，不含介面）。"""
from __future__ import annotations

from dataclasses import dataclass

from .review import site_value

UP, DOWN, REVERTED = 'up', 'down', 'reverted'
MUST_REPAIR = 3                          # U≧3 列入「應維修構件」


@dataclass(frozen=True)
class UChange:
    kind: str = ''                       # up 升等／down 降等／reverted 已改回前期／'' 沒有異動
    prior: int = 0
    now: int = 0                         # 將填寫的 U
    site: int = 0                        # 網站現值

    @property
    def changed(self):
        return self.kind in (UP, DOWN)

    @property
    def severe(self):
        """升到 U≧3。"""
        return self.kind == UP and self.now >= MUST_REPAIR


NONE = UChange()


def number(text):
    text = str(text or '').strip()
    return int(text) if text in ('0', '1', '2', '3', '4') else None


def u_change(pair, now=None):
    """now：將填寫的 U（沒給＝網站現值）。
    沒有前期、沒有本期、U 不是數字（_、空白）時不提示（已維修的缺失只有前期，不會走到這裡）。"""
    if pair is None or pair.prior is None or pair.current is None:
        return NONE
    prior, site = number(site_value(pair.prior, 'u')), number(site_value(pair.current, 'u'))
    value = site if now is None else number(now)
    if prior is None or value is None:
        return NONE
    base = site if site is not None else value
    if value > prior:
        return UChange(UP, prior, value, base)
    if value < prior:
        return UChange(DOWN, prior, value, base)
    return UChange(REVERTED, prior, value, base) if site is not None and site != prior else NONE


def tag(change):
    """清單用短標：▲U 1→2。"""
    if not change.changed:
        return ''
    return f"{'▲' if change.kind == UP else '▼'}U {change.prior}→{change.now}"


def title_text(change):
    if change.kind == REVERTED:
        return f'✓ 已改回前期 U={change.now}（網站原為 {change.site}）'
    if not change.changed:
        return ''
    word = 'U急升' if change.severe else 'U升等' if change.kind == UP else 'U降等'
    return f"{'▲' if change.kind == UP else '▼'} {word} {change.prior}→{change.now}"


def banner_text(change):
    if not change.changed:
        return ''
    where = '本期網站填' if change.now == change.site else '本期將填'
    if change.kind == UP:
        extra = f'（U≧{MUST_REPAIR} 會列入應維修構件）' if change.severe else ''
        return f'⚠ U 值升等：前期 U={change.prior} → {where} U={change.now}{extra}，請核對照片是否確實惡化'
    return f'⚠ U 值降等：前期 U={change.prior} → {where} U={change.now}，請確認是否誤填'


def accept_text(change):
    if not change.changed:
        return '確認並下一筆'
    return f"確認 U{'升等' if change.kind == UP else '降等'}({change.prior}→{change.now}) 並下一筆"
