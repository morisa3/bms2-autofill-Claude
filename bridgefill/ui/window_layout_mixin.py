"""主視窗版面建立 Mixin：上方工具列與六個步驟分頁的元件（由 MainWindow.__init__ 依序呼叫）。"""
from pathlib import Path

from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QListWidget,
    QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QSplitter, QStackedWidget, QTableWidget, QTabWidget,
    QToolButton, QVBoxLayout, QWidget,
)

from .opinion_groups import ChoiceTabs
from .window_bars_mixin import WindowBarsMixin
from ..core.local_files import KEYS_DIR, LAYOUT_FILE
from ..core.opinion import STYLE_COMPACT, STYLE_DETAILED
from . import theme
from .site_veil import SiteVeil
from .fe_page import FeDownloadPage
from .monthly_page import MonthlyPage
from .photo_panel import PhotoPanel
from .progress_ui import InlineProgressBanner
from .second_screen import COMPARE
from .side_compare_dialog import SideCompareWidget
from .step_bar import StepBar, StepTabs
from .layout_widgets import (
    KindBadgeDelegate, SiteRail, _SteppedChoiceScrollArea, make_photo_options_button,  # noqa: F401
)
from .ui_constants import ADVICE, FILL_BUTTONS, FILL_COLUMNS, STEPS


class WindowLayoutMixin(WindowBarsMixin):

    def free_site(self):
        """停掉畫面上還在載入的網頁，讓背景讀寫排得到連線：瀏覽器對同一網站最多同時 6 條連線，
        照片簿、缺失照片的大圖會把連線占滿，背景頁面就一直等到逾時（已顯示的內容不受影響）。回傳停了幾個。"""
        from PySide6.QtWebEngineWidgets import QWebEngineView
        busy = [v for v in self.findChildren(QWebEngineView) if v.page().isLoading()]
        for view in busy:
            view.stop()
        if busy:
            self.log(f'已暫停畫面上 {len(busy)} 個網頁的載入，讓寫入／讀取優先使用連線')
        return len(busy)

    def _build_fill_tab(self):
        """② 回填網站分頁：篩選膠囊、填寫清單與送出按鈕。"""
        # ② 回填網站：人性化逐行色標差異（原值 ➜ 新值）、區分「✓ 已確認可送出」與「⏳ 未確認」、雙擊跳回 ① 修改
        fill = QWidget()
        fill_box = QVBoxLayout(fill)
        fill_box.setSpacing(6)
        explain = QLabel('列出將寫入網站的欄位變更（每欄一行：灰字原值 ➜ 粗藍新值）；雙擊任一列可回到「① 核對缺失」修改或確認。'
                         '支援整批送出、依構件送出，或 Ctrl／Shift 多選送出，每筆送出後皆重新開啟回讀核對。')
        explain.setWordWrap(True)
        explain.setStyleSheet('color:#444;')
        self.fill_summary = QLabel('')
        self.fill_filter = 'all'
        self.fill_filter_buttons = {}
        fill_pills_widget = QWidget()
        fill_pills_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        fill_pills = theme.FlowLayout(fill_pills_widget, hspacing=5, vspacing=4)
        for fkey, flabel, fbg, ftip in (
            ('confirmed', '✓ 可立即送出', '#d4edda', '已在 ① 確認完成，按下送出即寫入網站'),
            ('unconfirmed', '⏳ 尚未確認', '#fff7db', '尚未在 ① 按確認；雙擊可回到 ① 核對確認'),
            ('done', '已送出', '#ddebf7', '已寫入網站並回讀一致'),
            ('issue', '異常／待確認', '#f8cbad', '送出結果不明或失敗，請核對待確認'),
            ('all', '全部', '#ffffff', '顯示所有待送出與已送出項目'),
        ):
            fb = QPushButton(flabel)
            fb.setCheckable(True)
            fb.setToolTip(ftip)
            fb.clicked.connect(lambda _=False, k=fkey: self.set_fill_filter(k))
            fill_pills.addWidget(fb)
            self.fill_filter_buttons[fkey] = (fb, flabel, fbg)

        self.fill_table = QTableWidget(0, len(FILL_COLUMNS))
        self.fill_table.setHorizontalHeaderLabels(FILL_COLUMNS)
        self.fill_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.fill_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.fill_table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)    # 多選：Ctrl／Shift＋點選
        self.fill_table.setWordWrap(True)
        self.fill_table.setAlternatingRowColors(False)
        self.fill_table.setItemDelegateForColumn(2, theme.HtmlDiffDelegate(self.fill_table))
        fh = self.fill_table.horizontalHeader()
        fh.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        fh.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        fh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        fh.setSectionResizeMode(3, QHeaderView.ResizeMode.Interactive)
        self.fill_table.setColumnWidth(0, 82)
        self.fill_table.setColumnWidth(1, 130)
        self.fill_table.setColumnWidth(3, 105)
        self.fill_table.setMinimumWidth(200)
        self.fill_table.cellDoubleClicked.connect(self.open_fill_item)
        self.fill_table.itemSelectionChanged.connect(self.refresh_send_buttons)
        self.fill_component = QComboBox()
        self.fill_component.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.fill_component.setToolTip('只列出這個構件；「送出此構件」送出這個構件全部「可送出」的項目')
        self.fill_component.currentIndexChanged.connect(lambda _: self.refresh_fill_table())
        actions_widget = QWidget()
        actions_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        actions = theme.FlowLayout(actions_widget, hspacing=6, vspacing=4)
        comp_group = QWidget()
        cg_lay = QHBoxLayout(comp_group)
        cg_lay.setContentsMargins(0, 0, 0, 0)
        cg_lay.setSpacing(5)
        cg_lay.addWidget(QLabel('構件'))
        cg_lay.addWidget(self.fill_component)
        actions.addWidget(comp_group)
        for key, text, tip, slot in (
                ('send_component', '送出此構件', '送出目前選的構件全部「已確認可送出」的項目（逐筆送出並回讀核對；遇到結果不明立即停止）',
                 lambda: self.fill_component_items()),
                ('send_one', '送出選取的項目', '只送出表格中選取的項目（可多選：Ctrl／Shift＋點選、Ctrl＋A 全選；'
                 '可送出、送出待確認或失敗的才會送出）', lambda: self.fill_selected()),
                ('send_all', '整批送出', '填寫全部「已確認可送出」：逐筆送出並回讀核對；遇到結果不明立即停止', lambda: self.fill_all()),
                ('verify_pending', '核對待確認', '網路恢復後只重新讀取網站、不送出：已寫入的改為已完成，'
                 '沒寫入的改回可再送出，其他維持待確認', lambda: self.verify_pending()),
                ('fill_changes_diff', '檢視已寫入變更…', '檢視本次已寫入網站的所有欄位前後對照表（原值 → 新值），方便複查或複製留存',
                 lambda: self.show_fill_changes_summary())):
            button = QPushButton(text)
            button.setToolTip(tip)
            button.clicked.connect(slot)
            actions.addWidget(button)
            self.buttons[key] = button
        self.buttons['skip_fix2'] = self.skip_button('fix')
        actions.addWidget(self.buttons['skip_fix2'])
        self.fill_summary.setWordWrap(True)
        fill_box.addWidget(explain)
        fill_box.addWidget(fill_pills_widget)
        fill_box.addWidget(actions_widget)
        fill_box.addWidget(self.fill_summary)
        fill_box.addWidget(self.fill_table, 1)
        self.fill_items, self.fill_visible, self.fill_log, self.filler = [], [], None, None
        self.sending = None              # 送出中：{bridge, date, done, total}（期間可開其他已掃描的橋）
        return fill

    def _build_opinion_tab(self, fill):
        """③ 填寫意見分頁：基本資料摘要、意見條目清單、待填卡片與意見預覽。"""
        # ③ 填寫意見（v4.6：左欄專注條目清單，右上方橘色雙欄【…】待填卡片緊鄰意見預覽、填完自動收合）
        opinion = QWidget()
        box = QVBoxLayout(opinion)
        box.setSpacing(6)
        row_host = QWidget()
        row_host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        row = theme.FlowLayout(row_host, hspacing=6, vspacing=4)   # 自動換行：窄螢幕不撐寬工作區（並排網站時網站區才夠寬）
        self.opinion_style_combo = QComboBox()
        self.opinion_style_combo.addItem('精簡版（跨構件合併、E≧3獨立判斷）', STYLE_COMPACT)
        self.opinion_style_combo.addItem('詳細版（含位置）', STYLE_DETAILED)
        self.opinion_style_combo.setToolTip('詳細版：列出各構件位置（S1、S3主梁…）；\n'
                                            '精簡版：U=2 且 E<3 不列位置、跨構件合併同樣態；E≧3 獨立出來人工判斷是否維修（伸縮縫漏水不計入）')
        self.opinion_style_combo.activated.connect(self.opinion_style_changed)
        row.addWidget(QLabel('意見版本'))
        row.addWidget(self.opinion_style_combo)
        for key, text, hint, slot in (('opinion_build', '重新產生', '依目前的審查與修改重新產生（會取代右側手動修改）',
                                       lambda: self.build_opinion(force=True)),
                                      ('opinion_write', '↑ 寫入網站（檢測員意見）', '把右側意見寫入本期缺失主頁面的「檢測員意見」並送出',
                                       lambda: self.write_opinion())):
            button = QPushButton(text)
            button.setToolTip(hint)
            button.clicked.connect(slot)
            row.addWidget(button)
            self.buttons[key] = button
        self.buttons['skip_opinion'] = self.skip_button('opinion')
        row.addWidget(self.buttons['skip_opinion'])

        status_row = QHBoxLayout()
        status_row.setSpacing(10)
        self.opinion_target_label = QLabel('')
        self.opinion_target_label.setStyleSheet('color:#0f4c81; font-weight:bold; font-size:9pt;')
        self.opinion_target_label.setWordWrap(True)
        status_row.addWidget(self.opinion_target_label)
        self.opinion_status = QLabel('')
        self.opinion_status.setWordWrap(True)
        status_row.addWidget(self.opinion_status, 1)

        self.opinion_list = QListWidget()
        self.opinion_list.setWordWrap(True)                 # 長文字自動換行，不用左右捲動
        self.opinion_list.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.opinion_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.opinion_list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.opinion_list.setSpacing(2)
        self.opinion_list.itemChanged.connect(lambda _: self.opinion_changed())
        left_box = QGroupBox('條目清單（勾選即時增減）')
        left_lay = QVBoxLayout(left_box)
        left_lay.setContentsMargins(6, 6, 6, 6)
        left_lay.addWidget(self.opinion_list)
        left_box.setMinimumWidth(140)

        # 右上方：橘色雙欄【…】待填卡片（原本擠在左下角，現緊鄰意見編輯框，填完自動收合）
        self.choice_card = QFrame()
        self.choice_card.setObjectName('ChoiceCard')
        cc_lay = QVBoxLayout(self.choice_card)
        cc_lay.setContentsMargins(10, 7, 10, 7)
        cc_lay.setSpacing(6)
        cc_head = QHBoxLayout()
        cc_head.setContentsMargins(0, 0, 0, 0)
        self.choice_heading = QLabel('★ 待選與待填【…】（點選後下方意見即時更新，全部填完自動收合）')
        self.choice_heading.setStyleSheet('color:#9a4d00; font-weight:bold; border:none;')
        self.choice_heading.setWordWrap(True)
        self.choice_toggle_btn = QToolButton()
        self.choice_toggle_btn.setText('收合')
        self.choice_toggle_btn.setCheckable(True)
        self.choice_toggle_btn.setChecked(True)
        self.choice_toggle_btn.setArrowType(Qt.ArrowType.DownArrow)
        self.choice_toggle_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        cc_head.addWidget(self.choice_heading, 1)
        cc_head.addWidget(self.choice_toggle_btn)
        cc_lay.addLayout(cc_head)
        self.choice_box = QWidget()
        self.choice_form = QGridLayout(self.choice_box)
        self.choice_form.setContentsMargins(4, 3, 4, 3)
        self.choice_form.setHorizontalSpacing(8)
        self.choice_form.setVerticalSpacing(6)
        self.choice_form.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.choice_form.setColumnStretch(1, 1)
        self.choice_scroll = _SteppedChoiceScrollArea()
        self.choice_scroll.setWidget(self.choice_box)
        self.choice_tabs = ChoiceTabs()
        self.choice_tabs.changed.connect(self.fill_choice_panel)
        cc_lay.addWidget(self.choice_tabs)
        cc_lay.addWidget(self.choice_scroll)

        def toggle_choice_card(on):
            self.choice_scroll.setVisible(on)
            self.choice_tabs.setVisible(on and len(self.choice_tabs.groups) > 1)
            self.choice_toggle_btn.setArrowType(Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow)
            self.choice_toggle_btn.setText('收合' if on else '展開修改')
        self.choice_toggle_btn.toggled.connect(toggle_choice_card)
        self.choice_card.hide()

        self.opinion_edit = QPlainTextEdit()
        self.opinion_edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.opinion_edit.textChanged.connect(self.opinion_typed)
        self.prior_opinion = QPlainTextEdit(readOnly=True)
        self.site_opinion = QPlainTextEdit(readOnly=True)
        for reference in (self.site_opinion, self.prior_opinion):
            reference.setMinimumHeight(40)            # 參考用、可捲動：畫面矮時先縮這裡
        editor = QWidget()
        editor_box = QVBoxLayout(editor)
        editor_box.setContentsMargins(0, 0, 0, 0)
        editor_box.setSpacing(6)
        editor_box.addWidget(self.choice_card)
        heading = QLabel('意見全文預覽（可直接修改）')
        heading.setStyleSheet('font-weight:bold;')
        editor_box.addWidget(heading)                # 標題獨立一列，不和按鈕搶寬度（避免截字）
        advice_host = QWidget()                      # 自動換行：窄螢幕時按鈕排到下一行，不截字也不撐寬工作區
        advice_host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        advice = theme.FlowLayout(advice_host, hspacing=6, vspacing=4)
        advice.addWidget(QLabel('快捷改寫建議：'))
        for text in ADVICE:
            button = QPushButton(text.replace('建議', ''))
            button.setToolTip(f'游標所在那一條改成「{text}」（沒有建議時補上）；游標不在編號條目上時插入在游標處')
            button.clicked.connect(lambda _=False, t=text: self.insert_advice(t))
            advice.addWidget(button)
        editor_box.addWidget(advice_host)
        editor_box.addWidget(self.opinion_edit, 1)
        references = QTabWidget()                    # 參考資料收成分頁，畫面只留一個主要編輯框
        references.addTab(self.site_opinion, '網站目前的意見')
        references.addTab(self.prior_opinion, '前期意見（可複製本橋特有文字）')
        ref_panel = QWidget()
        ref_lay = QVBoxLayout(ref_panel)
        ref_lay.setContentsMargins(0, 0, 0, 0)
        ref_lay.setSpacing(6)
        ref_lay.addWidget(self.build_height_verify_card())
        ref_lay.addWidget(references, 1)
        right = QSplitter(Qt.Orientation.Vertical)
        right.addWidget(editor)
        right.addWidget(ref_panel)
        right.setSizes([540, 270])
        right.setMinimumWidth(240)
        parts = QSplitter(Qt.Orientation.Horizontal)
        parts.addWidget(left_box)
        parts.addWidget(right)
        parts.setSizes([310, 560])
        box.addWidget(row_host)
        box.addLayout(status_row)
        box.addWidget(self.build_basic_box())
        box.addWidget(parts, 1)
        self.opinion_items, self.opinion_inputs, self.opinion_values, self.opinion_loading = [], {}, {}, False
        self.height_line = ''
        self.opinion_tab = opinion
        self.send_tab = self.fill_tab = fill          # ② 回填網站
        self.photo_panel = PhotoPanel()
        self.photo_panel.changed.connect(self.save_photo_plan)
        self.photo_panel.changed.connect(self.update_photo_badge)
        self.photo_panel.upload.connect(self.upload_photos)
        self.photo_panel.choose.connect(self.photo_choose_bridge)
        self.photo_panel.choose_list.connect(self.photo_choose_from_list)
        self.photo_panel.pull.connect(self.pull_current_photos)
        self.photo_panel.rename.connect(self.rename_photo_titles)
        self.photo_panel.edit_titles.connect(self.photo_titles_dialog)
        self.photo_panel.reload_book.connect(lambda: self.check_photo_book(force=True))
        self.photo_panel.manage.connect(self.photo_manage)
        self.photo_bridge = None          # 照片的橋：{name, date, inventory, agency, river_cross}（可不掃描，只選橋）
        self.access_bridge = None         # 下橋路徑的目標橋（可獨立從總表選橋編輯並單獨寫入總表）
        self.photo_panel.upload_button.setEnabled(False)
        self.inventory = ''
        for key in FILL_BUTTONS:
            self.buttons[key].setEnabled(False)

    def _build_export_tab(self):
        """⑤ 下橋路徑／匯出分頁：下橋路徑與輔助設備、其他自訂項目、匯出前後期比對 Excel。"""
        # ⑤ 下橋路徑／匯出（v4.12 三區塊設計：一、下橋路徑與輔助設備｜二、其他自訂項目填寫｜三、匯出前後期比對 Excel）
        export_scroll = QScrollArea()
        export_scroll.setWidgetResizable(True)
        export_scroll.setFrameShape(QFrame.Shape.NoFrame)
        export = QWidget()
        export_box = QVBoxLayout(export)
        export_box.setContentsMargins(6, 6, 6, 6)
        export_box.setSpacing(10)

        # 區塊一（上方）：下橋路徑與輔助設備（補充備註有填時自動同步至「其他檢測特殊情形」）
        export_box.addWidget(self.build_access_box())

        # 區塊二（中間）：其他自訂項目填寫（緊湊膠囊按鈕＋點選原地展開編輯）
        export_box.addWidget(self.build_custom_box())

        # 區塊三（下方）：匯出前後期比對 Excel 與同步寫入總表
        export_group = QGroupBox('三、匯出前後期比對 Excel（需先完成掃描與核對，存至「判讀結果」資料夾）')
        eg_lay = QVBoxLayout(export_group)
        eg_lay.setContentsMargins(10, 10, 10, 8)
        eg_lay.setSpacing(6)
        explain = QLabel('輸出後可依「⑥ 寫入總表設定」自動同步；請勾選本次要一併產出的工作表：')
        explain.setWordWrap(True)
        explain.setStyleSheet('color:#475569;')
        eg_lay.addWidget(explain)

        self.export_skip_banner = QFrame()
        self.export_skip_banner.setObjectName('WarnBanner')
        esb_lay = QHBoxLayout(self.export_skip_banner)
        esb_lay.setContentsMargins(10, 6, 10, 6)
        esb_lbl = QLabel(
            '⚡ <b>目前為「認可已完成（跳過①②）」模式</b>：輸出將以網站現值採<b>最大化模糊比對</b>自動產出前後期總表、'
            'U值變化、新增劣化、疑似漏建供自行核對，且<b>不會自動同步至橋梁總表</b>。'
        )
        esb_lbl.setWordWrap(True)
        esb_lbl.setStyleSheet('color:#8a4500; border:none; font-size:9pt;')
        esb_lay.addWidget(esb_lbl)
        self.export_skip_banner.hide()
        eg_lay.addWidget(self.export_skip_banner)

        self.export_options = {}
        opt_grid = QGridLayout()
        opt_grid.setHorizontalSpacing(16)
        opt_grid.setVerticalSpacing(6)
        always_cb = QCheckBox('前後期總表比對（預設必產出）')
        always_cb.setChecked(True)
        always_cb.setEnabled(False)
        always_cb.setToolTip('一定輸出：含前後期 DERU／劣化類型／備註／數量／單位、程式判定、最終判定與變化')
        opt_grid.addWidget(always_cb, 0, 0)
        sheet_specs = (
            ('U值增減', 'U值變化', '前後期都有、U 值不同（以修改後 U 值為準）'),
            ('新增劣化', '新增劣化', '最終判定為本期新增之劣化'),
            ('未建（漏建）劣化', '未建（漏建）劣化', '最終判定為確實漏建或疑似漏建'),
            ('淨高', '橋下（梁下）淨高', '彙整前期／本期意見淨高、草稿與基本資料淨高'),
            ('下橋路徑', '下橋路徑', '輸出本橋的下橋路徑(ABCD)與輔助設備(A/B)'),
            ('其他自訂項目', '其他自訂項目', '偵測到有自訂欄位或特殊情形備註時，一併輸出為「其他自訂項目」工作表'),
        )
        for idx, (key, label, tip) in enumerate(sheet_specs, 1):
            opt_cb = QCheckBox(label)
            opt_cb.setToolTip(tip)
            opt_cb.setChecked(True)
            opt_grid.addWidget(opt_cb, idx // 3, idx % 3)
            self.export_options[key] = opt_cb
        eg_lay.addLayout(opt_grid)
        self.refresh_export_custom_option()

        export_card = QFrame()
        export_card.setObjectName('ExportCard')
        ec_lay = QVBoxLayout(export_card)
        ec_lay.setContentsMargins(10, 6, 10, 6)
        ec_lay.setSpacing(4)
        ec_row = theme.FlowLayout(hspacing=8, vspacing=5)
        self.buttons['export'] = QPushButton('▶ 輸出 Excel')
        self.buttons['export'].setToolTip('將前後期比對結果輸出為 Excel 報表並存至「判讀結果」資料夾')
        self.buttons['export'].clicked.connect(lambda: self.unsent.allow('輸出') and self.export_report())
        self.buttons['export'].setEnabled(False)
        self.list_auto = QCheckBox('同步輸出到總表')
        self.list_auto.setToolTip('勾選時於「輸出 Excel」後自動依「工作進度」寫入總表設定同步至本機 Excel 或 Google 試算表；取消勾選時可按右側「輸出到總表」手動寫入')
        self.buttons['list_sync'] = QPushButton('輸出到總表')
        self.buttons['list_sync'].setToolTip('依「工作進度」寫入總表設定，將目前開啟橋梁的本期資料手動寫入總表（勾選「同步輸出到總表」時停用）')
        self.buttons['list_sync'].clicked.connect(lambda: self.unsent.allow('同步總表') and self.sync_bridge_list())
        theme.send(self.buttons['list_sync'])
        self.buttons['results'] = QPushButton('開啟判讀結果資料夾')
        self.buttons['results'].setToolTip('開啟「判讀結果」資料夾查看輸出的前後期比對 Excel')
        self.buttons['results'].clicked.connect(self.open_results)
        self.export_auto_open = QCheckBox('輸出完成後自動開啟資料夾')
        self.export_auto_open.setChecked(True)
        self.export_auto_open.toggled.connect(lambda on: self.remember_setting('export_auto_open', bool(on)))
        ec_row.addWidget(self.buttons['export'])
        ec_row.addWidget(self.list_auto)
        ec_row.addWidget(self.buttons['list_sync'])
        ec_row.addWidget(self.buttons['results'])
        ec_row.addWidget(self.export_auto_open)
        from .widgets import AutoHideLabel
        self.export_status = AutoHideLabel('')
        self.export_status.setWordWrap(True)
        self.export_status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        ec_lay.addLayout(ec_row)
        ec_lay.addWidget(self.export_status)
        eg_lay.addWidget(export_card)

        export_box.addWidget(export_group)
        export_box.addStretch()
        export_scroll.setWidget(export)
        return export_scroll

    def _build_work_area(self, export_scroll, fill):
        """右側工作區：六個步驟分頁、紀錄區，以及左側網站與工作區的分隔視窗。"""
        self.output = QPlainTextEdit(readOnly=True)
        self.output.setFont(QFont('Consolas', 9))
        self.tabs = StepTabs()
        self.tabs.setObjectName('StepTabs')               # ①～⑤ 由上方的 StepBar 顯示名稱與剩餘數量
        self.tabs.setDocumentMode(True)
        self.progress_dashboard = self.build_list_tab()
        self.fill_list_tools(self.progress_dashboard.list_tools_menu)
        self.list_tab = self.progress_dashboard
        for widget, text in zip((self.check_page, fill, self.opinion_tab, self.photo_panel, export_scroll), STEPS):
            self.tabs.addTab(widget, text)
        self.tabs.currentChanged.connect(self.tab_changed)
        self.step_bar = StepBar(self.tabs)
        self.log_toggle = QToolButton()
        self.log_toggle.setText('紀錄')
        self.log_toggle.setCheckable(True)
        self.log_toggle.setChecked(True)
        self.log_toggle.setArrowType(Qt.ArrowType.DownArrow)
        self.log_toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.log_toggle.setAutoRaise(True)
        self.log_toggle.setToolTip('收合／展開紀錄（收合後清單與工作區更高）')
        self.log_toggle.toggled.connect(self.set_log_visible)
        # 常駐目前作業橋梁資訊條（於 ①②③④⑤⑥ 全分頁上方一目了然顯示正在檢核／填寫的橋梁）
        self.current_bridge_bar = QFrame()
        self.current_bridge_bar.setStyleSheet('QFrame{background:transparent; border:none;}')
        cb_lay = QHBoxLayout(self.current_bridge_bar)
        cb_lay.setContentsMargins(0, 0, 0, 0)
        self.current_bridge_label = QLabel('尚未開啟橋梁')
        self.current_bridge_label.setStyleSheet('color:#0f2c4c; font-weight:bold; font-size:9.3pt; border:none;')
        self.current_bridge_label.setWordWrap(False)       # 資訊列：橋名一行顯示，不被摘要擠成多行
        self.current_bridge_label.setMinimumWidth(170)              # 視窗較窄時先縮短這裡，完整內容看滑鼠提示
        cb_lay.addWidget(self.current_bridge_label, 1)
        self.current_bridge_bar.hide()
        self.current_bridge_bar.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)

        tabs_host = QWidget()
        th_lay = QVBoxLayout(tabs_host)
        th_lay.setContentsMargins(0, 0, 0, 0)
        th_lay.setSpacing(4)
        self.task_banner = InlineProgressBanner(tabs_host)
        th_lay.addWidget(self.task_banner)
        th_lay.addWidget(self.step_bar)
        th_lay.addWidget(self.tabs, 1)

        work_row = QWidget()                               # 方案 B：網站隱藏時左側出現窄邊，點一下展開網站
        wr_lay = QHBoxLayout(work_row)
        wr_lay.setContentsMargins(0, 0, 0, 0)
        wr_lay.setSpacing(6)
        self.site_rail = SiteRail()
        self.site_rail.clicked.connect(self.toggle_site)
        self.site_rail.hide()
        self._site_hidden_layout = False
        wr_lay.addWidget(self.site_rail)
        wr_lay.addWidget(tabs_host, 1)
        self.work = QSplitter(Qt.Orientation.Vertical)     # 右側工作區：上步驟、下紀錄抽屜（收合時完全隱藏不佔高）
        self.work.addWidget(work_row)
        self.work.addWidget(self.output)
        self.work.setSizes([820, 120])

        # 左右網站各自加上原生期別標題條（換頁不消失，一眼分辨前期／本期與載入狀態）
        self.prior_site_box = QWidget()
        ps_lay = QVBoxLayout(self.prior_site_box)
        ps_lay.setContentsMargins(0, 0, 0, 0)
        ps_lay.setSpacing(0)
        self.prior_site_banner = QLabel('【前期網站】尚未載入前期資料')
        self.prior_site_banner.setStyleSheet(
            'background:#fef3c7; color:#92400e; font-weight:bold; font-size:9pt; '
            'padding:4px 8px; border-bottom:1px solid #f59e0b;'
        )
        ps_lay.addWidget(self._site_banner_row(self.prior_site_banner))
        ps_lay.addWidget(self.prior_view, 1)
        self.prior_veil = SiteVeil(self.prior_view, self.prior_site_box, self.update_site_headers)
        self.prior_site_box.hide()

        self.current_site_box = QWidget()
        cs_lay = QVBoxLayout(self.current_site_box)
        cs_lay.setContentsMargins(0, 0, 0, 0)
        cs_lay.setSpacing(0)
        self.current_site_banner = QLabel('【本期網站】尚未載入本期資料')
        self.current_site_banner.setStyleSheet(
            'background:#e0f2fe; color:#075985; font-weight:bold; font-size:9pt; '
            'padding:4px 8px; border-bottom:1px solid #38bdf8;'
        )
        cs_lay.addWidget(self._site_banner_row(self.current_site_banner))
        cs_lay.addWidget(self.view, 1)
        self.current_veil = SiteVeil(self.view, self.current_site_box, self.update_site_headers)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.sites = QSplitter(Qt.Orientation.Horizontal)
        self.sites.addWidget(self.prior_site_box)
        self.sites.addWidget(self.current_site_box)
        self.splitter.addWidget(self.sites)
        self.work_stack = QStackedWidget()                # 網站右側：填報工作區／資料下載頁，共用同一個網站
        self.work_stack.addWidget(self.work)
        self.fe_page = FeDownloadPage(self)
        self.work_stack.addWidget(self.fe_page)
        self.splitter.addWidget(self.work_stack)
        self.splitter.setSizes([980, 700])
        from .ui_constants import SCAN_DIR
        self.layout_file = LAYOUT_FILE if Path(self.scan_dir) == SCAN_DIR else self.scan_dir.parent / 'layout.json'
        self.keys_dir = KEYS_DIR if Path(self.scan_dir) == SCAN_DIR else self.scan_dir.parent / 'keys'
        self.autoload_key_files()
        self.migrate_tokens()
        self.load_list_settings()
        self.refresh_screens()
        app = QGuiApplication.instance()
        if app is not None:                       # 啟動後才接上／拔掉螢幕（筆電接擴充座）也即時更新副螢幕按鈕
            app.screenAdded.connect(lambda *_: self.refresh_screens())
            app.screenRemoved.connect(lambda *_: self.refresh_screens())
        if self.layout_ratios().get('split_screens') and len(QGuiApplication.screens()) > 1:
            QTimer.singleShot(0, self, lambda: self.buttons['screens'].setChecked(True))   # 上次使用副螢幕：啟動後沿用
        self.splitter.splitterMoved.connect(self.remember_layout)

    def _site_banner_row(self, banner):
        """網站期別標題條右側加「◀ 收合」（隱藏網站，工作區改全寬）。"""
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(banner, 1)
        btn = QToolButton()
        btn.setText('◀ 收合')
        btn.setToolTip('隱藏網站，工作區改為全寬（清單與詳細左右並排）；點左側窄邊即可展開')
        btn.clicked.connect(self.toggle_site)
        btn.setObjectName('SiteCollapse')
        lay.addWidget(btn)
        self.site_collapse_buttons = getattr(self, 'site_collapse_buttons', []) + [btn]
        return row

    def _build_root(self, bar):
        """查到橋梁後的確認列，組合主視窗版面。"""
        # 查到橋梁後先開基本資料，請使用者確認是這座橋再掃描
        self.pending_bridge = None
        self.confirm_bar = QFrame()
        self.confirm_bar.setStyleSheet('QFrame{background:#fff2cc; border-radius:6px;}')
        confirm = QHBoxLayout(self.confirm_bar)
        self.confirm_text = QLabel('')
        self.confirm_text.setWordWrap(True)
        yes, no = QPushButton('是這座橋，開始掃描'), QPushButton('不是，取消')
        yes.setStyleSheet('font-weight:bold;')
        yes.clicked.connect(lambda: self.confirm_bridge(True))
        no.clicked.connect(lambda: self.confirm_bridge(False))
        confirm.addWidget(self.confirm_text, 1)
        confirm.addWidget(yes)
        confirm.addWidget(no)
        self.confirm_buttons = (yes, no)
        self.confirm_bar.hide()
        root = QWidget()
        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        top = QFrame()                                    # 第一排：功能切換；第二排：橋梁搜尋、本橋資訊與網站
        top.setObjectName('TopBar')
        bar.setContentsMargins(12, 6, 12, 6)
        top.setLayout(bar)
        self.top_bar = top
        layout.addWidget(top)
        self.info_strip = QFrame()                        # 本橋（ID／期別）＋審查摘要；放不下時摘要以「…」省略
        self.info_strip.setObjectName('InfoStrip')
        info = QHBoxLayout(self.info_strip)
        info.setContentsMargins(10, 1, 10, 1)
        info.setSpacing(10)
        info.addWidget(self.current_bridge_bar)
        info.addWidget(self.summary, 1)
        info.addStretch(0)                                # 其他頁面不顯示摘要時，橋名仍靠左
        second = QFrame()
        second.setObjectName('BridgeBar')
        self.bridge_row.setContentsMargins(12, 5, 12, 5)
        self.bridge_row.addWidget(self.info_strip, 1)
        for widget in self._top_right:
            self.bridge_row.addWidget(widget)
        second.setLayout(self.bridge_row)
        layout.addWidget(second)
        body = QWidget()
        body_lay = QVBoxLayout(body)
        body_lay.setContentsMargins(8, 6, 8, 4)
        body_lay.setSpacing(6)
        body_lay.addWidget(self.confirm_bar)
        self.mode_stack = QStackedWidget()
        self.mode_stack.addWidget(self.splitter)
        self.side_compare_view = SideCompareWidget(self, embedded=True)
        self.side_compare_page = self.make_second_page(COMPARE, self.side_compare_view)
        self.mode_stack.addWidget(self.side_compare_page)
        self.mode_stack.addWidget(self.progress_dashboard)
        self.mode_stack.addWidget(self.build_own_photo_page())
        self.monthly_page = MonthlyPage(self)
        self.mode_stack.addWidget(self.monthly_page)
        body_lay.addWidget(self.mode_stack, 1)
        layout.addWidget(body, 1)
        self.setCentralWidget(root)
