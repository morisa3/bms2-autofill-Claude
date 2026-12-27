"""批次同步：已掃描的橋與核對完成檔同步到總表／Google 試算表，及核對完成檔離線檢視。

（由 list_batch_mixin.py 拆出；ListBatchMixin 繼承本類別，方法名稱與用法不變。）
"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QListWidget, QListWidgetItem, QMessageBox, QVBoxLayout
from ..core import batch_report, bridge_list
from ..core.google_sync import GoogleSyncError
from ..core.local_files import APP_DIR, BACKUP_DIR
from ..core.review import saved_sessions
from ..core.storage import discover_completed_outputs, read_completed_output, sources_from_completed
from .ui_constants import history_text


class BatchSyncMixin:
    def batch_sync_sessions(self, items=None, ask=True):
        """批次同步已掃描的橋：本機 Excel 逐座開啟並同步；Google 試算表模式改為讀取 now-output\\*-完成.json 離線批次同步。"""
        if self.list_is_google():
            return self.batch_sync_completed_to_google(items=items, ask=ask)
        path = self.list_ready(ask)
        if path is None:
            return {}
        sessions = saved_sessions(self.scan_dir, self.review_dir)
        if items is None:
            items = self.choose_sessions(sessions, '批次同步已掃描的橋', '勾選要同步到橋梁總表的橋：')
            if not items:
                return {}
        opened = next((i['path'] for i in sessions if (i['bridge'], i['date']) == (self.review.bridge, self.review.current_date)),
                      None)
        results = {}
        labels = batch_report.unique_labels([i['bridge'] for i in items], [i.get('township') or '' for i in items])
        done_count = failed_count = processed_count = 0
        self.stop_requested = False
        self._begin_batch_progress('批次同步已掃描的橋', len(items))
        for idx, (item, label) in enumerate(zip(items, labels), 1):
            if self.stop_requested:
                results[label] = '已停止'
                continue
            self._update_batch_progress(
                idx, len(items), bridge=item['bridge'], done=done_count, failed=failed_count,
                detail=f"目前同步：{item['bridge']}", completed=processed_count,
            )
            if self.prior_for_current(item['path']) is None:
                results[label] = '失敗：找不到前期掃描檔'
                failed_count += 1
                processed_count += 1
                self._update_batch_progress(
                    idx, len(items), bridge=item['bridge'], done=done_count, failed=failed_count,
                    detail=f"略過：{item['bridge']}（找不到前期掃描檔）", completed=processed_count,
                )
                continue
            self.load_saved(item['path'])
            ok = self.sync_bridge_list(ask=False)
            results[label] = '完成' if ok else '失敗（見紀錄）'
            if ok:
                done_count += 1
            else:
                failed_count += 1
            processed_count += 1
            self._update_batch_progress(
                idx, len(items), bridge=item['bridge'], done=done_count, failed=failed_count,
                detail=f"剛同步：{item['bridge']}（{results[label]}）", completed=processed_count,
            )
        if opened:
            self.load_saved(opened)                    # 回到原本開著的橋
        done = sum(v == '完成' for v in results.values())
        summary = f'批次同步：完成 {done}／{len(items)} 座'
        self._finish_batch_progress(summary, stopped=bool(self.stop_requested))
        self.log('批次同步：' + batch_report.log_text(results))
        if ask:
            QMessageBox.information(self, '橋梁總表', '批次同步：' + batch_report.body(results))
        return results

    def choose_sessions(self, sessions, title, text):
        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        listing = QListWidget()
        for item in sessions:
            row = QListWidgetItem(history_text(item))
            row.setFlags(row.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            row.setCheckState(Qt.CheckState.Unchecked)
            listing.addItem(row)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        everything = buttons.addButton('全選', QDialogButtonBox.ButtonRole.ActionRole)
        everything.clicked.connect(lambda: [listing.item(i).setCheckState(Qt.CheckState.Checked) for i in range(listing.count())])
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel(text))
        layout.addWidget(listing)
        layout.addWidget(buttons)
        dialog.resize(760, 420)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return []
        return [sessions[i] for i in range(listing.count()) if listing.item(i).checkState() == Qt.CheckState.Checked]

    def batch_sync_completed_to_google(self, items=None, ask=True):
        """Google 試算表離線批次同步：讀取 temp\\**\\now-output\\*-完成.json，不需登入 BMS2 即可一次同步多座橋。"""
        client = self.google_client()
        if client is None:
            if ask:
                QMessageBox.information(self, '批次同步完成檔到 Google', '尚未設定 Google 試算表連線，請先按「設定 Google 試算表連線…」。')
            return {}
        if items is None:
            found = discover_completed_outputs(self.temp_dir)
            if not found:
                if ask:
                    QMessageBox.information(
                        self, '批次同步完成檔到 Google',
                        '目前 temp\\...\\now-output 尚無已輸出的「*-完成.json」檔案。\n'
                        '（於 ⑤ 輸出比對 Excel 時會自動產生；也可從「其他功能 → 開啟核對完成檔…」匯入同事交付的完成檔）',
                    )
                return {}
            dlg = QDialog(self)
            dlg.setWindowTitle('批次同步完成檔（now-output）到 Google 試算表')
            listing = QListWidget()
            for it in found:
                label = (f"{it['bridge']}（ID {it['inventory_id'] or '—'}｜{it['township'] or '未分鄉鎮'}｜"
                         f"本期 {it['date'] or '—'}｜輸出於 {it['saved_at'] or '—'}）")
                row = QListWidgetItem(label)
                row.setFlags(row.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                row.setCheckState(Qt.CheckState.Checked)
                listing.addItem(row)
            buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
            buttons.button(QDialogButtonBox.StandardButton.Ok).setText('開始批次同步到 Google')
            buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('取消')
            all_btn = buttons.addButton('全選', QDialogButtonBox.ButtonRole.ActionRole)
            none_btn = buttons.addButton('全不選', QDialogButtonBox.ButtonRole.ActionRole)
            all_btn.clicked.connect(lambda: [listing.item(i).setCheckState(Qt.CheckState.Checked) for i in range(listing.count())])
            none_btn.clicked.connect(lambda: [listing.item(i).setCheckState(Qt.CheckState.Unchecked) for i in range(listing.count())])
            buttons.accepted.connect(dlg.accept)
            buttons.rejected.connect(dlg.reject)
            lay = QVBoxLayout(dlg)
            lay.addWidget(QLabel(f'共找到 {len(found)} 份核對完成檔（免登入 BMS2，可直接寫入 Google 試算表）：'))
            lay.addWidget(listing, 1)
            lay.addWidget(buttons)
            dlg.resize(680, 420)
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return {}
            items = [found[i] for i in range(listing.count()) if listing.item(i).checkState() == Qt.CheckState.Checked]
            if not items:
                return {}

        results = {}
        labels = batch_report.unique_labels([i['bridge'] for i in items], [i.get('township') or '' for i in items])
        done_count = failed_count = processed_count = 0
        self.stop_requested = False
        self._begin_batch_progress('批次同步完成檔到 Google', len(items))
        self.set_busy(True)
        try:
            for idx, (item, label) in enumerate(zip(items, labels), 1):
                if self.stop_requested:
                    results[label] = '已停止'
                    continue
                self.statusBar().showMessage(f"批次同步完成檔到 Google {idx}／{len(items)}：{item['bridge']}")
                self._update_batch_progress(
                    idx, len(items), bridge=item['bridge'], done=done_count, failed=failed_count,
                    detail=f"目前同步：{item['bridge']} → Google 試算表", completed=processed_count,
                )
                try:
                    data = item.get('data') or read_completed_output(item['path'])
                    sources = sources_from_completed(data, current_only=True)
                    report = client.sync_bridge(sources, sheet=item.get('township', ''))
                    results[label] = '完成'
                    done_count += 1
                    for line in report:
                        self.log(f'Google 批次同步：{line}')
                except (GoogleSyncError, OSError, ValueError) as error:
                    results[label] = f'失敗：{error}'
                    failed_count += 1
                    self.log(f"Google 批次同步失敗（{item['bridge']}）：{error}")
                processed_count += 1
                self._update_batch_progress(
                    idx, len(items), bridge=item['bridge'], done=done_count, failed=failed_count,
                    detail=f"剛同步：{item['bridge']}（{results[label]}）", completed=processed_count,
                )
        finally:
            self.set_busy(False)
        cache = self.__dict__.get('_cloud_stats_cache')
        if isinstance(cache, dict):
            cache.pop(client.url, None)
        done = sum(v == '完成' for v in results.values())
        summary = f'Google 批次同步完成檔：完成 {done}／{len(items)} 座'
        self._finish_batch_progress(summary, stopped=bool(self.stop_requested))
        self.log(summary)
        self.statusBar().showMessage(summary, 10000)
        if ask:
            QMessageBox.information(self, 'Google 批次同步', 'Google 批次同步完成檔：' + batch_report.body(results))
        return results

    def open_completed_output_dialog(self, path=None):
        """離線檢視／交接 now-output\\*-完成.json（免登入 BMS2 即可複審比對結果、下橋路徑、意見，並一鍵同步到 Google 或本機總表）。"""
        from PySide6.QtWidgets import QFileDialog, QPlainTextEdit
        if not path:
            start = str(self.temp_dir if self.temp_dir.exists() else APP_DIR)
            path, _ = QFileDialog.getOpenFileName(self, '開啟核對完成整合檔（now-output）', start, '完成整合檔 (*-完成.json);;JSON 檔 (*.json)')
            if not path:
                return None
        try:
            data = read_completed_output(path)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, '開啟核對完成檔', f'無法讀取檔案：{error}')
            return None
        bridge = str(data.get('bridge') or '').strip()
        inv = str(data.get('inventory_id') or '').strip()
        acc = data.get('access') or {}
        comp = data.get('comparison') or []
        custom = (data.get('custom_fields') or {}).get('values') or {}
        lines = [
            f"橋梁名稱：{bridge}（二代系統ID：{inv or '—'}）",
            f"縣市／鄉鎮：{data.get('county') or '—'} ／ {data.get('township') or '—'}",
            f"檢測日期：前期 {data.get('prior_date') or '—'} → 本期 {data.get('current_date') or '—'}",
            f"輸出模式：{data.get('mode') or 'normal'}｜產出時間：{data.get('exported_at') or '—'}",
            f"比對筆數：共 {len(comp)} 筆",
            '',
            '【下橋路徑與輔助設備】',
            f"下橋路徑：{acc.get('access_path') or '（未填）'}",
            f"輔助設備：{acc.get('access_aux') or '（未填）'}",
            f"特殊情形備註：{acc.get('special_note') or '（無）'}",
        ]
        if custom:
            lines.append('')
            lines.append('【自訂欄位】')
            for k, v in custom.items():
                lines.append(f'・{k}：{v}')
        opinion_txt = str(((data.get('header') or {}).get('current') or {}).get('檢測員意見') or '').strip()
        if opinion_txt:
            lines.append('')
            lines.append('【本期檢測員意見】')
            lines.append(opinion_txt)
        lines.append('')
        lines.append('【比對明細預覽】')
        for r in comp[:40]:
            cur = r.get('current') or {}
            pri = r.get('prior') or {}
            lines.append(f"・[{r.get('final_kind') or r.get('auto_kind')}] {r.get('component')} {r.get('code') or ''}："
                         f"{cur.get('remark') or pri.get('remark') or '—'}")
        if len(comp) > 40:
            lines.append(f'…其餘 {len(comp) - 40} 筆')

        dlg = QDialog(self)
        dlg.setWindowTitle(f'核對完成檔離線檢視 — {bridge}')
        view = QPlainTextEdit('\n'.join(lines))
        view.setReadOnly(True)
        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        btns.button(QDialogButtonBox.StandardButton.Close).setText('關閉')
        sync_btn = btns.addButton('同步此完成檔到總表', QDialogButtonBox.ButtonRole.ActionRole)
        sync_btn.setEnabled(bool(self.google_client()) if self.list_is_google() else bool(self.list_path() and self.list_path().is_file()))

        def do_sync():
            try:
                sources = sources_from_completed(data, current_only=self.list_is_google())
                if self.list_is_google():
                    report = self.google_client().sync_bridge(sources, sheet=str(data.get('township') or ''))
                else:
                    report = bridge_list.write(self.list_path(), sources, BACKUP_DIR)
            except (GoogleSyncError, bridge_list.ListError, OSError, ValueError) as err:
                QMessageBox.warning(dlg, '同步失敗', str(err))
                return
            self.show_list_report(report, True)

        sync_btn.clicked.connect(do_sync)
        btns.rejected.connect(dlg.reject)
        lay = QVBoxLayout(dlg)
        lay.addWidget(view, 1)
        lay.addWidget(btns)
        dlg.resize(740, 520)
        dlg.exec()
        return data

