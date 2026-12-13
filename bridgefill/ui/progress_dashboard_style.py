"""工作進度溫度計：說明彈窗與日間／夜間配色（KPI 卡、鄉鎮膠囊、掃描回饋列）。

（由 progress_dashboard.py 拆出；ProgressDashboardWidget 繼承本類別，方法名稱與用法不變。）
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout,
)
from . import theme
from .progress_widgets import THERMO_HEAT_COLORS, WEEK_PAGE_SIZE, ThermometerBarWidget, _SpanBarCell   # noqa: F401（相容舊匯入）


class _DashboardStyleMixin:
    def _make_kpi_card(self, title: str, *, with_thermo: bool = False):
        card = QFrame()
        card.setObjectName('BasicBar')
        card.setMinimumWidth(0)
        card.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(12, 9, 12, 9)
        lay.setSpacing(5)

        t_lbl = QLabel(title)
        big_lbl = QLabel('—')
        thermo = ThermometerBarWidget(0.0, hero=True, show_pct=False, parent=card) if with_thermo else None
        sub_lbl = QLabel('尚未計算')
        sub_lbl.setWordWrap(True)
        foot_lbl = QLabel('')
        foot_lbl.setWordWrap(True)

        lay.addWidget(t_lbl)
        lay.addWidget(big_lbl)
        if thermo is not None:
            lay.addWidget(thermo)
        lay.addWidget(sub_lbl)
        lay.addWidget(foot_lbl)
        lay.addStretch()
        return card, t_lbl, big_lbl, sub_lbl, foot_lbl, thermo

    def _make_eta_card(self) -> QFrame:
        """Card 4：預估檢測完成時間（附「？計算說明」按鈕＋工作日版／日曆天版雙子卡）。"""
        card = QFrame()
        card.setObjectName('BasicBar')
        card.setMinimumWidth(0)
        card.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(12, 9, 12, 9)
        lay.setSpacing(5)

        head = QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(5)
        self.kpi_eta_title = QLabel('預估檢測完成時間')
        self.btn_eta_help = QPushButton('？說明')
        self.btn_eta_help.setFixedHeight(20)
        self.btn_eta_help.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_eta_help.setToolTip('檢視「工作日版（扣例假與國定假）」與「日曆天版（每日工作）」計算方式說明')
        self.btn_eta_help.clicked.connect(self.show_eta_help_dialog)
        self.kpi_eta_remain_badge = QLabel('待計算')
        self.kpi_eta_remain_badge.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        head.addWidget(self.kpi_eta_title, 0)
        head.addWidget(self.btn_eta_help, 0)
        head.addStretch(1)
        head.addWidget(self.kpi_eta_remain_badge, 0)
        lay.addLayout(head)

        # 子卡 1：工作日版
        self.eta_work_box = QFrame(card)
        w_lay = QVBoxLayout(self.eta_work_box)
        w_lay.setContentsMargins(8, 5, 8, 5)
        w_lay.setSpacing(2)
        w_top = QHBoxLayout()
        w_top.setContentsMargins(0, 0, 0, 0)
        w_top.setSpacing(6)
        self.eta_work_tag = QLabel('工作日版（扣例假與國定假）')
        self.kpi_eta_work_date = QLabel('—')
        self.kpi_eta_work_date.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        w_top.addWidget(self.eta_work_tag, 1)
        w_top.addWidget(self.kpi_eta_work_date, 0)
        self.kpi_eta_work_meta = QLabel('尚無檢測速率資料')
        self.kpi_eta_work_meta.setWordWrap(True)
        w_lay.addLayout(w_top)
        w_lay.addWidget(self.kpi_eta_work_meta)
        lay.addWidget(self.eta_work_box)

        # 子卡 2：日曆天版
        self.eta_cal_box = QFrame(card)
        c_lay = QVBoxLayout(self.eta_cal_box)
        c_lay.setContentsMargins(8, 5, 8, 5)
        c_lay.setSpacing(2)
        c_top = QHBoxLayout()
        c_top.setContentsMargins(0, 0, 0, 0)
        c_top.setSpacing(6)
        self.eta_cal_tag = QLabel('日曆天版（每日工作不休假）')
        self.kpi_eta_cal_date = QLabel('—')
        self.kpi_eta_cal_date.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        c_top.addWidget(self.eta_cal_tag, 1)
        c_top.addWidget(self.kpi_eta_cal_date, 0)
        self.kpi_eta_cal_meta = QLabel('尚無週橋孔統計')
        self.kpi_eta_cal_meta.setWordWrap(True)
        c_lay.addLayout(c_top)
        c_lay.addWidget(self.kpi_eta_cal_meta)
        lay.addWidget(self.eta_cal_box)

        self.kpi_eta_foot = QLabel('')
        self.kpi_eta_foot.setWordWrap(True)
        lay.addWidget(self.kpi_eta_foot)
        lay.addStretch()

        self.kpi_eta_big = self.kpi_eta_work_date
        self.kpi_eta_sub = self.kpi_eta_work_meta
        return card

    # ── 說明彈窗（工作日／日曆天說明、規則與顏色說明） ──
    def show_eta_help_dialog(self):
        """彈出「工作日版 vs 日曆天版」預估檢測完成時間計算說明視窗。"""
        dlg = QDialog(self)
        dlg.setWindowTitle('預估檢測完成時間 — 工作日版與日曆天版計算說明')
        dlg.resize(560, 390)
        lay = QVBoxLayout(dlg)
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

    def show_rules_help_dialog(self):
        """彈出「總表詳細規則與顏色說明」視窗。"""
        dlg = QDialog(self)
        dlg.setWindowTitle('詳細規則與顏色說明')
        dlg.resize(640, 420)
        lay = QVBoxLayout(dlg)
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
        self.list_label.setStyleSheet(f'font-weight:bold; color:{t["accent"] if dark else "#0f2c4c"};')
        self.list_status.setStyleSheet(f'color:{t["text_muted"]}; font-size:9pt;')
        self._target_prefix.setStyleSheet(f'color:{t["header_fg"]};')
        self._scope_prefix.setStyleSheet(f'font-weight:bold; color:{t["header_fg"]}; font-size:9pt;')
        self._center_nav_prefix.setStyleSheet(f'font-weight:bold; color:{t["header_fg"]}; font-size:9pt;')
        self.scope_hint_lbl.setStyleSheet(
            f'background:{t["surface_subtle"]}; color:{t["header_fg"]}; '
            f'border:1px solid {t["border"]}; border-radius:10px; padding:2px 9px; font-size:8.4pt;'
        )
        self.scan_meta_badge.setStyleSheet(
            f'background:{t["surface_subtle"]}; color:{t["header_fg"]}; '
            f'border:1px solid {t["border"]}; border-radius:10px; padding:2px 9px; font-size:8.4pt;'
        )
        self.list_batch_frame.setStyleSheet(
            f'QFrame{{background:{"#172554" if dark else "#eff6ff"}; '
            f'border:1px solid {"#3b82f6" if dark else "#93c5fd"}; border-radius:6px;}}'
        )
        self.list_batch_title.setStyleSheet(f'font-weight:bold; color:{"#bfdbfe" if dark else "#1e3a8a"}; font-size:9.6pt; border:none;')
        self.list_batch_meta.setStyleSheet(f'color:{t["header_fg"]}; font-size:8.8pt; border:none;')
        self.list_batch_detail.setStyleSheet(f'color:{t["text_muted"]}; font-size:8.6pt; border:none;')

        for title_lbl in (self.kpi_insp_title, self.kpi_fill_title, self.kpi_gap_title, self.kpi_eta_title):
            title_lbl.setStyleSheet(f'font-weight:bold; color:{t["header_fg"]}; font-size:9pt;')
        for sub_lbl in (self.kpi_insp_sub, self.kpi_fill_sub, self.kpi_gap_sub):
            sub_lbl.setStyleSheet(f'color:{t["text"]}; font-size:8.8pt;')
        for foot_lbl in (self.kpi_insp_foot, self.kpi_fill_foot, self.kpi_gap_foot, self.kpi_eta_foot):
            foot_lbl.setStyleSheet(f'color:{t["text_muted"]}; font-size:8.1pt;')

        self.kpi_insp_big.setStyleSheet(f'font-weight:bold; font-size:18pt; color:{"#38bdf8" if dark else "#0284c7"};')
        self.kpi_fill_big.setStyleSheet(f'font-weight:bold; font-size:18pt; color:{"#4ade80" if dark else "#15803d"};')
        self.kpi_gap_big.setStyleSheet(f'font-weight:bold; font-size:18pt; color:{"#fb923c" if dark else "#c2410c"};')

        # Card 4 樣式
        self.btn_eta_help.setStyleSheet(
            f'QPushButton{{background:{t["surface_subtle"]}; color:{t["header_fg"]}; '
            f'border:1px solid {t["border"]}; border-radius:9px; padding:1px 7px; font-size:7.9pt;}}'
            f'QPushButton:hover{{border-color:{t["accent"]}; color:{t["accent"]};}}'
        )
        self.kpi_eta_remain_badge.setStyleSheet(
            f'background:{"#312e81" if dark else "#eef2ff"}; color:{"#c7d2fe" if dark else "#4338ca"}; '
            f'border:1px solid {"#4f46e5" if dark else "#c7d2fe"}; border-radius:9px; '
            f'padding:1px 7px; font-size:8pt; font-weight:bold;'
        )
        self.eta_work_box.setStyleSheet(
            f'QFrame{{background:{"#1e1b4b" if dark else "#f5f3ff"}; '
            f'border:1px solid {"#6d28d9" if dark else "#ddd6fe"}; border-radius:6px;}}'
        )
        self.eta_work_tag.setStyleSheet(
            f'font-weight:bold; font-size:8.2pt; color:{"#ddd6fe" if dark else "#5b21b6"}; border:none;'
        )
        self.kpi_eta_work_date.setStyleSheet(
            f'font-weight:bold; font-size:12pt; color:{"#c084fc" if dark else "#6d28d9"}; border:none;'
        )
        self.kpi_eta_work_meta.setStyleSheet(f'color:{t["text"]}; font-size:8.1pt; border:none;')

        self.eta_cal_box.setStyleSheet(
            f'QFrame{{background:{"#0c2a3e" if dark else "#f0f9ff"}; '
            f'border:1px solid {"#0284c7" if dark else "#bae6fd"}; border-radius:6px;}}'
        )
        self.eta_cal_tag.setStyleSheet(
            f'font-weight:bold; font-size:8.2pt; color:{"#bae6fd" if dark else "#0369a1"}; border:none;'
        )
        self.kpi_eta_cal_date.setStyleSheet(
            f'font-weight:bold; font-size:12pt; color:{"#38bdf8" if dark else "#0284c7"}; border:none;'
        )
        self.kpi_eta_cal_meta.setStyleSheet(f'color:{t["text"]}; font-size:8.1pt; border:none;')

        # 中央視圖切換按鈕樣式
        nav_btn_ss = (
            f'QPushButton{{background:{t["surface_subtle"]}; color:{t["text"]}; '
            f'border:1px solid {t["border"]}; border-radius:14px; padding:4px 12px; font-size:8.8pt; font-weight:bold;}}'
            f'QPushButton:hover{{border-color:{t["accent"]};}}'
            f'QPushButton:checked{{background:{"#0284c7" if dark else "#0067c0"}; color:#ffffff; '
            f'border:1px solid {"#38bdf8" if dark else "#00549e"};}}'
        )
        for btn in (self.btn_view_overview, self.btn_view_filled, self.btn_view_backlog, self.btn_view_uninspected):
            btn.setStyleSheet(nav_btn_ss)
        self.center_collapse_btn.setStyleSheet(
            f'QToolButton{{font-weight:bold; color:{t["header_fg"]}; border:none; padding:2px 4px;}}'
        )

        self.forecast_banner.setStyleSheet(
            f'background:{"#1e293b" if dark else "#f0f9ff"}; color:{t["text"]}; '
            f'border:1px solid {"#334155" if dark else "#bae6fd"}; border-radius:6px; padding:6px 10px; font-size:8.5pt;'
        )
        self.week_pager_bar.setStyleSheet(
            f'QFrame{{background:{t["surface_subtle"]}; border:1px solid {t["border"]}; border-radius:5px;}}'
        )
        self.week_page_lbl.setStyleSheet(f'color:{t["header_fg"]}; font-size:8.4pt; font-weight:bold; border:none;')
        self.town_empty_lbl.setStyleSheet(f'color:{t["text_muted"]}; font-size:8.8pt; padding:12px;')
        self.week_empty_lbl.setStyleSheet(f'color:{t["text_muted"]}; font-size:8.8pt; padding:12px;')
        self.backlog_summary_lbl.setStyleSheet(f'color:{t["header_fg"]}; font-size:8.8pt; font-weight:bold;')
        self.uninsp_summary_lbl.setStyleSheet(f'color:{t["header_fg"]}; font-size:8.8pt; font-weight:bold;')
        self.filled_summary_lbl.setStyleSheet(f'color:{t["header_fg"]}; font-size:8.8pt; font-weight:bold;')
        if self._feedback_kind:
            self._style_feedback_bar(self._feedback_kind)

        if self._last_metrics is not None:
            self.render_metrics(
                self._last_metrics,
                source_label=self._last_source_label,
                updated_at=self._last_updated_at,
            )

    # ── 鄉鎮市篩選膠囊建置 ──
    def _pill_style(self, active: bool) -> str:
        t = theme.tokens()
        dark = theme.is_dark()
        if active:
            bg = '#0284c7' if dark else '#0067c0'
            bd = '#38bdf8' if dark else '#00549e'
            return (
                f'QPushButton{{background:{bg}; color:#ffffff; border:1px solid {bd}; '
                f'border-radius:12px; padding:3px 10px; font-size:8.4pt; font-weight:bold;}}'
            )
        return (
            f'QPushButton{{background:{t["surface_subtle"]}; color:{t["text"]}; border:1px solid {t["border"]}; '
            f'border-radius:12px; padding:3px 10px; font-size:8.4pt;}}'
            f'QPushButton:hover{{border-color:{t["accent"]};}}'
        )

    def _rebuild_town_pills(
        self,
        flow_layout,
        items: list[dict],
        sheet_order: list[str],
        selected_sheet: str,
        on_pick,
    ) -> tuple[str, list[QPushButton]]:
        while flow_layout.count():
            it = flow_layout.takeAt(0)
            w = it.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

        counts: dict[str, int] = {}
        for item in items:
            sh = str(item.get('sheet') or '未分類')
            counts[sh] = counts.get(sh, 0) + 1

        ordered_sheets = [s for s in sheet_order if counts.get(s, 0) > 0]
        for s in counts:
            if s not in ordered_sheets:
                ordered_sheets.append(s)

        if selected_sheet and selected_sheet not in counts:
            selected_sheet = ''

        btns: list[QPushButton] = []
        pill_specs = [('', f'全部（{len(items)}）')] + [(s, f'{s}（{counts[s]}）') for s in ordered_sheets]
        for sheet_key, label in pill_specs:
            btn = QPushButton(label)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet(self._pill_style(sheet_key == selected_sheet))
            btn.clicked.connect(lambda _=False, sk=sheet_key: on_pick(sk))
            flow_layout.addWidget(btn)
            btns.append(btn)
        return selected_sheet, btns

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

