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
from . import credentials, theme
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
            res = run_bg(RulesCloudClient(c['url'], c['token'], admin_token=self.rules_admin()).ping)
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
            + (f'\n正式規則第 {res["rules_rev"]} 版｜{self._rules_role_text(res)}' if 'rules_rev' in res else '')
            + (f'\n⚠ {warn}' if warn else '')
        )
        cloud_status.setStyleSheet(('color:#b45309;' if warn else 'color:#1b5e20;') + ' font-weight:bold; font-size:8.5pt;')

    def _rules_role_text(self, ping):
        if not self.rules_admin():
            return '一般使用者：正式規則鎖定，可新增劣化'
        return '管理員：可發佈正式規則' if ping.get('is_admin') else '⚠ 管理員金鑰不正確，或 Apps Script 還沒設定 ADMIN_TOKEN'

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
        if ok and mode == 'kept' and QMessageBox.question(
                dialog, '本機規則表沒有被覆蓋', f'{msg}。\n\n要改用雲端的正式規則取代本機嗎？本機檔會先備份到 user_data\\backup。',
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            cloud_progress.start('☁ 正在下載雲端正式規則並備份本機檔…')
            try:
                ok, mode, msg = self.sync_cloud_full_rules(force=True, quiet=False, replace=True)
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
        toast_txt = {'full_synced': '☁ 已更新為雲端正式規則', 'same': '✓ 本機規則表已是最新', 'kept': '已保留本機規則表'}.get(mode) or f'☁ 已同步 {self.cloud_rules_count} 條雲端新規則'
        theme.show_toast(dialog, toast_txt)

    def _rules_dialog_save_admin(self, *, admin_token, btn_push_cloud, apply_lock):
        """管理員金鑰另外存（Windows 認證管理員），不會寫進連線設定檔。"""
        token = admin_token.text().strip()
        if token != self.rules_admin():
            if not token:
                credentials.forget_token('rules_admin')
            self.remember_setting('rules_admin', {'token': token})
        btn_push_cloud.setVisible(bool(token))
        apply_lock()

    def _rules_dialog_push_local_to_existing_cloud(self, *, btn_open_cloud, cloud_progress, cloud_status, dialog, save_cloud_cfg):
        """管理員把本機規則表發佈成雲端正式版；發佈前檢查內容，雲端較新時再確認一次。"""
        from ..core import rule_sync
        from ..core.google_sync import script_version_warning
        from ..core.rule_cloud import RulesCloudError

        def show(text, color):
            cloud_status.setText(text)
            cloud_status.setStyleSheet(f'color:{color}; font-weight:bold; font-size:8.5pt;')

        save_cloud_cfg()
        client = self.rules_cloud_client()
        if client is None:
            show('請先貼入 Apps Script 網頁應用程式網址。', '#b91c1c')
            return
        if not self.rules_path or not Path(self.rules_path).is_file():
            QMessageBox.warning(dialog, '找不到本機規則表', '目前沒有可用的本機規則表檔案，請先選擇本機 v3.xlsx。')
            return
        path = Path(self.rules_path)
        cloud_progress.start('☁ 正在檢查雲端版本與權限…')
        try:
            ping = run_bg(client.ping)
        except RulesCloudError as error:
            show(f'連線失敗：{error}', '#b91c1c')
            return
        finally:
            cloud_progress.finish()
        warn = script_version_warning(ping, 'RulesCode.gs')
        if warn:
            QMessageBox.warning(dialog, '請先更新 RulesCode.gs', f'{warn}\n\n原網址不變，同事不必重新設定。')
            return
        if not ping.get('is_admin'):
            text = '管理員金鑰不正確。' if ping.get('admin_ready') else \
                'Apps Script 還沒有設定 ADMIN_TOKEN（或與 SECRET_TOKEN 相同），請填好後重新部署。'
            QMessageBox.warning(dialog, '無法發佈', text)
            return
        if QMessageBox.question(
                dialog, '發佈正式規則到雲端',
                f'把本機「{path.name}」發佈為「{ping.get("title", "雲端規則表")}」的正式規則？\n\n'
                f'目前雲端第 {ping.get("rules_rev", 0)} 版、本機第 {rule_sync.read_rev(path)} 版。\n'
                '・雲端的正式規則工作表會換成本機內容，之後只有試算表擁有者能直接修改\n'
                '・同事下次開啟程式時自動更新（舊版程式也會）\n'
                '・「新增規則清單」「既有規則擴建」不會變動') != QMessageBox.StandardButton.Yes:
            return
        cloud_progress.start('⬆ 正在發佈正式規則，請勿關閉程式…')
        try:
            try:
                result = run_bg(rule_sync.publish, client, path, base=self.rules_sync_base())
            except rule_sync.NewerCloud as error:
                cloud_progress.finish()
                if QMessageBox.question(dialog, '雲端的規則改過', f'{error}\n\n繼續發佈會用本機內容蓋掉雲端的修改。要繼續嗎？\n（不確定時請選「否」，再按「從雲端更新」）',
                                        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                        QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                    show('沒有發佈：雲端的規則改過，可先按「從雲端更新」。', '#b45309')
                    return
                cloud_progress.start('⬆ 正在發佈正式規則，請勿關閉程式…')
                result = run_bg(rule_sync.publish, client, path, force=True)
        except PermissionError:
            show(f'雲端已發佈，但 {path.name} 正在 Excel 開啟，沒有記下版號：請關閉 Excel 後再發佈一次。', '#b91c1c')
            return
        except FILE_ERRORS as error:                         # RulesCloudError 也在其中
            show(f'發佈沒有完成：{error}', '#b91c1c')
            self.log(f'規則表發佈失敗：{error}')
            return
        finally:
            cloud_progress.finish()
        self.remember_rules_base(result['base']['local'], result['base']['cloud'])
        if result['sheet_url']:
            self.remember_setting('rules_cloud', {**self.rules_cloud_config(), 'sheet_url': result['sheet_url']})
            btn_open_cloud.setEnabled(True)
        extra = f'；雲端另有本機沒有的工作表：{"、".join(result["extra"])}' if result['extra'] else ''
        message = f'✓ 已發佈正式規則第 {result["rev"]} 版（{result["count"]} 個工作表）{extra}'
        show(message, '#1b5e20')
        self.log(f'規則表雲端發佈：{message}')
        theme.show_toast(dialog, f'⬆ 已發佈第 {result["rev"]} 版')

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
            f'✓ 已產生雲端完整規則表：{out_path.name}（上傳至 Google 雲端硬碟 → 另存為 Google 試算表 → 貼入 RulesCode.gs v6.9.0 部署即可）'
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
        if self.rules_locked():
            self._rules_dialog_send_new_rule(rule_dict, add_status=add_status, clear_form=clear_form, dialog=dialog,
                                             refresh_overview=refresh_overview)
            return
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

    def _rules_dialog_send_new_rule(self, rule, *, add_status, clear_form, dialog, refresh_overview):
        """一般使用者新增規則：只寫入雲端「新增規則清單」，不改本機正式規則表。"""
        from openpyxl import load_workbook
        from ..core.rule_add import sheet_for
        try:
            book = load_workbook(self.rules_path)
            sheet = sheet_for(book, rule['component'])
            title = sheet.title if sheet is not None else ''
            book.close()
        except FILE_ERRORS as error:
            QMessageBox.warning(dialog, '讀取規則表失敗', str(error))
            return
        if not title:
            QMessageBox.warning(dialog, '無法對應工作表', f'規則表中找不到構件「{rule["component"]}」對應的工作表，請改選既有標準構件名稱。')
            return
        ok, message = self.sync_rules_to_cloud([('', title, rule)], source_label='程式手動新增', force=True)
        if not ok:
            add_status.setText(f'⚠ 沒有新增：{message}')
            add_status.setStyleSheet('color:#b91c1c; font-weight:bold;')
            return
        self.load_cloud_rules(force=True, quiet=True)
        self.apply_merged_rules(rebuild_plan=bool(getattr(self, 'pairs', None)))
        refresh_overview()
        add_status.setText(f'✓ {message}\n立即生效，團隊共用；由管理員審核後併入正式規則。')
        add_status.setStyleSheet('color:#1b5e20; font-weight:bold;')
        theme.show_toast(dialog, '✓ 已寫入雲端新增規則清單')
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
