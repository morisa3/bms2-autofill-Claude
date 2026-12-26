"""帳密、歷史紀錄、規則表、雙螢幕與操作速查等輔助視窗 Mixin。"""
import json
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFrame, QGridLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMessageBox, QPushButton, QTabWidget, QVBoxLayout, QWidget,
)

from ..core import fill_done
from ..core.local_files import SHEETS_DIR
from ..core.review import (
    WORK_YEAR_KEY, Review, clear_sessions, group_sessions_by_book, group_sessions_by_date, saved_sessions,
    sessions_before_date, sessions_for_dates,
)
from . import credentials, theme
from .history_panel import HistoryPanel
from .review_card import SiteWindow
from .second_screen import MODES
from .work_role import LEAD_PAGES
from .ui_constants import VERSION, history_text

class DialogsMixin:
    def set_workspace_mode(self, mode_index: int):
        """頂部滑軌切換（0＝填報作業，1＝前後期並排檢核，2＝工作進度，3＝照片核對，4＝資料下載，5＝工作月報），共用同一個主視窗不另開新視窗。"""
        idx = max(0, min(5, int(mode_index)))
        if idx in LEAD_PAGES and not self.work_role.is_lead():
            idx = 0                                       # 檢測員模式沒有工作進度與工作月報
        moved = next((key for key, mode in MODES.items() if mode == idx and self.on_second(key)), None)
        if moved:                                         # 內容在副螢幕：叫出該視窗，主視窗維持目前頁面
            self.raise_second(moved)
            self.sync_second_screen()
            return
        if hasattr(self, 'mode_switch') and self.mode_switch.current_index() != idx:
            self.mode_switch.set_index(idx, animate=True, emit=False)
        if not hasattr(self, 'mode_stack'):
            return
        if hasattr(self, 'work_stack'):                   # 資料下載頁保留左側網站，只換右邊
            self.work_stack.setCurrentWidget(self.fe_page if idx == 4 else self.work)
        if idx == 4 and hasattr(self, 'fe_page'):
            self.summary.hide()
            self.mode_stack.setCurrentWidget(self.splitter)
            self.fe_page.activate()
            return
        if idx == 1 and hasattr(self, 'side_compare_view'):
            if getattr(self, 'prior_scan', None) and getattr(self, 'current_scan', None):
                self.side_compare_view.sync_from_main(quiet=True)
            else:
                self.side_compare_view.render_view()
            if hasattr(self, 'summary'):
                self.summary.hide()
            self.mode_stack.setCurrentWidget(self.side_compare_page)
        elif idx == 2 and hasattr(self, 'progress_dashboard'):
            if hasattr(self, 'summary'):
                self.summary.hide()
            self.mode_stack.setCurrentWidget(self.progress_dashboard)
            if hasattr(self, 'refresh_list_status'):
                self.refresh_list_status()
        elif idx == 5 and hasattr(self, 'monthly_page'):
            self.summary.hide()
            self.mode_stack.setCurrentWidget(self.monthly_page)
            self.monthly_page.activate()
        elif idx == 3 and hasattr(self, 'own_photo_page'):
            if hasattr(self, 'summary'):
                self.summary.hide()
            self.mode_stack.setCurrentWidget(self.own_photo_page)
            self.show_own_photos()
        else:
            if hasattr(self, 'summary'):
                self.summary.show()
            self.mode_stack.setCurrentWidget(self.splitter)

    def work_year_dialog(self):
        """設定作業年度：預設依目前總表名稱自動判斷；跨年後仍在做去年度的橋、總表名稱又沒有年度時手動指定。"""
        saved = str(self.layout_ratios().get(WORK_YEAR_KEY) or '')
        self.remember_setting(WORK_YEAR_KEY, '')
        auto, today = self.this_year(), datetime.now().year
        self.remember_setting(WORK_YEAR_KEY, saved)
        choices = [f'自動（依總表名稱，目前是 {int(auto) - 1911} 年）'] + [f'{y - 1911} 年（{y}）' for y in (today + 1, today, today - 1)]
        years = ['', str(today + 1), str(today), str(today - 1)]
        now = years.index(saved) if saved in years else 0
        picked, ok = QInputDialog.getItem(self, '作業年度', '這個年度（含之後）的檢測當作本期，更早的當作前期：', choices, now, False)
        if not ok:
            return
        self.remember_setting(WORK_YEAR_KEY, years[choices.index(picked)])
        self.log(f'作業年度：{picked}')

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
            '先在左側登入網站 → 頂部輸入<b>橋名或純數字 ID</b> 按「<b>▶ 開始掃描</b>」（或按「<b>總表／排程掃描</b>」批次處理）→ 依下方 ①～⑤ 完成填報；'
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
            ('📊 工作進度', '#0f766e', '#f0fdfa',
             '上方滑軌「工作進度」：管理本機 Excel／Google 試算表目標、增量掃描 BMS2 網站檢測日期並寫入總表末欄，即時呈現各鄉鎮檢測與填寫進度、週橋孔產能與預估完工日；點上方卡片或表格內紅色「落差」可直接看清單。'),
        )
        if not self.work_role.is_lead():               # 檢測員模式看不到工作進度，改介紹出門前會用的功能
            step_cards = step_cards[:-1] + ((
                '📥 資料下載', '#0f766e', '#f0fdfa',
                '出門前按「現場檢測資料(前期)」輸出前期資料帶到現場核對；「橋梁所有資料(最新)」可下載基本資料、照片與最新一期檢測。'),)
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
        tabs.addTab(tab_flow, '🧭 作業流程')

        # ════════════════════════ 分頁 2：顏色與按鈕圖例 ════════════════════════
        tab_color = QWidget()
        tc_lay = QVBoxLayout(tab_color)
        tc_lay.setContentsMargins(12, 10, 12, 10)
        tc_lay.setSpacing(8)

        tc_lay.addWidget(QLabel('<b>一、表格與總表底色意義</b>'))
        color_specs = (
            ('飽滿綠／淺綠', '#93c47d', '#14532d', '#6aa84f', '總表橋名：飽滿綠＝路徑＋劣化＆淨高＋橋名牌＆限重牌全齊；淺薄荷綠＝主體完成僅缺橋名牌／限重牌；表格中淺綠＝高信心建議／可送出。'),
            ('淺藍底', '#cfe2f3', '#0b5394', '#6fa8dc', '總表橋名：內業劣化＆淨高已完成、僅缺下橋路徑；表格中代表已送出或已修改欄位。'),
            ('黃底', '#ffff00', '#7f6000', '#d6b656', '總表橋名：外業已填下橋路徑、尚缺劣化或跨水橋淨高；表格中代表待人工確認。'),
            ('淺灰／橘底', '#f8cbad', '#9a3412', '#f4a261', '總表橋名淺灰＝僅填次要自訂項目；橘底＝異常／基本資料與網站不同（保留原值加附註）／精簡版 E≧3。'),
        )
        def even_width(pills):
            """同一組色塊取最長文字的寬度（不截字、對齊整齊）。"""
            width = max(p.sizeHint().width() for p in pills) + 4
            for p in pills:
                p.setFixedWidth(width)

        color_pills = []
        for tag, bg, fg, bd, desc in color_specs:
            row_w = QFrame()
            row_w.setStyleSheet('QFrame { background:#ffffff; border:1px solid #e2e8f0; border-radius:6px; }')
            rl = QHBoxLayout(row_w)
            rl.setContentsMargins(10, 6, 10, 6)
            rl.setSpacing(10)
            pill = QLabel(tag)
            pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
            color_pills.append(pill)
            pill.setStyleSheet(
                f'background:{bg}; color:{fg}; border:1px solid {bd}; border-radius:10px; padding:3px 6px; font-weight:bold;'
            )
            dl = QLabel(desc)
            dl.setWordWrap(True)
            dl.setStyleSheet('color:#334155; border:none;')
            rl.addWidget(pill)
            rl.addWidget(dl, 1)
            tc_lay.addWidget(row_w)
        even_width(color_pills)

        tc_lay.addSpacing(4)
        tc_lay.addWidget(QLabel('<b>二、按鈕三級色系一眼辨識風險</b>'))
        btn_specs = (
            ('藍色主按鈕', '#0067c0', '#ffffff', '查詢、掃描、確認並下一筆、輸出本機 Excel 等不直接改寫網站／雲端的主要作業。'),
            ('綠色寫入鈕', '#1b7a3d', '#ffffff', '實際寫入網站或總表的動作（整批送出、寫入意見、上傳照片、單獨寫入總表、寫入新規則）。'),
            ('紅框警示鈕', '#ffffff', '#b91c1c', '停止目前作業、清除資料等需特別留意的操作。'),
        )
        button_pills = []
        for tag, bg, fg, desc in btn_specs:
            row_w = QFrame()
            row_w.setStyleSheet('QFrame { background:#ffffff; border:1px solid #e2e8f0; border-radius:6px; }')
            rl = QHBoxLayout(row_w)
            rl.setContentsMargins(10, 6, 10, 6)
            rl.setSpacing(10)
            border_c = '#dc2626' if bg == '#ffffff' else bg
            pill = QLabel(tag)
            pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
            button_pills.append(pill)
            pill.setStyleSheet(
                f'background:{bg}; color:{fg}; border:1.5px solid {border_c}; border-radius:6px; padding:3px 6px; font-weight:bold;'
            )
            dl = QLabel(desc)
            dl.setWordWrap(True)
            dl.setStyleSheet('color:#334155; border:none;')
            rl.addWidget(pill)
            rl.addWidget(dl, 1)
            tc_lay.addWidget(row_w)
        even_width(button_pills)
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
            ('Alt + → / F2', '① 核對缺失：開啟／關閉「修改本期」編輯模式（單手方向鍵順手切換，亦保留 Ctrl + E）'),
            ('Ctrl + Enter', '① 核對缺失（編輯中）：直接儲存修改、確認本筆並跳下一筆'),
            ('Alt + ←', '① 核對缺失：依目前勾選期別快速開啟缺失照片'),
        )
        for r, (ktxt, desc) in enumerate(shortcuts):
            cap = QLabel(ktxt)
            cap.setAlignment(Qt.AlignmentFlag.AlignCenter)
            cap.setFixedWidth(108)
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
            '<b>• 並排檢核、照片核對的「⇱ 移到副螢幕」</b>：兩項都移過去時共用一個視窗、以上方分頁切換；移走的功能在頂部滑軌先隱藏，收回或關閉該視窗後恢復。',
            '<b>• 劣化規則與維修單價管理</b>（其他功能 → ⚙ 設定）：可直接在程式新增規則並自動同步團隊 Google 規則管理表；遇未命中規則劣化時也會智慧推薦既有規則「補充關鍵字」。',
        )
        if self.work_role.is_lead():
            tips += (
                '<b>• 新橋建置</b>（工作進度 → 總表工具）：總表加了橋時，只掃描那座橋的基本資料與前期並寫回總表。',
                '<b>• 本機 Excel 比對導入 Google 試算表</b>（工作進度 → 總表工具）：一鍵比對並將本機已完成橋梁導入雲端 Google 試算表。',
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

        from ..core.local_files import DOCS_DIR, resolve_existing
        footer = QHBoxLayout()
        guide = '操作說明_詳細版' if self.work_role.is_lead() else '操作說明_簡易版'      # 依使用模式開對應的一份
        manual_path = resolve_existing(DOCS_DIR / f'{guide}.pdf', DOCS_DIR / f'{guide}.md')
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

    def logout_site(self):
        """其他功能 → ⚙ 設定 → 登出 BMS2 網站：開啟網站的登出頁（與網站頁首「登出」相同），不刪除任何本機資料。
        掃描、送出等作業進行中不登出；監看排程會先暫停（網站登出後無法輪詢）。"""
        from ..site.session import LOGOUT_URL
        if self.busy:
            QMessageBox.information(self, '登出 BMS2 網站', '目前有作業進行中（掃描、送出或寫入），請等完成或按停止後再登出。')
            return False
        watch = getattr(self, 'watch_queue', None)
        watching = bool(watch is not None and watch.enabled and watch.pending_items())
        text = '確定登出 BMS2 網站？\n\n登出後左側網站回到登入頁，掃描與回填網站前需重新登入；本機資料（掃描檔、核對進度）不受影響。'
        if watching:
            text += '\n\n⚠ 監看排程會一併暫停（剩餘橋梁保留在佇列，重新登入後可在「總表／排程掃描」重新啟用）。'
        if QMessageBox.question(self, '登出 BMS2 網站', text) != QMessageBox.StandardButton.Yes:
            return False
        if watching:
            watch.enabled = False
            if hasattr(self, 'update_schedule_label'):
                self.update_schedule_label()
        self.show_site(True)
        self.view.open(LOGOUT_URL)
        self.log('已登出 BMS2 網站（左側網站回到登入頁）' + ('；監看排程已暫停' if watching else ''))
        return True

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

    def history_sessions(self):
        """全部歷史紀錄，並依「檢測進度計算」存下的系統填寫完成日期標示已填寫。"""
        sessions = saved_sessions(self.scan_dir, self.review_dir)
        current = self.list_book_name() if hasattr(self, 'list_book_name') else ''
        folder = self._active_schedule_dir() if hasattr(self, '_active_schedule_dir') else None
        self._history_totals, self._history_unscanned = {}, []
        groups = group_sessions_by_book(sessions, current)
        if current and current not in dict(groups):          # 目前總表還沒掃過任何一座：仍列出全部未掃描的橋
            groups.append((current, []))
        for book, items in groups:
            index = fill_done.load_index(folder, book) if folder is not None else {}
            self._history_totals[book] = fill_done.unscanned_by_town(items, index)
            for item in items:
                fill_done.mark(item, index)
            self._history_unscanned += fill_done.unscanned_items(items, index, book)
        return sessions, current

    def open_history(self):
        """歷史紀錄選橋面板（不擋主視窗）；再次開啟時保留上次的總表、鄉鎮與篩選。"""
        panel = getattr(self, '_history_panel', None)
        if panel is None:
            panel = self._history_panel = HistoryPanel(self, self.open_history_item, self._clear_from_panel,
                                                       self._clear_dates_from_panel)
            panel.add_list_tools(self.progress_dashboard.show_rules_help_dialog, self.calculate_from_history,
                                 self.open_bridge_list_target)
        self.refresh_history_panel()
        panel.show()
        panel.raise_()
        panel.activateWindow()
        panel.search.setFocus()
        panel.search.selectAll()
        return panel

    def calculate_from_history(self):
        """歷史紀錄的「檢測進度計算」：與工作進度同一個計算，完成後更新面板。"""
        if self.list_is_google() and self.google_client() is None:
            QMessageBox.information(self._history_panel, '檢測進度計算',
                                    '尚未設定 Google 試算表連線，請到「其他功能 → ⚙ 設定 → 同步設定」設定。')
            return
        self.refresh_cloud_progress(force=True)
        self._history_panel.keep_place(self.refresh_history_panel)

    def refresh_history_panel(self):
        panel = getattr(self, '_history_panel', None)
        if panel is not None:
            sessions, current = self.history_sessions()
            panel.load(sessions, current, self.layout_ratios().get('recent_bridges') or [],
                       totals=getattr(self, '_history_totals', None), unscanned=getattr(self, '_history_unscanned', ()))

    def open_history_item(self, item):
        if self.busy and not self.sending:
            QMessageBox.information(self._history_panel, '歷史紀錄', '目前正在掃描、上傳照片或寫入意見，完成或按「停止」後才能開啟其他橋。')
            return
        if not self.unsent.allow('換橋', self._history_panel):
            return
        if not self.switch_list_for_book(item.get('book'), self._history_panel):
            return
        if item.get('unscanned'):
            self.scan_unscanned(item)
            return
        self._history_panel.hide()
        self.resume(item['path'])

    def scan_unscanned(self, item):
        """歷史紀錄點未掃描的橋：確認後依二代系統ID（沒有就橋名）開始掃描（唯讀）。"""
        ident = item.get('inventory_id') or ''
        if QMessageBox.question(self._history_panel, '歷史紀錄', f"「{item['bridge']}」（ID {ident or '總表未填'}）還沒有掃描紀錄，"
                                '要現在掃描嗎？\n（需已登入網站；只讀取資料，不修改網站）') != QMessageBox.StandardButton.Yes:
            return
        self._history_panel.hide()
        self.run_by_name(ident or item['bridge'])

    def switch_list_for_book(self, book, parent=None):
        """開啟歷史紀錄前：這座橋屬於另一份總表時，自動改用同名的 Google 連線或本機 Excel（templates\\sheets、
        目前總表的資料夾）；都找不到時詢問是否用目前的總表繼續。舊紀錄沒有總表名稱的不切換。回傳是否繼續開啟。"""
        from ..core.review import NO_BOOK
        book = str(book or '').strip()
        current = self.list_book_name() if hasattr(self, 'list_book_name') else ''
        if not book or book == NO_BOOK or book == current or not hasattr(self, 'google_profiles'):
            return True
        if book in self.google_profiles():
            self.use_google_profile(book)
            self.remember_setting('list_mode', 'google')
            self.refresh_list_status()
            return self._switched_to(book, 'Google 試算表')
        folders = [SHEETS_DIR] + ([self.list_path().parent] if self.list_path() else [])
        found = next((p for folder in folders if folder.is_dir() for p in sorted(folder.glob('*.xlsx'))
                      if p.stem == book and not p.name.startswith('~$')), None)
        if found is not None:
            self.remember_setting('list_path', str(found))
            self.remember_setting('list_mode', 'local')
            self.refresh_list_status()
            return self._switched_to(book, '本機 Excel')
        box = QMessageBox(QMessageBox.Icon.Warning, '切換總表',
                          f'這座橋屬於「{book}」總表，但找不到這個 Google 試算表連線或本機 Excel。\n\n'
                          f'要用目前的「{current or "（未設定）"}」繼續開啟嗎？（同步總表會寫到目前這份）', parent=parent or self)
        keep = box.addButton('用目前總表繼續', QMessageBox.ButtonRole.AcceptRole)
        box.setDefaultButton(box.addButton('取消', QMessageBox.ButtonRole.RejectRole))
        box.exec()
        if box.clickedButton() is not keep:
            return False
        self.log(f'歷史紀錄：找不到「{book}」總表，以目前的「{current}」開啟')
        return True

    def _switched_to(self, book, kind):
        self.log(f'歷史紀錄：這座橋屬於「{book}」總表，已自動切換（{kind}）')
        theme.show_toast(self, f'已切換總表：{book}（{kind}）', kind='info')
        return True

    def _clear_from_panel(self, items):
        self.clear_history_items(items, '選取')
        self.refresh_history_panel()

    def _clear_dates_from_panel(self):
        self.clear_history()
        self.refresh_history_panel()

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

    def clear_history_items(self, items, date_str=''):
        """刪除指定的本機歷史紀錄（同一份總表、同一檢測日期）；只刪本機檔案，不影響網站。"""
        if self.busy or not items or not self.confirm_clear(items):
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
        """查詢到多座相似的橋（例：菊例大橋、菊例大橋(2)）時請使用者選擇；取消回傳 None。"""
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
        btn.setVisible(True)        # 一律顯示（單螢幕時反灰並說明）：隱藏會讓人以為功能不見（7.0 修正）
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
        if hasattr(self, 'apply_site_hidden_layout'):
            self.apply_site_hidden_layout()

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
