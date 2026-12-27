"""U 值升降等提示：判斷、卡片顯示、清單短標與篩選。橋名、構件資料皆為虛構。"""
import pytest

from bridgefill.core import u_change as uc
from bridgefill.core.matching import Defect, Pair
from bridgefill.core.review import Review


def defect(u):
    fields = dict(d='2', e='2', r='2', u=u, deterioration='漏水', d_location='A2', method='伸縮縫修復，填縫料更換',
                  amount='8', unit='公尺', price='700', remark='A2 漏水。(8m)')
    return Defect('本期', ('伸縮縫', '1'), '伸縮縫', 'A2', f'222{u}', '漏水', fields=fields)


def pair(prior, current):
    kind = '沿用' if prior is not None and current is not None else '新增' if prior is None else '疑似漏建'
    return Pair(kind, defect(prior) if prior is not None else None, defect(current) if current is not None else None)


@pytest.mark.parametrize('prior, site, now, kind, tag', [
    ('1', '2', None, uc.UP, '▲U 1→2'), ('2', '1', None, uc.DOWN, '▼U 2→1'), ('2', '2', None, '', ''),
    ('1', '2', '1', uc.REVERTED, ''), ('1', '1', '3', uc.UP, '▲U 1→3'), ('_', '2', None, '', ''),
    ('2', '_', None, '', ''), (None, '3', None, '', ''), ('3', None, None, '', '')])
def test_kinds(prior, site, now, kind, tag):
    change = uc.u_change(pair(prior, site), now)
    assert (change.kind, uc.tag(change)) == (kind, tag)


@pytest.fixture
def card():
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from bridgefill.ui.review_card import ReviewCard
    widget = ReviewCard()
    widget._app = app
    yield widget
    widget.deleteLater()


def show(card, item):
    review = Review('測試橋', '2026-11-05', '2024-11-05')
    review.sync([item])
    card.show_pair(item, review.decision(item), '第 1／1 組')
    card.set_fill_status(None)


def test_card_warns_and_reverts(card):
    show(card, pair('1', '2'))
    assert '▲ U升等 1→2' in card.title.text()
    assert card.accept_button.text() == '確認 U升等(1→2) 並下一筆'
    assert '前期 U=1 → 本期網站填 U=2' in card.fill_text.text() and not card.fill_banner.isHidden()
    assert 'U:1' in card.cells[('DERU', 1)].text() and not card.edit_toggle.isChecked()
    card.u_alert.banner_button.click()
    assert card.values()['u'] == '1' and card.edit_toggle.isChecked() and card.dirty()
    assert '已改回前期 U=1（網站原為 2）' in card.title.text()
    assert card.accept_button.text() == '確認並下一筆' and card.fill_banner.isHidden()
    assert '網站 U=2 與前期 U=1 不同' in card.edit_status.text()
    card.restore()                                     # 還原網站值：警示回來
    assert card.u_alert.change.kind == uc.UP


def test_card_is_unchanged_without_a_difference(card):
    show(card, pair('1', '3'))
    assert 'U急升 1→3' in card.title.text() and '應維修' in card.fill_text.text()
    show(card, pair('2', '2'))                         # 換到沒有異動的一筆：上一筆的提示要清乾淨
    assert card.accept_button.text() == '確認並下一筆' and card.accept_button.styleSheet() == ''
    assert card.fill_banner.isHidden() and card.u_alert.row_button.isHidden() and card.u_label.text() == 'U'
    assert '▲' not in card.title.text() and card.cells[('DERU', 1)].text().replace(' ', '') == '2222'
    show(card, pair('2', '1'))
    assert '▼ U降等 2→1' in card.title.text()
    card.show_done('核對完成')
    assert card.accept_button.text() == '確認並下一筆' and card.title.text() == '✔ 核對完成'
    assert card.fill_banner.isHidden() and card.u_alert.row_button.isHidden()


def test_confirm_all_lists_the_changes():
    from bridgefill.ui.u_alert import U_CHANGED, U_DOWN, U_UP, matches, warning_lines
    up = uc.u_change(pair('1', '2'))
    assert matches(U_UP, up) and matches(U_CHANGED, up) and not matches(U_DOWN, up)
    assert warning_lines([]) == ''
    text = warning_lines([('伸縮縫 A2', up)] * 8)
    assert '其中 8 筆' in text and '▲U 1→2' in text and '另有 2 筆' in text


def test_u_change_blinks_when_shown_and_when_edited(card, monkeypatch):
    """換到 U 異動的一筆、或手動把 U 改成異動時連閃三次；同一筆重新整理不重複閃。"""
    from bridgefill.ui import feedback
    monkeypatch.setattr(feedback, 'animated', lambda: True)
    alert = card.u_alert
    card.resize(700, 500)
    card.show()
    changed, same = pair('1', '2'), pair('2', '2')
    show(card, changed)
    assert alert.timer.isActive()
    alert.timer.stop()
    alert.pulse()
    assert alert.effect.geometry().contains(card.fill_banner.geometry().center())
    assert alert.effect._anim.duration() == feedback.BLINK_MS * 3 and feedback.BLINK_MS > 334      # 每秒不到 3 次
    show(card, changed)
    assert not alert.timer.isActive()
    show(card, same)
    assert not alert.timer.isActive() and alert.effect is None
    card.set_editing(True)
    card.deru[3].setCurrentText('3')
    assert alert.timer.isActive()
    card.show_done('核對完成')
    assert not alert.timer.isActive()
    card.hide()
