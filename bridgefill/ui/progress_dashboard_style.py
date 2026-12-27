"""工作進度：說明彈窗與日間／夜間配色（左欄卡片、右邊大卡、掃描回饋列）。

（由 progress_dashboard.py 拆出；ProgressDashboardWidget 繼承本類別，方法名稱與用法不變。）
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QGridLayout, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout,
)
from . import theme
from .drawer import slide_from_right
from .progress_widgets import TONES


class _DashboardStyleMixin:

    # ── 說明彈窗（工作日／日曆天說明、規則與顏色說明） ──
    def show_eta_help_dialog(self):
        """彈出「工作日版 vs 日曆天版」預估檢測完成時間計算說明視窗。"""
        dlg = QDialog(self)
        dlg.setWindowTitle('預估檢測完成時間 — 工作日版與日曆天版計算說明')
        dlg.resize(560, 390)
        lay = QVBoxLayout(dlg)
        slide_from_right(dlg, dlg.width())
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        m = self._last_metrics
        fc = (m.forecast or {}) if m else {}
        live_html = ''
        if m and m.active_total > 0 and fc.get('estimated_finish_date'):
            rate = float(fc.get('recent_workday_rate') or fc.get('overall_workday_rate') or 0.0)
            live_html = (
                '<hr>'
                f'<p><b>目前總表即時基準</b>：剩餘 <b>{m.remaining_spans} 孔</b>（{m.remaining_bridges} 座）÷ '
                f'近 4 有效週出勤均速 <b>{rate:.1f} 孔／出勤日</b> ＝ 需出勤 <b>{fc.get("estimated_workdays")} 天</b></p>'
                f'<ul>'
                f'<li><b>工作日版</b>：<b>{fc.get("estimated_finish_date_workday")}</b>'
                f'（需 {fc.get("estimated_workdays")} 工作日、跨 {fc.get("workday_calendar_days")} 日曆天，含扣國定假 {fc.get("workday_holidays_skipped", 0)} 天）</li>'
                f'<li><b>日曆天版</b>：<b>{fc.get("estimated_finish_date")}</b>'
                f'（需 {fc.get("estimated_days")} 天／{fc.get("estimated_weeks", 0.0):.1f} 週，每日連續出勤）</li>'
                f'</ul>'
            )

        body = QLabel(
            '<h3>一、共同基準：實際出勤日均速（排除空白週）</h3>'
            '<p>系統只計算<b>實際有檢測紀錄的週與出勤日</b>（中間因停工或氣候未出勤的空白週不拉低均速），'
            '先依近 4 個有效週算出「<b>出勤均速 ＝ 橋孔數 ÷ 實際出勤天數</b>」，再算出剩餘橋孔還需要實際出勤的天數 <code>N</code>。</p>'
            '<h3>二、兩種排班版本差異</h3>'
            '<ul>'
            '<li><b>🗓 工作日版（週休二日＋扣台灣國定假日）</b>：假設週一～週五出勤，自動跳過週六、週日以及內建之 '
            '<b>2025～2028 年台灣國定假日與補假</b>（元旦、春節、228、清明、勞動節、端午、中秋、教師節、國慶、光復節、行憲紀念日），'
            '顯示所需工作日數與實際橫跨之日曆總天數。</li>'
            '<li><b>📆 日曆天版（每日工作不休假）</b>：假設一週 7 天連續趕工不休假，以相同日產能直接累加 <code>N</code> 天，'
            '因此預計完工日永遠<b>早於或等於</b>工作日版。</li>'
            '</ul>'
            + live_html
        )
        body.setWordWrap(True)
        body.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(body)
        lay.addStretch()

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok)
        btns.button(QDialogButtonBox.StandardButton.Ok).setText('了解')
        btns.accepted.connect(dlg.accept)
        lay.addWidget(btns)
        dlg.exec()

    def show_rules_help_dialog(self, parent=None):
        """彈出「總表詳細規則與顏色說明」視窗。"""
        dlg = QDialog(parent or self)
        dlg.setWindowTitle('詳細規則與顏色說明')
        dlg.resize(640, 420)
        lay = QVBoxLayout(dlg)
        slide_from_right(dlg, dlg.width())
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        lay.addWidget(QLabel('<b>一、總表顏色意義對照</b>'))
        color_grid = QGridLayout()
        color_grid.setHorizontalSpacing(10)
        color_grid.setVerticalSpacing(7)
        badges = []
        for r_i, (badge_txt, bg_c, fg_c, bd_c, extra_css, desc_txt) in enumerate((
            ('橋名 飽滿綠', '#93c47d', '#14532d', '#6aa84f', '',
             '三大類全數完整：① 下橋路徑 ＋ ② 新增劣化（無新增寫「本期無新增劣化」，U=1/2/≧3 皆同）與本期淨高（陸橋免填） ＋ ③ 自訂項目（橋名牌＋限重牌）'),
            ('橋名 淺薄荷綠', '#d9ead3', '#1b5e20', '#93c47d', '',
             '主體已完成：① 下橋路徑 ＋ ② 新增劣化與本期淨高皆已填齊，僅缺次要自訂項目（橋名牌或限重牌）'),
            ('橋名 淺藍', '#cfe2f3', '#0b5394', '#6fa8dc', '',
             '內業已完成：② 新增劣化與本期淨高皆已填齊，僅缺 ① 下橋路徑'),
            ('橋名 亮黃', '#ffff00', '#7f6000', '#d6b656', '',
             '外業已完成：① 下橋路徑已填寫，尚缺 ② 新增劣化或跨水橋本期淨高'),
            ('橋名 淺灰', '#efefef', '#475569', '#cbd5e1', '',
             '僅填次要自訂項目（橋名牌／限重牌），① 下橋路徑與 ② 劣化／淨高均未開始'),
            ('儲存格 橘底', '#f8cbad', '#9a3412', '#f4a261', '',
             '總表原值與網站基本資料不同（系統保留原值並加上附註提醒，不直接覆寫，請人工核對）'),
            ('異動／免檢列', '#f4cccc', '#7f1d1d', '#e5989b', 'text-decoration:line-through;',
             '「其他檢測特殊情形／橋名／序號」含已拆除、已改建／原橋改建、重複建檔、已移交／待移交／移交、已損毀、解除管養、免檢，或橋梁名稱套用刪除線 → 保留原底色且自動自應檢分母扣除（輸出 Excel 檔同步保留刪除線與底色）'),
        )):
            badge = QLabel(badge_txt)
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            badges.append(badge)
            badge.setStyleSheet(
                f'background:{bg_c}; color:{fg_c}; border:1px solid {bd_c}; border-radius:4px; '
                f'font-weight:bold; font-size:8.6pt; padding:3px 6px; {extra_css}'
            )
            desc_l = QLabel(desc_txt)
            desc_l.setWordWrap(True)
            color_grid.addWidget(badge, r_i, 0, Qt.AlignmentFlag.AlignTop)
            color_grid.addWidget(desc_l, r_i, 1)
        badge_w = max(b.sizeHint().width() for b in badges) + 4    # 取最長文字的寬度，不截字
        for b in badges:
            b.setFixedWidth(badge_w)
        color_grid.setColumnStretch(1, 1)
        lay.addLayout(color_grid)

        lay.addWidget(QLabel('<b>二、檢測完成日期（動態末欄）與增量排程快取</b>'))
        rules_lbl = QLabel(
            '• <b>系統檢測完成日期（末欄）</b>：與「系統填寫完成」區隔，記錄網站定期檢測列表之實際檢測日；首次寫入自動新增於各工作表最後一欄，不影響既有公式。<br>'
            '• <b>低負擔增量掃描</b>：每張總表的開工第一天與最後掃描日期儲存在 <code>user_data\\schedule\\</code>（可由「其他功能 → 開發人員選項 → 開啟排程快取資料夾」開啟，不上傳雲端，更換電腦可直接複製遷移）；預設僅查上次掃描日～今日，勾選「重新掃描」則重掃今年。<br>'
            '• <b>Google 試算表單次批次寫入</b>：離線完成比對後，透過 Apps Script <code>batch_inspect_dates</code>（需 <code>Code.gs v6.0.0</code>）一次寫回全部匹配列並由 <code>LockService</code> 排隊鎖保護，不影響同事同時編輯。<br>'
            '• <b>前期保護與日常同步</b>：前期與維修格含「填報助手產生」識別附註，人工修改後不覆寫；日常單橋寫入總表整合在「<b>⑤ 下橋路徑／匯出</b>」區塊三。'
        )
        rules_lbl.setWordWrap(True)
        lay.addWidget(rules_lbl)
        lay.addStretch()

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok)
        btns.button(QDialogButtonBox.StandardButton.Ok).setText('關閉')
        btns.accepted.connect(dlg.accept)
        lay.addWidget(btns)
        dlg.exec()

    # ── 主題樣式 ──
    def apply_theme(self):
        t = theme.tokens()
        dark = theme.is_dark()
        muted = f'color:{t["text_muted"]}; font-size:9pt; border:none; background:transparent;'
        self.list_label.setStyleSheet(f'font-weight:bold; color:{t["accent"] if dark else "#0f2c4c"};')
        self.list_status.setStyleSheet(muted)
        self._style_segments(t)
        self.list_batch_frame.setStyleSheet(
            f'QFrame{{background:{"#172554" if dark else "#eff6ff"}; '
            f'border:1px solid {"#3b82f6" if dark else "#93c5fd"}; border-radius:6px;}}'
        )
        self.list_batch_title.setStyleSheet(f'font-weight:bold; color:{"#bfdbfe" if dark else "#1e3a8a"}; font-size:9.6pt; border:none;')
        self.list_batch_meta.setStyleSheet(f'color:{t["header_fg"]}; font-size:8.8pt; border:none;')
        self.list_batch_detail.setStyleSheet(f'color:{t["text_muted"]}; font-size:8.6pt; border:none;')

        for label in (self.progress_title, self.kpi_eta_title, self.towns_title):
            label.setStyleSheet(f'font-weight:bold; color:{t["text"]}; font-size:10.5pt;')
        self.view_title.setStyleSheet(f'font-weight:bold; color:{t["text"]}; font-size:12pt;')
        for label, tone in ((self.kpi_insp_big, 'blue'), (self.kpi_fill_big, 'green')):
            label.setStyleSheet(f'font-weight:bold; font-size:29pt; color:{TONES[tone][dark]};')
        for label in (self.kpi_insp_sub, self.kpi_fill_sub):
            label.setStyleSheet(f'color:{t["text"]}; font-size:10pt;')
        for label in (self.kpi_foot, self.scan_meta_badge, self.kpi_eta_foot, self.filled_note, self.town_empty_lbl,
                      self.week_empty_lbl, self.backlog_note, self.uninsp_note):
            label.setStyleSheet(muted)
        for label in (self.kpi_eta_work_meta, self.kpi_eta_cal_meta):
            label.setStyleSheet(f'color:{t["text"]}; font-size:9.5pt;')
        for label in (self.kpi_eta_work_date, self.kpi_eta_cal_date):
            label.setStyleSheet(f'font-weight:bold; font-size:14pt; color:{TONES["blue"][dark]};')
        amber, red = (('#451a03', '#fde68a', '#b45309'), ('#451a1a', '#fca5a5', '#f87171')) if dark else (
            ('#fff4d6', '#7a4100', '#f0c36d'), ('#fee2e2', '#b91c1c', '#f3a6a6'))
        self.view_tag.setStyleSheet(f'background:{amber[0]}; color:{amber[1]}; border:1px solid {amber[2]}; border-radius:6px;'
                                    ' padding:2px 8px; font-size:9pt; font-weight:bold;')
        self.kpi_missing_btn.setStyleSheet(
            f'QPushButton{{background:{red[0]}; color:{red[1]}; border:1px solid {red[2]}; border-radius:6px;'
            ' padding:2px 8px; min-height:18px; font-size:9pt; font-weight:bold;}')
        small = (f'QPushButton{{background:{t["surface"]}; color:{t["text"]}; border:1px solid {t["border_strong"]};'
                 ' border-radius:5px; padding:0 9px; min-height:18px; font-size:8.6pt;}'
                 f'QPushButton:hover{{border-color:{t["accent"]}; color:{t["accent"]};}}'
                 f'QPushButton:checked{{background:{t["accent_soft"]}; border-color:{t["accent"]}; color:{t["accent_fg"]};}}')
        for button in (self.btn_eta_help, self.btn_view_overview):
            button.setStyleSheet(small)
        table = (f'QTableWidget{{border:none; border-radius:0;}} QTableWidget::item{{border-bottom:1px solid {t["gridline"]}; padding:0 6px;}}'
                 f'QTableWidget::item:selected{{background:{t["accent_soft"]}; color:{t["text"]};}}'
                 'QHeaderView::section{border-right:none; padding:5px 9px;}')
        for widget in (self.backlog_table, self.uninsp_table, self.filled_table):
            widget.setStyleSheet(table)
        for widget in (self.week_table, self.town_table):
            widget.setStyleSheet('QTableWidget{border:none; border-radius:0;}')
        self.week_pager_bar.setStyleSheet(
            f'QFrame{{background:{t["surface_subtle"]}; border:1px solid {t["border"]}; border-radius:5px;}}'
        )
        self.week_page_lbl.setStyleSheet(f'color:{t["header_fg"]}; font-size:8.4pt; font-weight:bold; border:none;')
        if self._feedback_kind:
            self._style_feedback_bar(self._feedback_kind)

        if self._last_metrics is not None:
            self.render_metrics(
                self._last_metrics,
                source_label=self._last_source_label,
                updated_at=self._last_updated_at,
            )

    def _style_segments(self, t):
        for box in self._segments:
            box.setStyleSheet(
                f'QFrame#Segment{{background:{t["surface_subtle"]}; border:1px solid {t["border"]}; border-radius:7px;}}'
                f'QRadioButton, QPushButton{{padding:3px 10px; border-radius:5px; color:{t["text"]}; spacing:0; border:none; background:transparent;}}'
                f'QRadioButton::indicator{{width:0; height:0; image:none; border:none;}}'
                f'QRadioButton:hover, QPushButton:hover{{color:{t["accent"]};}}'
                f'QRadioButton:checked, QPushButton:checked{{background:{t["accent_soft"]}; color:{t["accent_fg"]}; font-weight:bold;}}'
            )

    # ── 頂部回饋提示條與日誌 ──
    def _style_feedback_bar(self, kind: str):
        dark = theme.is_dark()
        styles = {
            'error': ('#450a0a', '#f87171', '#fecaca') if dark else ('#fef2f2', '#ef4444', '#991b1b'),
            'warn': ('#451a03', '#f59e0b', '#fde68a') if dark else ('#fffbeb', '#f59e0b', '#92400e'),
            'ok': ('#052e16', '#22c55e', '#bbf7d0') if dark else ('#f0fdf4', '#22c55e', '#166534'),
        }
        bg, bd, fg = styles.get(kind, styles['warn'])
        self.scan_feedback_frame.setStyleSheet(
            f'QFrame{{background:{bg}; border:1px solid {bd}; border-radius:6px;}}'
        )
        self.scan_feedback_label.setStyleSheet(f'color:{fg}; font-size:8.8pt; border:none;')
        self.scan_feedback_close.setStyleSheet(
            f'QPushButton{{background:transparent; color:{fg}; border:none; font-weight:bold;}}'
        )

