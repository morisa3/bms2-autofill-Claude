"""9.0：工作月報——檢測紀錄另存、逐日計算、年度報表保留人工內容、舊月報匯入、附件與頁面。橋名、人名、合約皆為虛構。"""
import json
from datetime import date
from types import SimpleNamespace

import pytest
from openpyxl import Workbook, load_workbook

from bridgefill.core import monthly_attach, monthly_book, monthly_calc, paper_records
from bridgefill.core.monthly_calc import SUMMARY, checks, month_reports, percent
from bridgefill.core.monthly_profile import default_profile, full_town, load_profile, parse_day, save_profile
from bridgefill.core.progress_tracker import build_bridge_index

TODAY = date(2026, 11, 20)


def record(name, day, town='斗六', people='王測試、李測試', **extra):
    return {'key': name, 'name': name, 'township': town, 'sheet': town, 'inspect_date': day, 'inspectors': people,
            'inspect_id': f'{name}{day}', **extra}


def profile(county='雲林', **extra):
    return {**default_profile(county), 'title': '測試檢測案', 'sign_date': '115.9.1', 'start_date': '115.11.1', 'contractor': '測試公司',
            'phone': '000', **extra}


def data(*records, **extra):
    return {'records': list(records), 'townships': {'10.斗六市': 8, '11.林內鄉': 2}, 'scanned_to': '2026-11-20', 'updated_at': '', **extra}


def site_row(name, day, people, number='1', agency='雲林縣政府'):
    return SimpleNamespace(inventory_id='', bridge=name, township='斗六', place='雲林縣斗六市', date=day, spans=1, inspect_id=number,
                           inspectors=people, inspect_time='30分', agency=agency)


# ---------------------------------------------------------------- 檢測紀錄
def test_scan_records_are_kept_per_county(tmp_path):
    bridges = [{'name': '甲橋', 'sheet': '10.斗六市'}, {'name': '乙橋', 'sheet': '10.斗六市'}]
    index = build_bridge_index(bridges)
    found = paper_records.collect([site_row('甲橋', '2026-11-02', '王測試', '1'), site_row('別處橋', '2026-11-02', '王測試', '2')], index)
    assert [(r['name'], r['inspectors']) for r in found] == [('甲橋', '王測試')]
    path = paper_records.save_scan(tmp_path, '115測試總表', found, bridges, scanned_to='2026-11-05')
    assert path == tmp_path / '雲林縣政府' / '115測試總表.json'
    # 增量掃描：保留舊的、加入新的；同一筆檢測改日期時以新的為準
    more = paper_records.collect([site_row('甲橋', '2026-11-03', '王測試、李測試', '1'), site_row('乙橋', '2026-11-06', '李測試', '3')], index)
    paper_records.save_scan(tmp_path, '115測試總表', more, bridges, scanned_to='2026-11-06')
    saved = paper_records.load(path)
    assert [(r['name'], r['inspect_date']) for r in saved['records']] == [('甲橋', '2026-11-03'), ('乙橋', '2026-11-06')]
    assert saved['townships'] == {'10.斗六市': 2} and saved['scanned_to'] == '2026-11-06'
    # 完整掃描：網站上已刪除的檢測不留下
    paper_records.save_scan(tmp_path, '115測試總表', more[:1], bridges, scanned_to='2026-11-07', replace_from='2026-11-01')
    assert [r['name'] for r in paper_records.load(path)['records']] == ['甲橋']


def test_date_cache_fills_bridges_without_inspectors(tmp_path):
    (tmp_path / 'sched').mkdir()
    (tmp_path / 'sched' / 'a.json').write_text(json.dumps({
        'book_name': '115雲林測試', 'last_scan_date': '2026-11-01',
        'records': {'甲橋': record('甲橋', '2026-10-01', people=''), '乙橋': record('乙橋', '2026-10-02', people='')}}), encoding='utf-8')
    paper_records.save_scan(tmp_path / 'paper', '115雲林測試', [record('甲橋', '2026-10-01', agency='雲林縣政府')], [], scanned_to='2026-11-09')
    names = paper_records.books_of(tmp_path / 'paper', tmp_path / 'sched', '雲林縣政府')
    loaded = paper_records.load_county(tmp_path / 'paper', tmp_path / 'sched', '雲林縣政府', names)
    assert names == ['115雲林測試'] and [r['inspectors'] for r in loaded['records']] == ['王測試、李測試', '']
    assert paper_records.default_books(['114雲林', '115雲林'], date(2026, 7, 1)) == ['115雲林']


def test_people_text():
    assert paper_records.people_of('王測試、李測試,陳測試') == ['王測試', '李測試', '陳測試']
    assert paper_records.people_of('王測試 李測試') == ['王測試', '李測試'] and paper_records.people_of('') == []


# ---------------------------------------------------------------- 計算
def test_days_calendar_people_and_progress():
    records = [record('甲橋', '2026-11-03'), record('乙橋', '2026-11-03', '林內', '王測試、李測試、陳測試'), record('丙橋', '2026-11-07')]
    report = month_reports(profile(total=10), data(*records), {}, 2026, TODAY)[11]
    days = {d.day.day: d.value for d in report.days}
    assert (days[1]['cal'], days[1]['work'], days[1]['am']) == (1, '休假日', 0)      # 起算日是星期日
    assert (days[2]['am'], days[2]['work'], days[2]['plan'], days[2]['actual']) == (2, '橋梁管理系統資料維護及修正', 0.005, 0.005)
    assert days[3]['am'] == 6 and days[3]['work'] == '外業檢測及成果上傳管理系統：斗六、林內'
    assert days[3]['actual'] == pytest.approx(0.09 + 2 / 10 * 0.8 / 2)      # 只上傳、還沒填系統：算一半
    assert days[7]['am'] == 4                                                       # 星期六有檢測：列為出勤
    assert (days[25]['am'], days[25]['work'], days[25]['actual'], days[25]['cal']) == (None, None, None, 25)   # 還沒到
    assert days[28]['work'] == '休假日'
    assert report.done == report.total_done == 3 and '累計完成3座' in report.summary and '實際進度21%' in report.summary
    assert not any('休假日有出勤' in text for _level, text in checks(profile(total=10), data(*records), report, TODAY))


def test_manual_values_carry_forward():
    manual = {(date(2026, 11, 10), 'cal'): 5, (date(2026, 11, 10), 'plan'): 0.2, (date(2026, 11, 4), 'am'): 9}
    report = month_reports(profile(), data(), manual, 2026, TODAY)[11]
    days = {d.day.day: d.value for d in report.days}
    assert days[11]['cal'] == 6 and days[11]['plan'] == pytest.approx(0.205)
    assert report.people[0] == report.people[1] + 7


def test_same_bridge_counts_once_and_totals_follow_contract():
    records = [record('甲橋', '2026-10-05'), record('甲橋', '2026-11-05'), record('舊橋', '2026-05-05')]
    reports = month_reports(profile(), data(*records), {(date(2026, 3, 2), 'am'): 50}, 2026, TODAY)
    assert (reports[10].done, reports[11].done, reports[11].total_done) == (1, 0, 1)
    assert reports[8].people_total == (0, 0)                                         # 合約開始前不列入彙計
    assert reports[11].people_total[0] == sum(reports[m].people[0] for m in (9, 10, 11))


def test_workday_plan_and_nantou_text():
    records = [record('甲橋', '2026-11-03', '集集'), record('乙橋', '2026-11-03', '名間'), record('丙橋', '2026-11-03', '名間')]
    report = month_reports(profile('南投', plan_mode='workday'), data(*records), {}, 2026, TODAY)[11]
    days = {d.day.day: d.value for d in report.days}
    assert days[3]['work'] == '名間鄉及集集鎮車行橋梁檢測'
    assert days[8]['plan'] == days[7]['plan'] == days[6]['plan'] == pytest.approx(0.02)
    assert report.summary == '1.辦理車行橋梁定期檢測作業，本月完成集集鎮1座、名間鄉2座，合計3座。'


def test_checks_report_missing_previous_year():
    reports = month_reports(profile(), data(), {}, 2027, date(2027, 1, 20))
    texts = [t for level, t in checks(profile(), data(), reports[1], date(2027, 1, 20)) if level == 'red']
    assert any('沒有 115 年度報表' in t for t in texts)
    assert not any('年度報表' in t for _l, t in checks(profile(), data(), reports[1], date(2027, 1, 20), {2026, 2027}))


def test_small_helpers():
    assert percent(0.355) == '35.5%' and percent(0.240264) == '24.03%' and percent(1.0, 0) == '100%'
    assert parse_day('115.7.1') == parse_day('2026-07-01') == date(2026, 7, 1) and parse_day('115.13.1') is None
    assert full_town('雲林', '14.西螺鎮') == full_town('雲林', '西螺') == '西螺鎮' and full_town('雲林', '台西') == '臺西鄉'


# ---------------------------------------------------------------- 年度報表
def test_year_book_keeps_what_people_changed(tmp_path):
    prof, path = profile(), tmp_path / '年度.xlsx'
    first = data(record('甲橋', '2026-11-03'))
    monthly_book.write_year(path, prof, first, month_reports(prof, first, {}, 2026, TODAY))
    assert monthly_book.read_manual(path, profile()) == {}
    book = load_workbook(path)
    assert book.sheetnames[:12] == [f'115.{m:02d}' for m in range(1, 13)] and book['程式紀錄'].sheet_state == 'hidden'
    sheet = book['115.11']
    assert sheet['G7'].value == '休假日' and sheet['A7'].fill.fill_type == 'solid' and sheet['B38'].value == "=B37+'115.10'!B39"
    sheet['O10'], sheet['B9'], sheet['G11'] = '測字第1號', 6, None                       # 在 Excel 裡改
    book.create_sheet('自己的筆記')['A1'] = '保留'
    book.save(path)
    manual = monthly_book.read_manual(path, profile())
    assert manual == {(date(2026, 11, 4), 'remark'): '測字第1號', (date(2026, 11, 3), 'am'): 6, (date(2026, 11, 5), 'work'): None}
    # 之後多了檢測資料：自動格更新，人工格不動
    later = data(record('甲橋', '2026-11-03'), record('乙橋', '2026-11-04'))
    monthly_book.write_year(path, prof, later, month_reports(prof, later, manual, 2026, TODAY))
    book = load_workbook(path)
    assert book['115.11']['G10'].value.endswith('斗六') and book['115.11']['O10'].value == '測字第1號' and book['115.11']['B9'].value == 6
    assert book['自己的筆記']['A1'].value == '保留' and monthly_book.read_manual(path, profile()) == manual


def test_foreign_workbook_is_not_overwritten(tmp_path):
    path = tmp_path / '別的.xlsx'
    Workbook().save(path)
    with pytest.raises(ValueError, match='不是本程式建立'):
        monthly_book.read_manual(path, profile())


def test_locked_book_says_close_excel(tmp_path, monkeypatch):
    def locked(*_args):
        raise PermissionError('使用中')
    monkeypatch.setattr(monthly_book.os, 'replace', locked)
    prof = profile()
    with pytest.raises(PermissionError, match='請先關閉 Excel'):
        monthly_book.write_year(tmp_path / 'a.xlsx', prof, data(), month_reports(prof, data(), {}, 2026, TODAY))
    assert list(tmp_path.iterdir()) == []


def test_month_output_has_plain_numbers(tmp_path):
    prof, records = profile(), data(record('甲橋', '2026-11-03'))
    report = month_reports(prof, records, {}, 2026, TODAY)[11]
    sheet = load_workbook(monthly_book.write_month(tmp_path / '月.xlsx', prof, records, report)).active
    values = [c.value for row in sheet.iter_rows() for c in row if c.value is not None]
    assert not any(isinstance(v, str) and v.startswith('=') for v in values)
    assert sheet['B37'].value == report.people[0] and sheet['D38'].value == report.people_total[0] * 4 and sheet['Q9'].value is None


def test_old_report_import(tmp_path):
    book = Workbook()
    sheet = book.active
    sheet['K1'], sheet['A3'], sheet['D3'] = '中華民國：115 年 11 月份', '工   程   名   稱', '舊測試案'
    sheet['H3'], sheet['I3'], sheet['J3'], sheet['K3'] = '簽訂約日期', '115.9.1', '承 包 商', '測試公司'
    for ref, text in (('A5', '日'), ('G5', '主   要   工   作   項   目'), ('M5', '預定進度'), ('N5', '實際進度'), ('O5', '備'), ('O6', '註')):
        sheet[ref] = text
    for day in range(1, 31):
        sheet.cell(6 + day, 1).value, sheet.cell(6 + day, 2).value, sheet.cell(6 + day, 3).value = day, 0, 0
    sheet['B8'] = sheet['C8'] = 2
    sheet['G8'], sheet['O8'], sheet['A39'] = '測試橋會勘', '測字第2號', '當月成果說明：\n1.測試'
    path = tmp_path / '舊.xlsx'
    book.save(path)
    header, values, months = monthly_book.read_old_report(path, 2026)
    assert months == [11] and header == {'title': '舊測試案', 'sign_date': '115.9.1', 'sign_label': '簽訂約日期', 'contractor': '測試公司'}
    kept = monthly_book.differences(month_reports(profile(), data(), {}, 2026, TODAY), values, date(2026, 9, 1), TODAY)
    assert kept[date(2026, 11, 2), 'work'] == '測試橋會勘' and kept[date(2026, 11, 2), 'remark'] == '測字第2號'
    assert kept[date(2026, 11, 1), SUMMARY] == '1.測試'
    assert (date(2026, 11, 2), 'am') not in kept and not any(day > TODAY for day, _name in kept)
    assert monthly_book.read_old_report(path, 2025)[2] == []
    with pytest.raises(ValueError, match='另存成 .xlsx'):
        monthly_book.read_old_report(tmp_path / '舊.xls', 2026)


# ---------------------------------------------------------------- 附件
def test_attachments(tmp_path):
    from docx import Document
    records = data(record('甲橋', '2026-11-03'), record('乙橋', '2026-11-04', '林內'), record('丙橋', '2026-11-05', '林內'),
                   record('丁橋', '2026-11-05', '林內'))
    prof = profile(towns={'斗六市': {'walk': 1}, '林內鄉': {'note': '新增檢測'}}, duration=200)
    report = month_reports(prof, records, {}, 2026, TODAY)[11]
    rows = monthly_attach.town_rows(prof, records, report)
    assert rows[9] == (10, '斗六', 8, 1, 1, '', '') and rows[10] == (11, '林內', 2, 0, 3, 1, '新增檢測') and rows[-1][2:5] == (10, 1, 4)
    document = Document(monthly_attach.write_progress_report(tmp_path / 'a.docx', prof, records, report))
    text = '\n'.join(p.text for p in document.paragraphs)
    assert '斗六市1座、林內鄉3座，共完成4座橋梁' in text and '116年5月19日前' in text and len(document.tables[0].rows) == 22
    miaoli = profile('苗栗')
    listed = data(record('甲橋', '2026-11-03', '頭份'))
    report = month_reports(miaoli, listed, {}, 2026, TODAY)[11]
    sheet = load_workbook(monthly_attach.write_bridge_list(tmp_path / 'b.xlsx', miaoli, report)).active
    assert [c.value for c in sheet[4]][:5] == [1, '2026/11/3', '頭份', '甲橋', '王測試、李測試']


def test_profile_round_trip(tmp_path):
    save_profile(tmp_path, {**profile(), 'books': ['115測試'], 'total': 756})
    loaded = load_profile(tmp_path, '雲林')
    assert loaded['total'] == 756 and loaded['books'] == ['115測試'] and load_profile(tmp_path, '苗栗')['title'] == ''


# ---------------------------------------------------------------- 頁面
class Window:
    """頁面用到的主視窗介面。"""
    def __init__(self, folder):
        self.scan_dir, self.saved, self.lines, self.busy = folder / 'scan', {}, [], False
        self.folder = folder

    def _active_schedule_dir(self):
        return self.folder / 'sched'

    def layout_ratios(self):
        return self.saved

    def remember_setting(self, key, value):
        self.saved[key] = value

    def log(self, text):
        self.lines.append(text)


@pytest.fixture
def page(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication, QWidget
    app = QApplication.instance() or QApplication([])
    from bridgefill.ui import monthly_page

    class Host(Window, QWidget):
        def __init__(self, folder):
            QWidget.__init__(self)
            Window.__init__(self, folder)

    class Day(date):
        @classmethod
        def today(cls):
            return cls(2026, 11, 20)
    monkeypatch.setattr(monthly_page, 'date', Day)
    monkeypatch.setattr(monthly_page.QDesktopServices, 'openUrl', lambda *_a: True)
    monkeypatch.setattr(monthly_page.QMessageBox, 'question', lambda *_a, **_k: monthly_page.QMessageBox.StandardButton.Yes)
    host = Host(tmp_path)
    widget = monthly_page.MonthlyPage(host)
    save_profile(widget.folders['profile'], profile(total=10))
    paper_records.save_scan(widget.folders['paper'], '115測試', [record('甲橋', '2026-11-03', agency='雲林縣政府')],
                            [{'name': '甲橋', 'sheet': '10.斗六市'}], scanned_to='2026-11-20')
    widget.activate()
    widget._keep = (app, host)
    yield widget
    widget.pending.clear()
    host.deleteLater()


def cell(page, day, name):
    from bridgefill.ui.monthly_page import COLUMNS
    return page.table.item(day - 1, [c[0] for c in COLUMNS].index(name))


def test_page_creates_year_book_and_saves_edits(page):
    assert page.book_file().is_file() and cell(page, 3, 'work').text().endswith('斗六') and cell(page, 1, 'cal').text() == '1'
    cell(page, 10, 'plan').setText('20')
    assert cell(page, 11, 'plan').text() == '20.5%' and page.pending and '尚未存檔' in page.status.text()
    page.summary_edit.setPlainText('自己寫的說明')
    assert page.flush() and not page.pending
    page.reload()
    assert cell(page, 10, 'plan').text() == '20%' and page.summary_edit.toPlainText() == '自己寫的說明'
    page.table.setCurrentItem(cell(page, 10, 'plan'))
    page.restore_selected()
    page.set_value(page._first(), SUMMARY, __import__('bridgefill.ui.monthly_page', fromlist=['RESTORE']).RESTORE)
    assert page.flush() and cell(page, 10, 'plan').text() == '4.5%' and '累計完成1座' in page.summary_edit.toPlainText()


def test_page_keeps_edits_when_excel_has_the_book(page, monkeypatch):
    from bridgefill.ui import monthly_page
    cell(page, 4, 'am').setText('7')

    def locked(*_args):
        raise PermissionError('請先關閉 Excel')
    monkeypatch.setattr(monthly_page.monthly_book, 'write_year', locked)
    monkeypatch.setattr(monthly_page.QMessageBox, 'warning', lambda *_a: None)
    page.set_county('苗栗')
    assert page.county == '雲林' and page.pending and '關閉 Excel' in page.status.text() and page.county_buttons['雲林'].isChecked()


def test_page_rejects_bad_number(page, monkeypatch):
    from bridgefill.ui import monthly_page
    shown = []
    monkeypatch.setattr(monthly_page.QMessageBox, 'information', lambda *a: shown.append(a[-1]))
    cell(page, 4, 'am').setText('兩人')
    assert shown and not page.pending and cell(page, 4, 'am').text() == '2'


def test_page_exports_month(page):
    page.export()
    names = sorted(p.name for p in (page.folders['output'] / '雲林縣政府' / '115年11月').iterdir())
    assert names == ['115年11月工作月報表.xlsx', '115年11月附件、定期檢測進度報告.docx']
    page.set_doc(1)
    assert page.table.item(9, 1).text() == '斗六' and page.table.item(9, 4).text() == '1'


def test_page_does_not_create_books_before_contract(page):
    page.year = 2025
    page.reload()
    assert not page.book_file().is_file() and any('合約開始之前' in t for _l, t in page.checks())


def test_settings_dialog_round_trip(page):
    from bridgefill.ui.monthly_settings import MonthlySettingsDialog
    dialog = MonthlySettingsDialog(page, page.profile, ['115測試'], ['115測試'], {'斗六市': 1})
    assert dialog.values() == {**page.profile}
    dialog.town_table.item(9, 3).setText('2')
    dialog.fields['total'].setValue(20)
    values = dialog.values()
    assert values['towns'] == {'斗六市': {'walk': 2}} and values['total'] == 20 and values['books'] == []
    dialog.town_table.item(9, 3).setText('二')
    with pytest.raises(ValueError):
        dialog.values()


def test_page_cleans_only_its_own_photos(page, monkeypatch):
    from bridgefill.core.picture_cache import clean
    from bridgefill.ui import monthly_photos
    store, boxes = page.photos, monthly_photos.QMessageBox
    assert store.label.text() == '護欄照片暫存 0 張' and not store.button.isEnabled()
    mine, other = store.root() / '2026-11-03-1' / 'a.jpg', store.root().parent / '雲林縣政府' / 'b.jpg'
    for path in (mine, other):
        path.parent.mkdir(parents=True)
        path.write_bytes(b'x' * 2048)
    page.reload()
    assert '1 張（2.0 KB）' in store.label.text() and store.button.isEnabled()
    monkeypatch.setattr(boxes, 'question', lambda *_a: boxes.StandardButton.No)
    store.button.click()
    assert mine.is_file()
    monkeypatch.setattr(boxes, 'question', lambda *_a: boxes.StandardButton.Yes)
    store.button.click()
    assert not mine.exists() and other.is_file() and not store.button.isEnabled()
    assert any('清理護欄照片 1 張' in line for line in page.win.lines)
    assert clean(other.parent) == (0, 0) and other.is_file()                 # 其他資料夾一律不清
    page.export()
    assert store.isEnabled()
