"""帳密、歷史紀錄、規則表、雙螢幕與操作速查等輔助視窗 Mixin。"""
import json
import re
import shutil
from dataclasses import asdict
from datetime import datetime, time as dt_time
from pathlib import Path

from PySide6.QtCore import QDateTime, QEvent, QTime, QTimer, QUrl, Qt, Signal
from PySide6.QtGui import QAction, QActionGroup, QColor, QDesktopServices, QFont, QGuiApplication, QTextCursor
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFrame,
    QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
    QRadioButton, QScrollArea, QSizePolicy, QSpinBox, QSplitter, QStackedWidget, QTableWidget,
    QTableWidgetItem, QTabWidget, QTimeEdit, QToolButton, QVBoxLayout, QWidget,
)

from ..core import access as access_mod, bridge_list, list_template, store_organize
from ..core.basic_info import NAMES as BASIC_NAMES, OPTIONS as BASIC_OPTIONS
from ..core.basic_info import changes as basic_changes, defaults as basic_defaults, options as basic_options
from ..core.bridge_photos import (
    BUILT_IN, CUSTOM, CUSTOM_KINDS, VERSIONS, PhotoPlan, government, load_custom,
    parse_photo_list, photo_list_url, rename_plan, save_custom, six_uploaded, year_photos,
)
from ..core.editing import RULES_NAME, load_rules_checked, rules_file
from ..core.fill import (
    DONE, FAILED, KEPT, PENDING as FILL_PENDING, READY, REVIEW, SAME, SKIP,
    FillLog, build_plan, fill_log_path,
)
from ..core.google_sync import GoogleSheetClient, GoogleSyncError, read_profiles, write_profiles
from ..core.inspection import supervisors
from ..core.local_files import APP_DIR
from ..core.matching import KIND_REPAIRED, defect_id, defects_from_scan, match_scans
from ..core.opinion import (
    OpinionItem, STYLE_COMPACT, STYLE_DETAILED, absorb, apply_choices, blanks,
    choice_label, choices, compose, entries_from, generate, height_text, heights,
    numbering_ok, unresolved, upgrade_saved,
)
from ..core.report import report_name, write_report
from ..core.review import (
    ACCEPTED, CHANGED, KIND_PRIOR_WRONG, PENDING, Review, choices_for, clear_sessions,
    county_of, group_sessions_by_date, review_path, saved_sessions, sessions_before_date,
    sessions_for_dates, site_value,
)
from ..core.scheduler import (
    STATUS_AMBIGUOUS, STATUS_DONE, STATUS_FAILED, STATUS_STABILIZING, STATUS_WAITING,
    WatchItem, WatchQueue, disambiguate_bridge, load_list_bridges,
)
from ..site.pages import (
    group_bridges, needs_choice, parse_basic_data, parse_history,
    parse_inspection, parse_repairs, previous_inspection,
)
from ..site.scan import (
    Stopped, basic_urls, deck_thickness, find_prior, history_url, inventory_id,
    repair_url, scan_basic, scan_inspection, scan_prior, scan_record,
)
from . import credentials, theme
from .fetcher import FetchError
from .filler import FillError, OPINION_KEY, SiteFiller
from .review_card import SiteWindow
from .ui_constants import (
    BASIC_FOLDER, BridgeChoice, KEEP_ALIVE_SECONDS, NO_CURRENT_TIP, PRIOR_FOLDER,
    SEARCH_URL, SENDABLE, SENT, SEND_ISSUE, STEPS, TODO, VERSION,
    changed_rows, history_text, is_bridge_id, repaired_note, roc_year_of, split_names,
)


class DialogsMixin:
    def show_quick_guide(self):
        """？操作速查（v4.11 視覺卡片版）：六步驟流程卡片、顏色與按鈕圖例、快捷鍵與進階工具一覽。"""
        dlg = QDialog(self)
        dlg.setWindowTitle(f'快速操作導覽（{VERSION}）')
        outer = QVBoxLayout(dlg)
        outer.setContentsMargins(14, 12, 14, 12)
        outer.setSpacing(10)

        # ── 頂部標題導覽條 ──
        hero = QFrame()
        hero.setStyleSheet(
            'QFrame { background: #eef5ff; border: 1px solid #bfdbfe; border-radius: 8px; }'
        )
        h_lay = QVBoxLayout(hero)
        h_lay.setContentsMargins(14, 10, 14, 10)
        h_lay.setSpacing(3)
        h_title = QLabel(f'<span style="font-size:11.5pt; font-weight:bold; color:#0f3a66;">公路橋梁填報助手 {VERSION} — 快速操作導覽</span>')
        h_sub = QLabel(
            '先在左側登入網站 → 頂部輸入<b>橋名或純數字 ID</b> 按「<b>▶ 開始掃描</b>」（或按「<b>總表／排程掃描</b>」批次處理）→ 依下方 ①～⑥ 完成填報；'
            '掃描全程唯讀，確認送出後每筆皆自動回讀核對。'
        )
        h_sub.setWordWrap(True)
        h_sub.setStyleSheet('color:#334155; font-size:9pt; border:none;')
        h_title.setStyleSheet('border:none;')
        h_lay.addWidget(h_title)
        h_lay.addWidget(h_sub)
        outer.addWidget(hero)

        tabs = QTabWidget()

        # ════════════════════════ 分頁 1：六步驟作業流程圖 ════════════════════════
        tab_flow = QWidget()
        tf_lay = QVBoxLayout(tab_flow)
        tf_lay.setContentsMargins(10, 10, 10, 10)
        tf_lay.setSpacing(10)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(10)
        step_cards = (
            ('① 核對缺失', '#0067c0', '#f0f7ff',
             '優先檢查黃底「需人工判讀」與綠底「程式建議(待確認)」；可用「改配對」「★ 套用樣態／Excel 規則」調整後按「確認並下一筆」。'
             '點選「良好／無法檢測照片」可直達最終照片編輯頁。'),
            ('② 回填網站', '#1b5e20', '#f1f8f2',
             '以「灰字原值 ➜ 粗藍新值」逐欄檢視所有將送出的變更；篩選「✓ 可立即送出」確認無誤後，按綠色「整批送出」自動寫入網站並回讀核對。'),
            ('③ 填寫意見', '#9a4d00', '#fffaf0',
             '可切換「詳細版／精簡版」，右上方橘色卡片集中填完【…】待填與待選項目（填完自動收合），預覽無誤後一鍵寫入網站檢測員意見。'),
            ('④ 基本照片', '#0369a1', '#f0f9ff',
             '不需先掃描：左上直接「選擇橋梁…」（支援純數字 ID）或「從總表選橋…」，拖曳六張照片入格上傳；內建「修正照片標題」與「各縣市標題設定」。'),
            ('⑤ 下橋路徑／匯出', '#4338ca', '#f5f3ff',
             '上方「下橋路徑與輔助設備」內嵌 ABCD 說明，可獨立選橋並單獨寫入本機／Google 總表；下方一鍵匯出 6 張工作表前後期比對 Excel。'),
            ('⑥ 橋梁總表', '#0f766e', '#f0fdfa',
             '支援「本機 Excel」與「Google 試算表」多人同步；輸出比對後可自動寫入總表。提供「開啟檢核」與「本機 Excel 比對導入 Google 試算表」。'),
        )
        for idx, (title, accent, bg, desc) in enumerate(step_cards):
            card = QFrame()
            card.setStyleSheet(
                f'QFrame {{ background: {bg}; border: 1px solid #d5dce6; border-left: 4px solid {accent}; border-radius: 6px; }}'
            )
            cl = QVBoxLayout(card)
            cl.setContentsMargins(10, 8, 10, 8)
            cl.setSpacing(4)
            tl = QLabel(f'<b style="color:{accent}; font-size:9.8pt;">{title}</b>')
            tl.setStyleSheet('border:none;')
            dl = QLabel(desc)
            dl.setWordWrap(True)
            dl.setStyleSheet('color:#334155; font-size:8.8pt; border:none;')
            cl.addWidget(tl)
            cl.addWidget(dl, 1)
            grid.addWidget(card, idx // 2, idx % 2)
        tf_lay.addLayout(grid, 1)

        fast_box = QFrame()
        fast_box.setObjectName('WarnBanner')
        fb_lay = QHBoxLayout(fast_box)
        fb_lay.setContentsMargins(12, 8, 12, 8)
        fb_lbl = QLabel(
            '<b>⚡ 別人已填完網站，只想寫意見與下橋路徑？</b><br>'
            '按 ① 的「<b>認可已完成（跳過①②）</b>」→ 程式會先幫您檢核漏填／空白欄位（雙擊可跳回補填）；'
            '認可後 ③ 直接依網站現值產出意見，⑤ 改採「最大化模糊比對」輸出比對 Excel 供自行核對，且<b>不會自動同步覆寫總表</b>。'
        )
        fb_lbl.setWordWrap(True)
        fb_lbl.setStyleSheet('color:#7c3a00; font-size:8.8pt; border:none;')
        fb_lay.addWidget(fb_lbl)
        tf_lay.addWidget(fast_box)
        tabs.addTab(tab_flow, '🧭 六步驟作業流程')

        # ════════════════════════ 分頁 2：顏色與按鈕圖例 ════════════════════════
        tab_color = QWidget()
        tc_lay = QVBoxLayout(tab_color)
        tc_lay.setContentsMargins(12, 10, 12, 10)
        tc_lay.setSpacing(8)

        tc_lay.addWidget(QLabel('<b>一、表格與總表底色意義</b>'))
        color_specs = (
            ('黃底', '#fff2cc', '#8a5a00', '#e6c25a', '待人工處理：需人工判讀、配對未確認、填寫需確認，或總表前期尚未建檔。'),
            ('淺綠底', '#e2efda', '#1b5e20', '#9ccc65', '程式高信心建議（待確認）／可送出；在橋梁總表中橋名變綠代表 ①②③ 全數完成。'),
            ('藍底', '#ddebf7', '#00549e', '#64b5f6', '已送出並回讀一致；在核對卡片中代表「已修改、與網站現值不同」的欄位。'),
            ('橘底', '#f8cbad', '#9a3412', '#f4a261', '異常／特別注意：送出待確認或失敗、精簡版意見 E≧3 需人工判斷、或總表與系統資料不符。'),
        )
        for tag, bg, fg, bd, desc in color_specs:
            row_w = QFrame()
            row_w.setStyleSheet('QFrame { background:#ffffff; border:1px solid #e2e8f0; border-radius:6px; }')
            rl = QHBoxLayout(row_w)
            rl.setContentsMargins(10, 6, 10, 6)
            rl.setSpacing(10)
            pill = QLabel(tag)
            pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
            pill.setFixedWidth(72)
            pill.setStyleSheet(
                f'background:{bg}; color:{fg}; border:1px solid {bd}; border-radius:10px; padding:3px 6px; font-weight:bold;'
            )
            dl = QLabel(desc)
            dl.setWordWrap(True)
            dl.setStyleSheet('color:#334155; border:none;')
            rl.addWidget(pill)
            rl.addWidget(dl, 1)
            tc_lay.addWidget(row_w)

        tc_lay.addSpacing(4)
        tc_lay.addWidget(QLabel('<b>二、按鈕三級色系一眼辨識風險</b>'))
        btn_specs = (
            ('藍色主按鈕', '#0067c0', '#ffffff', '查詢、掃描、確認並下一筆、輸出本機 Excel 等不直接改寫網站／雲端的主要作業。'),
            ('綠色寫入鈕', '#1b7a3d', '#ffffff', '實際寫入網站或總表的動作（整批送出、寫入意見、上傳照片、單獨寫入總表、寫入新規則）。'),
            ('紅框警示鈕', '#ffffff', '#b91c1c', '停止目前作業、清除資料等需特別留意的操作。'),
        )
        for tag, bg, fg, desc in btn_specs:
            row_w = QFrame()
            row_w.setStyleSheet('QFrame { background:#ffffff; border:1px solid #e2e8f0; border-radius:6px; }')
            rl = QHBoxLayout(row_w)
            rl.setContentsMargins(10, 6, 10, 6)
            rl.setSpacing(10)
            border_c = '#dc2626' if bg == '#ffffff' else bg
            pill = QLabel(tag)
            pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
            pill.setFixedWidth(90)
            pill.setStyleSheet(
                f'background:{bg}; color:{fg}; border:1.5px solid {border_c}; border-radius:6px; padding:3px 6px; font-weight:bold;'
            )
            dl = QLabel(desc)
            dl.setWordWrap(True)
            dl.setStyleSheet('color:#334155; border:none;')
            rl.addWidget(pill)
            rl.addWidget(dl, 1)
            tc_lay.addWidget(row_w)
        tc_lay.addStretch()
        tabs.addTab(tab_color, '🎨 顏色與按鈕速查')

        # ════════════════════════ 分頁 3：快捷鍵與進階工具 ════════════════════════
        tab_keys = QWidget()
        tk_lay = QVBoxLayout(tab_keys)
        tk_lay.setContentsMargins(12, 10, 12, 10)
        tk_lay.setSpacing(10)

        tk_lay.addWidget(QLabel('<b>一、核對與掃描常用快捷鍵</b>'))
        key_grid = QGridLayout()
        key_grid.setHorizontalSpacing(10)
        key_grid.setVerticalSpacing(6)
        shortcuts = (
            ('Enter', '在頂部「橋名」欄輸入橋名或純數字二代系統 ID 後按 Enter，直接開始查詢掃描'),
            ('Alt + ↓', '① 核對缺失：確認目前這一筆並自動跳到下一筆待處理缺失'),
            ('Alt + ↑', '① 核對缺失：回到上一筆缺失'),
            ('Ctrl + E', '① 核對缺失：快速開啟／關閉目前卡片的「修改本期」編輯模式'),
        )
        for r, (ktxt, desc) in enumerate(shortcuts):
            cap = QLabel(ktxt)
            cap.setAlignment(Qt.AlignmentFlag.AlignCenter)
            cap.setFixedWidth(88)
            cap.setStyleSheet(
                'background:#f1f5f9; color:#0f172a; border:1px solid #94a3b8; border-bottom:2px solid #64748b; '
                'border-radius:5px; padding:3px 8px; font-family:Consolas; font-weight:bold;'
            )
            dl = QLabel(desc)
            dl.setWordWrap(True)
            dl.setStyleSheet('color:#334155;')
            key_grid.addWidget(cap, r, 0)
            key_grid.addWidget(dl, r, 1)
        key_grid.setColumnStretch(1, 1)
        tk_lay.addLayout(key_grid)

        tk_lay.addWidget(QLabel('<b>二、實用進階工具入口</b>'))
        tips_box = QFrame()
        tips_box.setObjectName('BasicBar')
        tb_lay = QVBoxLayout(tips_box)
        tb_lay.setContentsMargins(12, 8, 12, 8)
        tb_lay.setSpacing(6)
        tips = (
            '<b>• 頂部「總表／排程掃描」</b>：模式 A 從總表勾選多座橋立即批次掃描；模式 B 出外檢設定監看時段自動輪詢（四層防半成品保護）。',
            '<b>• 頂部「網站移至副螢幕」</b>：接上雙螢幕時一鍵把左側網站彈出到副螢幕最大化，主視窗專注核對工作區。',
            '<b>• 劣化規則與維修單價管理</b>（其他功能 → ⚙ 設定）：可直接在程式新增規則並自動同步團隊 Google 規則管理表；遇未命中規則劣化時也會智慧推薦既有規則「補充關鍵字」。',
            '<b>• 本機 Excel 比對導入 Google 試算表</b>（其他功能 → 年度總表初始化）：一鍵比對並將本機已完成橋梁導入雲端 Google 試算表。',
        )
        for t in tips:
            lbl = QLabel(t)
            lbl.setWordWrap(True)
            lbl.setStyleSheet('color:#334155; font-size:9pt; border:none;')
            tb_lay.addWidget(lbl)
        tk_lay.addWidget(tips_box)
        tk_lay.addStretch()
        tabs.addTab(tab_keys, '⌨ 快捷鍵與進階工具')

        outer.addWidget(tabs, 1)

        footer = QHBoxLayout()
        manual_path = APP_DIR / 'docs' / '操作說明.md'
        if manual_path.is_file():
            open_doc = QPushButton('開啟完整操作說明')
            open_doc.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(manual_path))))
            footer.addWidget(open_doc)
        footer.addStretch()
        close_btn = QPushButton('關閉')
        theme.primary(close_btn)
        close_btn.clicked.connect(dlg.accept)
        footer.addWidget(close_btn)
        outer.addLayout(footer)

        dlg.resize(740, 560)
        dlg.exec()

    def login_dialog(self):
        """其他功能 → 記住帳號密碼：可存多組（以標籤區分，例：雲林、嘉義），存在 Windows 認證管理員；
        登入頁開啟時自動填入「預設」那組，其他組從「其他功能 → 登入頁填入帳號」選擇。驗證與登入仍由使用者操作。"""
        dialog = QDialog(self)
        dialog.setWindowTitle('記住帳號密碼')
        listing = QListWidget()
        label, user, secret = QLineEdit(), QLineEdit(), QLineEdit()
        label.setPlaceholderText('例：雲林縣、嘉義縣（空白時用帳號）')
        secret.setEchoMode(QLineEdit.EchoMode.Password)
        show = QCheckBox('顯示密碼')
        show.toggled.connect(lambda on: secret.setEchoMode(QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password))
        tip = QLabel('可以記住多組帳號密碼，每組加一個標籤。帳號密碼存在 Windows「認證管理員」'
                     '（控制台 → 認證管理員 → Windows 認證 → BridgeFill:bms2:標籤），由 Windows 加密保存，'
                     '程式資料夾與紀錄都不會有密碼。登入頁開啟時自動填入「預設」那組；要用其他組，'
                     '從「其他功能 → 登入頁填入帳號」選擇。「我不是機器人」與「確定登入」仍由你操作。')
        tip.setWordWrap(True)
        save, remove, default = QPushButton('儲存（新增或更新這組）'), QPushButton('刪除選取的帳號'), QPushButton('設為預設')
        theme.primary(save)

        def refresh(select=''):
            listing.clear()
            chosen = credentials.default_label()
            for name, account in credentials.accounts():
                item = QListWidgetItem(f"{name}　（{account}）" + ('　★預設' if name == chosen else ''))
                item.setData(Qt.ItemDataRole.UserRole, name)
                listing.addItem(item)
                if name == select:
                    listing.setCurrentItem(item)
            remove.setEnabled(listing.count() > 0)
            default.setEnabled(listing.count() > 0)

        def picked():
            item = listing.currentItem()
            if item is None:
                return
            name = item.data(Qt.ItemDataRole.UserRole)
            saved = credentials.load(name) or ('', '')
            label.setText(name)
            user.setText(saved[0])
            secret.setText(saved[1])

        def store():
            if not user.text().strip() or not secret.text():
                QMessageBox.information(dialog, '記住帳號密碼', '請輸入帳號與密碼')
                return
            try:
                name = credentials.save(user.text().strip(), secret.text(), label.text().strip())
            except (OSError, ValueError) as error:
                QMessageBox.warning(dialog, '記住帳號密碼', str(error))
                return
            self.log(f'已記住帳號 {user.text().strip()}（標籤 {name}；密碼存在 Windows 認證管理員）')
            refresh(name)
            self.autofill_login()

        def delete():
            item = listing.currentItem()
            if item is None:
                return
            name = item.data(Qt.ItemDataRole.UserRole)
            credentials.clear(name)
            self.log(f'已刪除記住的帳號（標籤 {name}）')
            label.clear(), user.clear(), secret.clear()
            refresh()

        def make_default():
            item = listing.currentItem()
            if item is not None:
                credentials.set_default(item.data(Qt.ItemDataRole.UserRole))
                refresh(item.data(Qt.ItemDataRole.UserRole))
        listing.currentItemChanged.connect(lambda *_: picked())
        save.clicked.connect(store)
        remove.clicked.connect(delete)
        default.clicked.connect(make_default)
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(dialog.reject)
        form = QGridLayout()
        for row, (text, widget) in enumerate((('標籤', label), ('帳號', user), ('密碼', secret))):
            form.addWidget(QLabel(text), row, 0)
            form.addWidget(widget, row, 1)
        form.addWidget(show, 3, 1)
        actions = QHBoxLayout()
        actions.addWidget(save)
        actions.addStretch()
        actions.addWidget(default)
        actions.addWidget(remove)
        layout = QVBoxLayout(dialog)
        layout.addWidget(tip)
        layout.addWidget(QLabel('已記住的帳號'))
        layout.addWidget(listing)
        layout.addLayout(form)
        layout.addLayout(actions)
        layout.addWidget(close)
        dialog.resize(560, 460)
        if not credentials.available():
            for widget in (label, user, secret, save, remove, default):
                widget.setEnabled(False)
            tip.setText(tip.text() + '\n\n這台電腦沒有 Windows 認證管理員，無法使用。')
        refresh(credentials.default_label())
        dialog.exec()

    def fill_account_menu(self):
        """其他功能 → 登入頁填入帳號：列出記住的帳號（標籤），選了就填入登入頁並設為預設。"""
        self.account_menu.clear()
        found = credentials.accounts()
        if not found:
            self.account_menu.addAction('（尚未記住帳號，請先到「記住帳號密碼…」新增）').setEnabled(False)
        chosen = credentials.default_label()
        for name, account in found:
            action = self.account_menu.addAction(f"{name}（{account}）" + ('　★' if name == chosen else ''),
                                                 lambda n=name: self.use_account(n))
            action.setEnabled('/public/public/login' in self.view.url().toString())

    def use_account(self, label):
        credentials.set_default(label)
        self.autofill_login(force=True)
        self.log(f'登入頁已填入帳號（標籤 {label}），請勾選驗證後按「確定登入」')

    def autofill_login(self, _ok=True, force=False):
        """左側網站開到登入頁時填入預設帳號的帳號密碼（不勾驗證、不按登入）；force：覆蓋已填的值（換帳號）。"""
        if '/public/public/login' not in self.view.url().toString():
            return
        saved = credentials.load()
        if saved:
            self.view.page().runJavaScript(credentials.LOGIN_FILL_JS % (json.dumps(saved[0]), json.dumps(saved[1]),
                                                                        'true' if force else 'false'))

    def fill_history(self):
        """歷史紀錄依最新檢測日期分組（由新到舊），避免紀錄一多雜亂；每個日期子選單也可一鍵清除該日紀錄。"""
        self.history_menu.clear()
        sessions = saved_sessions(self.scan_dir, self.review_dir)
        if not sessions:
            self.history_menu.addAction('（尚無掃描紀錄）').setEnabled(False)
        else:
            for date_str, group in group_sessions_by_date(sessions):
                sub = self.history_menu.addMenu(f'📅 {date_str}（{len(group)} 座）')
                for item in group:
                    sub.addAction(history_text(item), lambda p=item['path']: self.resume(p))
                sub.addSeparator()
                sub.addAction(f'🗑 清除 {date_str} 全部紀錄（{len(group)} 筆）…',
                              lambda d=date_str: self.clear_history_by_date(d))
        self.history_menu.addSeparator()
        clear = self.history_menu.addAction('清除歷史紀錄（依日期篩選／多選）…', self.clear_history)
        clear.setEnabled(bool(sessions))

    def choose_history(self, sessions):
        """勾選要清除的歷史紀錄（支援依檢測日期篩選、勾選單一日期或早於指定日期）；回傳選取的項目。"""
        dialog = QDialog(self)
        dialog.setWindowTitle('清除歷史紀錄（可依檢測日期篩選）')
        grouped = group_sessions_by_date(sessions)
        ordered = [item for _, grp in grouped for item in grp]
        selected_paths = set()

        date_combo = QComboBox()
        date_combo.addItem(f'全部日期（{len(ordered)} 筆）', '__ALL__')
        for date_str, grp in grouped:
            date_combo.addItem(f'{date_str}（{len(grp)} 筆）', date_str)
        pick_date_btn = QPushButton('勾選此日期全部')
        pick_older_btn = QPushButton('勾選早於此日期')
        count_label = QLabel('已勾選 0 筆')
        listing = QListWidget()

        def rebuild():
            listing.blockSignals(True)
            listing.clear()
            chosen_date = date_combo.currentData()
            visible_items = ordered if chosen_date == '__ALL__' else sessions_for_dates(ordered, [chosen_date])
            for item in visible_items:
                row = QListWidgetItem(history_text(item))
                row.setFlags(row.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                row.setData(Qt.ItemDataRole.UserRole, item)
                row.setCheckState(Qt.CheckState.Checked if Path(item['path']) in selected_paths
                                  else Qt.CheckState.Unchecked)
                listing.addItem(row)
            listing.blockSignals(False)
            pick_date_btn.setEnabled(chosen_date != '__ALL__')
            pick_older_btn.setEnabled(chosen_date not in ('__ALL__', '未知日期'))
            count_label.setText(f'已勾選 {len(selected_paths)} 筆（目前顯示 {listing.count()} 筆）')

        def on_item_changed(row_item):
            item = row_item.data(Qt.ItemDataRole.UserRole)
            path = Path(item['path'])
            if row_item.checkState() == Qt.CheckState.Checked:
                selected_paths.add(path)
            else:
                selected_paths.discard(path)
            count_label.setText(f'已勾選 {len(selected_paths)} 筆（目前顯示 {listing.count()} 筆）')

        def check_visible(on):
            for i in range(listing.count()):
                item = listing.item(i).data(Qt.ItemDataRole.UserRole)
                if on:
                    selected_paths.add(Path(item['path']))
                else:
                    selected_paths.discard(Path(item['path']))
            rebuild()

        def check_this_date():
            chosen_date = date_combo.currentData()
            if chosen_date == '__ALL__':
                return
            for item in sessions_for_dates(ordered, [chosen_date]):
                selected_paths.add(Path(item['path']))
            rebuild()

        def check_older():
            chosen_date = date_combo.currentData()
            older = sessions_before_date(ordered, chosen_date)
            for item in older:
                selected_paths.add(Path(item['path']))
            date_combo.setCurrentIndex(0)
            rebuild()

        listing.itemChanged.connect(on_item_changed)
        date_combo.currentIndexChanged.connect(rebuild)
        pick_date_btn.clicked.connect(check_this_date)
        pick_older_btn.clicked.connect(check_older)

        buttons = QDialogButtonBox()
        everything = buttons.addButton('全選目前顯示', QDialogButtonBox.ButtonRole.ActionRole)
        nothing = buttons.addButton('全不選', QDialogButtonBox.ButtonRole.ActionRole)
        remove = buttons.addButton('清除勾選的紀錄', QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton(QDialogButtonBox.StandardButton.Cancel).setText('取消')
        everything.clicked.connect(lambda: check_visible(True))
        nothing.clicked.connect(lambda: (selected_paths.clear(), rebuild()))
        remove.clicked.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)

        filter_row = QHBoxLayout()
        filter_row.addWidget(QLabel('檢測日期'))
        filter_row.addWidget(date_combo)
        filter_row.addWidget(pick_date_btn)
        filter_row.addWidget(pick_older_btn)
        filter_row.addStretch()
        filter_row.addWidget(count_label)

        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel('勾選要清除的紀錄（可先依檢測日期篩選，或一鍵勾選單日／早於指定日期）。\n'
                                '只刪除本機紀錄，不影響網站資料；「判讀結果」資料夾的比對 Excel 不會刪除。'))
        layout.addLayout(filter_row)
        layout.addWidget(listing, 1)
        layout.addWidget(buttons)
        dialog.resize(780, 460)
        rebuild()
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return []
        return [item for item in ordered if Path(item['path']) in selected_paths]

    def clear_history_by_date(self, date_str):
        """直接刪除指定檢測日期的全部本機歷史紀錄。"""
        if self.busy:
            return
        sessions = saved_sessions(self.scan_dir, self.review_dir)
        items = sessions_for_dates(sessions, [date_str])
        if not items or not self.confirm_clear(items):
            return
        removed = clear_sessions(items, self.scan_dir, self.review_dir)
        self.log(f'已清除 {date_str} 的 {len(items)} 筆歷史紀錄（{len(removed)} 個檔案）')
        current = (self.review.bridge, self.review.current_date)
        if any((i['bridge'], i['date']) == current for i in items):
            self.reset_session()

    def confirm_clear(self, items):
        names = '\n'.join(f'・{history_text(i)}' for i in items[:10]) + (f'\n…另 {len(items) - 10} 筆' if len(items) > 10 else '')
        return QMessageBox.question(self, '清除歷史紀錄', f'確定清除 {len(items)} 筆紀錄？清除後無法復原：\n{names}') \
            == QMessageBox.StandardButton.Yes

    def clear_history(self):
        if self.busy:
            return
        sessions = saved_sessions(self.scan_dir, self.review_dir)
        items = self.choose_history(sessions)
        if not items or not self.confirm_clear(items):
            return
        removed = clear_sessions(items, self.scan_dir, self.review_dir)
        self.log(f'已清除 {len(items)} 筆歷史紀錄（{len(removed)} 個檔案）')
        current = (self.review.bridge, self.review.current_date)
        if any((i['bridge'], i['date']) == current for i in items):
            self.reset_session()

    def reset_session(self):
        """目前開著的紀錄被清除：清空畫面，避免之後自動存檔又把紀錄寫回來。"""
        self.pairs, self.auto_pairs, self.visible, self.fill_items, self.good_unable_rows = [], [], [], [], []
        self.review, self.review_file, self.index = Review(), None, -1
        self.refresh_table()
        self.refresh_fill_table()
        self.buttons['export'].setEnabled(False)
        self.tabs.setCurrentWidget(self.check_page)
        self.summary.setText('目前的紀錄已清除。輸入橋名按「開始」重新掃描，或從「歷史紀錄」開啟其他紀錄。')

    def choose_bridge(self, name, bridges):
        """查詢到多座相似的橋（例：龍門大橋、龍門大橋(2)）時請使用者選擇；取消回傳 None。"""
        dialog = QDialog(self)
        dialog.setWindowTitle('請確認橋梁')
        listing = QListWidget()
        for bridge in bridges:
            latest = bridge.latest.date if bridge.latest else '—'
            listing.addItem(f'{bridge.name}｜橋梁系統ID {bridge.inventory_id}｜{bridge.agency}｜{bridge.place}｜'
                            f'最新檢測 {latest}')
        exact = [i for i, b in enumerate(bridges) if b.name == name]
        listing.setCurrentRow(exact[0] if exact else 0)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        listing.itemDoubleClicked.connect(lambda _: dialog.accept())
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel(f'「{name}」查到 {len(bridges)} 座橋，請選擇要處理的橋梁：'))
        layout.addWidget(listing)
        layout.addWidget(buttons)
        dialog.resize(720, 320)
        return bridges[listing.currentRow()] if dialog.exec() == QDialog.DialogCode.Accepted else None

    def chosen_rules_path(self):
        """「其他功能 → 規則表」選擇的規則表（存在才用）；layout_file 尚未設定時讀不到，回傳 None。"""
        try:
            path = json.loads((self.scan_dir.parent / 'layout.json').read_text(encoding='utf-8')).get('rules_path', '')
        except (OSError, ValueError):
            return None
        return Path(path) if path and Path(path).is_file() else None

    def rules_summary(self):
        """目前規則表的狀態文字（檔名、修改時間、規則數、各工作表條數、樣態同義詞與位置代碼對照筆數）。"""
        from ..core.synonyms import read_tables
        path = self.rules_path
        lines = [f'使用中的規則表：{path or "（沒有）"}']
        if path and Path(path).is_file():
            lines.append(f'檔案修改時間：{datetime.fromtimestamp(Path(path).stat().st_mtime):%Y-%m-%d %H:%M}')
        if self.rules_error or not self.rules:
            lines.append(f'⚠ 沒有讀到規則：{self.rules_error or "原因不明"}')
            lines.append('沒有規則時，填寫無法自動帶入工法、單位、單價（Excel 規則選單也是空的）。')
            return '\n'.join(lines)
        sheets = {}
        for rule in self.rules:
            name = str(rule.get('source', '')).split()[0] if rule.get('source') else '（未知）'
            sheets[name] = sheets.get(name, 0) + 1
        lines.append(f'✔ 已讀取 {len(self.rules)} 條規則（{len(sheets)} 個工作表）')
        lines.append('、'.join(f'{k} {v}' for k, v in sheets.items()))
        tables = read_tables(path) if path else {'patterns': [], 'locations': []}
        lines.append(f"樣態同義詞 {len(tables['patterns'])} 筆、位置代碼對照 {len(tables['locations'])} 筆")
        if self.migrated_rules:
            lines.append(f'啟動時從舊規則表搬入 {self.migrated_rules} 條程式自動新增的規則')
        return '\n'.join(lines)

    def reload_rules_file(self, path=None):
        """重新讀取規則表（或改用 path）；回傳是否讀到規則。"""
        if path:
            self.rules_path = Path(path)
        self.rules, self.rules_error = load_rules_checked(self.rules_path)
        self.card.set_rules(self.rules)
        if self.rules:
            self.log(f'規則表：已讀取 {self.rules_path.name}（{len(self.rules)} 條規則）')
            if self.pairs:
                self.build_fill_plan()                     # 依新規則重新整理填寫清單
        else:
            self.log(f'規則表：沒有讀到規則：{self.rules_error}')
        return bool(self.rules)

    def rules_cloud_config(self):
        cfg = self.layout_ratios().get('rules_cloud')
        return dict(cfg) if isinstance(cfg, dict) else {'url': '', 'token': '', 'auto': True, 'sheet_url': ''}

    def rules_cloud_client(self):
        from ..core.rule_cloud import RulesCloudClient
        cfg = self.rules_cloud_config()
        url = str(cfg.get('url') or '').strip()
        return RulesCloudClient(url, str(cfg.get('token') or '').strip()) if url else None

    def sync_rules_to_cloud(self, added, source_label='程式手動新增', force=False):
        """將剛寫入本機規則表的新規則自動同步匯入 Google 規則管理試算表。回傳 (ok, message)。"""
        from ..core.rule_cloud import RulesCloudError, build_cloud_rule_row
        cfg = self.rules_cloud_config()
        if not force and not cfg.get('auto', True):
            return False, '未啟用自動同步雲端'
        client = self.rules_cloud_client()
        if client is None:
            return False, '尚未設定 Google 規則管理表連線'
        rows = [build_cloud_rule_row(rid, sheet, rule, source_label=source_label) for rid, sheet, rule in added]
        if not rows:
            return True, ''
        try:
            res = client.append_rules(rows)
        except RulesCloudError as error:
            self.log(f'規則同步至 Google 試算表失敗：{error}')
            return False, str(error)
        if res.get('sheet_url'):
            cfg['sheet_url'] = res['sheet_url']
            self.remember_setting('rules_cloud', cfg)
        msg = f"已同步至 Google 規則表（新增 {res.get('added', 0)} 條" + (
            f"，略過重複 {res.get('skipped', 0)} 條" if res.get('skipped') else ''
        ) + '）'
        self.log(f'規則表雲端同步：{msg}')
        return True, msg

    def rules_dialog(self):
        """其他功能 → ⚙ 設定 → 規則表（v4.9 雙分頁升級版）：
        - 分頁 1：規則表總覽（清晰摘要卡＋工作表條數表）＋ Google 試算表雲端新規則同步設定與範本產生；
        - 分頁 2：直接於程式輸入必要欄位寫入本機規則表（自動備份重載，並透過 Apps Script 自動匯入 Google 規則表）。"""
        from openpyxl import load_workbook
        from ..core.data import repair_components
        from ..core.rule_add import add_rules, remark_template, rule_sheets, sheet_for, writable_rules_file
        from ..core.rule_cloud import RulesCloudClient, RulesCloudError
        from ..core.synonyms import read_tables

        dialog = QDialog(self)
        dialog.setWindowTitle('劣化規則與維修單價管理')
        outer = QVBoxLayout(dialog)
        outer.setContentsMargins(12, 10, 12, 10)
        outer.setSpacing(8)

        intro = QLabel(
            '可直接於「＋ 新增新規則」寫入本機規則表（並自動同步至團隊 Google 規則管理表）；'
            '若以 Excel 手動編輯，存檔關閉後按「重新讀取」即可立即套用，不需重開程式。'
        )
        intro.setWordWrap(True)
        intro.setStyleSheet('color:#334155;')
        outer.addWidget(intro)

        tabs = QTabWidget()

        # ════════════════════════════════ 分頁 1：總覽與雲端同步 ════════════════════════════════
        tab_info = QWidget()
        ti_lay = QVBoxLayout(tab_info)
        ti_lay.setContentsMargins(10, 10, 10, 10)
        ti_lay.setSpacing(8)

        summary_card = QFrame()
        summary_card.setObjectName('BasicBar')
        sc_lay = QVBoxLayout(summary_card)
        sc_lay.setContentsMargins(12, 8, 12, 8)
        sc_lay.setSpacing(3)
        sum_lbl = QLabel('')
        sum_lbl.setWordWrap(True)
        sum_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        sc_lay.addWidget(sum_lbl)
        ti_lay.addWidget(summary_card)

        sheet_table = QTableWidget(0, 2)
        sheet_table.setHorizontalHeaderLabels(('規則工作表', '規則條數'))
        sheet_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        sheet_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        sheet_table.setAlternatingRowColors(True)
        sheet_table.verticalHeader().setVisible(False)
        sheet_table.verticalHeader().setDefaultSectionSize(25)
        sh_h = sheet_table.horizontalHeader()
        sh_h.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        sh_h.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        sheet_table.setColumnWidth(1, 96)
        ti_lay.addWidget(sheet_table, 1)

        # Google 試算表雲端新規則管理區
        cloud_box = QGroupBox('Google 試算表規則管理（自動匯入新增缺失，方便團隊統一維護）')
        cb_lay = QGridLayout(cloud_box)
        cb_lay.setContentsMargins(10, 10, 10, 8)
        cb_lay.setHorizontalSpacing(8)
        cb_lay.setVerticalSpacing(6)
        cfg = self.rules_cloud_config()
        cloud_url = QLineEdit(str(cfg.get('url') or ''))
        cloud_url.setPlaceholderText('貼上 RulesCode.gs 部署後的網頁應用程式網址（https://script.google.com/macros/s/.../exec）')
        cloud_token = QLineEdit(str(cfg.get('token') or ''))
        cloud_token.setPlaceholderText('對應 RulesCode.gs 的 SECRET_TOKEN 金鑰')
        cloud_token.setEchoMode(QLineEdit.EchoMode.Password)
        cloud_auto = QCheckBox('新增規則時自動同步匯入 Google 試算表')
        cloud_auto.setChecked(bool(cfg.get('auto', True)))
        cloud_status = QLabel('')
        cloud_status.setWordWrap(True)
        cloud_status.setStyleSheet('color:#475569; font-size:8.5pt;')
        if cfg.get('url'):
            cloud_status.setText('已設定雲端連線網址（可按「測試連線」確認或點「開啟雲端規則表」檢視）')

        btn_test_cloud = QPushButton('儲存並測試連線')
        btn_open_cloud = QPushButton('開啟雲端規則表')
        btn_open_cloud.setEnabled(bool(cfg.get('sheet_url')))
        btn_export_cfg = QPushButton('匯出連線…')
        btn_export_cfg.setToolTip('將 Google 規則管理表的 Apps Script 網址與金鑰匯出成設定檔，供團隊成員直接匯入共用')
        btn_import_cfg = QPushButton('匯入連線…')
        btn_import_cfg.setToolTip('匯入團隊共用的 Google 規則管理表連線設定檔（.json）')

        def save_cloud_cfg():
            c = self.rules_cloud_config()
            c['url'] = cloud_url.text().strip()
            c['token'] = cloud_token.text().strip()
            c['auto'] = cloud_auto.isChecked()
            self.remember_setting('rules_cloud', c)
            return c

        def test_cloud():
            c = save_cloud_cfg()
            if not c['url']:
                cloud_status.setText('請先貼入 Apps Script 網頁應用程式網址。')
                cloud_status.setStyleSheet('color:#b91c1c; font-size:8.5pt;')
                return
            try:
                res = RulesCloudClient(c['url'], c['token']).ping()
            except RulesCloudError as error:
                cloud_status.setText(f'連線失敗：{error}')
                cloud_status.setStyleSheet('color:#b91c1c; font-size:8.5pt;')
                return
            if res.get('sheet_url'):
                c['sheet_url'] = res['sheet_url']
                self.remember_setting('rules_cloud', c)
                btn_open_cloud.setEnabled(True)
            cloud_status.setText(f"✓ 連線成功：{res.get('title', 'Google 試算表')}（工作表「{res.get('sheet', '')}」目前 {res.get('count', 0)} 條紀錄）")
            cloud_status.setStyleSheet('color:#1b5e20; font-weight:bold; font-size:8.5pt;')

        def open_cloud_sheet():
            url = str(self.rules_cloud_config().get('sheet_url') or '').strip()
            if url:
                QDesktopServices.openUrl(QUrl(url))

        def export_cloud_cfg():
            c = save_cloud_cfg()
            if not c.get('url'):
                QMessageBox.information(dialog, '匯出規則雲端連線', '請先填入 Apps Script 網址再匯出。')
                return
            default_out = str(APP_DIR / '規則管理表連線設定.json')
            target, _ = QFileDialog.getSaveFileName(dialog, '匯出 Google 規則管理表連線設定', default_out, 'JSON 設定檔 (*.json)')
            if not target:
                return
            payload = {
                'type': 'bridgefill_rules_cloud',
                'url': c.get('url', ''),
                'token': c.get('token', ''),
                'auto': bool(c.get('auto', True)),
                'sheet_url': c.get('sheet_url', ''),
            }
            try:
                Path(target).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
            except OSError as error:
                QMessageBox.warning(dialog, '匯出失敗', str(error))
                return
            cloud_status.setText(f'✓ 已匯出連線設定：{Path(target).name}（可直接傳給團隊成員匯入）')
            cloud_status.setStyleSheet('color:#00549e; font-size:8.5pt;')

        def import_cloud_cfg():
            target, _ = QFileDialog.getOpenFileName(dialog, '匯入 Google 規則管理表連線設定', str(APP_DIR), 'JSON 設定檔 (*.json)')
            if not target:
                return
            try:
                raw = json.loads(Path(target).read_text(encoding='utf-8'))
            except (OSError, ValueError) as error:
                QMessageBox.warning(dialog, '匯入失敗', f'無法讀取設定檔：{error}')
                return
            if not isinstance(raw, dict) or not str(raw.get('url') or '').strip():
                QMessageBox.warning(dialog, '格式不符', '這份設定檔沒有有效的 Apps Script 網址。')
                return
            new_cfg = {
                'url': str(raw.get('url') or '').strip(),
                'token': str(raw.get('token') or '').strip(),
                'auto': bool(raw.get('auto', True)),
                'sheet_url': str(raw.get('sheet_url') or '').strip(),
            }
            self.remember_setting('rules_cloud', new_cfg)
            cloud_url.setText(new_cfg['url'])
            cloud_token.setText(new_cfg['token'])
            cloud_auto.setChecked(new_cfg['auto'])
            btn_open_cloud.setEnabled(bool(new_cfg['sheet_url']))
            cloud_status.setText(f'✓ 已匯入連線設定（{Path(target).name}），建議按「儲存並測試連線」確認')
            cloud_status.setStyleSheet('color:#1b5e20; font-weight:bold; font-size:8.5pt;')
            self.log(f'規則管理表雲端設定：已匯入 {Path(target).name}')

        cloud_url.editingFinished.connect(save_cloud_cfg)
        cloud_token.editingFinished.connect(save_cloud_cfg)
        cloud_auto.toggled.connect(lambda *_: save_cloud_cfg())
        btn_test_cloud.clicked.connect(test_cloud)
        btn_open_cloud.clicked.connect(open_cloud_sheet)
        btn_export_cfg.clicked.connect(export_cloud_cfg)
        btn_import_cfg.clicked.connect(import_cloud_cfg)

        cb_lay.addWidget(QLabel('Apps Script 網址'), 0, 0)
        cb_lay.addWidget(cloud_url, 0, 1, 1, 3)
        cb_lay.addWidget(QLabel('金鑰'), 1, 0)
        cb_lay.addWidget(cloud_token, 1, 1)
        cb_lay.addWidget(btn_test_cloud, 1, 2)
        cb_lay.addWidget(btn_open_cloud, 1, 3)
        cb_lay.addWidget(cloud_auto, 2, 0, 1, 2)
        cb_lay.addWidget(btn_export_cfg, 2, 2)
        cb_lay.addWidget(btn_import_cfg, 2, 3)
        cb_lay.addWidget(cloud_status, 3, 0, 1, 4)
        cb_lay.setColumnStretch(1, 1)
        ti_lay.addWidget(cloud_box)

        # ════════════════════════════════ 分頁 2：直接新增新規則 ════════════════════════════════
        tab_add = QWidget()
        ta_lay = QVBoxLayout(tab_add)
        ta_lay.setContentsMargins(12, 10, 12, 10)
        ta_lay.setSpacing(8)

        add_tip = QLabel('輸入以下必要欄位後按「寫入新規則」，程式會自動編號（劣化ID）、備份並寫入對應工作表，立即生效並同步至雲端規則管理表。')
        add_tip.setWordWrap(True)
        add_tip.setStyleSheet('color:#475569;')
        ta_lay.addWidget(add_tip)

        # 收集規則表中所有可用構件、各構件劣化類型、常用維修工法
        all_components = []
        comp_dets = {}
        all_methods = []
        sheet_map_preview = {}
        try:
            if self.rules_path and Path(self.rules_path).is_file():
                wb_ro = load_workbook(self.rules_path, read_only=True)
                for ws in rule_sheets(wb_ro):
                    if ws.title == '通用規則':
                        continue
                    for c in repair_components(ws.title):
                        if c not in all_components:
                            all_components.append(c)
                            sheet_map_preview[c] = ws.title
                wb_ro.close()
        except Exception:
            pass
        for r in self.rules or ():
            for c in r.get('components') or ():
                if c not in all_components:
                    all_components.append(c)
                det = str(r.get('deterioration') or '').strip()
                if det:
                    comp_dets.setdefault(c, [])
                    if det not in comp_dets[c]:
                        comp_dets[c].append(det)
            m = str(r.get('method') or '').strip()
            if m and m not in all_methods:
                all_methods.append(m)

        form = QGridLayout()
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(7)

        f_comp = QComboBox()
        f_comp.setEditable(True)
        f_comp.addItems(all_components)
        f_sheet_lbl = QLabel('')
        f_sheet_lbl.setStyleSheet('color:#00549e; font-weight:bold; font-size:8.5pt;')

        f_det = QComboBox()
        f_det.setEditable(True)
        f_det.lineEdit().setPlaceholderText('選擇或輸入網站劣化類型（必填）')

        f_pattern = QLineEdit()
        f_pattern.setPlaceholderText('例：混凝土局部剝落、AC表面網狀龜裂（必填）')

        f_method = QComboBox()
        f_method.setEditable(True)
        f_method.addItems([''] + sorted(all_methods))
        f_method.lineEdit().setPlaceholderText('選擇或輸入建議維修工法（必填）')

        f_unit = QComboBox()
        f_unit.setEditable(True)
        f_unit.addItems(['平方公尺', '公尺', '立方公尺', '處', '式', '個', '支', '組', '座', '塊', '根', '條', '片'])

        f_price = QLineEdit()
        f_price.setPlaceholderText('數字，例：350 或 4500（必填）')

        f_mode = QComboBox()
        f_mode.addItems(['自動', '需確認'])

        f_any_kw = QLineEdit()
        f_any_kw.setPlaceholderText('預設同劣化樣態；多關鍵字可用頓號「、」分隔')
        f_req_kw = QLineEdit()
        f_req_kw.setPlaceholderText('選填：備註必須同時包含的字詞')
        f_exc_kw = QLineEdit()
        f_exc_kw.setPlaceholderText('選填：備註含此字詞時不套用本規則')

        f_tpl = QLineEdit()
        f_tpl.setPlaceholderText('自動依單位與樣態產生，例：{位置} {樣態}。(m*m)*1')
        f_note = QLineEdit()
        f_note.setPlaceholderText('選填：補充來源橋梁或單價依據（寫入說明欄並標黃底）')

        def on_comp_changed(text):
            c = text.strip()
            target_ws = sheet_map_preview.get(c, '自動對應構件工作表')
            f_sheet_lbl.setText(f'目標工作表：{target_ws}')
            cur_det = f_det.currentText().strip()
            f_det.blockSignals(True)
            f_det.clear()
            f_det.addItems(comp_dets.get(c, []))
            if cur_det:
                f_det.setCurrentText(cur_det)
            f_det.blockSignals(False)

        auto_sync_kw = {'kw': True, 'tpl': True}

        def on_pattern_or_unit_changed(*_):
            pat = f_pattern.text().strip()
            unit = f_unit.currentText().strip()
            if auto_sync_kw['kw']:
                f_any_kw.blockSignals(True)
                f_any_kw.setText(pat)
                f_any_kw.blockSignals(False)
            if auto_sync_kw['tpl'] and pat and unit:
                f_tpl.blockSignals(True)
                f_tpl.setText(remark_template(unit, pat))
                f_tpl.blockSignals(False)

        f_comp.currentTextChanged.connect(on_comp_changed)
        f_pattern.textChanged.connect(on_pattern_or_unit_changed)
        f_unit.currentTextChanged.connect(on_pattern_or_unit_changed)
        f_any_kw.textEdited.connect(lambda *_: auto_sync_kw.__setitem__('kw', False))
        f_tpl.textEdited.connect(lambda *_: auto_sync_kw.__setitem__('tpl', False))
        if all_components:
            on_comp_changed(all_components[0])

        form.addWidget(QLabel('適用構件 *'), 0, 0)
        form.addWidget(f_comp, 0, 1)
        form.addWidget(f_sheet_lbl, 0, 2, 1, 2)
        form.addWidget(QLabel('劣化類型 *'), 1, 0)
        form.addWidget(f_det, 1, 1, 1, 3)
        form.addWidget(QLabel('劣化樣態 *'), 2, 0)
        form.addWidget(f_pattern, 2, 1, 1, 3)
        form.addWidget(QLabel('維修工法 *'), 3, 0)
        form.addWidget(f_method, 3, 1, 1, 3)

        u_row = QHBoxLayout()
        u_row.setSpacing(8)
        u_row.addWidget(f_unit, 1)
        u_row.addWidget(QLabel('單價（元）*'))
        u_row.addWidget(f_price, 1)
        u_row.addWidget(QLabel('處理方式'))
        u_row.addWidget(f_mode)
        form.addWidget(QLabel('維修單位 *'), 4, 0)
        form.addLayout(u_row, 4, 1, 1, 3)

        form.addWidget(QLabel('任一關鍵字'), 5, 0)
        form.addWidget(f_any_kw, 5, 1, 1, 3)
        form.addWidget(QLabel('必要關鍵字'), 6, 0)
        form.addWidget(f_req_kw, 6, 1)
        form.addWidget(QLabel('排除關鍵字'), 6, 2)
        form.addWidget(f_exc_kw, 6, 3)
        form.addWidget(QLabel('備註範本'), 7, 0)
        form.addWidget(f_tpl, 7, 1, 1, 3)
        form.addWidget(QLabel('補充說明'), 8, 0)
        form.addWidget(f_note, 8, 1, 1, 3)
        form.setColumnStretch(1, 1)
        form.setColumnStretch(3, 1)
        ta_lay.addLayout(form)

        add_status = QLabel('')
        add_status.setWordWrap(True)
        btn_write_rule = QPushButton('✓ 寫入新規則（本機＋自動同步雲端）')
        theme.send(btn_write_rule)
        btn_clear_form = QPushButton('清空欄位')

        def clear_form():
            f_pattern.clear()
            f_method.setCurrentText('')
            f_price.clear()
            f_any_kw.clear()
            f_req_kw.clear()
            f_exc_kw.clear()
            f_tpl.clear()
            f_note.clear()
            auto_sync_kw['kw'] = True
            auto_sync_kw['tpl'] = True

        def submit_new_rule():
            comp = f_comp.currentText().strip()
            det = f_det.currentText().strip()
            pat = f_pattern.text().strip()
            method = f_method.currentText().strip()
            unit = f_unit.currentText().strip()
            price_raw = f_price.text().strip()
            missing = [lbl for lbl, val in (
                ('適用構件', comp), ('劣化類型', det), ('劣化樣態', pat),
                ('維修工法', method), ('維修單位', unit), ('單價', price_raw),
            ) if not val]
            if missing:
                QMessageBox.warning(dialog, '欄位尚未填寫', f'請先填寫必填欄位：{"、".join(missing)}')
                return
            try:
                price_val = float(price_raw)
                price_num = int(price_val) if price_val.is_integer() else price_val
            except ValueError:
                QMessageBox.warning(dialog, '單價格式錯誤', f'單價請輸入數字（目前為「{price_raw}」）')
                return
            if not self.rules_path or not Path(self.rules_path).is_file():
                QMessageBox.warning(dialog, '找不到規則表', '尚未載入有效的本機規則表 Excel 檔，請先至「總覽」選擇規則表。')
                return
            rule_dict = {
                'component': comp,
                '劣化類型': det,
                '劣化樣態': pat,
                '維修工法': method,
                '維修單位': unit,
                '單價': price_num,
                '處理方式': f_mode.currentText().strip() or '自動',
                '任一關鍵字': f_any_kw.text().strip() or pat,
                '必要關鍵字': f_req_kw.text().strip(),
                '排除關鍵字': f_exc_kw.text().strip(),
                '備註範本': f_tpl.text().strip() or remark_template(unit, pat),
                '說明': f_note.text().strip(),
                'kind': '手動新增',
                'source': '程式手動新增',
            }
            try:
                target = writable_rules_file(self.rules_path)
                added = add_rules(target, [rule_dict])
            except PermissionError:
                QMessageBox.warning(dialog, '無法寫入規則表',
                                    f'{Path(self.rules_path).name} 目前正在 Excel 中開啟，請關閉 Excel 後再試。')
                return
            except Exception as error:
                QMessageBox.warning(dialog, '寫入規則表失敗', str(error))
                return
            if not added:
                QMessageBox.warning(dialog, '無法對應工作表',
                                    f'規則表中找不到構件「{comp}」對應的工作表，請改選既有標準構件名稱。')
                return
            rid, ws_title, _ = added[0]
            self.reload_rules_file(target)
            refresh_overview()
            ok_cloud, cloud_msg = self.sync_rules_to_cloud(added, source_label='程式手動新增')
            detail = f'✓ 已寫入本機規則表「{ws_title}」（劣化ID {rid}）並重新讀取生效！'
            if ok_cloud and cloud_msg:
                detail += f'\n☁ {cloud_msg}'
            elif self.rules_cloud_client() is not None and cloud_msg and '未啟用' not in cloud_msg:
                detail += f'\n⚠ 雲端同步未完成：{cloud_msg}'
            add_status.setText(detail)
            add_status.setStyleSheet('color:#1b5e20; font-weight:bold;')
            self.log(f'規則表手動新增 {rid}（{ws_title}）：{comp}／{det}／{pat} → {method}（{unit} {price_num}）')
            theme.show_toast(dialog, f'✓ 已新增規則 {rid}（{ws_title}）')
            clear_form()

        btn_write_rule.clicked.connect(submit_new_rule)
        btn_clear_form.clicked.connect(clear_form)
        add_btn_row = QHBoxLayout()
        add_btn_row.addWidget(btn_clear_form)
        add_btn_row.addStretch()
        add_btn_row.addWidget(btn_write_rule)
        ta_lay.addLayout(add_btn_row)
        ta_lay.addWidget(add_status)
        ta_lay.addStretch()

        tabs.addTab(tab_info, '📋 規則表總覽與雲端同步')
        tabs.addTab(tab_add, '＋ 新增新規則（直接寫入）')
        outer.addWidget(tabs, 1)

        def refresh_overview():
            path = self.rules_path
            mtime = datetime.fromtimestamp(Path(path).stat().st_mtime).strftime('%Y-%m-%d %H:%M') \
                if path and Path(path).is_file() else '—'
            if self.rules_error or not self.rules:
                sum_lbl.setText(
                    f'<b>使用中規則表</b>：{path or "（尚未選擇）"}<br>'
                    f'<span style="color:#b91c1c;"><b>⚠ 沒有讀到規則</b>：{self.rules_error or "原因不明"}</span>'
                )
                sheet_table.setRowCount(0)
                return
            sheets = {}
            for rule in self.rules:
                name = str(rule.get('source', '')).split()[0] if rule.get('source') else '（未知）'
                sheets[name] = sheets.get(name, 0) + 1
            tables = read_tables(path) if path else {'patterns': [], 'locations': []}
            sum_lbl.setText(
                f'<b>使用中規則表</b>：{path}<br>'
                f'<b>修改時間</b>：{mtime}　｜　'
                f'<span style="color:#1b5e20;"><b>✓ 已讀取 {len(self.rules)} 條規則（{len(sheets)} 個工作表）</b></span>'
                f"　｜　樣態同義詞 {len(tables['patterns'])} 筆、位置代碼對照 {len(tables['locations'])} 筆"
            )
            sheet_table.setRowCount(len(sheets))
            for r, (sname, cnt) in enumerate(sheets.items()):
                it0 = QTableWidgetItem(sname)
                it1 = QTableWidgetItem(f'{cnt} 條')
                it1.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                sheet_table.setItem(r, 0, it0)
                sheet_table.setItem(r, 1, it1)

        # ── 底部單一整合操作列 ──
        again = QPushButton('重新讀取')
        theme.primary(again)
        open_xl = QPushButton('開啟本機 Excel')
        choose = QPushButton('選擇規則表…')
        folder = QPushButton('開啟所在資料夾')
        close_btn = QPushButton('關閉')

        def reload(path=None):
            self.reload_rules_file(path)
            refresh_overview()

        def pick():
            start = str(Path(self.rules_path).parent if self.rules_path else APP_DIR / 'data')
            name, _ = QFileDialog.getOpenFileName(dialog, '選擇規則表', start, 'Excel 檔 (*.xlsx)')
            if name:
                reload(name)
                if self.rules:
                    self.remember_setting('rules_path', name)

        again.clicked.connect(lambda: reload())
        open_xl.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.rules_path)))
                                if self.rules_path and Path(self.rules_path).is_file() else None)
        choose.clicked.connect(pick)
        folder.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(
            str(Path(self.rules_path).parent if self.rules_path else APP_DIR / 'data'))))
        close_btn.clicked.connect(dialog.reject)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        footer.addWidget(again)
        footer.addWidget(open_xl)
        footer.addWidget(choose)
        footer.addWidget(folder)
        footer.addStretch()
        footer.addWidget(close_btn)
        outer.addLayout(footer)

        refresh_overview()
        dialog.resize(780, 580)
        dialog.exec()

    def resolve_missing_rules_dialog(self, additions):
        """未在規則表內的劣化處理視窗（v4.11）：
        對每筆缺少規則的新劣化，自動搜尋同構件相近規則（工法一致／類型相同／敘述相近），
        讓使用者選擇：① 補充關鍵字至既有規則（避免重複建規則）、② 檢視修改表單後新增為新規則（連動雲端）、或 ③ 暫不處理。
        回傳 {'enrich': [...], 'add': [...], 'decline': [...]} 或 None（使用者全部取消）。"""
        from ..core.rule_add import remark_template, similar_existing_rules

        dialog = QDialog(self)
        dialog.setWindowTitle('新劣化規則補充與管理（支援補充既有規則關鍵字或編輯新增）')
        outer = QVBoxLayout(dialog)
        outer.setContentsMargins(12, 10, 12, 10)
        outer.setSpacing(8)

        intro = QLabel(
            f'本次掃描發現 <b>{len(additions)}</b> 種尚未命中規則表的劣化敘述。'
            '若只是敘述寫法不同但<b>維修工法一致</b>，建議直接「補充關鍵字到既有相近規則」以免規則表膨脹；'
            '若屬全新工法／單價，則可檢視修改欄位後「新增為新規則」（皆自動備份寫入並同步 Google 規則管理表）。'
        )
        intro.setWordWrap(True)
        intro.setStyleSheet('color:#334155;')
        outer.addWidget(intro)

        all_methods = sorted({str(r.get('method') or '').strip() for r in (self.rules or ()) if str(r.get('method') or '').strip()})

        # 為每筆新劣化初始化狀態與相似規則候選
        states = []
        for rule in additions:
            sims = similar_existing_rules(rule, self.rules, limit=6)
            best_sim = sims[0] if sims else None
            # 若最高分相近規則達 50 分（例：工法一致或類型+敘述高度相近），預設推薦「補充關鍵字」
            default_action = 'enrich' if (best_sim and best_sim['score'] >= 50) else 'add'
            states.append({
                'orig': rule,
                'sims': sims,
                'action': default_action,                      # 'enrich' | 'add' | 'skip'
                'selected_sim_idx': 0 if sims else -1,
                'enrich_kw': str(rule.get('劣化樣態') or '').strip(),
                'form': {
                    'component': str(rule.get('component') or '').strip(),
                    '劣化類型': str(rule.get('劣化類型') or '').strip(),
                    '劣化樣態': str(rule.get('劣化樣態') or '').strip(),
                    '維修工法': str(rule.get('維修工法') or '').strip(),
                    '維修單位': str(rule.get('維修單位') or '').strip(),
                    '單價': str(rule.get('單價') or '').strip(),
                    '處理方式': str(rule.get('處理方式') or '自動').strip(),
                    '任一關鍵字': str(rule.get('任一關鍵字') or rule.get('劣化樣態') or '').strip(),
                    '備註範本': str(rule.get('備註範本') or '').strip(),
                    '說明': str(rule.get('origin') or '').rstrip('；'),
                },
            })

        body = QHBoxLayout()
        body.setSpacing(10)

        # 左側：待處理新劣化清單（多筆時一眼切換）
        left_list = QListWidget()
        left_list.setMinimumWidth(210)
        left_list.setMaximumWidth(250)
        if len(states) > 1:
            body.addWidget(left_list)

        # 右側：詳細處置面板
        right_panel = QWidget()
        rp = QVBoxLayout(right_panel)
        rp.setContentsMargins(0, 0, 0, 0)
        rp.setSpacing(8)

        ctx_card = QFrame()
        ctx_card.setObjectName('AnchorCard')
        cc_lay = QVBoxLayout(ctx_card)
        cc_lay.setContentsMargins(10, 7, 10, 7)
        ctx_lbl = QLabel('')
        ctx_lbl.setWordWrap(True)
        ctx_lbl.setStyleSheet('color:#1e3a5f; border:none;')
        cc_lay.addWidget(ctx_lbl)
        rp.addWidget(ctx_card)

        # 動作單選列
        act_grp = QButtonGroup(dialog)
        rb_enrich = QRadioButton('🔗 補充關鍵字到既有相近規則（推薦，不重複建規則）')
        rb_add = QRadioButton('＋ 新增為規則表新規則（可先修改欄位）')
        rb_skip = QRadioButton('⏭ 暫不處理（留待人工核對）')
        act_grp.addButton(rb_enrich, 0)
        act_grp.addButton(rb_add, 1)
        act_grp.addButton(rb_skip, 2)
        act_row = QVBoxLayout()
        act_row.setSpacing(4)
        act_row.addWidget(rb_enrich)
        act_row.addWidget(rb_add)
        act_row.addWidget(rb_skip)
        rp.addLayout(act_row)

        # ── 模式 A 面板：相近既有規則清單 ＋ 補充關鍵字輸入 ──
        enrich_box = QGroupBox('相近既有規則建議（點選要補充關鍵字的規則）')
        eb_lay = QVBoxLayout(enrich_box)
        eb_lay.setContentsMargins(8, 10, 8, 8)
        eb_lay.setSpacing(6)
        sim_tbl = QTableWidget(0, 4)
        sim_tbl.setHorizontalHeaderLabels(('劣化ID', '既有劣化樣態', '維修工法／單位單價', '推薦理由'))
        sim_tbl.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        sim_tbl.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        sim_tbl.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        sim_tbl.setAlternatingRowColors(True)
        sim_tbl.verticalHeader().setVisible(False)
        sim_tbl.verticalHeader().setDefaultSectionSize(28)
        sh = sim_tbl.horizontalHeader()
        sh.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        sh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        sh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        sh.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        sim_tbl.setColumnWidth(0, 62)
        sim_tbl.setMinimumHeight(140)
        eb_lay.addWidget(sim_tbl)

        kw_row = QHBoxLayout()
        kw_row.addWidget(QLabel('欲補充的關鍵字'))
        e_kw = QLineEdit()
        e_kw.setPlaceholderText('輸入要加入該規則「任一關鍵字」的詞彙（例：AC表面網裂）')
        kw_row.addWidget(e_kw, 1)
        eb_lay.addLayout(kw_row)
        rp.addWidget(enrich_box)

        # ── 模式 B 面板：可編輯新規則表單（與劣化管理表新增表單一致） ──
        add_box = QGroupBox('新規則欄位（可直接修正後寫入本機 v3 規則表並同步雲端）')
        ab = QGridLayout(add_box)
        ab.setContentsMargins(10, 10, 10, 8)
        ab.setHorizontalSpacing(8)
        ab.setVerticalSpacing(6)
        f_comp = QLineEdit()
        f_det = QLineEdit()
        f_pat = QLineEdit()
        f_method = QComboBox()
        f_method.setEditable(True)
        f_method.addItems([''] + all_methods)
        f_unit = QComboBox()
        f_unit.setEditable(True)
        f_unit.addItems(['平方公尺', '公尺', '立方公尺', '處', '式', '個', '支', '組', '座', '塊'])
        f_price = QLineEdit()
        f_mode = QComboBox()
        f_mode.addItems(['自動', '需確認'])
        f_any = QLineEdit()
        f_tpl = QLineEdit()
        f_note = QLineEdit()

        ab.addWidget(QLabel('適用構件'), 0, 0)
        ab.addWidget(f_comp, 0, 1)
        ab.addWidget(QLabel('劣化類型'), 0, 2)
        ab.addWidget(f_det, 0, 3)
        ab.addWidget(QLabel('劣化樣態'), 1, 0)
        ab.addWidget(f_pat, 1, 1, 1, 3)
        ab.addWidget(QLabel('維修工法'), 2, 0)
        ab.addWidget(f_method, 2, 1, 1, 3)
        u_sub = QHBoxLayout()
        u_sub.addWidget(f_unit, 1)
        u_sub.addWidget(QLabel('單價'))
        u_sub.addWidget(f_price, 1)
        u_sub.addWidget(QLabel('處理方式'))
        u_sub.addWidget(f_mode)
        ab.addWidget(QLabel('維修單位'), 3, 0)
        ab.addLayout(u_sub, 3, 1, 1, 3)
        ab.addWidget(QLabel('任一關鍵字'), 4, 0)
        ab.addWidget(f_any, 4, 1)
        ab.addWidget(QLabel('備註範本'), 4, 2)
        ab.addWidget(f_tpl, 4, 3)
        ab.addWidget(QLabel('補充說明'), 5, 0)
        ab.addWidget(f_note, 5, 1, 1, 3)
        ab.setColumnStretch(1, 1)
        ab.setColumnStretch(3, 1)
        rp.addWidget(add_box)
        rp.addStretch()

        body.addWidget(right_panel, 1)
        outer.addLayout(body, 1)

        cur_idx = {'i': 0, 'loading': False}
        bold_font = QFont()
        bold_font.setBold(True)

        def refresh_left_list():
            left_list.blockSignals(True)
            left_list.clear()
            tag_map = {'enrich': '🔗補詞', 'add': '＋新增', 'skip': '⏭略過'}
            for idx, st in enumerate(states):
                tag = tag_map[st['action']]
                it = QListWidgetItem(f"[{tag}] {st['form']['component']}\n  {st['form']['劣化樣態']}")
                left_list.addItem(it)
            if 0 <= cur_idx['i'] < len(states):
                left_list.setCurrentRow(cur_idx['i'])
            left_list.blockSignals(False)

        def save_current():
            if cur_idx['loading'] or not 0 <= cur_idx['i'] < len(states):
                return
            st = states[cur_idx['i']]
            st['action'] = 'enrich' if rb_enrich.isChecked() else ('add' if rb_add.isChecked() else 'skip')
            st['enrich_kw'] = e_kw.text().strip()
            if sim_tbl.currentRow() >= 0:
                st['selected_sim_idx'] = sim_tbl.currentRow()
            st['form'].update({
                'component': f_comp.text().strip(),
                '劣化類型': f_det.text().strip(),
                '劣化樣態': f_pat.text().strip(),
                '維修工法': f_method.currentText().strip(),
                '維修單位': f_unit.currentText().strip(),
                '單價': f_price.text().strip(),
                '處理方式': f_mode.currentText().strip() or '自動',
                '任一關鍵字': f_any.text().strip(),
                '備註範本': f_tpl.text().strip(),
                '說明': f_note.text().strip(),
            })
            refresh_left_list()

        def update_panels():
            enrich_box.setVisible(rb_enrich.isChecked())
            add_box.setVisible(rb_add.isChecked())

        def load_index(idx):
            if not 0 <= idx < len(states):
                return
            cur_idx['loading'] = True
            cur_idx['i'] = idx
            st = states[idx]
            orig = st['orig']
            ctx_lbl.setText(
                f"<b>構件</b>：{orig.get('component', '')}　｜　<b>劣化類型</b>：{orig.get('劣化類型', '')}　｜　"
                f"<b>劣化樣態</b>：{orig.get('劣化樣態', '')}<br>"
                f"<span style='color:#475569;'>網站建議：{orig.get('維修工法', '')} ／ {orig.get('維修單位', '')} {orig.get('單價', '')}"
                f"　（來源：{str(orig.get('origin', '')).rstrip('；')}）</span>"
            )
            sims = st['sims']
            rb_enrich.setEnabled(bool(sims))
            rb_enrich.setText(
                f'🔗 補充關鍵字到既有相近規則（找到 {len(sims)} 條相近規則，不重複建規則）' if sims
                else '🔗 補充關鍵字到既有相近規則（此構件查無相近既有規則）'
            )
            if st['action'] == 'enrich' and not sims:
                st['action'] = 'add'
            rb_enrich.setChecked(st['action'] == 'enrich')
            rb_add.setChecked(st['action'] == 'add')
            rb_skip.setChecked(st['action'] == 'skip')

            sim_tbl.blockSignals(True)
            sim_tbl.setRowCount(len(sims))
            for r, s in enumerate(sims):
                c0 = QTableWidgetItem(s['rule_id'])
                c0.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                c0.setFont(bold_font)
                c1 = QTableWidgetItem(s['pattern'])
                c1.setFont(bold_font)
                c2 = QTableWidgetItem(f"{s['method']}（{s['units_text']}）")
                c3 = QTableWidgetItem('、'.join(s['reasons']))
                c3.setForeground(QColor('#1b5e20'))
                sim_tbl.setItem(r, 0, c0)
                sim_tbl.setItem(r, 1, c1)
                sim_tbl.setItem(r, 2, c2)
                sim_tbl.setItem(r, 3, c3)
            if sims and 0 <= st['selected_sim_idx'] < len(sims):
                sim_tbl.selectRow(st['selected_sim_idx'])
            sim_tbl.blockSignals(False)
            e_kw.setText(st['enrich_kw'])

            fm = st['form']
            f_comp.setText(fm['component'])
            f_det.setText(fm['劣化類型'])
            f_pat.setText(fm['劣化樣態'])
            f_method.setCurrentText(fm['維修工法'])
            f_unit.setCurrentText(fm['維修單位'])
            f_price.setText(fm['單價'])
            f_mode.setCurrentText(fm['處理方式'])
            f_any.setText(fm['任一關鍵字'])
            f_tpl.setText(fm['備註範本'])
            f_note.setText(fm['說明'])
            update_panels()
            cur_idx['loading'] = False
            refresh_left_list()

        def on_left_row(row):
            if row >= 0 and row != cur_idx['i']:
                save_current()
                load_index(row)

        left_list.currentRowChanged.connect(on_left_row)
        act_grp.idClicked.connect(lambda *_: (update_panels(), save_current()))
        sim_tbl.currentCellChanged.connect(lambda *_: save_current())
        for w in (e_kw, f_comp, f_det, f_pat, f_price, f_any, f_tpl, f_note):
            w.textEdited.connect(lambda *_: save_current())
        f_method.currentTextChanged.connect(lambda *_: save_current())
        f_unit.currentTextChanged.connect(lambda *_: (
            f_tpl.setText(remark_template(f_unit.currentText().strip(), f_pat.text().strip()))
            if (not cur_idx['loading'] and f_pat.text().strip()) else None,
            save_current(),
        ))
        f_mode.currentTextChanged.connect(lambda *_: save_current())

        # 底部操作列
        btn_manage = QPushButton('⚙ 開啟完整劣化管理視窗…')
        btn_manage.setToolTip('開啟完整「劣化規則與維修單價管理」視窗檢視規則表與雲端連線設定')
        btn_manage.clicked.connect(self.rules_dialog)
        btn_skip_all = QPushButton('全部暫不處理')
        btn_apply = QPushButton('✓ 套用設定並更新規則表')
        theme.send(btn_apply)
        btn_skip_all.clicked.connect(dialog.reject)
        btn_apply.clicked.connect(lambda: (save_current(), dialog.accept()))

        footer = QHBoxLayout()
        footer.setSpacing(8)
        footer.addWidget(btn_manage)
        footer.addStretch()
        footer.addWidget(btn_skip_all)
        footer.addWidget(btn_apply)
        outer.addLayout(footer)

        load_index(0)
        dialog.resize(860 if len(states) > 1 else 740, 560)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None

        plan = {'enrich': [], 'add': [], 'decline': []}
        for st in states:
            orig = st['orig']
            if st['action'] == 'enrich' and st['sims'] and 0 <= st['selected_sim_idx'] < len(st['sims']) and st['enrich_kw']:
                sim = st['sims'][st['selected_sim_idx']]
                plan['enrich'].append({
                    'rule_id': sim['rule_id'],
                    'sheet': sim['sheet'],
                    'keyword': st['enrich_kw'],
                    'orig': orig,
                })
            elif st['action'] == 'add':
                fm = st['form']
                if not (fm['component'] and fm['劣化類型'] and fm['劣化樣態'] and fm['維修工法'] and fm['維修單位']):
                    plan['decline'].append(orig)
                    continue
                try:
                    pv = float(fm['單價'])
                    price_num = int(pv) if pv.is_integer() else pv
                except ValueError:
                    price_num = fm['單價']
                new_rule = dict(orig)
                new_rule.update({
                    'component': fm['component'],
                    '劣化類型': fm['劣化類型'],
                    '劣化樣態': fm['劣化樣態'],
                    '維修工法': fm['維修工法'],
                    '維修單位': fm['維修單位'],
                    '單價': price_num,
                    '處理方式': fm['處理方式'],
                    '任一關鍵字': fm['任一關鍵字'] or fm['劣化樣態'],
                    '備註範本': fm['備註範本'] or remark_template(fm['維修單位'], fm['劣化樣態']),
                    '說明': fm['說明'],
                    'kind': '手動新增',
                    'source': '掃描互動新增',
                })
                plan['add'].append(new_rule)
            else:
                plan['decline'].append(orig)
        return plan

    def refresh_screens(self):
        """有兩個以上螢幕才能使用「網站移至副螢幕」（單一頂部工具列按鈕控制）。"""
        many = len(QGuiApplication.screens()) > 1
        btn = self.buttons.get('screens')
        if btn is None:
            return
        checked = self.site_window is not None or btn.isChecked()
        enabled = many or checked
        tip = (
            '點此將副螢幕上的網站收回主視窗左側' if checked else
            ('將左側網站彈出移至另一個螢幕獨立顯示，主視窗專注工作區（再次點擊收回）' if many else '只偵測到一個螢幕，接上副螢幕即可啟用')
        )
        btn.blockSignals(True)
        btn.setChecked(checked)
        btn.setText('收回網站視窗' if checked else '網站移至副螢幕')
        btn.setEnabled(enabled)
        btn.setToolTip(tip)
        btn.blockSignals(False)

    def other_screen(self):
        """主視窗不在的那個螢幕（沒有時回傳 None）。"""
        here = self.screen() or QGuiApplication.primaryScreen()
        return next((s for s in QGuiApplication.screens() if s is not here), None)

    def split_screens(self, on):
        """網站移到另一個螢幕的獨立視窗（最大化），主視窗只留工作區；關掉網站視窗或再次點擊即收回。"""
        if on and self.site_window is None:
            screen = self.other_screen()
            if screen is None:
                btn = self.buttons.get('screens')
                if btn is not None:
                    btn.blockSignals(True)
                    btn.setChecked(False)
                    btn.blockSignals(False)
                self.refresh_screens()
                QMessageBox.information(self, '網站移至副螢幕', '只偵測到一個螢幕，無法將網站移至另一個螢幕。')
                return
            window = SiteWindow(self.dock_sites)
            window.setWindowTitle(f'公路橋梁填報助手 {VERSION}－網站')
            layout = QVBoxLayout(window)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.addWidget(self.sites)                    # 從主視窗的分隔區移到網站視窗
            self.sites.show()
            window.setGeometry(screen.availableGeometry())
            window.showMaximized()
            self.site_window = window
            if self.site_mode() == 'none':
                self.set_site_mode(self.chosen_mode)
            self.log(f'副螢幕模式：網站已移至另一個螢幕（{screen.name()}），主視窗專注工作區')
            theme.show_toast(self, '✓ 網站已移至副螢幕獨立顯示', kind='info')
        elif not on and self.site_window is not None:
            self.dock_sites()
        self.remember_setting('split_screens', bool(on))
        self.refresh_screens()

    def dock_sites(self):
        """網站收回主視窗左側。"""
        window, self.site_window = self.site_window, None
        if window is None:
            return
        self.splitter.insertWidget(0, self.sites)
        self.sites.show()
        window.closing = None
        window.close()
        window.deleteLater()
        btn = self.buttons.get('screens')
        if btn is not None and btn.isChecked():
            btn.blockSignals(True)
            btn.setChecked(False)
            btn.blockSignals(False)
            self.remember_setting('split_screens', False)
        self.refresh_screens()
        self.set_site_mode(self.chosen_mode)
        self.log('副螢幕模式：網站已收回主視窗')
        theme.show_toast(self, '✓ 網站已收回主視窗', kind='info')
