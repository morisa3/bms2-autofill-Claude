"""排程掃描視窗（模式 A 立即掃描、模式 B 監看輪詢、模式 C 已完成橋梁下載）。

（由 schedule_mixin.py 拆出；ScheduleMixin 繼承本類別，方法名稱與用法不變。）
"""
from PySide6.QtCore import QTime, Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QPushButton, QSpinBox, QTableWidget, QTableWidgetItem, QTabWidget, QTimeEdit, QVBoxLayout,
    QWidget,
)
from .schedule_dialog_actions import ScheduleDialogActionsMixin
from ..core.review import saved_sessions
from ..core.scheduler import (
    STATUS_AMBIGUOUS, STATUS_DONE, STATUS_DRIFT, STATUS_FAILED, STATUS_SCANNING, STATUS_STABILIZING,
    STATUS_WAITING, display_township, field_exempt_bridges, field_filled_bridges, field_pending_bridges,
)
from . import theme
from .list_source import EXEMPT_KEY, ListSource, SourceBar, exempt_check


class ScheduleDialogMixin(ScheduleDialogActionsMixin):
    def schedule_dialog(self, initial_tab=0):
        """總表選橋與排程掃描（v4.6 合併視窗）：
        - 模式 A：依橋梁總表立即掃描（從 Excel／Google 總表勾選橋梁，帶入鄉鎮與二代系統ID防同名誤判，一鍵依序掃描）
        - 模式 B：監看時段自動輪詢（原模式 A：出外檢開啟時段輪詢＋上傳穩定緩衝＋立即掃描剩餘排程）
        - 模式 C：已完成本期檢測橋梁下載（總表有「系統檢測完成日期」但尚未填寫的橋；沒有前期一併下載前期）
        原舊模式 B（單次定時掃描）已移除。"""
        dialog = QDialog(self)
        dialog.setWindowTitle('排程掃描')

        mode_tabs = QTabWidget()
        bold_font = QFont()
        bold_font.setBold(True)

        def style_table(tbl):
            return self._schedule_dialog_style_table(tbl)

        # ---------------- 模式 A：依橋梁總表立即掃描（對齊表格＋鄉鎮純文字＋跨數） ----------------
        tab_a = QWidget()
        la = QVBoxLayout(tab_a)
        la.setContentsMargins(12, 10, 12, 10)
        la.setSpacing(8)
        tip_a = QLabel('從本機 Excel 或 Google 試算表勾選今日橋梁（自動帶入鄉鎮、跨數與二代系統 ID 防同名誤判），勾選後直接依序掃描。')
        tip_a.setWordWrap(True)
        tip_a.setStyleSheet('color:#475569; font-size:9pt;')
        la.addWidget(tip_a)

        immediate_entries = list(getattr(self, '_schedule_mode_a_entries', None) or [])
        pick_a_btn = QPushButton('從橋梁總表勾選橋梁…')
        theme.primary(pick_a_btn)
        manual_a = QLineEdit()
        manual_a.setPlaceholderText('或手動輸入橋名／二代系統ID（以頓號分隔），按 Enter 加入…')
        manual_a.setFixedHeight(32)
        add_manual_a = QPushButton('加入清單')

        input_a_row = QHBoxLayout()
        input_a_row.setSpacing(6)
        input_a_row.addWidget(pick_a_btn)
        input_a_row.addWidget(manual_a, 1)
        input_a_row.addWidget(add_manual_a)
        la.addLayout(input_a_row)

        info_a_card = QFrame()
        info_a_card.setObjectName('BasicBar')
        ia_lay = QHBoxLayout(info_a_card)
        ia_lay.setContentsMargins(12, 7, 12, 7)
        count_a_lbl = QLabel('尚未選擇橋梁')
        count_a_lbl.setStyleSheet('color:#00549e; font-weight:bold;')
        hint_a_lbl = QLabel('有總表 ID 時會自動精準對應，不需逐座手動確認橋名（支援 Ctrl／Shift 多選移除）')
        hint_a_lbl.setStyleSheet('color:#64748b; font-size:8.8pt;')
        ia_lay.addWidget(count_a_lbl, 1)
        ia_lay.addWidget(hint_a_lbl)
        la.addWidget(info_a_card)

        list_a = QTableWidget(0, 6)
        list_a.setHorizontalHeaderLabels(('鄉鎮', '序號', '橋梁名稱', '跨數', '二代系統 ID', '總表狀態'))
        style_table(list_a)
        ha = list_a.horizontalHeader()
        ha.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        ha.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        ha.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        ha.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        ha.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        ha.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        list_a.setColumnWidth(0, 96)
        list_a.setColumnWidth(1, 56)
        list_a.setColumnWidth(3, 68)
        list_a.setColumnWidth(4, 106)
        list_a.setColumnWidth(5, 92)
        la.addWidget(list_a, 1)

        scan_a_btn = QPushButton('▶ 立即依序掃描（0 座）')
        theme.send(scan_a_btn)
        scan_a_btn.setEnabled(False)
        to_watch_btn = QPushButton('轉入模式 B 監看佇列 →')
        to_watch_btn.setEnabled(False)
        remove_a_btn = QPushButton('移除選取')
        clear_a_btn = QPushButton('全部清空')
        theme.danger(clear_a_btn)

        act_a_row = QHBoxLayout()
        act_a_row.setSpacing(6)
        act_a_row.addWidget(scan_a_btn)
        act_a_row.addWidget(to_watch_btn)
        act_a_row.addStretch()
        act_a_row.addWidget(remove_a_btn)
        act_a_row.addWidget(clear_a_btn)
        la.addLayout(act_a_row)

        # ---------------- 模式 B：監看時段自動輪詢（兩行清爽設定卡＋對齊狀態表格） ----------------
        tab_b = QWidget()
        lb = QVBoxLayout(tab_b)
        lb.setContentsMargins(12, 10, 12, 10)
        lb.setSpacing(8)
        tip_b = QLabel('出外檢時開啟監看：偵測到本期後改以 2 分鐘短間隔複查「主頁內容指紋」（含空殼保護，避免剛上傳到一半就被掃到）；'
                       '指紋連續穩定達緩衝時間才正式掃描。提早收工可按「▶ 立即掃描剩餘排程」。')
        tip_b.setWordWrap(True)
        tip_b.setStyleSheet('color:#475569; font-size:9pt;')
        lb.addWidget(tip_b)

        pick_b_btn = QPushButton('從橋梁總表勾選橋梁…')
        theme.primary(pick_b_btn)
        names_b = QLineEdit(self.bridge_name.text())
        names_b.setPlaceholderText('或手動輸入橋名／二代系統ID（以頓號分隔），按 Enter 加入監看…')
        names_b.setFixedHeight(32)
        add_watch_btn = QPushButton('加入監看')

        input_b_row = QHBoxLayout()
        input_b_row.setSpacing(6)
        input_b_row.addWidget(pick_b_btn)
        input_b_row.addWidget(names_b, 1)
        input_b_row.addWidget(add_watch_btn)
        lb.addLayout(input_b_row)

        cfg_b_card = QFrame()
        cfg_b_card.setObjectName('BasicBar')
        cb_outer = QVBoxLayout(cfg_b_card)
        cb_outer.setContentsMargins(12, 8, 12, 8)
        cb_outer.setSpacing(6)

        watch_enable = QCheckBox('啟用監看時段')
        watch_enable.setChecked(self.watch_queue.enabled or bool(self.watch_queue.items))
        start_edit = QTimeEdit(QTime(self.watch_queue.start_time.hour, self.watch_queue.start_time.minute))
        end_edit = QTimeEdit(QTime(self.watch_queue.end_time.hour, self.watch_queue.end_time.minute))
        start_edit.setDisplayFormat('HH:mm')
        end_edit.setDisplayFormat('HH:mm')
        interval_spin = QSpinBox()
        interval_spin.setRange(2, 60)
        interval_spin.setValue(self.watch_queue.interval_minutes)
        interval_spin.setSuffix(' 分鐘')
        stabilize_chk = QCheckBox('指紋穩定緩衝')
        stabilize_chk.setChecked(self.watch_queue.stabilize_minutes > 0)
        stabilize_chk.setToolTip('偵測到本期紀錄後，若尚無構件資料（空殼）或內容指紋仍在變動會持續等待，連續穩定達指定分鐘數才掃描')
        stabilize_spin = QSpinBox()
        stabilize_spin.setRange(1, 30)
        stabilize_spin.setValue(max(1, self.watch_queue.stabilize_minutes or 5))
        stabilize_spin.setSuffix(' 分鐘')
        alive = QCheckBox('每 30 分鐘保持登入')
        alive.setChecked(self.schedule_alive)

        # 第一列：輪詢時段與緩衝設定（留足間距不擁擠）
        w_row1 = QHBoxLayout()
        w_row1.setSpacing(8)
        w_row1.addWidget(watch_enable)
        w_row1.addWidget(QLabel('時段：'))
        w_row1.addWidget(start_edit)
        w_row1.addWidget(QLabel('～'))
        w_row1.addWidget(end_edit)
        w_row1.addSpacing(8)
        w_row1.addWidget(QLabel('每'))
        w_row1.addWidget(interval_spin)
        w_row1.addWidget(QLabel('輪詢'))
        w_row1.addSpacing(8)
        w_row1.addWidget(stabilize_chk)
        w_row1.addWidget(stabilize_spin)
        w_row1.addStretch()

        # 第二列：保持登入 ＋ 即時狀態統計摘要
        w_row2 = QHBoxLayout()
        w_row2.setSpacing(10)
        w_row2.addWidget(alive)
        w_row2.addStretch()
        watch_summary = QLabel('')
        watch_summary.setStyleSheet('color:#00549e; font-weight:bold;')
        w_row2.addWidget(watch_summary)

        cb_outer.addLayout(w_row1)
        cb_outer.addLayout(w_row2)
        lb.addWidget(cfg_b_card)

        watch_list = QTableWidget(0, 6)
        watch_list.setHorizontalHeaderLabels(('狀態', '鄉鎮', '橋梁名稱', '跨數', '二代系統 ID', '監看進度／說明'))
        style_table(watch_list)
        hb = watch_list.horizontalHeader()
        hb.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        hb.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        hb.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        hb.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        hb.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        hb.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        watch_list.setColumnWidth(0, 110)
        watch_list.setColumnWidth(1, 128)
        watch_list.setColumnWidth(2, 130)
        watch_list.setColumnWidth(3, 66)
        watch_list.setColumnWidth(4, 96)
        lb.addWidget(watch_list, 1)

        run_now = QPushButton('▶ 立即掃描剩餘排程')
        theme.send(run_now)
        drift_btn = QPushButton('🔄 檢查已掃橋梁有無新上傳')
        drift_btn.setToolTip('針對已掃完的橋梁輕量比對網站最新指紋，若外檢後來有補傳缺失會自動標示提醒重掃')
        remove_b = QPushButton('移除選取')
        clear_b = QPushButton('全部清空')
        theme.danger(clear_b)
        manage_b = QHBoxLayout()
        manage_b.setSpacing(6)
        manage_b.addWidget(run_now)
        retry_failed_b = QPushButton('🔄 重試失敗項目')
        retry_failed_b.setToolTip('將連線逾時或失敗的監看項目重新排回等待佇列並立刻開始掃描')
        manage_b.addWidget(drift_btn)
        manage_b.addWidget(retry_failed_b)
        manage_b.addStretch()
        manage_b.addWidget(remove_b)
        manage_b.addWidget(clear_b)
        lb.addLayout(manage_b)

        # ---------------- 模式 C：已完成本期檢測橋梁下載（依總表「系統檢測完成日期」） ----------------
        tab_c, c_state = self._build_mode_c_tab(dialog, style_table, bold_font)
        tab_d, d_state = self._build_mode_c_tab(dialog, style_table, bold_font, filled=True)      # 模式 D：總表已填寫、要重新下載

        mode_tabs.addTab(tab_a, '模式 A：依橋梁總表立即掃描')
        mode_tabs.addTab(tab_b, '模式 B：監看時段自動輪詢')
        mode_tabs.addTab(tab_c, '模式 C：已完成本期檢測橋梁下載')
        mode_tabs.addTab(tab_d, '模式 D：已填寫橋梁重新下載')
        mode_tabs.currentChanged.connect(lambda index: {2: c_state, 3: d_state}[index]['sync']() if index in (2, 3) else None)
        mode_tabs.setCurrentIndex(initial_tab if initial_tab in (1, 2, 3) else 0)

        added_names = []
        run_action = {'mode': None, 'entries': []}

        def trigger_scan_c():
            return self._schedule_dialog_trigger_scan_c(c_state=c_state, dialog=dialog, run_action=run_action)

        def trigger_scan_d():
            self._schedule_dialog_trigger_scan_c(c_state=d_state, dialog=dialog, run_action=run_action)
            if run_action['entries']:
                run_action['mode'] = 'batch_d'

        c_state['run_btn'].clicked.connect(trigger_scan_c)
        d_state['run_btn'].clicked.connect(trigger_scan_d)

        status_colors = {
            STATUS_WAITING: '#00549e',
            STATUS_STABILIZING: '#b45309',
            STATUS_SCANNING: '#0369a1',
            STATUS_DONE: '#1b5e20',
            STATUS_DRIFT: '#7c2d12',
            STATUS_AMBIGUOUS: '#b91c1c',
            STATUS_FAILED: '#b91c1c',
        }

        def fmt_spans(raw_spans):
            return self._schedule_dialog_fmt_spans(raw_spans)

        def refresh_a():
            return self._schedule_dialog_refresh_a(
                bold_font=bold_font,
                clear_a_btn=clear_a_btn,
                count_a_lbl=count_a_lbl,
                fmt_spans=fmt_spans,
                immediate_entries=immediate_entries,
                list_a=list_a,
                remove_a_btn=remove_a_btn,
                scan_a_btn=scan_a_btn,
                to_watch_btn=to_watch_btn,
            )

        def refresh_b():
            return self._schedule_dialog_refresh_b(
                bold_font=bold_font,
                clear_b=clear_b,
                drift_btn=drift_btn,
                fmt_spans=fmt_spans,
                remove_b=remove_b,
                retry_failed_b=retry_failed_b,
                run_now=run_now,
                status_colors=status_colors,
                watch_list=watch_list,
                watch_summary=watch_summary,
            )

        def apply_watch_settings():
            return self._schedule_dialog_apply_watch_settings(
                alive=alive,
                end_edit=end_edit,
                interval_spin=interval_spin,
                stabilize_chk=stabilize_chk,
                stabilize_spin=stabilize_spin,
                start_edit=start_edit,
                watch_enable=watch_enable,
            )

        def merge_entries(target_list, new_entries):
            return self._schedule_dialog_merge_entries(target_list, new_entries)

        def pick_for_a():
            return self._schedule_dialog_pick_for_a(
                dialog=dialog,
                immediate_entries=immediate_entries,
                merge_entries=merge_entries,
                refresh_a=refresh_a,
            )

        def add_manual_for_a():
            return self._schedule_dialog_add_manual_for_a(
                immediate_entries=immediate_entries,
                manual_a=manual_a,
                merge_entries=merge_entries,
                refresh_a=refresh_a,
            )

        def remove_selected_a():
            return self._schedule_dialog_remove_selected_a(
                immediate_entries=immediate_entries,
                list_a=list_a,
                refresh_a=refresh_a,
            )

        def move_a_to_watch():
            return self._schedule_dialog_move_a_to_watch(
                added_names=added_names,
                apply_watch_settings=apply_watch_settings,
                immediate_entries=immediate_entries,
                mode_tabs=mode_tabs,
                refresh_a=refresh_a,
                refresh_b=refresh_b,
                watch_enable=watch_enable,
            )

        def trigger_scan_a():
            return self._schedule_dialog_trigger_scan_a(
                dialog=dialog,
                immediate_entries=immediate_entries,
                run_action=run_action,
            )

        def pick_and_add_b():
            return self._schedule_dialog_pick_and_add_b(
                added_names=added_names,
                apply_watch_settings=apply_watch_settings,
                dialog=dialog,
                refresh_b=refresh_b,
                watch_enable=watch_enable,
            )

        def add_watch_manual_b():
            return self._schedule_dialog_add_watch_manual_b(
                added_names=added_names,
                apply_watch_settings=apply_watch_settings,
                names_b=names_b,
                refresh_b=refresh_b,
                watch_enable=watch_enable,
            )

        def remove_selected_b():
            return self._schedule_dialog_remove_selected_b(refresh_b=refresh_b, watch_list=watch_list)

        def trigger_now_b():
            return self._schedule_dialog_trigger_now_b(
                apply_watch_settings=apply_watch_settings,
                dialog=dialog,
                run_action=run_action,
            )

        def trigger_drift_b():
            return self._schedule_dialog_trigger_drift_b(
                apply_watch_settings=apply_watch_settings,
                dialog=dialog,
                run_action=run_action,
            )

        pick_a_btn.clicked.connect(pick_for_a)
        add_manual_a.clicked.connect(add_manual_for_a)
        manual_a.returnPressed.connect(add_manual_for_a)
        remove_a_btn.clicked.connect(remove_selected_a)
        clear_a_btn.clicked.connect(lambda: (immediate_entries.clear(), refresh_a()))
        to_watch_btn.clicked.connect(move_a_to_watch)
        scan_a_btn.clicked.connect(trigger_scan_a)

        pick_b_btn.clicked.connect(pick_and_add_b)
        add_watch_btn.clicked.connect(add_watch_manual_b)
        names_b.returnPressed.connect(add_watch_manual_b)
        remove_b.clicked.connect(remove_selected_b)
        clear_b.clicked.connect(lambda: (self.cancel_schedule(), refresh_b()))
        def trigger_retry_failed_b():
            return self._schedule_dialog_trigger_retry_failed_b(
                apply_watch_settings=apply_watch_settings,
                dialog=dialog,
                run_action=run_action,
            )

        run_now.clicked.connect(trigger_now_b)
        drift_btn.clicked.connect(trigger_drift_b)
        retry_failed_b.clicked.connect(trigger_retry_failed_b)
        for ctrl in (watch_enable, start_edit, end_edit, interval_spin, stabilize_chk, stabilize_spin, alive):
            if hasattr(ctrl, 'toggled'):
                ctrl.toggled.connect(lambda *_: apply_watch_settings())
            elif hasattr(ctrl, 'timeChanged'):
                ctrl.timeChanged.connect(lambda *_: apply_watch_settings())
            elif hasattr(ctrl, 'valueChanged'):
                ctrl.valueChanged.connect(lambda *_: apply_watch_settings())

        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.button(QDialogButtonBox.StandardButton.Close).setText('關閉')
        close.rejected.connect(dialog.reject)
        close.accepted.connect(dialog.accept)

        layout = QVBoxLayout(dialog)
        layout.addWidget(mode_tabs, 1)
        layout.addWidget(close)
        dialog.resize(840, 580)
        refresh_a()
        refresh_b()
        dialog.exec()
        apply_watch_settings()
        if run_action['mode'] == 'batch_a':
            self.run_batch_entries(run_action['entries'], unattended=False)
        elif run_action['mode'] == 'batch_c':
            self.log(f"模式 C：下載已完成本期檢測（總表尚未填寫）的橋 {len(run_action['entries'])} 座；沒有前期資料的會一併下載前期")
            self.run_batch_entries(run_action['entries'], unattended=False)
        elif run_action['mode'] == 'batch_d':
            self.log(f"模式 D：重新下載總表已填寫的橋 {len(run_action['entries'])} 座")
            self.run_batch_entries(run_action['entries'], unattended=False)
        elif run_action['mode'] == 'watch_now':
            self.run_remaining_schedule_now()
        elif run_action['mode'] == 'check_drift':
            self.check_watch_drift()
        elif added_names:
            targets = [n for n in added_names if n in self.schedule_names or any(
                (i.inventory_id or i.name) == n for i in self.watch_queue.items)]
            if targets:
                self.prescan_priors(targets)

    def _build_mode_c_tab(self, dialog, style_table, bold_font, filled=False):
        """模式 C 分頁：列出總表有「系統檢測完成日期」但還沒填寫完成（已外業待填）的橋，依總表工作表（鄉鎮）分類，
        與 scan／temp 資料夾的分類一致（{縣市政府}\\{總表名稱}\\{工作表}）；勾選後下載本期資料（沒有前期資料的一併下載前期）。
        filled=True 是模式 D：改列總表已填寫的橋，供重新下載，預設都不勾選。
        只讀網站，不送出任何資料。回傳 (分頁, 狀態)。"""
        tab = QWidget()
        lay = QVBoxLayout(tab)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(8)
        tip = QLabel('依橋梁總表「系統檢測完成日期」找出<b>已檢測上傳到系統、但總表還沒填寫完成</b>（已外業待填）的橋，'
                     '依總表工作表（鄉鎮）分類，下載的資料存到對應的 <code>scan／temp\\縣市政府\\總表\\工作表</code> 資料夾；'
                     '沒有前期資料的橋會一併下載前期。已下載過的橋預設不勾選。') if not filled else QLabel(
            '列出<b>總表已填寫完成</b>、網站也有本期檢測的橋，供重新下載本期資料（例如網站內容後來有修改）。'
            '預設都不勾選，請自行挑選；只讀取網站，不會改網站與總表。')
        tip.setText(tip.text() + '換另一份總表後按下載，程式同步的總表也會改用那一份。')
        tip.setWordWrap(True)
        tip.setStyleSheet('color:#475569; font-size:9pt;')
        lay.addWidget(tip)
        bar = SourceBar(ListSource.current(self), '讀取總表', always_refresh=True)
        theme.primary(bar.refresh_btn)
        lay.addWidget(bar)
        skip_exempt = exempt_check(self)
        info = QLabel('尚未讀取總表')
        info.setStyleSheet('color:#00549e; font-weight:bold;')
        top = QHBoxLayout()
        top.addWidget(info, 1)
        top.addWidget(skip_exempt)
        lay.addLayout(top)
        sheet_box = QComboBox()
        sheet_box.setMinimumWidth(180)
        folder_lbl = QLabel('')
        folder_lbl.setStyleSheet('color:#64748b; font-size:8.8pt;')
        folder_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        filt = QHBoxLayout()
        filt.addWidget(QLabel('總表工作表'))
        filt.addWidget(sheet_box)
        filt.addWidget(folder_lbl, 1)
        lay.addLayout(filt)
        table = QTableWidget(0, 7)
        table.setHorizontalHeaderLabels(('選取', '工作表（鄉鎮）', '序號', '橋梁名稱', '跨數', '系統檢測完成日期', '本機'))
        style_table(table)
        hh = table.horizontalHeader()
        for col, width in ((0, 48), (1, 110), (2, 56), (4, 64), (5, 128), (6, 80)):
            hh.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
            table.setColumnWidth(col, width)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        lay.addWidget(table, 1)
        run_btn = QPushButton('▶ 下載本期資料（0 座）')
        theme.send(run_btn)
        run_btn.setEnabled(False)
        all_btn, new_btn, none_btn = QPushButton('全選（此工作表）'), QPushButton('只選未下載'), QPushButton('全不選')
        row = QHBoxLayout()
        row.addWidget(run_btn)
        row.addStretch()
        for b in (all_btn, new_btn, none_btn):
            row.addWidget(b)
        lay.addLayout(row)
        state = {'entries': [], 'visible': [], 'checked': set(), 'sheets': [], 'run_btn': run_btn, 'catalog': None}

        def key(e):
            return (str(e.get('sheet') or ''), str(e.get('name') or ''), str(e.get('inventory_id') or ''))

        def downloaded_keys():
            """本機已下載：同總表（或舊版未分總表）、同橋名、同檢測日期的本期檔。"""
            book = bar.source.book()
            return {(str(i.get('bridge') or ''), str(i.get('date') or ''))
                    for i in saved_sessions(self.scan_dir, self.review_dir) if str(i.get('book') or '') in (book, '')}

        def folder_text(sheet):
            county = str(getattr(self, 'login_agency', '') or '') or '{縣市政府}'
            book = bar.source.book()
            parts = ['workspace\\temp', county] + ([book] if book else []) + [sheet or '{工作表}', 'now-brigdedata']
            return '存放：' + '\\'.join(parts)

        def update_count():
            n = len(state['checked'])
            run_btn.setText(f'▶ 下載本期資料（{n} 座）')
            run_btn.setEnabled(n > 0 and not self.busy)

        def rebuild():
            sel, book = sheet_box.currentData() or '', bar.source.book()
            folder_lbl.setText(folder_text(sel) if sel else ('存放：依各橋工作表分到 workspace\\temp\\縣市政府\\'
                                                            + (f'{book}\\' if book else '') + '{工作表}'))
            visible = [e for e in state['entries'] if not sel or e.get('sheet') == sel]
            state['visible'] = visible
            table.blockSignals(True)
            table.setRowCount(len(visible))
            for r, e in enumerate(visible):
                got = e.get('_downloaded')
                chk = QTableWidgetItem('')
                chk.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable)
                chk.setCheckState(Qt.CheckState.Checked if key(e) in state['checked'] else Qt.CheckState.Unchecked)
                cells = (e.get('township') or display_township(e.get('sheet', '')), str(e.get('serial') or ''),
                         e.get('name') or '', str(e.get('spans') or ''), str(e.get('inspect_date') or ''),
                         ('已下載' if got else '未下載') if not e.get('exempt') else f"⊘ {e.get('exempt_reason') or '異動'}")
                table.setItem(r, 0, chk)
                for c, text in enumerate(cells, 1):
                    item = QTableWidgetItem(text or '—')
                    if c != 3:
                        item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    if c == 1:
                        item.setToolTip(f"總表工作表：{e.get('sheet', '')}")
                    if c == 3:
                        item.setFont(bold_font)
                    if c == 6:
                        item.setForeground(QColor('#64748b' if got else '#b45309'))
                    table.setItem(r, c, item)
            table.blockSignals(False)
            update_count()

        def show_catalog(catalog, _switched=False):
            state['catalog'], book = catalog, bar.source.book()
            bridges = catalog.get('bridges') or []
            order = {s: i for i, s in enumerate(catalog.get('sheets') or [])}
            entries = [dict(e) for e in (field_filled_bridges if filled else field_pending_bridges)(bridges)]
            entries += [] if skip_exempt.isChecked() else [dict(e) for e in field_exempt_bridges(bridges)]
            entries.sort(key=lambda e: (order.get(e.get('sheet'), len(order)), str(e.get('inspect_date') or ''),
                                        str(e.get('serial') or '').zfill(6)))      # 依總表工作表順序，再依檢測日期
            have = downloaded_keys()
            for e in entries:
                e['_downloaded'] = (str(e.get('name') or ''), str(e.get('inspect_date') or '')) in have
            state['entries'] = entries
            state['checked'] = set() if filled else {key(e) for e in entries if not e['_downloaded'] and not e.get('exempt')}   # 異動橋不自動勾選
            sheets = list(dict.fromkeys(e.get('sheet') or '' for e in entries))
            state['sheets'] = sheets
            sheet_box.blockSignals(True)
            sheet_box.clear()
            sheet_box.addItem(f'全部工作表（{len(entries)} 座）', '')
            for sh in sheets:
                count = sum(1 for e in entries if e.get('sheet') == sh)
                todo = sum(1 for e in entries if e.get('sheet') == sh and not e['_downloaded'])
                sheet_box.addItem(f'{sh or "未分工作表"}（{count} 座，未下載 {todo}）', sh)
            sheet_box.blockSignals(False)
            dated = sum(1 for b in bridges if str(b.get('inspect_date') or '').strip())
            if not dated:
                info.setText('總表還沒有「系統檢測完成日期」：請先在工作進度按「更新最新檢測進度」')
            else:
                odd = sum(1 for e in entries if e.get('exempt'))
                info.setText(f'{book or "目前總表"}：{"總表已填寫" if filled else "已外業待填"} {len(entries) - odd} 座，分 {len(sheets)} 個工作表'
                             + (f'；另有異動橋 {odd} 座' if odd else '') + f'（總表有系統檢測完成日期 {dated} 座）')
                done = 0 if filled or entries else len(field_filled_bridges(bridges))
                if done:                                  # 全部填完：說明清單為什麼是空的
                    info.setText(f'{book or "目前總表"}：沒有待填的橋，{done} 座總表都已填寫；要重新下載請用「模式 D」')
            rebuild()

        def check(mode):
            for e in state['visible']:
                on = mode == 'all' or (mode == 'new' and not e.get('_downloaded') and not e.get('exempt'))
                (state['checked'].add if on else state['checked'].discard)(key(e))
            rebuild()

        def on_item(item):
            if item.column() != 0 or not (0 <= item.row() < len(state['visible'])):
                return
            k = key(state['visible'][item.row()])
            (state['checked'].add if item.checkState() == Qt.CheckState.Checked else state['checked'].discard)(k)
            update_count()

        def chosen():
            """勾選的橋（含其他工作表已勾選的），依總表工作表順序。"""
            return [{**{k: v for k, v in e.items() if not k.startswith('_')}, 'book': bar.source.book()} for e in state['entries']
                    if key(e) in state['checked']]

        def toggle_exempt(_on):
            if state['catalog'] is not None:
                before = set(state['checked'])
                show_catalog(state['catalog'])             # 原本勾選的橋維持不變
                state['checked'] = before & {key(e) for e in state['entries']}
                rebuild()

        def sync():
            """切到這一頁：勾選項跟其他頁一致；程式的總表在別頁換過時改用新的，清單要重新讀取。"""
            skip_exempt.setChecked(bool(self.layout_ratios().get(EXEMPT_KEY, True)))
            now = ListSource.current(self)
            if now.key() == bar.source.start:
                return
            bar.source = now
            bar.show_source()
            state.update(entries=[], checked=set(), sheets=[], catalog=None)
            sheet_box.clear()
            info.setText('總表已更換，請按「讀取總表」')
            rebuild()

        bar.loaded.connect(show_catalog)
        skip_exempt.toggled.connect(toggle_exempt)
        sheet_box.currentIndexChanged.connect(lambda *_: rebuild())
        all_btn.clicked.connect(lambda: check('all'))
        new_btn.clicked.connect(lambda: check('new'))
        none_btn.clicked.connect(lambda: check('none'))
        table.itemChanged.connect(on_item)
        state.update(chosen=chosen, load=bar.reload, bar=bar, skip_exempt=skip_exempt, sync=sync, commit=lambda: bar.source.commit(), table=table, info=info, sheet_box=sheet_box, folder=folder_lbl)
        return tab, state

