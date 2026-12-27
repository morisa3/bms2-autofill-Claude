"""9.13：月報字級比照各縣市原報表、列印範圍外沒有內容、派工欄位可插入與改名、同一縣市多份合約。橋名、合約皆為虛構。"""
from datetime import date

import pytest
from openpyxl import Workbook, load_workbook
from test_monthly_dispatch import city, days_of, scanned, taichung  # noqa: F401
from test_monthly_report import TODAY, data, page, profile, record  # noqa: F401

from bridgefill.core import monthly_book, monthly_dispatch
from bridgefill.core.monthly_calc import checks, month_reports
from bridgefill.core.monthly_profile import add_contract, contracts, load_profile, remove_contract, save_profile


def write(path, prof, info, manual=None):
    monthly_book.write_year(path, prof, info, month_reports(prof, info, manual or {}, 2026, TODAY))
    return load_workbook(path)


def outside(sheet, last):
    return [c.coordinate for row in sheet.iter_rows(min_col=last + 1, max_col=60) for c in row if c.value is not None or c.has_style and c.border.left.style]


# ---------------------------------------------------------------- 版面
@pytest.mark.parametrize(('county', 'sizes'), [
    ('雲林', {'A3': 14, 'D3': 12, 'I4': 14, 'A9': 12, 'B9': 14, 'F9': 14, 'G9': 12, 'M9': 12, 'O9': 12, 'A37': 10, 'A38': 12, 'B37': 12, 'A39': 14}),
    ('苗栗', {'A3': 14, 'D3': 12, 'I4': 14, 'A9': 14, 'B9': 14, 'F9': 14, 'G9': 12, 'M9': 14, 'O9': 12, 'A37': 10, 'A38': 12, 'B37': 14, 'A39': 14}),
    ('南投', {'A3': 14, 'D3': 12, 'I4': 10, 'A9': 14, 'B9': 14, 'F9': 14, 'G9': 12, 'K9': 14, 'M9': 14, 'O9': 12, 'A37': 10, 'B37': 14, 'A39': 14}),
    ('臺中', {'A3': 16, 'D3': 16, 'I4': 16, 'A9': 14, 'B9': 16, 'F9': 16, 'G9': 16, 'M9': 14, 'A37': 14, 'B37': 14, 'A39': 16}),
])
def test_font_sizes_follow_old_reports(tmp_path, county, sizes):
    prof, info = (taichung(term_text='270日曆天'), scanned()) if county == '臺中' else (profile(county, term_text='270日曆天'), data(record('甲橋', '2026-11-03')))
    report = month_reports(prof, info, {}, 2026, TODAY)[11]
    out = load_workbook(monthly_book.write_month(tmp_path / '月.xlsx', prof, info, report)).active
    year = write(tmp_path / '年.xlsx', prof, info)[monthly_book.sheet_name(prof, 2026, 11)]
    for sheet in (out, year):
        assert {ref: sheet[ref].font.size for ref in sizes} == sizes and sheet['G1'].font.size == 20
        assert sheet.max_column == 15 and not outside(sheet, 15) and 'H3:H4' not in [str(m) for m in sheet.merged_cells.ranges]


def test_long_work_makes_the_row_higher(tmp_path):
    prof = taichung()
    report = month_reports(prof, scanned(), {(date(2026, 11, 4), 'work'): '\n'.join(['測試內容'] * 7)}, 2026, TODAY)[11]
    sheet = load_workbook(monthly_book.write_month(tmp_path / '月.xlsx', prof, scanned(), report)).active
    assert 'H3:H4' in [str(m) for m in sheet.merged_cells.ranges]                             # 沒有工程期限：日期欄上下合併
    assert sheet.row_dimensions[10].height > 150 and sheet.row_dimensions[13].height == 40


# ---------------------------------------------------------------- 舊檔換新版面
def old_book(path, base=None):
    """9.12 的年度報表：輔助欄在 Q～T。"""
    book = Workbook()
    sheet = book.active
    sheet.title = '115.11'
    log = book.create_sheet('程式紀錄')
    for day in range(1, 31):
        sheet.cell(6 + day, 1).value = day
        sheet.cell(6 + day, 17).value = 3
        if base and day >= 5:
            sheet.cell(6 + day, 20).value = 0.09 if day > 5 else base
            log.append([f'2026-11-{day:02d}|base', '0.09'])
    sheet['O10'] = '測字第1號'
    sheet['A39'] = '當月成果說明：\n自己寫的'
    book.create_sheet('自己的筆記')['A1'] = '保留'
    book.save(path)


def test_old_book_is_redrawn_without_losing_input(tmp_path):
    path, prof, info = tmp_path / '年.xlsx', profile(), data(record('甲橋', '2026-11-03'))
    old_book(path, base=0.12)
    state = monthly_book.read_book(path, prof)
    assert state.found and not state.current and state.manual[date(2026, 11, 5), 'base'] == 0.12
    book = write(path, prof, info, state.manual)
    sheet = book['115.11']
    assert sheet['O10'].value == '測字第1號' and not outside(sheet, 15) and book['自己的筆記']['A1'].value == '保留'
    again = monthly_book.read_book(path, prof)
    assert again.current and again.manual[date(2026, 11, 5), 'base'] == 0.12 and again.manual[date(2026, 11, 1), 'summary'] == '自己寫的'
    assert again.manual == state.manual
    backup = load_workbook(tmp_path / '年(重排前備份).xlsx')
    assert backup['115.11']['Q7'].value == 3
    stamp = (tmp_path / '年(重排前備份).xlsx').stat().st_mtime_ns
    write(path, prof, info, again.manual)
    assert (tmp_path / '年(重排前備份).xlsx').stat().st_mtime_ns == stamp       # 版面沒變就不再重排


# ---------------------------------------------------------------- 派工欄位
def test_dispatch_numbers_and_order():
    assert [monthly_dispatch.numeral(n) for n in (1, 10, 12, 20, 35)] == ['一', '十', '十二', '二十', '三十五']
    prof = taichung()
    name = monthly_dispatch.add(prof, '錨座檢視進度', 'p1')
    assert list(monthly_dispatch.used(prof)) == ['p1', name, 'p2', 'p3'] and monthly_dispatch.title(prof, 'p2') == '二派工作進度'
    monthly_dispatch.rename(prof, 'p2', '五派工作進度')
    assert monthly_dispatch.title(prof, 'p2') == '五派工作進度' and monthly_dispatch.word(prof, 'p2') == '第二次派工'
    assert monthly_dispatch.next_number(['五派工作進度', '六派工作進度'], '五派工作進度') == 7


def test_inserting_a_dispatch_keeps_filled_progress(tmp_path):
    path, prof, manual = tmp_path / '年.xlsx', taichung(), {(date(2026, 11, 4), 'p1'): 0.4, (date(2026, 11, 6), 'p2'): 0.3}
    write(path, prof, scanned(), manual)
    monthly_dispatch.add(prof, '補派工作進度', 'p1')
    assert monthly_book.read_manual(path, prof) == manual
    sheet = write(path, prof, scanned(), manual)['115-11']
    assert [sheet.cell(5, c).value for c in range(13, 17)] == ['一派工作進度', '補派工作進度', '二派工作進度', '備註']
    assert sheet['M10'].value == 0.4 and sheet['O12'].value == 0.3 and monthly_book.read_manual(path, prof) == manual


def test_columns_changed_in_excel(tmp_path):
    path, prof = tmp_path / '年.xlsx', taichung()
    book = write(path, prof, scanned(), {(date(2026, 11, 4), 'p1'): 0.4})
    sheet = book['115-11']
    for area in list(sheet.merged_cells.ranges):
        sheet.unmerge_cells(str(area))
    sheet.insert_cols(14)
    sheet['N5'], sheet['N12'] = '補派工作進度', 0.2
    book['115-10']['M5'] = '甲派工作進度'
    book.save(path)
    state = monthly_book.read_book(path, prof)
    assert state.added == [('補派工作進度', 'p1', date(2026, 11, 1))] and state.renamed == {'p1': '甲派工作進度'}
    monthly_dispatch.rename(prof, 'p1', '甲派工作進度')
    name = monthly_dispatch.add(prof, '補派工作進度', 'p1', start='115.11.1')
    manual = monthly_book.read_manual(path, prof)
    assert manual[date(2026, 11, 6), name] == 0.2 and manual[date(2026, 11, 4), 'p1'] == 0.4
    book = write(path, prof, scanned(), manual)
    assert [book['115-11'].cell(5, c).value for c in range(13, 17)] == ['甲派工作進度', '補派工作進度', '二派工作進度', '備註']
    assert book['115-10']['N5'].value == '備註' and monthly_book.read_manual(path, prof) == manual


def test_page_adopts_columns_from_excel(city):  # noqa: F811
    path = city.book_file()
    book = load_workbook(path)
    book['115-11']['N5'] = '橋梁補測進度'
    book.save(path)
    city.reload()
    assert '橋梁補測進度' in [c[1].replace('\n', '') for c in city.columns()]
    assert monthly_dispatch.title(load_profile(city.folders['profile'], '臺中'), 'p2') == '橋梁補測進度'


def test_dispatch_table_edits(city):  # noqa: F811
    from bridgefill.ui.monthly_dispatch_table import START, TITLE, DispatchTable
    widget = DispatchTable(taichung())
    widget.table.setCurrentCell(0, 0)
    widget.insert()
    assert widget.text(1, TITLE) == '四派工作進度' and list(widget.values()) == ['1', '4', '2', '3']
    widget.move_row(-1)
    assert list(widget.values()) == ['4', '1', '2', '3']
    widget.delete()
    widget.insert()                                                                          # 刪掉的編號不再用
    assert '4' not in widget.values() and widget.table.rowCount() == 4
    widget.table.item(0, TITLE).setText('二派工作進度')
    with pytest.raises(ValueError, match='重複'):
        widget.values()
    widget.table.item(0, TITLE).setText('五派工作進度')
    widget.table.item(0, START).setText('下個月')
    with pytest.raises(ValueError, match='日期'):
        widget.values()


# ---------------------------------------------------------------- 工作表標題與合約
def test_sheet_title_follows_setting_and_excel(tmp_path):
    path, prof, info = tmp_path / '年.xlsx', profile(), data(record('甲橋', '2026-11-03'))
    book = write(path, prof, info, {(date(2026, 11, 4), 'remark'): '甲'})
    book['115.10'].title = '十月修正版'
    book.save(path)
    prof['sheet_title'] = '{年}-{月}(測試)'
    assert monthly_book.read_manual(path, prof) == {(date(2026, 11, 4), 'remark'): '甲'}
    book = write(path, prof, info, monthly_book.read_manual(path, prof))
    assert book.sheetnames[8:11] == ['115-9(測試)', '十月修正版', '115-11(測試)'] and len(book.sheetnames) == 13
    assert book['115-11(測試)']['B38'].value == "=B37+'十月修正版'!B39"
    book = write(path, prof, info)
    assert '十月修正版' in book.sheetnames and '115-10(測試)' not in book.sheetnames


def test_second_contract_has_its_own_sheets(tmp_path):
    folder, path = tmp_path / 'p', tmp_path / '年.xlsx'
    first = taichung(end_date='115.11.10')
    save_profile(folder, first)
    number = add_contract(folder, first, '後擴')
    second = load_profile(folder, '臺中', number)
    assert contracts(folder, '臺中') == [('', '合約1'), ('2', '後擴')] and second['sheet_title'] == '{年}-{月}(後擴)'
    assert second['contractor'] == '測試公司' and not second['title'] and second['dispatch'] == {}
    second.update(title='測試後續案', sign_date='115.11.4', start_date='115.11.4', dispatch={'5': {'mode': 'count', 'title': '五派工作進度', 'total': 4}})
    save_profile(folder, second)
    assert load_profile(folder, '臺中')['title'] == '測試檢測案'
    one = {(date(2026, 11, 4), 'p1'): 0.4}
    write(path, first, scanned(), one)
    assert not monthly_book.read_book(path, second).found
    two = {(date(2026, 11, 6), 'remark'): '後擴的備註'}
    book = write(path, second, scanned(), two)
    assert book.sheetnames[9:13] == ['115-10', '115-11', '115-11(後擴)', '115-12(後擴)']                   # 結束後、開始前的月份不建立
    assert book['115-11(後擴)']['M5'].value == '五派工作進度' and book['115-11(後擴)']['B38'].value.endswith('+0')
    assert monthly_book.read_manual(path, first) == one and monthly_book.read_manual(path, second) == two
    write(path, first, scanned(), one)
    assert monthly_book.read_manual(path, second) == two
    report, days = days_of(first)
    assert days[11].value['work'] is None and days[11].value['cal'] is None and report.total_done == 3
    late = month_reports(first, scanned(), {}, 2026, date(2026, 12, 20))[12]
    assert any('合約結束之後' in t for _l, t in checks(first, scanned(), late, TODAY))
    remove_contract(folder, '臺中', number)
    assert contracts(folder, '臺中') == [('', '合約1')] and add_contract(folder, first, '新案') == '3'


def test_old_report_picks_the_sheet_of_this_contract(tmp_path):
    book = Workbook()
    book.remove(book.active)
    for title, name, work, month in (('115-11(後擴)', '測試後續案', '後擴工作', 11), ('115-11', '測試檢測案', '原約工作', 11),
                                     ('115-12(後擴)', '測試後續案', '後擴工作', 12)):
        sheet = book.create_sheet(title)
        sheet['K1'], sheet['A3'], sheet['D3'], sheet['A5'], sheet['G5'] = f'中華民國:  115年{month}月份', '工 程 名 稱', name, '日', '主要工作項目'
        sheet['M5'], sheet['N5'], sheet['A7'], sheet['G7'] = '五派工作進度', '備', 1, work
    book.save(tmp_path / '舊.xlsx')

    def work_of(**extra):
        values = monthly_book.read_old_report(tmp_path / '舊.xlsx', 2026, taichung(title='', **extra))[1]
        return values.get((date(2026, 11, 1), 'work'))
    assert work_of() == '原約工作' and work_of(contract='2', sheet_title='{年}-{月}(後擴)') == '後擴工作'
    assert monthly_book.read_old_report(tmp_path / '舊.xlsx', 2026, taichung())[2] == [11]              # 12 月只有後擴的
    assert work_of(contract='3', sheet_title='{年}-{月}(其他)') is None


def test_page_switches_contracts(city, monkeypatch):  # noqa: F811
    from bridgefill.ui import monthly_contracts
    monkeypatch.setattr(monthly_contracts.QInputDialog, 'getText', lambda *_a: ('後擴', True))
    opened = []
    monkeypatch.setattr(city, 'open_settings', lambda: opened.append(city.contract))
    city.contract_box.add()
    assert city.contract == '2' and opened == ['2'] and city.contract_box.currentText() == '合約：後擴'
    save_profile(city.folders['profile'], {**city.profile, 'title': '測試後續案', 'sign_date': '115.11.4', 'start_date': '115.11.4',
                                          'dispatch': {'5': {'mode': 'manual', 'title': '五派工作進度'}}})
    city.reload()
    assert '115-11(後擴)' in load_workbook(city.book_file()).sheetnames
    assert city.output_files()[0].name == '115年11月(後擴)工作月報表.xlsx'
    city.set_county('雲林')
    assert city.contract == ''
    city.set_county('臺中')
    assert city.contract == '2'                                                              # 記住上次看的合約
    monkeypatch.setattr(monthly_contracts.QMessageBox, 'question', lambda *_a: monthly_contracts.QMessageBox.StandardButton.Yes)
    city.contract_box.remove()
    assert city.contract == '' and city.output_files()[0].name == '115年11月工作月報表.xlsx'
