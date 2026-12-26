"""9.3：工作月報自動帶入人數與工作項目、比照 Excel 的輸入方式、快速標籤。橋名、人名、文號皆為虛構。"""
from datetime import date

import pytest
from test_monthly_report import TODAY, cell, data, page, profile, record  # noqa: F401

from bridgefill.core import fill_done, monthly_tags, paper_records
from bridgefill.core.monthly_calc import month_reports


def november(prof, info, manual=None):
    report = month_reports(prof, info, manual or {}, 2026, TODAY)[11]
    return {d.day.day: d for d in report.days}


# ---------------------------------------------------------------- 自動帶入
def test_people_follow_inspectors():
    records = [record('甲橋', '2026-11-03', people='王測試'), record('乙橋', '2026-11-03', people='李測試'),
               record('丙橋', '2026-11-04', people='王測試'), record('丁橋', '2026-11-05', people='外測試、包測試'),
               record('戊橋', '2026-11-07', people='外測試、包測試'), record('己橋', '2026-11-09', people=''),
               record('庚橋', '2026-11-10', people='王測試、外測試、包測試')]
    days = november(profile(outsource=['外測試', '包測試']), data(*records))
    assert [days[n].value['am'] for n in (3, 4, 5, 7, 9, 10, 8)] == [4, 2, 2, 2, 2, 4, 0]
    assert all(days[n].value['am'] == days[n].value['pm'] for n in range(1, 21))
    kept = november(profile(), data(*records), {(date(2026, 11, 3), 'am'): 8})
    assert (kept[3].value['am'], kept[3].value['pm']) == (8, 4)


def test_work_items_follow_inspections_and_filling():
    records = [record('甲橋', '2026-11-03'), record('乙橋', '2026-11-04', '林內')]
    fills = {'2026-11-04': ['斗六', '林內', '林內'], '2026-11-05': ['西螺'], '2026-11-07': ['斗六']}
    days = november(profile(), data(*records, fills=fills))
    assert days[3].value['work'] == '外業檢測及成果上傳管理系統：斗六'
    assert days[4].value['work'] == '外業檢測及成果上傳管理系統：林內\n橋梁管理系統資料維護及修正：林內、斗六'
    assert days[5].value['work'] == '橋梁管理系統資料維護及修正：西螺' and days[6].value['work'] == '橋梁管理系統資料維護及修正'
    assert days[7].value['work'] == '休假日\n橋梁管理系統資料維護及修正：斗六' and days[7].value['am'] == 0
    days = november(profile(), data(record('丙橋', '2026-11-07'), fills=fills))
    assert days[7].value['work'] == '休假日\n外業檢測及成果上傳管理系統：斗六\n橋梁管理系統資料維護及修正：斗六' and days[8].value['work'] == '休假日'


def test_work_items_per_county():
    records, fills = [record('甲橋', '2026-11-03', '公館'), record('乙橋', '2026-11-04', '公館')], {'2026-11-04': ['銅鑼']}
    days = november(profile('苗栗'), data(*records, fills=fills))
    assert days[3].value['work'] == '外業檢測及成果上傳管理系統：公館\n橋梁管理系統資料維護及修正：公館'
    assert days[4].value['work'] == '外業檢測及成果上傳管理系統：公館\n橋梁管理系統資料維護及修正：銅鑼'
    records, fills = [record('甲橋', '2026-11-03', '集集')], {'2026-11-03': ['集集'], '2026-11-04': ['集集']}
    days = november(profile('南投'), data(*records, fills=fills))
    assert days[3].value['work'] == '集集鎮車行橋梁檢測\n車行橋梁檢測成果內業整理' and days[4].value['work'] == '車行橋梁檢測成果內業整理'


def test_fill_dates_come_from_the_list_index(tmp_path):
    bridges = [{'name': '甲橋', 'sheet': '10.斗六市', 'inventory_id': '1', 'done_date': '2026-11-04'},
               {'name': '甲橋', 'sheet': '10.斗六市', 'inventory_id': '2', 'done_date': '2026-11-05'},
               {'name': '乙橋', 'sheet': '11.林內鄉', 'done_date': '2026-11-04'}, {'name': '丙橋', 'sheet': '11.林內鄉', 'inventory_id': '3'}]
    fill_done.save_index(tmp_path, '115測試', bridges, None)
    loaded = paper_records.load_county(tmp_path / 'paper', tmp_path, '雲林縣政府', ['115測試'])
    assert loaded['fills'] == {'2026-11-04': ['斗六市', '林內鄉'], '2026-11-05': ['斗六市']}
    assert loaded['townships'] == {'斗六市': 2, '林內鄉': 2}                              # 還沒重新掃描，應檢座數也算得出來
    assert fill_done.filled_by_day({}) == {} and fill_done.filled_by_day({'by_name': {'斗六|舊橋': 'manual'}}) == {}


def test_extra_sheets_use_the_real_town(tmp_path):
    first = [{'name': '甲橋', 'sheet': '10.斗六市', 'inventory_id': '1'}, {'name': '乙橋', 'sheet': '11.林內鄉', 'inventory_id': '2'}]
    extra = [{'name': '甲橋', 'sheet': '加強檢測', 'inventory_id': '1', 'done_date': '2026-11-04'},
             {'name': '丙橋', 'sheet': '加強檢測', 'inventory_id': '3', 'done_date': '2026-11-04'}]
    for name, rows in (('115甲', first), ('115乙', extra)):
        fill_done.save_index(tmp_path, name, rows, None)
    found = [{**record('丙橋', '2026-11-03', '加強檢測'), 'key': 'id:3', 'inventory_id': '3', 'town': '西螺'}]
    paper_records.save_scan(tmp_path / 'paper', '115乙', found, extra, scanned_to='2026-11-20', government='雲林縣政府')
    loaded = paper_records.load_county(tmp_path / 'paper', tmp_path, '雲林縣政府', ['115甲', '115乙'])
    assert loaded['townships'] == {'斗六市': 1, '林內鄉': 1, '西螺': 1}                    # 甲橋列在兩份總表，只算一座
    assert loaded['fills'] == {'2026-11-04': ['斗六市', '西螺']}
    days = november(profile(), loaded)
    assert days[3].value['work'].endswith('：西螺') and days[3].value['actual'] == pytest.approx(0.09 + 1 / 3 * 0.8 / 2, abs=1e-6)


def test_scan_job_starts_where_the_names_are_missing(tmp_path):
    begin, paper = date(2026, 9, 1), tmp_path / 'paper'

    def since():
        return paper_records.scan_job(paper, tmp_path, '雲林縣政府', ['甲', '乙'], begin).since

    def save(book, start, end, found=()):
        return paper_records.save_scan(paper, book, list(found), [], scanned_from=start, scanned_to=end, government='雲林縣政府')
    save('甲', '2026-01-01', '2026-11-10', [record('甲橋', '2026-11-03')])
    assert since() == '2026-09-01'                                                       # 乙還沒掃過檢測人員
    assert save('乙', '2026-11-10', '2026-11-20') and since() == '2026-09-01'            # 只掃過最近幾天
    save('乙', '2026-09-01', '2026-11-20')
    assert since() == '2026-11-10'                                                       # 接著最舊的一份
    save('乙', '2026-11-20', '')                                                         # 沒掃完不改區間
    save('甲', '2026-11-10', '2026-11-20')
    assert since() == '2026-11-20'
    save('甲', '2026-12-01', '2026-12-05')
    assert since() == '2026-09-01'                                                       # 中間有一段沒掃


def test_county_from_township_office():
    rows = [{'agency': '西螺鎮公所', 'place': '雲林縣西螺鎮'}] * 2 + [{'agency': '雲林縣政府'}]
    assert paper_records.county_of(rows) == '雲林縣政府'


def test_zero_total_is_reported():
    from bridgefill.core.monthly_calc import checks
    info = {**data(record('甲橋', '2026-11-03')), 'townships': {}}
    report = month_reports(profile(), info, {}, 2026, TODAY)[11]
    assert any(level == 'red' and '應檢座數是 0' in text for level, text in checks(profile(), info, report, TODAY))


# ---------------------------------------------------------------- 標籤
def test_tags_by_column_and_county():
    records = [record('甲橋', '2026-11-03')]
    manual = {(date(2026, 11, n), 'work'): '整理竣工資料' for n in (10, 11)} | {(date(2026, 11, 9), 'remark'): '測字第1150000001號',
              (date(2026, 11, 10), 'remark'): '本公司於115年11月10日以測字第1150000002號函提送。'}
    days = november(profile(), data(*records), manual)
    listed = list(days.values())

    def texts(name, n, prof=None):
        return [t.text for t in monthly_tags.tags_for(name, prof or profile(), listed, days[n], manual)]
    assert texts('am', 4) == ['0', '2', '4', '6', '8', '10', '12'] and texts('cal', 4) == texts('plan', 4) == texts('abnormal', 4) == []
    work = texts('work', 4)
    assert work[0] == '外業檢測及成果上傳管理系統：斗六' and '橋梁管理系統資料維護及修正：斗六' in work and '整理竣工資料' in work
    assert texts('work', 7)[:2] == ['休假日', '國定假日'] and '休假日' not in work
    assert texts('remark', 16)[:2] == ['測字第號', '雲交工養字第號']
    assert texts('remark', 16, profile('苗栗', doc_word='甲字第'))[0] == '115.11.16甲字第號'
    south = monthly_tags.tags_for('remark', profile('南投'), listed, days[16], manual)
    assert south[0].text == '本公司於115年11月16日以測字第號函提送。' and south[0].text[south[0].cursor:] == '號函提送。'


def test_toggle_lines():
    assert monthly_tags.toggle('甲', '乙') == '甲\n乙' and monthly_tags.toggle('甲\n乙', '乙') == '甲'
    assert monthly_tags.toggle('甲', '甲') is None and monthly_tags.toggle('甲', '乙', replace=True) == '乙'


# ---------------------------------------------------------------- 表格輸入
@pytest.fixture
def grid(page):  # noqa: F811
    from PySide6.QtTest import QTest
    page.resize(1500, 900)
    page.window().resize(1500, 900)
    page.window().show()
    page.show()
    page.window().activateWindow()
    page.table.setFocus()
    QTest.qWait(20)
    page.names = page.table.names

    def click(day, name):
        from PySide6.QtCore import Qt
        page.table.scrollToItem(cell(page, day, name))
        QTest.mouseClick(page.table.viewport(), Qt.MouseButton.LeftButton, pos=page.table.visualItemRect(cell(page, day, name)).center())

    def keys(text, *special):
        from PySide6.QtWidgets import QApplication
        for piece in (*text, *special):                     # 逐字送到目前有焦點的元件，和實際打字相同
            for one in piece if isinstance(piece, str) else [piece]:
                target = QApplication.focusWidget() or page.table
                QTest.keyClicks(target, one) if isinstance(one, str) else QTest.keyClick(target, *(one if isinstance(one, tuple) else (one,)))
                QApplication.processEvents()

    def where():
        return page.table.currentRow() + 1, page.names[page.table.currentColumn()]
    page.click, page.keys, page.where = click, keys, where
    yield page
    page.window().hide()


def value(page, day, name):  # noqa: F811
    return page.report.days[day - 1].value[name]


def test_click_then_type_like_excel(grid):
    from PySide6.QtCore import Qt
    enter, shift = Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier
    grid.click(4, 'am')
    grid.keys('8', enter)
    assert value(grid, 4, 'am') == 8 and grid.where() == (5, 'am') and not grid.table.editing()
    grid.keys('10', enter, enter, (enter, shift))                                       # 沒有輸入也會換格
    assert value(grid, 5, 'am') == 10 and grid.where() == (6, 'am')
    grid.keys('6', Qt.Key.Key_Down)
    assert value(grid, 6, 'am') == 6 and grid.where() == (7, 'am')
    grid.keys('3', Qt.Key.Key_Escape)
    assert value(grid, 7, 'am') == 0
    grid.click(4, 'am')
    grid.keys('', Qt.Key.Key_Delete)
    assert value(grid, 4, 'am') is None and 'am' in grid.report.days[3].manual


def test_enter_directions(grid):
    from PySide6.QtCore import Qt
    enter = Qt.Key.Key_Enter
    grid.enter_box.setCurrentIndex(grid.enter_box.findData('people'))
    grid.click(4, 'am')
    grid.keys('4', enter, '6', enter, '8', enter)
    assert (value(grid, 4, 'am'), value(grid, 4, 'pm'), value(grid, 5, 'am')) == (4, 6, 8) and grid.where() == (5, 'pm')
    grid.enter_box.setCurrentIndex(grid.enter_box.findData('right'))
    assert grid.win.saved['monthly_enter'] == 'right'
    grid.click(9, 'pm')
    grid.keys('2', enter)
    assert grid.where() == (9, 'work')
    grid.keys('', enter, enter, enter)
    assert grid.where() == (9, 'remark')
    grid.keys('', enter)
    assert grid.where() == (10, 'am')
    grid.keys('', (enter, Qt.KeyboardModifier.ShiftModifier))
    assert grid.where() == (9, 'remark')
    grid.click(30, 'remark')
    grid.keys('', enter)
    assert grid.where() == (30, 'remark')                                               # 最後一格停住


def test_text_cells_take_several_lines(grid):
    from PySide6.QtCore import Qt
    grid.click(5, 'work')
    grid.keys('first', (Qt.Key.Key_Return, Qt.KeyboardModifier.AltModifier), 'second', Qt.Key.Key_Return)
    assert value(grid, 5, 'work') == 'first\nsecond' and grid.where() == (6, 'work')
    before = value(grid, 6, 'work')
    grid.keys('', Qt.Key.Key_F2, 'X', Qt.Key.Key_Return)                                  # F2：接在原內容後面
    assert value(grid, 6, 'work') == before + 'X'


def test_wrong_number_stays_on_the_cell(grid, monkeypatch):
    from PySide6.QtCore import Qt

    from bridgefill.ui import monthly_page
    shown = []
    monkeypatch.setattr(monthly_page.QMessageBox, 'information', lambda *a: shown.append(a[-1]))
    grid.click(4, 'plan')
    grid.keys('150', Qt.Key.Key_Return)
    assert shown and grid.where() == (4, 'plan') and 'plan' not in grid.report.days[3].manual
    grid.keys('15', Qt.Key.Key_Return)
    assert value(grid, 4, 'plan') == 0.15 and grid.where() == (5, 'plan')


def test_popup_fills_people_and_work(grid):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    def push(label):
        QTest.mouseClick(next(b for b in grid.tags.buttons if b.toolTip() == label), Qt.MouseButton.LeftButton)
    grid.click(4, 'am')
    assert grid.tags.isVisible() and [b.text() for b in grid.tags.buttons if b.isChecked()] == ['2']
    push('6')
    assert value(grid, 4, 'am') == 6 and grid.where() == (5, 'am') and grid.tags.isVisible()
    grid.click(4, 'cal')
    assert not grid.tags.isVisible()
    grid.click(4, 'work')
    push('工作計畫書修正')                                                              # 預設文字：直接換掉
    assert value(grid, 4, 'work') == '工作計畫書修正' and grid.where() == (4, 'work')
    push('橋梁管理系統資料維護及修正')
    assert value(grid, 4, 'work') == '工作計畫書修正\n橋梁管理系統資料維護及修正'
    push('工作計畫書修正')
    assert value(grid, 4, 'work') == '橋梁管理系統資料維護及修正'
    grid.click(3, 'work')
    push('工作計畫書修正')                                                              # 有檢測：保留檢測，加一行
    assert value(grid, 3, 'work') == '外業檢測及成果上傳管理系統：斗六\n工作計畫書修正'
    grid.move_month(-1)
    assert not grid.tags.isVisible()


def test_popup_waits_for_the_document_number(grid):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    grid.click(4, 'remark')
    QTest.mouseClick(grid.tags.buttons[1], Qt.MouseButton.LeftButton)
    assert grid.table.editing()
    grid.keys('1150000123', Qt.Key.Key_Return)
    assert value(grid, 4, 'remark') == '雲交工養字第1150000123號' and grid.where() == (5, 'remark')


def test_tag_keeps_what_is_being_typed(grid):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    grid.click(4, 'work')
    grid.keys('typing')
    QTest.mouseClick(next(b for b in grid.tags.buttons if b.toolTip() == '工作計畫書修正'), Qt.MouseButton.LeftButton)
    assert value(grid, 4, 'work') == 'typing\n工作計畫書修正'


def test_settings_list_outsourced_people(page):  # noqa: F811
    from PySide6.QtCore import Qt

    from bridgefill.ui.monthly_settings import MonthlySettingsDialog
    dialog = MonthlySettingsDialog(page, page.profile, [], [], {}, {'王測試', '外測試'})
    assert dialog.values()['outsource'] == []
    dialog.outsource_list.findItems('外測試', Qt.MatchFlag.MatchExactly)[0].setCheckState(Qt.CheckState.Checked)
    assert dialog.values()['outsource'] == ['外測試'] and page.scan_button.text() == '更新檢測進度'


# ---------------------------------------------------------------- 實際進度＝檢測進度＋基本進度
def test_base_progress_carries_forward():
    records = [record('甲橋', '2026-11-03'), record('乙橋', '2026-11-12')]
    days = november(profile(total=10), data(*records), {(date(2026, 11, 10), 'base'): 0.12, (date(2026, 11, 16), 'actual'): 0.5})
    assert [days[n].value['actual'] for n in (9, 10, 11, 12, 16, 17)] == pytest.approx([.13, .16, .16, .20, .5, .20])
    assert days[10].share == pytest.approx(.04) and days[25].value['base'] is None
    early = november(profile(total=10), data(*records), {(date(2026, 11, 2), 'base'): 0.03})
    assert [early[n].value['actual'] for n in (1, 2, 3)] == pytest.approx([0, .03, .07])
    assert november(profile('苗栗'), data(*records))[10].share is None


def test_editing_actual_only_changes_the_base(grid, monkeypatch):
    from PySide6.QtCore import Qt

    from bridgefill.core import monthly_book
    from bridgefill.ui import monthly_page
    enter = Qt.Key.Key_Return
    assert cell(grid, 10, 'actual').text() == '13%'                                      # 1／10 × 80% × 上傳占一半＋9%
    grid.click(10, 'actual')
    grid.keys('', Qt.Key.Key_F2)
    assert grid.table.editor.text() == '9'
    grid.keys('', Qt.Key.Key_Escape)
    grid.keys('12.5', enter)
    assert [cell(grid, n, 'actual').text() for n in (9, 10, 11)] == ['13%', '16.5%', '16.5%'] and grid.where() == (11, 'actual')
    assert grid.report.days[9].manual == {'base'} and '16.5%' in grid.report.summary
    shown = []
    monkeypatch.setattr(monthly_page.QMessageBox, 'information', lambda *a: shown.append(a[-1]))
    grid.keys('97', enter)
    assert shown and cell(grid, 11, 'actual').text() == '16.5%'
    assert grid.flush()                                                                  # 存進年度報表再讀回來
    assert grid.disk == {(date(2026, 11, 10), 'base'): 0.125} and cell(grid, 11, 'actual').text() == '16.5%'
    out = grid.folders['output'] / 'x.xlsx'
    monthly_book.write_month(out, grid.profile, grid.data, grid.report)
    from openpyxl import load_workbook
    assert not any(c.value for c in load_workbook(out).active['T'])
    grid.click(10, 'actual')
    grid.keys('', Qt.Key.Key_Delete)
    assert cell(grid, 10, 'actual').text() == '13%' and not grid.report.days[9].manual


def test_typed_total_from_before_becomes_base(grid):
    from PySide6.QtCore import Qt
    grid.set_value(date(2026, 11, 10), 'actual', 0.3)
    grid.click(10, 'actual')
    grid.keys('', Qt.Key.Key_F2)
    assert grid.table.editor.text() == '26'
    grid.keys('', Qt.Key.Key_Escape)
    grid.keys('10', Qt.Key.Key_Return)
    assert cell(grid, 10, 'actual').text() == '14%' and grid.report.days[9].manual == {'base'}


def test_update_refills_cleared_cells(grid):
    from PySide6.QtCore import Qt
    grid.win.scan_site_inspect_dates = lambda **_k: None
    before = value(grid, 3, 'work'), value(grid, 3, 'am')
    grid.set_value(date(2026, 11, 4), 'am', 8)
    for name in ('work', 'am'):
        grid.click(3, name)
        grid.keys('', Qt.Key.Key_Delete)
    grid.summary_edit.setPlainText('')
    assert value(grid, 3, 'work') is None and grid.flush() and value(grid, 3, 'work') is None      # 沒按更新前維持空白
    grid.scan()
    assert (value(grid, 3, 'work'), value(grid, 3, 'am')) == before and grid.report.summary
    assert value(grid, 4, 'am') == 8 and grid.disk == {(date(2026, 11, 4), 'am'): 8}


def test_people_settings_move_to_another_computer(page, tmp_path, monkeypatch):  # noqa: F811
    from bridgefill.ui import monthly_settings
    path, shown = tmp_path / '檢測人員設定', []
    monkeypatch.setattr(monthly_settings.QFileDialog, 'getSaveFileName', lambda *_a: (str(path), ''))
    monkeypatch.setattr(monthly_settings.QFileDialog, 'getOpenFileName', lambda *_a: (f'{path}.json', ''))
    monkeypatch.setattr(monthly_settings.QMessageBox, 'warning', lambda *a: shown.append(a[-1]))

    def dialog(people, **extra):
        return monthly_settings.MonthlySettingsDialog(page, {**page.profile, **extra}, [], [], {}, people)
    dialog({'王測試'}, outsource=['外測試'], team_size=3).export_people()
    other = dialog({'李測試', '王測試'}, outsource=['王測試'])
    other.import_people()
    values = other.values()
    assert (values['outsource'], values['team_size'], other.people) == (['外測試'], 3, ['外測試', '李測試', '王測試'])
    assert other.profile['outsource'] == ['王測試'] and not shown                         # 按儲存才套用
    for text in ('{"outsource": ["王測試"]}', '不是 JSON', '{"kind": "工作月報檢測人員設定", "team_size": 2, "outsource": "王測試"}'):
        (tmp_path / '檢測人員設定.json').write_text(text, encoding='utf-8')
        other.import_people()
    assert len(shown) == 3 and other.values() == values
