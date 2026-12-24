"""優先序 1、單價固定為「式」的規則：備註寫尺寸也要選它（伸縮縫漏水→持續追蹤）。"""
from pathlib import Path

import pytest

from bridgefill.core import rules_v2
from bridgefill.core.policy import automatic_plan

RULES = rules_v2.read_rules(Path(__file__).parents[1] / 'templates' / 'rules' / '劣化說明與維修單價v3.xlsx')


def plan(component, deterioration, remark, **extra):
    draft = dict.fromkeys(('method', 'unit', 'price', 'amount', 'd_location'), '')
    draft.update(deterioration=deterioration, remark=remark, **extra)
    return automatic_plan(draft, component, [], RULES, {'u': '2'})


@pytest.mark.parametrize('size', ['(10m)', '(1處)', '(2m*3m)', '(1式)'])
def test_joint_leak_is_tracked_whatever_the_size(size):
    result = plan('伸縮縫', '漏水', f'A1 漏水 {size}')
    assert not result.review, result.reason
    fields = result.fields
    assert (result.rule_id, fields['method'], fields['unit'], fields['price'], fields['amount']) == (
        '7-11', '持續追蹤', '式', '2000', '1')
    assert size.strip('()') in fields['remark']   # 尺寸仍保留在備註


def test_typed_lump_count_is_kept():
    assert plan('伸縮縫', '漏水', 'A1 漏水 (10m)', unit='式', amount='2').fields['amount'] == '2'


def test_rule_with_several_units_still_follows_the_remark():
    # 7-13 也是優先序 1，但有處、平方公尺、式三種單價：依備註的單位選。
    assert plan('伸縮縫', '其他損傷', 'A1 錨固混凝土剝落 (2m*3m)').fields['unit'] == '平方公尺'
    assert plan('伸縮縫', '其他損傷', 'A1 錨固混凝土剝落 (1處)').fields['unit'] == '處'


@pytest.mark.parametrize('filled, expected', [
    ({'method': '伸縮縫修復，填縫料更換', 'unit': '公尺', 'price': '700'}, '7-10'),
    ({'unit': '公尺', 'price': '700'}, '7-10'),
    ({'method': '持續追蹤', 'unit': '式', 'price': '2000', 'amount': '1'}, '7-11'),
    ({'method': '持續追蹤'}, '7-11'),
])
def test_method_already_filled_is_respected(filled, expected):
    # 每座橋狀況不同：已填填縫料更換的不改成持續追蹤，反之亦然。
    result = plan('伸縮縫', '漏水', 'A1 漏水 (10m)', **filled)
    assert not result.review, result.reason
    assert result.rule_id == expected
    assert result.fields['amount'] == ('10' if expected == '7-10' else '1')


def test_card_lets_the_user_pick_either_method():
    """規則選單兩種工法都列得出來，套用後可以互相切換，尺寸不會不見。"""
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from bridgefill.core.matching import Defect, Pair
    from bridgefill.core.review import Review
    from bridgefill.ui.review_card import ReviewCard
    assert app
    fields = dict(d='2', e='2', r='2', u='2', deterioration='漏水', d_location='A1', method='', amount='10', unit='公尺',
                  price='', remark='A1 漏水。(10m)')
    pair = Pair('新增', None, Defect('本期', ('伸縮縫', '1'), '伸縮縫', 'A1', '2222', '漏水', fields=fields))
    review = Review('測試橋', '2026-12-10', '2024-11-01')
    review.sync([pair])
    card = ReviewCard()
    card.set_rules([r for r in RULES if r['rule_id'] in ('7-10', '7-11')])
    card.show_pair(pair, review.decision(pair), '1／1')
    card.set_editing(True)
    listed = {card.rule.itemData(i)['method']: card.rule.itemData(i) for i in range(1, card.rule.count())}
    assert set(listed) == {'持續追蹤', '伸縮縫修復，填縫料更換'}
    for method, unit, price, amount in (('持續追蹤', '式', '2000', '1'), ('伸縮縫修復，填縫料更換', '公尺', '700', '10'),
                                        ('持續追蹤', '式', '2000', '1')):
        card.apply_rule(listed[method])
        values = card.values()
        assert (values['method'], values['unit'], values['price'], values['amount']) == (method, unit, price, amount)
        assert '(10m)' in values['remark']
    card.close()
