"""工作進度頁版面：可點的 KPI 卡、點落差看該鄉鎮、紀錄收合、狀態文字不重複。鄉鎮與橋名皆為虛構。"""
from datetime import date

import pytest

from bridgefill.core.dashboard_metrics import compute_dashboard_metrics
from bridgefill.ui.progress_widgets import GAP_ROLE, short_town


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


def test_cards_switch_the_view(dash):
    for view in ('filled', 'backlog', 'uninspected', 'overview'):
        dash._kpi_cards[view].clicked.emit()
        assert dash.current_center_view() == view
        assert [k for k, c in dash._kpi_cards.items() if c.active] == [view]


def test_gap_click_filters_the_town(dash):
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
    assert dash.kpi_gap_foot2.text() == '乙鎮 2・甲鎮 1'


def test_monthly_gap_click(dash):
    dash.set_stats_scope('monthly', '2026-11')
    assert not dash.month_combo.isHidden()
    assert dash.town_table.item(1, 4).data(GAP_ROLE) == '02.乙鎮'
    dash._on_town_table_clicked(1, 4)
    assert dash.backlog_table.rowCount() == 1              # 只算 11 月檢測的那一座
    dash.set_stats_scope('overall')
    assert dash.month_combo.isHidden()


def test_missing_tag_opens_incomplete_bridges(dash):
    metrics = dash._last_metrics
    metrics.completeness_available = True
    for item in metrics.filled_list:
        item['complete'] = item['name'] == '甲一橋'
    dash.render_metrics(metrics)
    assert dash.kpi_missing_btn.text() == '⚠ 表單缺項 1 座' and not dash.kpi_missing_btn.isHidden()
    dash.kpi_missing_btn.click()
    assert dash.current_center_view() == 'filled'
    assert [dash.filled_table.item(r, 2).text() for r in range(dash.filled_table.rowCount())] == ['丙一橋']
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


def test_short_town():
    assert [short_town(x) for x in ('13.甲鎮', '甲鎮', '甲.乙', '')] == ['甲鎮', '甲鎮', '甲.乙', '']


def test_table_fits_after_resizing(dash):
    """縮放視窗：進度條欄不窄於下限、總覽不會被縮窄，也不留捲軸的空間。"""
    dash.show()
    table = dash.town_table
    for width in (900, 1500, 1000, 1500):
        dash.resize(width, 860)
        for _ in range(4):
            dash._app.processEvents()
        assert min(table.columnWidth(1), table.columnWidth(3)) >= table.BAR_MIN
        assert dash._overview_split.width() > width - 60
        assert dash._overview_split.height() == dash._overview_split.maximumHeight()
    assert table.height() == table._base_height              # 夠寬：沒有左右捲軸
    dash.hide()
