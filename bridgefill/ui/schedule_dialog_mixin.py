"""總表／排程掃描視窗（模式 A 立即掃描、模式 B 監看輪詢、模式 C 已完成橋梁下載）。

（由 schedule_mixin.py 拆出；ScheduleMixin 繼承本類別，方法名稱與用法不變。）
"""
from datetime import time as dt_time
from pathlib import Path
from PySide6.QtCore import QDateTime, QTime, Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QMessageBox, QPushButton, QSpinBox, QTableWidget, QTableWidgetItem, QTabWidget, QTimeEdit, QVBoxLayout,
    QWidget,
)
from ..core.errors import FILE_ERRORS
from ..core.review import saved_sessions
from ..core.scheduler import (
    STATUS_AMBIGUOUS, STATUS_DONE, STATUS_DRIFT, STATUS_FAILED, STATUS_ICON, STATUS_LABEL, STATUS_SCANNING,
    STATUS_STABILIZING, STATUS_WAITING, display_township, field_pending_bridges,
)
from ..site.scan import inventory_id
from . import theme
from .ui_constants import is_bridge_id, split_names


class ScheduleDialogMixin:
    def schedule_dialog(self, initial_tab=0):
        """總表選橋與排程掃描（v4.6 合併視窗）：
        - 模式 A：依橋梁總表立即掃描（從 Excel／Google 總表勾選橋梁，帶入鄉鎮與二代系統ID防同名誤判，一鍵依序掃描）
        - 模式 B：監看時段自動輪詢（原模式 A：出外檢開啟時段輪詢＋上傳穩定緩衝＋立即掃描剩餘排程）
        - 模式 C：已完成本期檢測橋梁下載（總表有「系統檢測完成日期」但尚未填寫的橋；沒有前期一併下載前期）
        原舊模式 B（單次定時掃描）已移除。"""
        dialog = QDialog(self)
        dialog.setWindowTitle('總表選橋與排程掃描')

        mode_tabs = QTabWidget()
        bold_font = QFont()
        bold_font.setBold(True)

        def style_table(tbl):
            tbl.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
            tbl.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
            tbl.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
            tbl.setAlternatingRowColors(True)
            tbl.setShowGrid(False)
            tbl.verticalHeader().setVisible(False)
            tbl.verticalHeader().setDefaultSectionSize(32)
            tbl.horizontalHeader().setStretchLastSection(False)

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

        mode_tabs.addTab(tab_a, '模式 A：依橋梁總表立即掃描')
        mode_tabs.addTab(tab_b, '模式 B：監看時段自動輪詢')
        mode_tabs.addTab(tab_c, '模式 C：已完成本期檢測橋梁下載')
        mode_tabs.setCurrentIndex(initial_tab if initial_tab in (1, 2) else 0)

        added_names = []
        run_action = {'mode': None, 'entries': []}

        def trigger_scan_c():
            chosen = c_state['chosen']()
            if not chosen:
                return
            run_action['mode'] = 'batch_c'
            run_action['entries'] = chosen
            dialog.accept()

        c_state['run_btn'].clicked.connect(trigger_scan_c)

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
            s = str(raw_spans or '').strip()
            return f'{s} 跨' if s.isdigit() else (s or '—')

        def refresh_a():
            self._schedule_mode_a_entries = list(immediate_entries)
            list_a.setRowCount(len(immediate_entries))
            for r, entry in enumerate(immediate_entries):
                town = entry.get('township') or display_township(entry.get('sheet', ''))
                town_it = QTableWidgetItem(town or '手動輸入')
                town_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if not town:
                    town_it.setForeground(QColor('#94a3b8'))

                serial_raw = str(entry.get('serial') or '').strip()
                serial_it = QTableWidgetItem(serial_raw or '—')
                serial_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if not serial_raw:
                    serial_it.setForeground(QColor('#94a3b8'))

                name_it = QTableWidgetItem(entry.get('name') or entry.get('inventory_id') or '—')
                name_it.setFont(bold_font)

                spans_raw = str(entry.get('spans') or '').strip()
                spans_it = QTableWidgetItem(fmt_spans(spans_raw))
                spans_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if not spans_raw:
                    spans_it.setForeground(QColor('#94a3b8'))

                inv = str(entry.get('inventory_id') or '').strip()
                id_it = QTableWidgetItem(inv or '無 ID')
                id_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if not inv:
                    id_it.setForeground(QColor('#94a3b8'))

                done = bool(entry.get('done'))
                st_it = QTableWidgetItem('✓ 已完成' if done else '待掃描')
                st_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                st_it.setForeground(QColor('#1b5e20') if done else QColor('#00549e'))

                list_a.setItem(r, 0, town_it)
                list_a.setItem(r, 1, serial_it)
                list_a.setItem(r, 2, name_it)
                list_a.setItem(r, 3, spans_it)
                list_a.setItem(r, 4, id_it)
                list_a.setItem(r, 5, st_it)

            n = len(immediate_entries)
            towns_seen = list(dict.fromkeys(
                (e.get('township') or display_township(e.get('sheet', '')))
                for e in immediate_entries if (e.get('township') or e.get('sheet'))
            ))
            town_info = f"（{'、'.join(towns_seen[:3])}{'…' if len(towns_seen) > 3 else ''}）" if towns_seen else ''
            count_a_lbl.setText(f'已選擇 {n} 座{town_info}' if n else '尚未選擇橋梁')
            scan_a_btn.setText(f'▶ 立即依序掃描（{n} 座）')
            scan_a_btn.setEnabled(n > 0)
            to_watch_btn.setEnabled(n > 0)
            remove_a_btn.setEnabled(n > 0)
            clear_a_btn.setEnabled(n > 0)

        def refresh_b():
            items = self.watch_queue.items
            watch_list.setRowCount(len(items))
            for r, item in enumerate(items):
                icon = STATUS_ICON.get(item.status, '•')
                label = STATUS_LABEL.get(item.status, item.status)
                st_it = QTableWidgetItem(f'{icon} {label}')
                st_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                st_it.setFont(bold_font)
                st_it.setForeground(QColor(status_colors.get(item.status, '#334155')))

                town = display_township(item.sheet)
                town_it = QTableWidgetItem(town or '手動輸入')
                town_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if not town:
                    town_it.setForeground(QColor('#94a3b8'))

                name_it = QTableWidgetItem(item.name or item.inventory_id or '—')
                name_it.setFont(bold_font)

                spans_raw = str(getattr(item, 'spans', '') or '').strip()
                spans_it = QTableWidgetItem(fmt_spans(spans_raw))
                spans_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if not spans_raw:
                    spans_it.setForeground(QColor('#94a3b8'))

                inv = str(item.inventory_id or '').strip()
                id_it = QTableWidgetItem(inv or '無 ID')
                id_it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if not inv:
                    id_it.setForeground(QColor('#94a3b8'))

                msg = str(item.message or '').strip()
                if msg == label:
                    msg = ''
                msg_it = QTableWidgetItem(msg or '—')
                msg_it.setForeground(QColor('#475569'))

                watch_list.setItem(r, 0, st_it)
                watch_list.setItem(r, 1, town_it)
                watch_list.setItem(r, 2, name_it)
                watch_list.setItem(r, 3, spans_it)
                watch_list.setItem(r, 4, id_it)
                watch_list.setItem(r, 5, msg_it)

            watch_summary.setText(self.watch_queue.status_summary() or '尚未加入監看橋梁')
            has_any = bool(self.schedules or self.watch_queue.items)
            remove_b.setEnabled(has_any)
            clear_b.setEnabled(has_any)
            run_now.setEnabled(bool(self.schedules or self.watch_queue.pending_items()))
            drift_btn.setEnabled(any(i.status == STATUS_DONE for i in self.watch_queue.items))
            retry_failed_b.setEnabled(any(i.status == STATUS_FAILED for i in self.watch_queue.items))

        def apply_watch_settings():
            st, et = start_edit.time(), end_edit.time()
            self.watch_queue.start_time = dt_time(st.hour(), st.minute())
            self.watch_queue.end_time = dt_time(et.hour(), et.minute())
            self.watch_queue.interval_minutes = interval_spin.value()
            self.watch_queue.stabilize_minutes = stabilize_spin.value() if stabilize_chk.isChecked() else 0
            self.watch_queue.enabled = watch_enable.isChecked()
            self.schedule_alive = alive.isChecked()
            if self.watch_queue.enabled and self.watch_queue.pending_items():
                self.last_alive = self.last_alive or QDateTime.currentDateTime()
                self.schedule_timer.start(30 * 1000)
            self.update_schedule_label()

        def merge_entries(target_list, new_entries):
            existing = {(e.get('sheet', ''), e.get('name', ''), e.get('inventory_id', '')) for e in target_list}
            for e in new_entries:
                key = (e.get('sheet', ''), e.get('name', ''), e.get('inventory_id', ''))
                if key not in existing:
                    existing.add(key)
                    target_list.append(dict(e))

        def pick_for_a():
            picked = self.pick_from_bridge_list(dialog)
            if not picked:
                return
            merge_entries(immediate_entries, picked)
            refresh_a()

        def add_manual_for_a():
            wanted = split_names(manual_a.text())
            if not wanted:
                return
            entries = [{'name': '' if is_bridge_id(w) else w,
                        'inventory_id': w if is_bridge_id(w) else '',
                        'sheet': '', 'done': False} for w in wanted]
            merge_entries(immediate_entries, entries)
            manual_a.clear()
            refresh_a()

        def remove_selected_a():
            rows = sorted({idx.row() for idx in list_a.selectionModel().selectedRows()}, reverse=True)
            if not rows and list_a.currentRow() >= 0:
                rows = [list_a.currentRow()]
            for row in rows:
                if 0 <= row < len(immediate_entries):
                    immediate_entries.pop(row)
            refresh_a()

        def move_a_to_watch():
            if not immediate_entries:
                return
            watch_enable.setChecked(True)
            new_items = self.watch_queue.add_items(immediate_entries)
            apply_watch_settings()
            for it in new_items:
                token = it.inventory_id or it.name
                if token and token not in added_names:
                    added_names.append(token)
            self.log(f"已轉入監看佇列 {len(new_items)} 座：{'、'.join(i.name for i in new_items)}")
            immediate_entries.clear()
            refresh_a()
            refresh_b()
            mode_tabs.setCurrentIndex(1)

        def trigger_scan_a():
            if not immediate_entries:
                return
            run_action['mode'] = 'batch_a'
            run_action['entries'] = list(immediate_entries)
            dialog.accept()

        def pick_and_add_b():
            picked = self.pick_from_bridge_list(dialog)
            if not picked:
                return
            watch_enable.setChecked(True)
            new_items = self.watch_queue.add_items(picked)
            apply_watch_settings()
            for it in new_items:
                token = it.inventory_id or it.name
                if token and token not in added_names:
                    added_names.append(token)
            self.log(f"已從橋梁總表加入監看佇列 {len(new_items)} 座：{'、'.join(i.name for i in new_items)}")
            refresh_b()

        def add_watch_manual_b():
            wanted = split_names(names_b.text())
            if not wanted:
                return
            watch_enable.setChecked(True)
            entries = [{'name': '' if is_bridge_id(w) else w, 'inventory_id': w if is_bridge_id(w) else ''} for w in wanted]
            self.watch_queue.add_items(entries)
            apply_watch_settings()
            added_names.extend(w for w in wanted if w not in added_names)
            names_b.clear()
            refresh_b()

        def remove_selected_b():
            rows = sorted({idx.row() for idx in watch_list.selectionModel().selectedRows()}, reverse=True)
            if not rows and watch_list.currentRow() >= 0:
                rows = [watch_list.currentRow()]
            for wrow in rows:
                if 0 <= wrow < len(self.watch_queue.items):
                    removed = self.watch_queue.remove_at(wrow)
                    if removed:
                        self.log(f'已從監看佇列移除：{removed.name}')
            self.update_schedule_label()
            refresh_b()

        def trigger_now_b():
            apply_watch_settings()
            run_action['mode'] = 'watch_now'
            dialog.accept()

        def trigger_drift_b():
            apply_watch_settings()
            run_action['mode'] = 'check_drift'
            dialog.accept()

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
            cnt = self.watch_queue.retry_failed()
            if cnt:
                self.log(f'監看掃描：已將 {cnt} 座失敗項目重新排回監看佇列')
                apply_watch_settings()
                run_action['mode'] = 'watch_now'
                dialog.accept()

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
        elif run_action['mode'] == 'watch_now':
            self.run_remaining_schedule_now()
        elif run_action['mode'] == 'check_drift':
            self.check_watch_drift()
        elif added_names:
            targets = [n for n in added_names if n in self.schedule_names or any(
                (i.inventory_id or i.name) == n for i in self.watch_queue.items)]
            if targets:
                self.prescan_priors(targets)

    def _catalog_for_mode_c(self, parent):
        """模式 C 讀總表目錄（本機 Excel 或 Google 試算表，與「從橋梁總表勾選橋梁」同一來源）；讀不到回傳 None 並說明。"""
        use_cloud = getattr(self, 'list_mode_google', None) is not None and self.list_mode_google.isChecked()
        client = self.google_client() if use_cloud else None
        local_path = None if use_cloud else self.list_path()
        if (use_cloud and client is None) or (not use_cloud and (not local_path or not Path(local_path).is_file())):
            QMessageBox.information(parent, '模式 C', '請先到「工作進度溫度計」設定橋梁總表（本機 Excel 或 Google 試算表）。')
            return None
        try:
            return self._read_bridge_catalog(use_cloud, client, local_path, force_refresh=True, parent=parent)
        except PermissionError:
            QMessageBox.warning(parent, '模式 C', '總表檔正在 Excel 中開啟，請先關閉後再讀取。')
        except FILE_ERRORS as error:
            QMessageBox.warning(parent, '模式 C', f'無法讀取橋梁總表：{error}')
        return None

    def _build_mode_c_tab(self, dialog, style_table, bold_font):
        """模式 C 分頁：列出總表有「系統檢測完成日期」但還沒填寫完成（已外業待填）的橋，依總表工作表（鄉鎮）分類，
        與 scan／temp 資料夾的分類一致（{縣市政府}\\{總表名稱}\\{工作表}）；勾選後下載本期資料（沒有前期資料的一併下載前期）。
        只讀網站，不送出任何資料。回傳 (分頁, 狀態)。"""
        tab = QWidget()
        lay = QVBoxLayout(tab)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(8)
        tip = QLabel('依橋梁總表「系統檢測完成日期」找出<b>已檢測上傳到系統、但總表還沒填寫完成</b>（已外業待填）的橋，'
                     '依總表工作表（鄉鎮）分類，下載的資料存到對應的 <code>scan／temp\\縣市政府\\總表\\工作表</code> 資料夾；'
                     '沒有前期資料的橋會一併下載前期。已下載過的橋預設不勾選。')
        tip.setWordWrap(True)
        tip.setStyleSheet('color:#475569; font-size:9pt;')
        lay.addWidget(tip)
        load_btn = QPushButton('讀取總表（系統檢測完成日期）')
        theme.primary(load_btn)
        info = QLabel('尚未讀取總表')
        info.setStyleSheet('color:#00549e; font-weight:bold;')
        top = QHBoxLayout()
        top.addWidget(load_btn)
        top.addWidget(info, 1)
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
        state = {'entries': [], 'visible': [], 'checked': set(), 'sheets': [], 'run_btn': run_btn}
        book = self.list_book_name() if hasattr(self, 'list_book_name') else ''

        def key(e):
            return (str(e.get('sheet') or ''), str(e.get('name') or ''), str(e.get('inventory_id') or ''))

        def downloaded_keys():
            """本機已下載：同總表（或舊版未分總表）、同橋名、同檢測日期的本期檔。"""
            return {(str(i.get('bridge') or ''), str(i.get('date') or ''))
                    for i in saved_sessions(self.scan_dir, self.review_dir) if str(i.get('book') or '') in (book, '')}

        def folder_text(sheet):
            county = str(getattr(self, 'login_agency', '') or '') or '{縣市政府}'
            parts = ['workspace\\temp', county] + ([book] if book else []) + [sheet or '{工作表}', 'now-brigdedata']
            return '存放：' + '\\'.join(parts)

        def update_count():
            n = len(state['checked'])
            run_btn.setText(f'▶ 下載本期資料（{n} 座）')
            run_btn.setEnabled(n > 0 and not self.busy)

        def rebuild():
            sel = sheet_box.currentData() or ''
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
                         '已下載' if got else '未下載')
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

        def load():
            catalog = self._catalog_for_mode_c(dialog)
            if catalog is None:
                return
            bridges = catalog.get('bridges') or []
            order = {s: i for i, s in enumerate(catalog.get('sheets') or [])}
            entries = [dict(e) for e in field_pending_bridges(bridges)]
            entries.sort(key=lambda e: (order.get(e.get('sheet'), len(order)), str(e.get('inspect_date') or ''),
                                        str(e.get('serial') or '').zfill(6)))      # 依總表工作表順序，再依檢測日期
            have = downloaded_keys()
            for e in entries:
                e['_downloaded'] = (str(e.get('name') or ''), str(e.get('inspect_date') or '')) in have
            state['entries'] = entries
            state['checked'] = {key(e) for e in entries if not e['_downloaded']}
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
                info.setText('總表還沒有「系統檢測完成日期」：請先在工作進度溫度計按「掃描網站檢測日期並更新總表」')
            else:
                info.setText(f'{book or "目前總表"}：已外業待填 {len(entries)} 座，分 {len(sheets)} 個工作表'
                             f'（總表有系統檢測完成日期 {dated} 座）')
            rebuild()

        def check(mode):
            for e in state['visible']:
                on = mode == 'all' or (mode == 'new' and not e.get('_downloaded'))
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
            return [{k: v for k, v in e.items() if not k.startswith('_')} for e in state['entries']
                    if key(e) in state['checked']]

        load_btn.clicked.connect(load)
        sheet_box.currentIndexChanged.connect(lambda *_: rebuild())
        all_btn.clicked.connect(lambda: check('all'))
        new_btn.clicked.connect(lambda: check('new'))
        none_btn.clicked.connect(lambda: check('none'))
        table.itemChanged.connect(on_item)
        state.update(chosen=chosen, load=load, table=table, info=info, sheet_box=sheet_box, folder=folder_lbl)
        return tab, state

