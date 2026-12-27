"""工作進度頁版面：左欄卡片、鄉鎮篩選、待辦清單與「開啟」、紀錄收合、狀態文字不重複。鄉鎮與橋名皆為虛構。"""
from datetime import date

import pytest

from bridgefill.core.dashboard_metrics import compute_dashboard_metrics
from bridgefill.ui.progress_widgets import GAP_ROLE


class Owner:
    def __getattr__(self, name):
        if name.startswith('__'):
            raise AttributeError(name)
        return lambda *a, **k: None


def bridge(town, name, day, done, **extra):
    return {'sheet': town, 'name': name, 'inventory_id': '', 'spans': '4', 'inspect_date': day, 'done': done,
            'done_kind': 'program' if done else '', 'access_path': 'D', **extra}


@pytest.fixture
def dash():
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from bridgefill.ui.progress_dashboard import ProgressDashboardWidget
    widget = ProgressDashboardWidget(Owner())
    widget._app = app
    widget.resize(1320, 860)
    metrics = compute_dashboard_metrics([
        bridge('01.甲鎮', '甲一橋', '2026-11-10', True), bridge('01.甲鎮', '甲二橋', '2026-11-12', False),
        bridge('02.乙鎮', '乙一橋', '2026-11-20', False), bridge('02.乙鎮', '乙二橋', '2026-12-01', False),
        bridge('03.丙鄉', '丙一橋', '2026-12-02', True), bridge('03.丙鄉', '丙二橋', '', False),
    ], {'last_scan_date': '2026-12-05', 'records': {}}, today=date(2026, 12, 5))
    widget.render_metrics(metrics, source_label='測試總表', updated_at='10:00')
    yield widget
    widget.deleteLater()


def test_segment_switches_the_view(dash):
    titles = {'filled': '已填寫 2 座', 'backlog': '現在要處理：已檢測、還沒填寫 3 座', 'uninspected': '尚未檢測 1 座',
              'week': '週橋梁檢測進度（橋孔）', 'overview': '各鄉鎮明細'}
    for view, title in titles.items():
        dash.view_buttons[view].click()
        assert dash.current_center_view() == view and dash.view_title.text() == title
        assert dash.town_pick.isHidden() == (view in ('week', 'overview'))
    assert [b.text() for b in (dash.btn_view_backlog, dash.btn_view_filled, dash.btn_view_uninspected)] == ['待填寫 3', '已填寫 2', '尚未檢測 1']


def test_side_cards_show_the_whole_project(dash):
    assert (dash.kpi_insp_big.text(), dash.kpi_fill_big.text()) == ('83.3%', '33.3%')
    assert '5 / 6 座' in dash.kpi_insp_sub.text() and '20／24 孔' in dash.kpi_foot.text()
    assert '剩 1 座／4 孔' in dash.kpi_eta_foot.text()
    assert [(r.sheet, r.note) for r in dash.town_rows()] == [
        ('01.甲鎮', '檢測 2／填寫 1／共 2'), ('02.乙鎮', '檢測 2／填寫 0／共 2'), ('03.丙鄉', '檢測 1／填寫 1／共 2')]


def test_town_click_filters_every_list(dash):
    dash.set_center_view('week')
    dash.town_rows()[1].click()                            # 在週產能點鄉鎮：回到待填寫
    assert dash.current_center_view() == 'backlog' and dash.backlog_table.rowCount() == 2
    assert dash.town_pick.currentData() == '02.乙鎮' and dash.town_rows()[1].isChecked()
    assert dash.view_title.text().endswith('2 座') and dash.uninsp_table.rowCount() == 0
    dash.set_center_view('uninspected')
    assert not dash.uninsp_note.isHidden()
    dash.town_rows()[1].click()                            # 再點一次：恢復全部
    assert dash.uninsp_table.rowCount() == 1 and not any(r.isChecked() for r in dash.town_rows())


def test_gap_click_filters_the_town(dash):
    dash.set_center_view('overview')
    cells = [dash.town_table.item(r, 5) for r in range(dash.town_table.rowCount())]
    assert [c.text() for c in cells] == ['1 座', '2 座', '0', '3 座']
    assert [c.data(GAP_ROLE) for c in cells] == ['01.甲鎮', '02.乙鎮', None, '']
    dash._on_town_table_clicked(2, 5)                      # 沒有落差：不動作
    dash._on_town_table_clicked(1, 2)                      # 點其他欄：不動作
    assert dash.current_center_view() == 'overview'
    dash._on_town_table_clicked(1, 5)
    assert dash.current_center_view() == 'backlog' and dash.backlog_table.rowCount() == 2
    dash._on_town_table_clicked(3, 5)                      # 合計列：全部鄉鎮
    assert dash.backlog_table.rowCount() == 3


def test_monthly_gap_click(dash):
    dash.set_stats_scope('monthly', '2026-11')
    assert not dash.month_combo.isHidden()
    assert dash.town_table.item(1, 4).data(GAP_ROLE) == '02.乙鎮'
    dash._on_town_table_clicked(1, 4)
    assert dash.backlog_table.rowCount() == 1              # 只算 11 月檢測的那一座
    assert '2026年11月' in dash.view_title.text() and dash.btn_view_week.text() == '各月產能'
    dash.set_stats_scope('overall')
    assert dash.month_combo.isHidden()


def test_missing_tag_opens_incomplete_bridges(dash):
    metrics = dash._last_metrics
    metrics.completeness_available = True
    for item in metrics.filled_list:
        item['complete'] = item['name'] == '甲一橋'
    dash.render_metrics(metrics)
    dash.set_center_view('filled')
    assert dash.kpi_missing_btn.text() == '⚠ 表單缺項 1 座' and not dash.kpi_missing_btn.isHidden()
    dash.kpi_missing_btn.click()
    assert dash.current_center_view() == 'filled'
    assert [dash.filled_table.item(r, 0).text() for r in range(dash.filled_table.rowCount())] == ['丙一橋']
    metrics.completeness_available = False                 # 雲端程式太舊：不知道缺項就不顯示
    dash.render_metrics(metrics)
    assert dash.kpi_missing_btn.isHidden()


def test_log_is_one_line_until_scanning_or_an_error(dash):
    assert dash.log_output.isHidden()
    dash.append_log('10:01:00 已計算')
    assert '已計算' in dash.log_latest.text()
    dash.open_log()
    assert not dash.log_output.isHidden()
    dash.show_scan_feedback('完成', kind='ok')
    assert dash.log_output.isHidden()                      # 自動展開的，順利完成後收回
    dash.show_scan_feedback('連線逾時', kind='error')
    assert not dash.log_output.isHidden()
    dash.log_toggle.setChecked(False)
    dash.log_toggle.setChecked(True)                       # 使用者自己展開的不自動收
    dash.show_scan_feedback('完成', kind='ok')
    assert not dash.log_output.isHidden()


def test_status_text_only_warns_when_cards_show_the_numbers(dash):
    dash.list_status.setText('☁ 檢測進度：已完成 2／6 座')
    assert dash.list_status.isHidden()
    dash.list_status.setText('⚠ 尚未設定雲端網址與金鑰')
    assert not dash.list_status.isHidden()
    dash.render_metrics(None)
    dash.list_status.setText('共 6 座')
    assert not dash.list_status.isHidden()


def test_fits_after_resizing(dash):
    """縮放視窗：表格填滿高度、不超出寬度；窄視窗時切換鈕換到第二排。"""
    from PySide6.QtWidgets import QBoxLayout
    dash.show()
    for width in (1040, 1600, 1100, 1600):
        dash.resize(width, 860)
        for view in ('overview', 'backlog', 'filled', 'uninspected', 'week'):
            dash.set_center_view(view)
            for _ in range(4):
                dash._app.processEvents()
            assert dash.scroll.widget().width() <= dash.scroll.viewport().width()
            assert dash.scroll.verticalScrollBar().maximum() == 0
        assert dash.side.width() == max(300, min(400, width * 27 // 100))
        assert (dash.work_head.direction() == QBoxLayout.Direction.TopToBottom) == (width < 1300)
        assert min(dash.town_table.columnWidth(1), dash.town_table.columnWidth(3)) >= dash.town_table.BAR_MIN
    assert dash.center_stack.height() > 500
    dash.hide()


def test_open_uses_this_years_scan_or_fills_the_search(dash, monkeypatch):
    """「開啟」：本期掃描過直接開啟（同一份總表優先）；只有前幾年的紀錄或沒掃描，只把 ID 填入搜尋欄。"""
    from unittest import mock
    from bridgefill.ui import theme
    owner, toast = mock.Mock(), mock.Mock()
    monkeypatch.setattr(theme, 'show_toast', toast)
    dash.owner = owner
    owner.this_year.return_value = '2026'
    old = {'bridge': '甲二橋', 'inventory_id': '', 'date': '2024-11-12', 'book': '甲表'}
    owner.history_sessions.return_value = ([old], '甲表')
    assert [dash.backlog_table.item(r, 0).text() for r in range(3)] == ['甲二橋', '乙一橋', '乙二橋']      # 等最久的在前
    dash.backlog_table.cellClicked.emit(0, 1)              # 點其他欄只是選取
    owner.history_sessions.assert_not_called()
    dash.backlog_table.cellClicked.emit(0, 6)
    owner.open_scanned_bridge.assert_not_called()
    owner.bridge_name.setText.assert_called_once_with('甲二橋')
    owner.set_workspace_mode.assert_called_once_with(0)
    assert '還沒掃描' in toast.call_args.args[1]
    here, other = {**old, 'date': '2026-11-12'}, {**old, 'date': '2026-11-13', 'book': '乙表'}
    owner.history_sessions.return_value = ([old, other, here], '甲表')
    dash.backlog_table.cellActivated.emit(0, 0)
    owner.open_scanned_bridge.assert_called_once_with(here)
