"""9.6：臺中工作月報（依派工分欄）、檢測報表與附錄一；實際進度算法在頁面切換。橋名、人名、文號皆為虛構。"""
import json
from datetime import date

import pytest
from docx import Document
from openpyxl import Workbook, load_workbook
from test_monthly_report import TODAY, cell, data, page, profile, record  # noqa: F401

from bridgefill.core import monthly_attach, monthly_book, monthly_details, monthly_tags, paper_records
from bridgefill.core.monthly_calc import checks, month_reports
from bridgefill.core.monthly_profile import full_town, government_name, load_profile, save_profile


def taichung(**extra):
    plans = {'1': {'mode': 'manual'}, '2': {'mode': 'count', 'start': '115.11.2', 'end': '', 'total': 10, 'field': 70},
             '3': {'mode': 'manual', 'start': '115.12.1'}}
    return profile('臺中', **{'dispatch': plans, **extra})


def scanned():
    records = [record('甲橋', '2026-11-03', '西屯'), record('乙橋', '2026-11-03', '南區'), record('丙橋', '2026-11-05', '西屯')]
    return {**data(*records, fills={'2026-11-05': ['西屯', '南區']}), 'townships': {'01.西屯區': 4, '02.南區': 2}}


def days_of(prof, manual=None, year=2026, month=11):
    report = month_reports(prof, scanned(), manual or {}, year, TODAY)[month]
    return report, {d.day.day: d for d in report.days}


def test_work_items_and_progress_by_dispatch():
    _report, days = days_of(taichung(), {(date(2026, 11, 4), 'p1'): 0.4, (date(2026, 11, 10), 'p1'): 1})
    assert days[3].value['work'] == '1.第二次派工定期檢測:西屯區4座橋梁，已檢測1座。\n2.第二次派工定期檢測:南區2座橋梁，已檢測1座。'
    assert days[5].value['work'].split('\n') == [
        '1.第二次派工定期檢測:西屯區4座橋梁，已檢測2座。', '2.第二次派工內業系統資料整理:西屯區4座橋梁，已整理1座。',
        '3.第二次派工內業系統資料整理:南區2座橋梁，已整理1座。']
    assert days[4].value['work'] == days[7].value['work'] == '1.橋管系統資料維護及整理' and days[7].value['am'] == 2
    assert [days[n].value['p2'] for n in (2, 3, 5, 20)] == pytest.approx([0, .14, .27, .27])      # 外業 70%、內業 30%
    assert [days[n].value['p1'] for n in (3, 4, 9, 10, 20)] == [0, .4, .4, 1, 1] and days[25].value['p2'] is None
    _report, same = days_of(taichung(indoor_same=True))
    assert same[5].value['p2'] == pytest.approx(.3) and '已整理2座' in same[5].value['work']


def test_summary_and_checks():
    report, _days = days_of(taichung())
    assert report.summary == ('1.本月外業南區及西屯區等地區之車行橋梁定期檢測，外業共計完成3座橋梁，內業共計完成2座，橋梁明細表詳附錄一。')
    assert '內業亦同' in days_of(taichung(indoor_same=True))[0].summary
    texts = [t for level, t in checks(taichung(dispatch={}), scanned(), report, TODAY) if level == 'red']
    assert any('設定派工' in t for t in texts) and not any('休假日有出勤' in t for _l, t in checks(taichung(), scanned(), report, TODAY))
    assert government_name('臺中') == '臺中市政府' and full_town('臺中', '01.台中') == '臺中'
    assert [full_town('臺中', t) for t in ('北屯', '北區', '03.西區', '大里區')] == ['北屯區', '北區', '西區', '大里區']


def test_year_book_and_month_output(tmp_path):
    prof, path = taichung(), tmp_path / '年度.xlsx'
    manual = {(date(2026, 11, 4), 'p1'): 0.4, (date(2026, 11, 6), 'remark'): '測試備註'}
    reports = month_reports(prof, scanned(), manual, 2026, TODAY)
    monthly_book.write_year(path, prof, scanned(), reports)
    assert monthly_book.read_manual(path, prof) == manual
    book = load_workbook(path)
    sheet = book['115-11']
    assert sheet.max_column == 15 and [sheet.cell(5, c).value for c in (13, 14, 15)] == ['一派工作進度', '二派工作進度', '備註']    # 三派 12 月才開始
    assert book['115-12']['O5'].value == '三派工作進度'
    sheet['M10'], sheet['O12'] = 0.5, None                                               # 在 Excel 改
    book.save(path)
    assert monthly_book.read_manual(path, prof) == {(date(2026, 11, 4), 'p1'): 0.5}
    out = load_workbook(monthly_book.write_month(tmp_path / '月.xlsx', prof, scanned(), reports[11])).active
    assert [out.cell(5, c).value for c in range(13, 17)] == ['一派工作進度', '二派工作進度', '備註', None]    # 三派 12 月才開始
    assert out['M12'].value == 0.4 and out['O12'].value == '測試備註' and str(out['A37'].value) == '本頁合計'
    assert out['A39'].value.startswith('備註說明：(如橋下占用') and out.print_title_rows == '$1:$6'


def test_old_report_import_keeps_steps_only(tmp_path):
    book = Workbook()
    sheet = book.active
    sheet['K1'] = '中華民國:  115年11月份'
    for ref, text in (('A5', '日'), ('G5', '主 要 工 作 項 目'), ('M5', '一派工作進度'), ('N5', '四派工作進度'), ('O5', '備')):
        sheet[ref] = text
    for n in range(1, 31):
        row = 6 + n
        sheet.cell(row, 1, f'{n}.')
        sheet.cell(row, 2, 2), sheet.cell(row, 3, 2), sheet.cell(row, 7, '1.橋管系統資料維護及整理')
        sheet.cell(row, 13, 0.5 if n < 5 else 0 if n < 9 else 1), sheet.cell(row, 14, 0)
    sheet['A39'] = '備註說明：(如橋下占用、河道植生…等)\n1.測試說明。'
    book.save(tmp_path / '舊.xlsx')
    header, values, months = monthly_book.read_old_report(tmp_path / '舊.xlsx', 2026)
    assert header['dispatch'] == [('一派工作進度', 'first'), ('四派工作進度', 'p1')] and months == [11]
    prof = taichung(dispatch={'1': {'mode': 'manual'}, '4': {'mode': 'manual'}})
    info = {**data(), 'townships': {}}
    kept = monthly_book.differences(month_reports(prof, info, {}, 2026, TODAY), values, date(2026, 9, 1), TODAY, ['p1', 'p4'])
    assert kept == {(date(2026, 11, 1), 'p1'): 0.5, (date(2026, 11, 5), 'p1'): 0, (date(2026, 11, 9), 'p1'): 1,
                    (date(2026, 11, 1), 'summary'): '1.測試說明。'}


# ---------------------------------------------------------------- 附件
def save_bridge(folder, name, day, number, suffix='檢測', rows=(), **header):
    folder.mkdir(parents=True, exist_ok=True)
    head = {'橋梁名稱': name, '檢測日期': day, '橋梁編號': f'{number}-001', '道路等級': '市區道路', '橋梁總長': '17.3M', '總橋孔數': '2',
            '結構型式': '板橋', '檢測員意見': f'{name}的意見', '二代系統ID': number, **header}
    (folder / f'{day}-{name}-{suffix}.json').write_text(json.dumps(
        {'header': head, 'rows': list(rows)}, ensure_ascii=False), encoding='utf-8')


def test_attachments_use_scanned_files(tmp_path):
    rows = [{'deru': '', 'defects': [{'deru': '3 3 3 3'}, {'deru': '3 3 3 3', 'repaired': True}, {'deru': '2 1 1 1'}]}, {'deru': '4 3 3 4', 'defects': []}]
    save_bridge(tmp_path / 'a', '甲橋', '2026-11-03', '16', rows=rows)
    save_bridge(tmp_path / 'b', '乙橋', '2025-10-01', '2', suffix='前期', rows=rows)     # 只有去年的檔案
    info = scanned()
    for r, number in zip(info['records'], ('16', '2', '30')):
        r['inventory_id'] = number
    report = month_reports(taichung(), info, {}, 2026, TODAY)[11]
    details = monthly_details.load_details(report.records, (tmp_path / 'a', tmp_path / 'b', tmp_path / '沒有'))
    table = monthly_attach.report_rows(taichung(), report, details)
    assert table[0] == ('1.', '2-001', '乙橋', '南區', '市區道路', '17.3', '2', '板橋', '2026/11/3', '', '2027/11/2')
    assert table[1][1:3] == ('16-001', '甲橋') and table[1][9] == 2 and table[2][1:3] == ('', '丙橋')
    assert [r[3] for r in monthly_attach.opinion_rows(taichung(), report, details)] == ['', '甲橋的意見', '']
    files = [tmp_path / a.file for a in monthly_attach.ATTACHMENTS['臺中']]
    for attach, path in zip(monthly_attach.ATTACHMENTS['臺中'], files):
        attach.write(path, taichung(report_note='第二次派工'), info, report, details)
    first = Document(files[0])
    assert first.paragraphs[0].text == '臺中市政府建設局橋梁檢測115年度11月報表' and '6座(第二次派工)' in first.paragraphs[1].text
    assert '3座' in first.paragraphs[2].text and '50%' in first.paragraphs[2].text and len(first.tables[0].rows) == 4
    assert Document(files[1]).tables[0].cell(2, 3).text == '甲橋的意見'


# ---------------------------------------------------------------- 頁面
@pytest.fixture
def city(page):  # noqa: F811
    save_profile(page.folders['profile'], taichung())
    paper_records.save_scan(page.folders['paper'], '115臺中', [{**record('甲橋', '2026-11-03', '西屯'), 'inventory_id': '16'}],
                            [{'name': '甲橋', 'sheet': '01.西屯區'}], scanned_to='2026-11-20', government='臺中市政府')
    save_bridge(page.win.folder / 'scan' / 'x', '甲橋', '2026-11-03', '16')
    page.set_county('臺中')
    return page


def test_page_for_dispatch_county(city):
    names = [c[0] for c in city.columns()]
    assert names[-3:] == ['p1', 'p2', 'remark'] and city.table.horizontalHeaderItem(names.index('p2')).text() == '二派\n工作進度'
    assert city.mode_box.isHidden() and [b.isHidden() for b in city.doc_buttons] == [False] * 4
    city.table.item(9, names.index('p1')).setText('45.5')
    assert city.report.days[9].value['p1'] == 0.455 and city.report.days[15].value['p1'] == 0.455
    assert city.flush() and city.disk == {(date(2026, 11, 10), 'p1'): 0.455}
    city.set_doc(2)
    assert city.table.item(0, 3).text() == '甲橋的意見'
    city.export()
    out = sorted(p.name for p in (city.folders['output'] / '臺中市政府' / '115年11月').iterdir())
    assert out == ['115年11月工作月報表.xlsx', '115年11月檢測報表.docx', '115年11月附錄一、檢測員意見.docx']
    city.set_county('雲林')
    assert not city.mode_box.isHidden() and cell(city, 3, 'actual').text()               # 換回一般欄位


def test_numbered_work_tags(city):
    listed, day = city.report.days, city.report.days[2]
    tags = [t.text for t in monthly_tags.tags_for('work', city.profile, listed, day, {})]
    assert tags[0] == '第二次派工定期檢測:西屯區1座橋梁，已檢測1座。' and any('測試檢測案' in t for t in tags)
    value = monthly_tags.toggle(day.value['work'], '春節', numbered=True)
    assert value == '1.第二次派工定期檢測:西屯區1座橋梁，已檢測1座。\n2.春節'
    assert monthly_tags.toggle(value, tags[0], numbered=True) == '1.春節'


def test_dispatch_settings(city, monkeypatch):
    from bridgefill.ui import monthly_settings
    dialog = monthly_settings.MonthlySettingsDialog(city, city.profile, [], [], {})
    assert dialog.values()['dispatch']['2'] == {'mode': 'count', 'start': '115.11.2', 'end': '', 'total': 10, 'field': 70,
                                                 'title': '二派工作進度', 'word': '第二次派工'}
    shown = []
    monkeypatch.setattr(monthly_settings.QMessageBox, 'warning', lambda *a: shown.append(a[-1]))
    dialog.dispatch_table.table.item(1, 5).setText('十座')
    dialog._accept()
    assert '二派工作進度' in shown[0]


def test_every_county_can_follow_plan_or_count(page):  # noqa: F811
    for county in ('苗栗', '南投'):
        page.set_county(county)
        save_profile(page.folders['profile'], {**profile(county), 'total': 4, 'base': 5.0, 'weight': 90.0})
        page.reload()
        page.data = data(record('甲橋', '2026-11-03', '公館' if county == '苗栗' else '集集'))
        page.recalc()
        same = cell(page, 3, 'actual').text()
        assert same == cell(page, 3, 'plan').text()
        page.mode_box.setCurrentIndex(page.mode_box.findData('count'))
        page._mode_changed()
        assert cell(page, 3, 'actual').text() == '16.2%' and load_profile(page.folders['profile'], county)['actual_mode'] == 'count'
        page.mode_box.setCurrentIndex(page.mode_box.findData('same'))
        page._mode_changed()
        assert cell(page, 3, 'actual').text() == same
