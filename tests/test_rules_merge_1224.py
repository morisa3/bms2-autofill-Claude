"""2026-12-24 新增規則整理：部分相符的補關鍵字，沒有的才新增；單價沿用規則表。"""
from pathlib import Path

import pytest

from bridgefill.core import rules_v2, synonyms
from bridgefill.core.fill import shape_remark, standardize
from bridgefill.core.policy import automatic_plan

FILE = Path(__file__).parents[1] / 'templates' / 'rules' / '劣化說明與維修單價v3.xlsx'
RULES = rules_v2.read_rules(FILE)


@pytest.fixture(autouse=True)
def use_rules_file():
    before = synonyms._path
    synonyms.configure(FILE)
    yield
    synonyms.configure(before)


@pytest.mark.parametrize('component, kind, remark, rule_id, price', [
    ('橋護欄', '其他損傷', 'S1-L 馬賽克磁磚掉落 (2處)', '2-52/處', '800'),
    ('橋護欄', '其他損傷', 'S1-R 護欄缺少 (8m)', '2-53', '4900'),
    ('引道路堤護欄', '護欄損傷', 'A1-R 塊狀護欄位移 (1處)', '2-32', '2500'),
    ('引道路堤', '路堤損傷', 'A1 裂縫 (5m*5m)', '1-04', '350'),
    ('護床工', '其他損傷', 'S1 淘空 (3m*1m*0.2m)', '18-08', '5000'),
    ('主梁', '其他損傷', 'S1G1 表面髒污 (5m*4m)', 'G-30', '300'),
    ('主梁', '螺栓損傷、欠缺及鬆動', 'S1G1 螺栓生銹 (1處)', '13-68', '300'),
    ('橋台', '其他損傷', 'A1 掏空 (3m*2m*1m)', '6-45', '2000'),
])
def test_site_wording_finds_the_rule(component, kind, remark, rule_id, price):
    draft = dict.fromkeys(('method', 'unit', 'price', 'amount', 'd_location'), '')
    draft.update(deterioration=kind, remark=remark)
    draft = shape_remark(standardize(draft, component), component, {}, RULES)
    result = automatic_plan(draft, component, [], RULES, {'u': '2'})
    assert not result.review, result.reason
    assert (result.rule_id, str(result.fields['price'])) == (rule_id, price)


def test_every_row_with_a_method_has_an_id():
    """手動加在試算表的列若沒有劣化ID，程式會略過：正式表不可有這種列。"""
    from openpyxl import load_workbook
    book = load_workbook(FILE, read_only=True, data_only=True)
    missing = []
    for sheet in book:
        rows = sheet.iter_rows(values_only=True)
        heads = list(next(rows, ()))
        if '劣化ID' not in heads or '維修工法' not in heads or sheet.title in ('新增規則清單', '既有規則擴建'):
            continue
        missing += [(sheet.title, row[heads.index('劣化樣態')]) for row in rows
                    if row[heads.index('維修工法')] and not row[heads.index('劣化ID')]]
    assert not missing
