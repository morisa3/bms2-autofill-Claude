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
