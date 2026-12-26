"""9.7：月報進度新算法、車行／人行橋、免檢排除、發文字號、臺中護欄高度不足文件，以及 ③ 待選項目分組。橋名、人名、文號皆為虛構。"""
import json
import os
import time
from datetime import date

import pytest
from docx import Document
from PIL import Image
from test_monthly_dispatch import save_bridge, taichung
from test_monthly_report import TODAY, data, page, profile, record  # noqa: F401

from bridgefill.core import fill_done, monthly_attach, monthly_details, monthly_rail, monthly_tags, paper_records
from bridgefill.core.fill import DONE, FillLog, fill_log_path
from bridgefill.core.monthly_calc import bridge_total, checks, month_reports, walk_total
from bridgefill.core.monthly_profile import duration_of, is_footbridge, load_profile, save_profile, walk_log
from bridgefill.core.opinion import SIDEWALK, OpinionItem, upgrade_saved


def november(prof, info, manual=None):
    return {d.day.day: d for d in month_reports(prof, info, manual or {}, 2026, TODAY)[11].days}


# ---------------------------------------------------------------- 預定進度與實際進度
def test_plan_follows_calendar_days():
    prof = profile(duration=200)
    days = november(prof, data(), {(date(2026, 11, 10), 'cal'): 5, (date(2026, 11, 20), 'plan'): .5})
    assert [days[n].value['plan'] for n in (1, 9, 10, 11, 20, 21)] == [.005, .045, .025, .03, .5, .08]
    assert november(profile(duration=0, term_text='100日曆天'), data())[10].value['plan'] == .1
    assert november(profile(duration=5), data())[20].value['plan'] == 1 and duration_of(profile()) == 0
    report = month_reports(profile(), data(), {}, 2026, TODAY)[11]
    assert any('還沒填工期' in t for _l, t in checks(profile(), data(), report, TODAY))
    assert not any('還沒填工期' in t for _l, t in checks(prof, data(), report, TODAY))


def test_upload_and_system_fill_each_move_progress():
    info = data(record('甲橋', '2026-11-03'), record('乙橋', '2026-11-04', hand_filled=True), fills={'2026-11-05': ['斗六'], '2026-10-01': ['斗六']})
    days = november(profile(total=10, base=0.0, weight=100.0, start_date='115.11.1', sign_date='115.11.1'), info)
    assert [days[n].share for n in (3, 4, 5)] == pytest.approx([.05, .15, .2])            # 乙橋人工填寫沒有日期：檢測當天就算兩項
    only = november(profile(total=10, base=0.0, weight=100.0, field_share=100, sign_date='115.11.1'), info)
    assert [only[n].share for n in (3, 4, 5)] == pytest.approx([.1, .2, .2])


def test_footbridges_share_the_progress_but_not_the_attachments():
    info = data(record('甲橋', '2026-11-03'), record('測試人行景觀橋', '2026-11-03', walk=True), walk_towns={'斗六': 3})
    prof = profile(total=6, walk_total=4, base=0.0, weight=100.0, field_share=100, walk_log='115.11.4 2\n115.11.4 1')
    assert (bridge_total(prof, info), walk_total(prof, info), walk_total(profile(), info)) == (6, 4, 3)
    report = month_reports(prof, info, {}, 2026, TODAY)[11]
    days = {d.day.day: d for d in report.days}
    assert [days[n].share for n in (3, 4)] == pytest.approx([.2, .5]) and (report.done, report.walk_done) == (1, 4)
    assert [r['name'] for r in report.records] == ['甲橋'] and monthly_attach.town_rows(prof, info, report)[-1][4] == 1
    assert '車行橋梁計6座，人行橋梁計4座' in monthly_attach.progress_paragraphs(prof, info, report)[0]
    assert is_footbridge('測試人行天橋') and is_footbridge('甲橋', '人行橋') and not is_footbridge('永天橋') and not is_footbridge('人行道橋')
    assert walk_log('115/12/10 5座\n\n') == {date(2026, 12, 10): 5}
    with pytest.raises(ValueError):
        walk_log('十二月五座')


def test_exempt_bridges_are_left_out(tmp_path):
    rows = [{'name': '甲橋', 'sheet': '10.斗六市', 'inventory_id': '1', 'done_kind': 'manual', 'done': True},
            {'name': '舊橋', 'sheet': '10.斗六市', 'inventory_id': '2', 'exempt': True, 'exempt_reason': '重複建檔'},
            {'name': '測試人行橋', 'sheet': '10.斗六市', 'inventory_id': '3'}]
    fill_done.save_index(tmp_path, '115測試', rows, None)
    found = [{**record(r['name'], '2026-11-03', '10.斗六市'), 'key': 'id:' + r['inventory_id'], 'inventory_id': r['inventory_id']} for r in rows]
    paper_records.save_scan(tmp_path / 'paper', '115測試', found, rows, scanned_to='2026-11-20', government='雲林縣政府')
    loaded = paper_records.load_county(tmp_path / 'paper', tmp_path, '雲林縣政府', ['115測試'])
    assert [(r['name'], r['walk']) for r in loaded['records']] == [('甲橋', False), ('測試人行橋', True)]
    assert loaded['exempt'] == ['舊橋'] and loaded['townships'] == {'斗六市': 1} and loaded['walk_towns'] == {'斗六市': 1}
    report = month_reports(profile(), loaded, {}, 2026, TODAY)[11]
    texts = [t for _l, t in checks(profile(), loaded, report, TODAY)]
    assert any('1 座不列入：舊橋' in t for t in texts) and not any('多於應檢' in t for t in texts)
    # 同一座橋在另一份總表仍要檢測：照常計算
    fill_done.save_index(tmp_path, '115另一份', [{'name': '舊橋', 'sheet': '10.斗六市', 'inventory_id': '2'}], None)
    both = paper_records.load_county(tmp_path / 'paper', tmp_path, '雲林縣政府', ['115測試', '115另一份'])
    assert '舊橋' in [r['name'] for r in both['records']] and not both['exempt']


# ---------------------------------------------------------------- 舊設定檔與發文字號
def test_saved_settings_move_to_the_new_rules(tmp_path):
    old = {**profile('臺中'), 'plan_mode': 'daily', 'remark_tags': '', 'agency_word': '', 'work_tags': '{公司}{年}|號，申報\n{年}年春節'}
    del old['rules']
    (tmp_path / '臺中.json').write_text(json.dumps(old, ensure_ascii=False), encoding='utf-8')
    new = load_profile(tmp_path, '臺中')
    assert new['plan_mode'] == 'duration' and new['work_tags'] == '{公司}|號，申報\n{年}年春節'
    assert new['remark_tags'] and new['agency_word'].endswith('字第')
    save_profile(tmp_path, {**new, 'plan_mode': 'workday', 'doc_word': '測字第'})             # 之後自己改的照留
    assert load_profile(tmp_path, '臺中')['plan_mode'] == 'workday' and load_profile(tmp_path, '苗栗')['doc_word'] == '測字第'
    assert [monthly_tags.clean_word(t) for t in ('測', '測字第', '測字第1150001號', ' ')] == ['測字第'] * 3 + ['']


def test_company_word_is_asked_once(page, monkeypatch):  # noqa: F811
    from bridgefill.ui import monthly_page
    page.table.setCurrentItem(page.table.item(3, 10))
    tag = next(t for t in monthly_tags.tags_for('remark', page.profile, page.report.days, page.report.days[3], {}) if t.ask)
    asked = []
    monkeypatch.setattr(monthly_page.QInputDialog, 'getText', lambda *a: asked.append(1) or ('', False))
    page.pick_tag(tag)
    assert asked and page.report.days[3].value['remark'] is None
    monkeypatch.setattr(monthly_page.QInputDialog, 'getText', lambda *a: ('測', True))
    page.pick_tag(tag)
    assert page.report.days[3].value['remark'] == '測字第號' and load_profile(page.folders['profile'], '苗栗')['doc_word'] == '測字第'
    assert not any(t.ask for t in monthly_tags.tags_for('remark', page.profile, page.report.days, page.report.days[3], {}))


# ---------------------------------------------------------------- 護欄高度不足 1.1 公尺
def rail_row(height, photos=()):
    defects = [{'deru': '2 2 2 1', 'photos': list(photos), 'fields': {'remark': 'S1-L 護欄高度不足'}}] if photos else []
    return {'component': '橋護欄', 'columns': {'橋護欄高度': height}, 'deru': '', 'defects': defects}


WALK_ROW = {'component': '其他', 'columns': {'設施類別': '緣石或人行道'}, 'deru': '', 'defects': []}


def test_which_bridges_need_the_rail_document():
    info = monthly_rail.rail_info
    urls = ['https://x/a_take.jpg', 'https://x/a_mark.jpg', 'https://x/b.jpg', 'https://x/c.jpg']
    first = info({'rows': [rail_row('0.9', urls), WALK_ROW]}, '')
    assert first == {'low': True, 'height': '90cm', 'sidewalk': '有', 'urls': [urls[0], urls[2]]}
    assert not info({'rows': [rail_row('1.1'), WALK_ROW]}, '')['low'] and info({'rows': [rail_row('', urls)]}, '')['low']
    cases = {'現況有(地面劃線)人行道，': '有(地面劃線)', '現況設有 人行道': '有', '現況無人行道': '無', '現況未設有人行道': '無', '沒有人行道': '無',
             f'現況{SIDEWALK}人行道': '', '': ''}
    assert {t: monthly_rail.sidewalk_of({}, t) for t in cases} == cases
    detail = [({'name': n}, {'grade': '市道', 'rail': {**first, 'sidewalk': s}}) for n, s in (('甲橋', '有'), ('乙橋', ''), ('丙橋', '無'))]
    assert [r[1] for r in monthly_rail.rail_rows(detail)] == ['甲橋'] and monthly_rail.unknown(detail) == ['乙橋']


@pytest.fixture
def city(page):  # noqa: F811
    save_profile(page.folders['profile'], taichung())
    found = [{**record(n, '2026-11-03', '西屯'), 'inventory_id': i} for n, i in (('甲橋', '16'), ('乙橋', '17'), ('丙橋', '18'))]
    paper_records.save_scan(page.folders['paper'], '115臺中', found, [], scanned_to='2026-11-20', government='臺中市政府')
    scan = page.win.folder / 'scan' / 'x'
    save_bridge(scan, '甲橋', '2026-11-03', '16', rows=[rail_row('0.9', ['https://x/1.jpg', 'https://x/2.jpg']), WALK_ROW])
    save_bridge(scan, '乙橋', '2026-11-03', '17', rows=[rail_row('0.8')])
    save_bridge(scan, '丙橋', '2026-11-03', '18', rows=[rail_row('1.2'), WALK_ROW])
    page.win.review_dir = page.win.folder / 'review'
    page.set_county('臺中')
    return page


def test_rail_document_is_written_with_photos(city, monkeypatch):
    from bridgefill.ui import monthly_page
    from bridgefill.ui.fetcher import SessionExpiredError
    calls, shown = [], []

    def download(url, dest):
        calls.append(url)
        if len(calls) == 1:
            raise SessionExpiredError('測試')
        dest.parent.mkdir(parents=True, exist_ok=True)
        Image.new('RGB', (400, 300), 'red').save(dest)
    city.win.fetcher = type('F', (), {'download_file': staticmethod(download)})()
    monkeypatch.setattr(monthly_page.QMessageBox, 'information', lambda *a: shown.append(a[-1]))
    city.set_doc(3)
    assert city.table.rowCount() == 1 and [city.table.item(0, c).text() for c in range(1, 6)] == ['甲橋', '市區道路', '90cm', '有', '2 張，產出時下載']
    assert any('乙橋' in t and '地面劃線' in t for _l, t in city.checks())
    folder = city.folders['output'] / '臺中市政府' / '115年11月'
    file = folder / '115年11月橋梁護欄高度不足1.1公尺者.docx'
    city.export()                                                                        # 登入逾時：不再嘗試，文件留空格
    assert len(calls) == 1 and '甲橋' in shown[-1] and not Document(file).inline_shapes
    city.export()
    assert len(calls) == 3 and len(Document(file).inline_shapes) == 2
    table = Document(file).tables[0]
    assert len(table.rows) == 3 and table.cell(1, 1).text == table.cell(2, 1).text == '甲橋' and table.cell(1, 3).text == '90cm'
    city.export()
    assert len(calls) == 3                                                               # 已下載的沿用


def test_rail_document_only_when_needed(city):
    city.month = 10
    city.recalc()
    assert [p.name for p in city.output_files()] == ['115年10月工作月報表.xlsx', '115年10月檢測報表.docx', '115年10月附錄一、檢測員意見.docx']


def test_opinion_written_after_the_scan_is_used(city):
    records = [r for r in city.report.records if r['name'] == '乙橋']
    log = FillLog(fill_log_path(city.win.review_dir, '乙橋', '2026-11-03'))
    log.mark('檢測員意見', DONE, {'檢測員意見': '現況有(地面劃線)人行道，橋護欄高度不足110cm'})
    scan = next((city.win.folder / 'scan' / 'x').glob('*乙橋*'))
    os.utime(scan, (time.time() - 60,) * 2)
    roots = (city.win.folder / 'scan',)
    detail = monthly_details.load_details(records, roots, city.win.review_dir)['乙橋']
    assert detail['opinion'].startswith('現況有') and detail['rail']['sidewalk'] == '有(地面劃線)'
    os.utime(scan, (time.time() + 60,) * 2)                                              # 之後重新掃描過：以網站內容為準
    assert monthly_details.load_details(records, roots, city.win.review_dir)['乙橋']['opinion'] == '乙橋的意見'


def test_dispatch_table_gives_space_to_remarks(city):
    city.resize(1700, 800)
    city.window().show()
    city.show()
    names = [c[0] for c in city.columns()]
    city.table.fit()
    width = {n: city.table.columnWidth(i) for i, n in enumerate(names)}
    assert 260 <= width['work'] <= 460 and width['abnormal'] >= 74 and width['remark'] > 90


def test_settings_split_the_bridges(page, monkeypatch):  # noqa: F811
    from bridgefill.ui import monthly_settings
    dialog = monthly_settings.MonthlySettingsDialog(page, page.profile, [], [], {})
    assert not dialog.fields['plan_step'].isEnabled() and dialog.values()['field_share'] == 50
    dialog.fields['plan_mode'].setCurrentIndex(1)
    dialog.fields['walk_total'].setValue(7)
    assert dialog.fields['plan_step'].isEnabled() and dialog.values()['walk_total'] == 7
    shown = []
    monkeypatch.setattr(monthly_settings.QMessageBox, 'warning', lambda *a: shown.append(a[-1]))
    dialog.fields['walk_log'].setPlainText('五座')
    dialog._accept()
    assert '五座' in shown[0]


# ---------------------------------------------------------------- ③ 待選項目分組
def test_choices_are_grouped_by_opinion(page):  # noqa: F811
    from bridgefill.ui.opinion_groups import ChoiceTabs, groups_of
    items = [OpinionItem(f'且現況{SIDEWALK}人行道，建議【加高／重作】。', 'standard', True, note='護欄高度不足：已帶入'),
             OpinionItem('沒有待選。', 'defect'), OpinionItem('主梁混凝土裂縫，建議【甲／乙】。', 'defect'), OpinionItem('【丙／丁】', 'defect', False)]
    groups = groups_of(items, '梁下淨高：H=【H＿m】')
    assert [n for n, _t in groups] == ['1. 護欄高度不足', '3. 主梁混凝土裂縫', '梁下淨高']
    tabs = ChoiceTabs()
    tabs.set_groups(groups, {'【加高／重作】': '加高'})
    assert tabs.box.itemText(0) == '1. 護欄高度不足（剩 1）' and tabs.shown() == {SIDEWALK, '【加高／重作】'}
    tabs.steps[1].click()
    assert tabs.shown() == {'【甲／乙】'}
    items[3].checked = True
    tabs.set_groups(groups_of(items, '梁下淨高：H=【H＿m】'), {'【甲／乙】': '甲'})               # 新勾選的條目：切過去
    assert tabs.shown() == {'【丙／丁】'} and tabs.box.itemText(1).startswith('✓')


def test_old_draft_keeps_the_sidewalk_choice():
    items, values = upgrade_saved([{'text': '且現況【有／無】人行道'}], {'【有／無】': '無'})
    assert items[0]['text'] == f'且現況{SIDEWALK}人行道' and values[SIDEWALK] == '無'
