"""前期檢測表對話框：匯出流程（補掃描、產生檔案、收集照片、完成報告）。

（由 prior_sheet_dialog.py 拆出；PriorSheetDialog 繼承本類別，方法名稱與用法不變。）
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog, QMessageBox
from ..core.prior_sheet import PRIOR_DOC_DIR, detect_multi_span, lookup_meta_for_scan
from ..core.prior_sheet_docx import PdfConvertError, export_prior_docx, export_prior_photo_docx
from ..core.prior_sheet_pdf import export_prior_pdf, export_prior_pdfs, export_prior_photo_pdf, start_batch
from ..core.prior_sheet_xlsx import export_prior_xlsx
from ..core.prior_sheet_plan import build_prior_plan
from ..site.scan import Stopped
from . import theme
from .fetcher import FetchError
from .prior_sheet_text import _extract_clean_township
from .progress_ui import BusyProgressDialog
from .ui_constants import run_bg


class PriorSheetExportMixin:
    # ───────────────────────────── 輸出資料夾 ─────────────────────────────
    def out_dir(self) -> Path:
        return Path(self.out_dir_edit.text().strip() or str(PRIOR_DOC_DIR))

    def pick_dir(self):
        chosen = QFileDialog.getExistingDirectory(self, '選擇輸出資料夾', self.out_dir_edit.text() or str(PRIOR_DOC_DIR))
        if chosen:
            self.out_dir_edit.setText(chosen)

    def open_dir(self):
        target = self.out_dir()
        target.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

    # ───────────────────────────── 輸出 ─────────────────────────────
    def do_export(self):
        """按「產生前期資料」：檢查 → 補掃描 → 排版計畫 → 照片 → 寫檔 → 回報。"""
        selected = self._checked_for_export()
        if not selected:
            return
        out_dir = self.out_dir()
        out_dir.mkdir(parents=True, exist_ok=True)
        merge_all = self.cb_merge.isChecked() and len(selected) > 1   # 依勾選數決定（補掃描失敗的橋不影響）
        # 先延遲載入被勾選且本機已有前期檔的全文 JSON（未勾選的 500 座完全不讀磁碟）
        for e in selected:
            if e.get('has_file') and (e.get('scan') is None or e.get('basic') is None):
                self.win._load_entry_full_data(e)
        if any(e.get('scan') is None for e in selected):
            selected = self._scan_missing(selected)
            if not selected:
                return
        plans = self._build_plans(selected)
        photo_opts = self._collect_photos(selected, plans)
        if photo_opts is None:
            return
        created = self._write_files(plans, photo_opts, out_dir, merge_all)
        if created is None:
            return
        self._report_done(created, plans, out_dir)

    def _checked_for_export(self) -> list[dict]:
        """已勾選的橋；不符合模式或沒有選輸出格式時提示並回傳空清單。"""
        title = f'建立前期資料（{self.mode_name}）'
        selected = [e for e in self.entries if str(e['path']) in self.checked_keys]
        if not selected:
            QMessageBox.information(self, title, '請至少勾選一座適用本模式的橋梁，或點上方匯入／即時讀取。')
            return []
        if self.mode == 'span':
            invalid_single = [e['bridge'] for e in selected if not e['is_multi']]
            if invalid_single:
                QMessageBox.warning(
                    self, '跨數防呆攔截',
                    '單跨橋梁不可使用「建立前期資料(分跨)」，請改用「建立前期資料(不分跨)」：\n・' + '\n・'.join(invalid_single),
                )
                return []
        if not self.cb_docx.isChecked() and not self.cb_pdf.isChecked() and not self.cb_xlsx.isChecked():
            QMessageBox.information(self, title, '請至少勾選一種輸出格式（Word、PDF 或 Excel）。')
            return []
        return selected

    def _scan_missing(self, selected: list[dict]) -> list[dict]:
        """勾選的排程橋梁本機還沒有前期掃描檔：先唯讀掃描前期；回傳可以輸出的橋（掃不到的略過並提示）。"""
        win = self.win
        unscanned = [e for e in selected if e.get('scan') is None]
        if getattr(win, 'busy', False):
            QMessageBox.information(self, '忙碌中', '目前正在執行其他掃描任務，請稍候再試。')
            return []
        win.set_busy(True)
        win.stop_requested = False
        scan_failed = []
        scan_prog = BusyProgressDialog(
            self, f'自動唯讀掃描前期資料（{self.mode_name}）', f'準備掃描 {len(unscanned)} 座尚未快取的橋梁…',
            total=len(unscanned), detail='全程唯讀，完成後自動進入排版輸出',
            on_cancel=lambda: setattr(win, 'stop_requested', True),
        ).start()
        try:
            for idx_u, e in enumerate(unscanned, 1):
                if win.stop_requested:
                    scan_failed.append(f"{e['bridge']}（使用者停止）")
                    continue
                if hasattr(win, 'statusBar'):
                    win.statusBar().showMessage(f"建立前期資料自動掃描 {idx_u}／{len(unscanned)}：{e['bridge']}")
                scan_prog.set_step(f"正在掃描第 {idx_u}／{len(unscanned)} 座：{e['bridge']}", idx_u - 1, len(unscanned),
                                   detail='查詢歷史定期檢測與唯讀讀取前期資料…')
                try:
                    bridge = win.find_bridge(e['bridge'], unattended=True, inventory_id=e.get('inventory_id', ''),
                                             township=e.get('sheet') or e.get('township', ''))
                    if bridge is None:
                        scan_failed.append(f"{e['bridge']}（查無橋梁）")
                        continue
                    found = self._scan_prior(bridge)
                    if found is None:
                        scan_failed.append(f"{e['bridge']}（系統無前期檢測紀錄）")
                        continue
                    prior_record, scan_data, basic, msg = found
                    e['scan'] = scan_data
                    e['basic'] = basic
                    e['inventory_id'] = bridge.inventory_id
                    e['date'] = prior_record.date
                    e['is_multi'], e['span_count'] = detect_multi_span(scan_data, basic)
                    e['township'] = e.get('township') or _extract_clean_township(scan_data.get('header') or {}, ())
                    win.log(f'建立前期資料（{self.mode_name}・排程自動掃描）：{bridge.name} — {msg}')
                    scan_prog.set_step(f"已完成第 {idx_u}／{len(unscanned)} 座：{bridge.name}", idx_u, len(unscanned))
                except (FetchError, PermissionError, ValueError, Stopped) as err:
                    scan_failed.append(f"{e['bridge']}（{err}）")
                    win.log(f"建立前期資料自動掃描失敗（{e['bridge']}）：{err}")
        finally:
            scan_prog.finish()
            win.set_busy(False)
        self.populate_table()
        selected = [e for e in selected if e.get('scan') is not None]
        if self.mode == 'span':
            invalid_after = [e['bridge'] for e in selected if not e['is_multi']]
            if invalid_after:
                selected = [e for e in selected if e['is_multi']]
                scan_failed.extend(f'{b}（單跨僅適用不分跨）' for b in invalid_after)
        if scan_failed:
            QMessageBox.warning(self, '部分排程橋梁略過', '以下橋梁未能產出：\n・' + '\n・'.join(scan_failed))
        return selected

    def _build_plans(self, selected: list[dict]):
        defects_only = self.cb_defects_only.isChecked()
        plans = []
        for e in selected:
            ap, ax = self.resolve_entry_access(e)
            lmeta = lookup_meta_for_scan(self.lookup, e['scan'], e['basic']) if self.lookup else {}
            plans.append(build_prior_plan(
                e['scan'], e['basic'], mode=self.mode, defects_only=defects_only, access_path=ap, access_aux=ax,
                list_meta=lmeta, fallback_township=e.get('township', ''), inventory_id=e.get('inventory_id', ''),
            ))
        return plans

    def _collect_photos(self, selected, plans):
        """另存前期缺失照片：下載照片並回傳輸出參數；沒勾就回傳空 dict，沒勾任何 U 值回傳 None（中止）。"""
        if not self.cb_photos.isChecked():
            return {}
        u_set = {u for u, box in self.cb_photo_u.items() if box.isChecked()}
        if not u_set:
            QMessageBox.information(self, '前期缺失照片', '請至少勾選一個 U 值。')
            return None
        files, notes = self.win.collect_prior_photos(selected, plans, u_set, self)
        if notes:
            QMessageBox.warning(self, '部分照片未取得', '\n'.join(notes[:15]) + ('\n…' if len(notes) > 15 else '')
                                + '\n\n其餘照片照常輸出；缺的照片格會註明。')
        return {'photo_u': u_set, 'photo_files': files, 'include_mark': self.cb_mark.isChecked()}

    def _write_files(self, plans, photo_opts, out_dir: Path, merge_all: bool):
        """輸出 Word／Excel／PDF（合併或逐座）與前期缺失照片檔；回傳產出的檔案，失敗且無檔案時回傳 None。"""
        win, mode_name = self.win, self.mode_name
        check_col = self.cb_check_col.isChecked()
        want_docx, want_xlsx, want_pdf = self.cb_docx.isChecked(), self.cb_xlsx.isChecked(), self.cb_pdf.isChecked()
        created: list[Path] = []
        safe = win.safe_name if hasattr(win, 'safe_name') else (lambda s: str(s).replace('/', '_'))
        stamp = datetime.now().strftime('%Y-%m-%d')
        total_steps = (1 if merge_all else len(plans)) + (1 if want_pdf else 0) + (1 if photo_opts else 0)
        out_prog = BusyProgressDialog(self, f'正在建立前期資料（{mode_name}）', f'準備排版輸出 {len(plans)} 座橋梁…',
                                      total=total_steps, detail='正在產生 Word / Excel / PDF 檔案，請稍候').start()
        step_done, pdf_problems = 0, []
        start_batch()

        def make_pdf(export, *args, **options):
            """PDF 沒轉成只記下來，其他檔案（含缺失照片）照常輸出。"""
            try:
                made = run_bg(export, *args, **options)
            except PdfConvertError as error:
                pdf_problems.append(str(error))
                made = error.created
            created.extend(made if isinstance(made, list) else [made] if made else [])
        try:
            if merge_all:
                base_name = safe(f'{stamp}-前期資料彙整-{len(plans)}座({mode_name})')
                out_prog.set_step(f'正在排版彙整檔（{len(plans)} 座橋）…', step_done, total_steps)
                if want_docx:
                    created.append(run_bg(export_prior_docx, plans, out_dir / f'{base_name}.docx', include_check_col=check_col))
                if want_xlsx:
                    created.append(run_bg(export_prior_xlsx, plans, out_dir / f'{base_name}.xlsx', include_check_col=check_col))
                step_done += 1
                out_prog.set_step('Word／Excel 排版完成', step_done, total_steps)
                if want_pdf:
                    out_prog.set_step('正在轉換為 PDF 檔案…', step_done, total_steps, detail='呼叫 Word／LibreOffice 轉檔中，請稍候')
                    make_pdf(export_prior_pdf, plans, out_dir / f'{base_name}.pdf', include_check_col=check_col)
                    step_done += 1
                    out_prog.set_step('PDF 轉換完成', step_done, total_steps)
            else:
                pdf_jobs = []
                for idx_p, plan in enumerate(plans, 1):
                    prefix = f'{plan.prior_date}-' if plan.prior_date else ''
                    base_name = safe(f'{prefix}{plan.bridge_name}-前期資料({mode_name})')
                    out_prog.set_step(f'正在排版第 {idx_p}／{len(plans)} 座：{plan.bridge_name}', step_done, total_steps,
                                      detail=f'輸出檔案：{base_name}')
                    if want_docx:
                        created.append(run_bg(export_prior_docx, plan, out_dir / f'{base_name}.docx', include_check_col=check_col))
                    if want_xlsx:
                        created.append(run_bg(export_prior_xlsx, plan, out_dir / f'{base_name}.xlsx', include_check_col=check_col))
                    if want_pdf:
                        pdf_jobs.append((plan, out_dir / f'{base_name}.pdf'))
                    step_done += 1
                    out_prog.set_step(f'已完成排版：{plan.bridge_name}', step_done, total_steps)
                if pdf_jobs:
                    out_prog.set_step(f'正在批次轉換 {len(pdf_jobs)} 份 PDF 檔案…', step_done, total_steps,
                                      detail='Word／LibreOffice 轉檔中，完成後將自動提示')
                    make_pdf(export_prior_pdfs, pdf_jobs, include_check_col=check_col)
                    step_done += 1
                    out_prog.set_step('PDF 批次轉換完成', step_done, total_steps)
            if photo_opts:                                   # 缺失照片另存一份（與文字前期資料分開）
                out_prog.set_step('正在輸出前期缺失照片檔…', step_done, total_steps, detail='照片縮小後放入 Word，請稍候')
                if merge_all:
                    photo_jobs = [(plans, safe(f'{stamp}-前期缺失照片彙整-{len(plans)}座({mode_name})'))]
                else:
                    photo_jobs = [(p, safe(f"{(p.prior_date + '-') if p.prior_date else ''}{p.bridge_name}-前期缺失照片({mode_name})"))
                                  for p in plans]
                for target, name in photo_jobs:
                    if want_docx or not want_pdf:              # 只勾 Excel 時照片仍輸出 Word
                        made = run_bg(export_prior_photo_docx, target, out_dir / f'{name}.docx', **photo_opts)
                        if made:
                            created.append(made)
                    if want_pdf:
                        make_pdf(export_prior_photo_pdf, target, out_dir / f'{name}.pdf', **photo_opts)
                step_done += 1
                out_prog.set_step('前期缺失照片檔完成', step_done, total_steps)
        except OSError as err:
            out_prog.finish()
            QMessageBox.warning(self, '輸出失敗', f'無法寫入檔案（請確認檔案未被 Word 或 PDF 閱讀器開啟）：\n{err}')
            return None
        finally:
            out_prog.finish()
        if pdf_problems:
            text = '\n'.join(dict.fromkeys(pdf_problems))
            if not created:
                QMessageBox.warning(self, '無法輸出 PDF', text)
                return None
            QMessageBox.warning(self, '部分檔案未轉成 PDF', f'{text}\n\n已產出的檔案仍保留。')
        return created

    def _report_done(self, created, plans, out_dir: Path):
        win, mode_name = self.win, self.mode_name
        win.log(f'建立前期資料（{mode_name}）：已產出 {len(created)} 個檔案至 {out_dir}')
        theme.show_toast(win, f'已產出 {len(created)} 份前期資料（{mode_name}）', 'success')
        if self.cb_open_dir.isChecked():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(out_dir)))
        preview = '\n'.join(f'・{p.name}' for p in created[:15])
        if len(created) > 15:
            preview += f'\n…等共 {len(created)} 個檔案'
        QMessageBox.information(
            self, f'建立前期資料（{mode_name}）完成',
            f'已產出 {len(created)} 個檔案（共 {len(plans)} 座橋）：\n\n{preview}\n\n儲存位置：{out_dir}',
        )
