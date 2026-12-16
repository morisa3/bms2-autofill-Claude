"""劣化規則管理視窗的按鈕動作（雲端連線、同步、導入、匯出入連線、新增規則、總覽刷新）。

（由 rules_dialog_mixin.py 的 RulesDialogMixin.rules_dialog 拆出：內部函式搬成方法，原位置留同名轉接函式，行為不變。）
"""
import json
from datetime import datetime
from pathlib import Path
from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog, QMessageBox, QTableWidgetItem
from ..core.errors import FILE_ERRORS
from ..core.local_files import APP_DIR, KEYS_DIR, RULES_DIR, USER_DATA_DIR
from . import theme
from .ui_constants import run_bg


class RulesDialogActionsMixin:
    def _rules_dialog_save_cloud_cfg(self, *, cloud_auto, cloud_token, cloud_url):
        c = self.rules_cloud_config()
        c['url'] = cloud_url.text().strip()
        c['token'] = cloud_token.text().strip()
        c['auto'] = cloud_auto.isChecked()
        self.remember_setting('rules_cloud', c)
        return c

    def _rules_dialog_test_cloud(self, *, btn_open_cloud, cloud_progress, cloud_status, save_cloud_cfg):
        from ..core.rule_cloud import RulesCloudClient, RulesCloudError
        c = save_cloud_cfg()
        if not c['url']:
            cloud_status.setText('請先貼入 Apps Script 網頁應用程式網址。')
            cloud_status.setStyleSheet('color:#b91c1c; font-size:8.5pt;')
            return
        cloud_status.setText('⏳ 測試連線中…')
        cloud_status.setStyleSheet('color:#475569; font-size:8.5pt;')
        cloud_progress.start('☁ 正在連線 Google 規則管理表測試…')
        try:
            res = run_bg(RulesCloudClient(c['url'], c['token']).ping)
        except RulesCloudError as error:
            cloud_status.setText(f'連線失敗：{error}')
            cloud_status.setStyleSheet('color:#b91c1c; font-size:8.5pt;')
            return
        finally:
            cloud_progress.finish()
        if res.get('sheet_url'):
            c['sheet_url'] = res['sheet_url']
            self.remember_setting('rules_cloud', c)
            btn_open_cloud.setEnabled(True)
        from ..core.google_sync import script_version_warning
        warn = script_version_warning(res, 'RulesCode.gs')
        exp_part = f"｜「{res.get('expand_sheet', '既有規則擴建')}」{res.get('expand_count', 0)} 條" if 'expand_count' in res else ''
        mode_tag = (
            f"完整規則表：{res.get('master_sheet_count', res.get('sheet_count', 0))} 個主工作表｜"
            if res.get('has_full_rules')
            else '僅新規則管理表｜'
        )
        cloud_status.setText(
            f"✓ 連線成功：{res.get('title', 'Google 試算表')}（{mode_tag}"
            f"「{res.get('sheet', '新增規則清單')}」{res.get('count', 0)} 條{exp_part}）"
            + (f'\n⚠ {warn}' if warn else '')
        )
        cloud_status.setStyleSheet(('color:#b45309;' if warn else 'color:#1b5e20;') + ' font-weight:bold; font-size:8.5pt;')

    def _rules_dialog_sync_cloud_now(self, *, cloud_progress, cloud_status, dialog, refresh_overview, save_cloud_cfg):
        c = save_cloud_cfg()
        if not c['url']:
            cloud_status.setText('請先貼入 Apps Script 網頁應用程式網址。')
            cloud_status.setStyleSheet('color:#b91c1c; font-size:8.5pt;')
            return
        cloud_status.setText('⏳ 正在從 Google 試算表同步劣化規則並更新本機檔…')
        cloud_status.setStyleSheet('color:#475569; font-size:8.5pt;')
        cloud_progress.start('☁ 正在下載 Google 規則表並備份覆寫本機檔案…')
        try:
            ok, mode, msg = self.sync_cloud_full_rules(force=True, quiet=False)
        finally:
            cloud_progress.finish()
        if not ok:
            cloud_status.setText(f'同步失敗：{msg}')
            cloud_status.setStyleSheet('color:#b91c1c; font-size:8.5pt;')
            return
        refresh_overview()
        cloud_status.setText(f'✓ {msg}')
        cloud_status.setStyleSheet('color:#1b5e20; font-weight:bold; font-size:8.5pt;')
        self.log(f'規則表雲端同步：{msg}')
        toast_txt = '☁ 已同步雲端完整規則表並更新本機檔' if mode == 'full_synced' else f'☁ 已同步 {self.cloud_rules_count} 條雲端新規則'
        theme.show_toast(dialog, toast_txt)

    def _rules_dialog_push_local_to_existing_cloud(
        self,
        *,
        btn_open_cloud,
        cloud_progress,
        cloud_status,
        dialog,
        save_cloud_cfg,
    ):
        from ..core.rule_cloud import RulesCloudClient, RulesCloudError, read_local_rules_workbook_for_upload
        c = save_cloud_cfg()
        if not c['url']:
            cloud_status.setText('請先貼入原本的 Apps Script 網頁應用程式網址。')
            cloud_status.setStyleSheet('color:#b91c1c; font-size:8.5pt;')
            return
        if not self.rules_path or not Path(self.rules_path).is_file():
            QMessageBox.warning(dialog, '找不到本機規則表', '目前沒有可用的本機規則表檔案，請先選擇本機 v3.xlsx。')
            return
        client = RulesCloudClient(c['url'], c['token'])
        cloud_status.setText('⏳ 正在檢查原 Google 試算表與腳本版本…')
        cloud_status.setStyleSheet('color:#475569; font-size:8.5pt;')
        cloud_progress.start('☁ 正在連線檢查原 Google 試算表…')
        try:
            ping_res = run_bg(client.ping)
        except RulesCloudError as error:
            cloud_progress.finish()
            cloud_status.setText(f'連線失敗：{error}')
            cloud_status.setStyleSheet('color:#b91c1c; font-size:8.5pt;')
            return
        cloud_progress.finish()

        if ping_res.get('sheet_url'):
            c['sheet_url'] = ping_res['sheet_url']
            self.remember_setting('rules_cloud', c)
            btn_open_cloud.setEnabled(True)

        from ..core.google_sync import script_version_warning
        warn = script_version_warning(ping_res, 'RulesCode.gs')
        if warn:
            QMessageBox.warning(
                dialog,
                '請先更新原試算表的 RulesCode.gs（不需更換網址）',
                f'{warn}\n\n'
                '提醒：請用「管理部署作業 → 編輯（鉛筆）→ 版本選『新版本』→ 部署」，\n'
                '原網址與金鑰完全不變，其他未更新程式版本的同仁也能照常使用！',
            )
            return

        try:
            sheets_payload = read_local_rules_workbook_for_upload(self.rules_path)
        except FILE_ERRORS as error:
            QMessageBox.warning(dialog, '讀取本機規則表失敗', str(error))
            return

        target_title = ping_res.get('title') or '目前 Google 試算表'
        already_has = bool(ping_res.get('has_full_rules'))
        overwrite = False
        if already_has:
            box = QMessageBox(dialog)
            box.setWindowTitle('導入本機規則表到原雲端試算表')
            box.setIcon(QMessageBox.Icon.Question)
            box.setText(
                f'目標試算表：「{target_title}」\n'
                f'來源本機檔：{Path(self.rules_path).name}（共 {len(sheets_payload)} 個主工作表）\n\n'
                '此試算表已有部分或全部規則工作表。\n'
                '請選擇導入方式（原網址與「新增規則清單／既有規則擴建」資料皆完整保留不受影響）：'
            )
            btn_only_missing = box.addButton('只補建缺少的工作表（保留雲端既有）', QMessageBox.ButtonRole.AcceptRole)
            btn_overwrite = box.addButton('以本機規則覆寫同名工作表', QMessageBox.ButtonRole.DestructiveRole)
            btn_cancel = box.addButton('取消', QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(btn_only_missing)
            box.exec()
            clicked = box.clickedButton()
            if clicked is btn_cancel or clicked is None:
                return
            overwrite = (clicked is btn_overwrite)
        else:
            ans = QMessageBox.question(
                dialog,
                '導入本機規則表到原雲端試算表',
                f'即將把 {Path(self.rules_path).name} 的全部 {len(sheets_payload)} 個主工作表\n'
                f'直接導入原本的 Google 試算表「{target_title}」：\n\n'
                '• 試算表網址與金鑰完全不變，同事不需重新設定\n'
                '• 既有「新增規則清單」與「既有規則擴建」資料完全不動\n'
                '• 尚未更新程式版本的同仁仍可照常讀取／寫入新增規則\n\n'
                '確定開始導入？',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return

        total = len(sheets_payload)
        batch_size = 6
        created, updated, skipped = [], [], []
        cloud_progress.start(f'⬆ 正在導入規則工作表到原雲端（0 / {total}）…')
        try:
            for idx in range(0, total, batch_size):
                batch = sheets_payload[idx:idx + batch_size]
                sample_names = '、'.join(s['name'] for s in batch[:2])
                cloud_status.setText(f'⏳ 正在導入第 {idx + 1}～{min(idx + len(batch), total)} / {total} 個工作表（{sample_names}…）')
                cloud_progress.start(f'⬆ 正在導入規則工作表（{idx}/{total}）：{sample_names}…')
                res = run_bg(client.import_full_rules, batch, overwrite)
                created.extend(res.get('created') or ())
                updated.extend(res.get('updated') or ())
                skipped.extend(res.get('skipped') or ())
        except RulesCloudError as error:
            cloud_status.setText(f'導入中斷（已建立 {len(created)}、更新 {len(updated)}）：{error}')
            cloud_status.setStyleSheet('color:#b91c1c; font-size:8.5pt;')
            self.log(f'規則表導入雲端失敗：{error}')
            return
        finally:
            cloud_progress.finish()

        summary_parts = []
        if created:
            summary_parts.append(f'新增 {len(created)} 個工作表')
        if updated:
            summary_parts.append(f'更新 {len(updated)} 個工作表')
        if skipped:
            summary_parts.append(f'略過既有 {len(skipped)} 個')
        detail_txt = '、'.join(summary_parts) or '無須異動'
        msg = f'✓ 已導入「{target_title}」（{detail_txt}；原網址不變，新增規則清單／既有規則擴建完整保留）'
        cloud_status.setText(msg)
        cloud_status.setStyleSheet('color:#1b5e20; font-weight:bold; font-size:8.5pt;')
        self.log(f'規則表導入原雲端試算表：{msg}')
        theme.show_toast(dialog, f'⬆ 導入完成（{detail_txt}）')

    def _rules_dialog_generate_cloud_tpl(self, *, cloud_status, dialog):
        from ..core.rule_cloud import export_full_rules_upload_package, generate_rules_cloud_template
        has_local = bool(self.rules_path and Path(self.rules_path).is_file())
        default_name = '劣化說明與維修單價v3-雲端管理版.xlsx' if has_local else '橋梁劣化新規則管理表範本.xlsx'
        default_out = str(USER_DATA_DIR / default_name)
        title_txt = '另存雲端完整規則表（含全部分頁＋新增／擴建表）' if has_local else '另存 Google 雲端規則管理表範本'
        target, _ = QFileDialog.getSaveFileName(
            dialog, title_txt, default_out, 'Excel 活頁簿 (*.xlsx)'
        )
        if not target:
            return
        try:
            out_path = (
                export_full_rules_upload_package(self.rules_path, target)
                if has_local else generate_rules_cloud_template(target)
            )
        except FILE_ERRORS as error:
            QMessageBox.warning(dialog, '產生檔案失敗', str(error))
            return
        cloud_status.setText(
            f'✓ 已產生雲端完整規則表：{out_path.name}（上傳至 Google 雲端硬碟 → 另存為 Google 試算表 → 貼入 RulesCode.gs v6.7.0 部署即可）'
        )
        cloud_status.setStyleSheet('color:#00549e; font-weight:bold; font-size:8.5pt;')
        theme.show_toast(dialog, f'✓ 已產生：{out_path.name}')

    def _rules_dialog_open_cloud_sheet(self):
        url = str(self.rules_cloud_config().get('sheet_url') or '').strip()
        if url:
            QDesktopServices.openUrl(QUrl(url))

    def _rules_dialog_export_cloud_cfg(self, *, cloud_status, dialog, save_cloud_cfg):
        c = save_cloud_cfg()
        if not c.get('url'):
            QMessageBox.information(dialog, '匯出規則雲端連線', '請先填入 Apps Script 網址再匯出。')
            return
        keys_folder = Path(getattr(self, 'keys_dir', None) or KEYS_DIR)
        keys_folder.mkdir(parents=True, exist_ok=True)
        default_out = str(keys_folder / '規則管理表連線設定.json')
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
            from ..core.storage import atomic_write_json
            atomic_write_json(target, payload, indent=2, ensure_ascii=False)
        except OSError as error:
            QMessageBox.warning(dialog, '匯出失敗', str(error))
            return
        cloud_status.setText(f'✓ 已匯出連線設定：{Path(target).name}（放進 user_data\\keys\\ 下次開啟即自動讀取）')
        cloud_status.setStyleSheet('color:#00549e; font-size:8.5pt;')

    def _rules_dialog_import_cloud_cfg(
        self,
        *,
        btn_open_cloud,
        cloud_auto,
        cloud_status,
        cloud_token,
        cloud_url,
        dialog,
    ):
        keys_folder = Path(getattr(self, 'keys_dir', None) or KEYS_DIR)
        start_dir = keys_folder if keys_folder.is_dir() and any(keys_folder.glob('*.json')) else APP_DIR
        target, _ = QFileDialog.getOpenFileName(dialog, '匯入 Google 規則管理表連線設定', str(start_dir), 'JSON 設定檔 (*.json)')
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

    def _rules_dialog_on_comp_changed(self, text, *, comp_dets, f_det, f_sheet_lbl, sheet_map_preview):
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

    def _rules_dialog_on_pattern_or_unit_changed(self, *_, auto_sync_kw, f_any_kw, f_pattern, f_tpl, f_unit):
        from ..core.rule_add import remark_template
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

    def _rules_dialog_clear_form(
        self,
        *,
        auto_sync_kw,
        f_any_kw,
        f_exc_kw,
        f_method,
        f_note,
        f_pattern,
        f_price,
        f_req_kw,
        f_tpl,
    ):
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

    def _rules_dialog_submit_new_rule(
        self,
        *,
        add_status,
        clear_form,
        dialog,
        f_any_kw,
        f_comp,
        f_det,
        f_exc_kw,
        f_method,
        f_mode,
        f_note,
        f_pattern,
        f_price,
        f_req_kw,
        f_tpl,
        f_unit,
        refresh_overview,
    ):
        from ..core.rule_add import add_rules, remark_template, writable_rules_file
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
        except FILE_ERRORS as error:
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

    def _rules_dialog_refresh_overview(self, *, sheet_table, sum_lbl):
        from ..core.synonyms import read_tables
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
        cloud_cnt = int(getattr(self, 'cloud_rules_count', 0) or 0)
        local_cnt = max(0, len(self.rules) - cloud_cnt)
        cnt_html = (
            f'✓ 已讀取 {len(self.rules)} 條規則（本機 {local_cnt} 條 ＋ 雲端新規則 {cloud_cnt} 條）'
            if cloud_cnt else f'✓ 已讀取 {len(self.rules)} 條規則（{len(sheets)} 個工作表）'
        )
        last_sync = str(self.rules_cloud_config().get('last_sync_at') or '').strip()
        sync_part = f'　｜　<b>上次雲端同步</b>：{last_sync}' if last_sync else ''
        sum_lbl.setText(
            f'<b>本機規則備份檔</b>：{path}<br>'
            f'<b>修改時間</b>：{mtime}{sync_part}　｜　'
            f'<span style="color:#1b5e20;"><b>{cnt_html}</b></span>'
            f"　｜　樣態同義詞 {len(tables['patterns'])} 筆、位置代碼對照 {len(tables['locations'])} 筆"
        )
        sheet_table.setRowCount(len(sheets))
        for r, (sname, cnt) in enumerate(sheets.items()):
            it0 = QTableWidgetItem(sname)
            it1 = QTableWidgetItem(f'{cnt} 條')
            it1.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            sheet_table.setItem(r, 0, it0)
            sheet_table.setItem(r, 1, it1)

    def _rules_dialog_reload(self, path, *, refresh_overview):
        self.reload_rules_file(path)
        refresh_overview()

    def _rules_dialog_pick(self, *, dialog, reload):
        start = str(Path(self.rules_path).parent if self.rules_path else RULES_DIR)
        name, _ = QFileDialog.getOpenFileName(dialog, '選擇規則表', start, 'Excel 檔 (*.xlsx)')
        if name:
            reload(name)
            if self.rules:
                self.remember_setting('rules_path', name)
