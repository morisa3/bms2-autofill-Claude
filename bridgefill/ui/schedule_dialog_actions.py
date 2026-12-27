"""總表選橋掃描視窗的動作（篩選、勾選、排程、開始掃描）。

（由 schedule_dialog_mixin.py 的 ScheduleDialogMixin.schedule_dialog 拆出：內部函式搬成方法，原位置留同名轉接函式，行為不變。）
"""
from datetime import time as dt_time
from PySide6.QtCore import QDateTime, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QTableWidget, QTableWidgetItem
from ..core.scheduler import STATUS_DONE, STATUS_FAILED, STATUS_ICON, STATUS_LABEL, display_township
from .ui_constants import is_bridge_id, split_names


class ScheduleDialogActionsMixin:
    def _schedule_dialog_style_table(self, tbl):
        tbl.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        tbl.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        tbl.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        tbl.setAlternatingRowColors(True)
        tbl.setShowGrid(False)
        tbl.verticalHeader().setVisible(False)
        tbl.verticalHeader().setDefaultSectionSize(32)
        tbl.horizontalHeader().setStretchLastSection(False)

    def _schedule_dialog_trigger_scan_c(self, *, c_state, dialog, run_action):
        chosen = c_state['chosen']()
        if not chosen:
            return
        c_state['commit']()                                # 下載的資料要存到選到的這份總表
        run_action['mode'] = 'batch_c'
        run_action['entries'] = chosen
        dialog.accept()

    def _schedule_dialog_fmt_spans(self, raw_spans):
        s = str(raw_spans or '').strip()
        return f'{s} 跨' if s.isdigit() else (s or '—')

    def _schedule_dialog_refresh_a(
        self,
        *,
        bold_font,
        clear_a_btn,
        count_a_lbl,
        fmt_spans,
        immediate_entries,
        list_a,
        remove_a_btn,
        scan_a_btn,
        to_watch_btn,
    ):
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

    def _schedule_dialog_refresh_b(
        self,
        *,
        bold_font,
        clear_b,
        drift_btn,
        fmt_spans,
        remove_b,
        retry_failed_b,
        run_now,
        status_colors,
        watch_list,
        watch_summary,
    ):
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

    def _schedule_dialog_apply_watch_settings(
        self,
        *,
        alive,
        end_edit,
        interval_spin,
        stabilize_chk,
        stabilize_spin,
        start_edit,
        watch_enable,
    ):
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

    def _schedule_dialog_merge_entries(self, target_list, new_entries):
        existing = {(e.get('sheet', ''), e.get('name', ''), e.get('inventory_id', '')) for e in target_list}
        for e in new_entries:
            key = (e.get('sheet', ''), e.get('name', ''), e.get('inventory_id', ''))
            if key not in existing:
                existing.add(key)
                target_list.append(dict(e))

    def _schedule_dialog_pick_for_a(self, *, dialog, immediate_entries, merge_entries, refresh_a):
        picked = self.pick_from_bridge_list(dialog)
        if not picked:
            return
        merge_entries(immediate_entries, picked)
        refresh_a()

    def _schedule_dialog_add_manual_for_a(self, *, immediate_entries, manual_a, merge_entries, refresh_a):
        wanted = split_names(manual_a.text())
        if not wanted:
            return
        entries = [{'name': '' if is_bridge_id(w) else w,
                    'inventory_id': w if is_bridge_id(w) else '',
                    'sheet': '', 'done': False} for w in wanted]
        merge_entries(immediate_entries, entries)
        manual_a.clear()
        refresh_a()

    def _schedule_dialog_remove_selected_a(self, *, immediate_entries, list_a, refresh_a):
        rows = sorted({idx.row() for idx in list_a.selectionModel().selectedRows()}, reverse=True)
        if not rows and list_a.currentRow() >= 0:
            rows = [list_a.currentRow()]
        for row in rows:
            if 0 <= row < len(immediate_entries):
                immediate_entries.pop(row)
        refresh_a()

    def _schedule_dialog_move_a_to_watch(
        self,
        *,
        added_names,
        apply_watch_settings,
        immediate_entries,
        mode_tabs,
        refresh_a,
        refresh_b,
        watch_enable,
    ):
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

    def _schedule_dialog_trigger_scan_a(self, *, dialog, immediate_entries, run_action):
        if not immediate_entries:
            return
        run_action['mode'] = 'batch_a'
        run_action['entries'] = list(immediate_entries)
        dialog.accept()

    def _schedule_dialog_pick_and_add_b(self, *, added_names, apply_watch_settings, dialog, refresh_b, watch_enable):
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

    def _schedule_dialog_add_watch_manual_b(
        self,
        *,
        added_names,
        apply_watch_settings,
        names_b,
        refresh_b,
        watch_enable,
    ):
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

    def _schedule_dialog_remove_selected_b(self, *, refresh_b, watch_list):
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

    def _schedule_dialog_trigger_now_b(self, *, apply_watch_settings, dialog, run_action):
        apply_watch_settings()
        run_action['mode'] = 'watch_now'
        dialog.accept()

    def _schedule_dialog_trigger_drift_b(self, *, apply_watch_settings, dialog, run_action):
        apply_watch_settings()
        run_action['mode'] = 'check_drift'
        dialog.accept()

    def _schedule_dialog_trigger_retry_failed_b(self, *, apply_watch_settings, dialog, run_action):
        cnt = self.watch_queue.retry_failed()
        if cnt:
            self.log(f'監看掃描：已將 {cnt} 座失敗項目重新排回監看佇列')
            apply_watch_settings()
            run_action['mode'] = 'watch_now'
            dialog.accept()
