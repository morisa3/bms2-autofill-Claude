"""v5.0 其他功能：「建立前期資料(不分跨)」與「建立前期資料(分跨)」對話框與批次輸出 Mixin。

特點：
- 純黑白標題加粗 Word (.docx) 或 PDF，不輸出檢測人員與開始／結束照片。
- 跨數防呆：不分跨支援單跨與多跨橋梁；分跨僅限多跨橋梁（單跨自動鎖定不可勾選並阻擋輸出）。
- 支援匯入前期總表 Excel（或一鍵從目前總表／Google 試算表帶入），自動依 二代系統ID → 橋梁編號 → 橋梁名稱
  匹配「下橋路徑」與「輔助設備」，一併輸出於基本資料下方供現場人員使用。
- 清單欄位順序：選取｜鄉鎮（純文字）｜橋梁名稱｜跨數｜下橋路徑｜前期日期｜缺失數｜來源位置。
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QColor, QDesktopServices, QFont
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QFileDialog, QFrame, QHBoxLayout, QHeaderView, QInputDialog,
    QLabel, QLineEdit, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem,
    QVBoxLayout,
)

from ..core import access as access_mod
from ..core.prior_sheet import (
    PRIOR_DOC_DIR, build_prior_plan, check_mode_compatibility, detect_multi_span,
    PdfConvertError, export_prior_docx, export_prior_pdf, export_prior_pdfs, export_prior_xlsx,
    load_access_lookup_from_excel, load_access_lookup_from_google, lookup_access_for_scan,
)
from ..core.scheduler import display_township
from ..core.storage import discover_completed_outputs
from ..site.pages import previous_inspection
from ..site.scan import Stopped
from . import theme
from .fetcher import FetchError


def _extract_clean_township(header: dict, folder_parts: tuple[str, ...] = ()) -> str:
    """萃取純文字鄉鎮名稱（去除如 '13.莿桐' 的前綴數字與縣市字樣）。"""
    town = str(header.get('所在鄉區') or header.get('所在區鄉') or '').strip()
    if town:
        return display_township(town)
    place = str(header.get('所在地') or '').strip()
    if place:
        m = re.match(r'^.{2,3}[縣市]\s*(.+)$', place)
        return display_township(m.group(1) if m else place)
    clean_parts = [p for p in folder_parts if p not in ('pre-brigdedata', 'pre-brigdeFEdata', '未分縣市')]
    if len(clean_parts) >= 2:
        return display_township(clean_parts[-1])
    if clean_parts:
        cand = clean_parts[-1]
        if not cand.endswith(('縣政府', '市政府')):
            return display_township(cand)
    return ''


def _short_access_preview(apath: str, aaux: str) -> str:
    """表格內精簡預覽下橋路徑／輔助設備。"""
    p = ' '.join(line.strip() for line in str(apath or '').splitlines() if line.strip())
    a = ' '.join(line.strip() for line in str(aaux or '').splitlines() if line.strip())
    txt = p or a
    if not txt:
        return '—'
    return txt if len(txt) <= 14 else txt[:13] + '…'


class PriorSheetMixin:
    def _local_saved_access(self, bridge_name: str, date: str = '') -> tuple[str, str]:
        """若本機曾於 ⑤ 暫存過下橋路徑 JSON 或曾輸出 now-output\\*-完成.json，讀回作為預設備援（支援跨年承接）。"""
        review_dir = getattr(self, 'review_dir', None)
        if review_dir and bridge_name:
            for d in (date, ''):
                try:
                    p = access_mod.access_path(review_dir, bridge_name, d)
                    if p.is_file():
                        data = json.loads(p.read_text(encoding='utf-8'))
                        ap = str(data.get('path') or '').strip()
                        ax = str(data.get('aux') or '').strip()
                        if ap or ax:
                            return ap, ax
                except (OSError, ValueError) as error:          # 下橋路徑存檔壞了：記錄後改找下一份
                    self.log(f'建立前期資料：{bridge_name} 下橋路徑存檔讀不到：{error}')
                    continue
        temp_dir = getattr(self, 'temp_dir', None)
        if temp_dir and bridge_name:
            for item in discover_completed_outputs(temp_dir):
                if item['bridge'] == bridge_name:
                    acc = (item.get('data') or {}).get('access') or {}
                    ap = str(acc.get('access_path') or '').strip()
                    ax = str(acc.get('access_aux') or '').strip()
                    if ap or ax:
                        return ap, ax
        return '', ''

    def _discover_prior_entries(self):
        """掃描本機已建檔之 *-前期.json（scan\\ 與 temp\\scan\\），回傳清單供對話框勾選。"""
        entries = []
        seen = set()

        def add_file(path: Path, source_tag: str, folder_parts: tuple[str, ...] = ()):
            try:
                data = json.loads(path.read_text(encoding='utf-8'))
            except (OSError, ValueError) as error:
                self.log(f'建立前期資料：前期掃描檔讀不到，略過 {path.name}：{error}')
                return
            if data.get('first_inspection') or not isinstance(data.get('rows'), list):
                return
            header = data.get('header') or {}
            bname = str(header.get('橋梁名稱') or '').strip()
            pdate = str(header.get('檢測日期') or '').strip()
            if not bname:
                parts = path.stem.split('-')
                if len(parts) >= 4 and parts[-1] == '前期':
                    pdate = pdate or '-'.join(parts[:3])
                    bname = '-'.join(parts[3:-1])
            key = (bname, pdate)
            if key in seen:
                return
            seen.add(key)
            basic = self._find_cached_basic(bname)
            is_multi, span_cnt = detect_multi_span(data, basic)
            township = _extract_clean_township(header, folder_parts)
            ap, ax = self._local_saved_access(bname, pdate)
            defects = sum(
                len([d for d in (r.get('defects') or []) if d.get('status') == '缺失' or d.get('deterioration')])
                for r in (data.get('rows') or [])
            )
            entries.append({
                'path': path,
                'township': township,
                'bridge': bname or path.stem,
                'date': pdate,
                'span_count': span_cnt,
                'is_multi': is_multi,
                'defects': defects,
                'source': source_tag,
                'scan': data,
                'basic': basic,
                'access_path': ap,
                'access_aux': ax,
            })

        # 1. 優先讀取正式前期存放區 scan\
        if hasattr(self, 'store_dir') and self.store_dir.is_dir():
            for p in sorted(self.store_dir.rglob('*-前期.json'), key=lambda x: x.stat().st_mtime, reverse=True):
                try:
                    raw_parts = p.parent.relative_to(self.store_dir).parts
                    parts = [display_township(s) if s not in ('pre-brigdedata', 'pre-brigdeFEdata') and i > 0 else s
                             for i, s in enumerate(raw_parts) if s != 'pre-brigdedata']
                    rel = '／'.join(parts) if parts else p.parent.name
                except ValueError:
                    raw_parts = ()
                    rel = p.parent.name
                add_file(p, rel, raw_parts)

        # 2. 補充 temp\scan\ 中的前期檔
        if hasattr(self, 'scan_dir') and self.scan_dir.is_dir():
            for p in sorted(self.scan_dir.glob('*-前期.json'), key=lambda x: x.stat().st_mtime, reverse=True):
                add_file(p, '暫存掃描')

        cur_bridge = getattr(getattr(self, 'review', None), 'bridge', '') or ''
        if cur_bridge:
            entries.sort(key=lambda e: (0 if e['bridge'] == cur_bridge else 1, e['township'], e['bridge'], e['date']))
        else:
            entries.sort(key=lambda e: (e['township'], e['bridge'], e['date']))
        return entries

    def _find_cached_basic(self, bridge_name: str) -> dict:
        """從 scan\\...\\pre-brigdeFEdata 找對應橋名的 *-基本資料.json（補齊總長／淨寬／路線／跨數等）。"""
        if not bridge_name or not hasattr(self, 'store_dir') or not self.store_dir.is_dir():
            return {}
        safe = self.safe_name(bridge_name) if hasattr(self, 'safe_name') else bridge_name
        for p in self.store_dir.rglob(f'*-{safe}-基本資料.json'):
            try:
                data = json.loads(p.read_text(encoding='utf-8'))
                if isinstance(data, dict):
                    return data.get('values', data) if isinstance(data.get('values'), dict) else data
            except (OSError, ValueError) as error:
                self.log(f'建立前期資料：基本資料檔讀不到，略過 {p.name}：{error}')
                continue
        return {}

    def prior_sheet_dialog(self, mode: str = 'flat'):
        """開啟「建立前期資料(不分跨)」或「建立前期資料(分跨)」輸出對話框（含單跨防呆與前期總表下橋路徑匹配）。"""
        mode = 'span' if mode == 'span' else 'flat'
        mode_name = '分跨' if mode == 'span' else '不分跨'

        dlg = QDialog(self)
        dlg.setWindowTitle(f'建立前期資料（{mode_name}）')
        layout = QVBoxLayout(dlg)
        layout.setSpacing(9)

        # 頂部說明卡片
        banner = QFrame()
        banner.setObjectName('ExportCard')
        b_lay = QVBoxLayout(banner)
        b_lay.setContentsMargins(12, 9, 12, 9)
        b_lay.setSpacing(4)
        if mode == 'flat':
            desc = (
                '<b>模式：建立前期資料（不分跨）</b> — 純黑白標題加粗排版（<b>不輸出檢測人員與開始／結束照片</b>，基本資料下方含下橋路徑與輔助設備）<br>'
                '・<b>適用範圍</b>：<b>單跨與多跨橋梁皆可輸出不分跨格式</b>，統一依「<b>一、上構部分</b>（含 1.1 特殊橋構件）→ <b>二、下構部分</b>」排列。'
            )
        else:
            desc = (
                '<b>模式：建立前期資料（分跨）</b> — 純黑白標題加粗排版（<b>不輸出檢測人員與開始／結束照片</b>，基本資料下方含下橋路徑與輔助設備）<br>'
                '・<b>防呆規則</b>：<b>僅限多跨橋梁（2 跨以上）勾選輸出</b>；單跨橋梁已自動鎖定不可勾選，請改用「建立前期資料(不分跨)」。<br>'
                '・依「<b>橋頭側 → 橋尾側 → 整體構件（河道、護床工、排水設施、橋護欄、其他）→ 第 1 跨 → 第 2 跨…</b>」排列，每區段內按單跨上下構排版。'
            )
        lbl_desc = QLabel(desc)
        lbl_desc.setWordWrap(True)
        lbl_desc.setStyleSheet('color:#1e3a5f; font-size:9pt;')
        b_lay.addWidget(lbl_desc)
        layout.addWidget(banner)

        # 前期總表匯入列（自動匹配下橋路徑與輔助設備）
        access_card = QFrame()
        access_card.setObjectName('BasicBar')
        ac_lay = QHBoxLayout(access_card)
        ac_lay.setContentsMargins(10, 7, 10, 7)
        ac_lay.setSpacing(6)
        btn_import_excel = QPushButton('📂 匯入前期總表 Excel 匹配下橋路徑…')
        btn_import_excel.setToolTip('選擇前期或現行橋梁總表 Excel（.xlsx），自動依 二代系統ID／橋梁編號／橋梁名稱 匹配「下橋路徑」與「輔助設備」')
        theme.rule(btn_import_excel)
        btn_from_current_list = QPushButton('從目前總表帶入')
        btn_from_current_list.setToolTip('直接從「⑥ 橋梁總表」已設定的本機 Excel 或 Google 試算表讀取下橋路徑與輔助設備')
        btn_clear_access = QPushButton('清除匯入')
        btn_clear_access.setEnabled(False)
        access_status = QLabel('尚未匯入前期總表（可匯入 Excel 或從目前總表帶入下橋路徑與輔助設備）')
        access_status.setStyleSheet('color:#475569; font-size:9pt;')
        ac_lay.addWidget(btn_import_excel)
        ac_lay.addWidget(btn_from_current_list)
        ac_lay.addWidget(btn_clear_access)
        ac_lay.addWidget(access_status, 1)
        layout.addWidget(access_card)

        access_state = {'lookup': None}

        # 篩選與來源操作列
        entries = self._discover_prior_entries()
        cur_bridge = getattr(getattr(self, 'review', None), 'bridge', '') or ''

        def is_entry_allowed(entry) -> bool:
            if mode == 'span':
                return bool(entry['is_multi'])
            return True

        def resolve_entry_access(entry) -> tuple[str, str]:
            """優先取已匯入總表的下橋路徑／輔助設備，無則沿用本機暫存。"""
            if access_state['lookup'] is not None:
                ap, ax = lookup_access_for_scan(access_state['lookup'], entry['scan'], entry['basic'])
                if ap or ax:
                    return ap, ax
            return entry.get('access_path', ''), entry.get('access_aux', '')

        top_bar = QHBoxLayout()
        top_bar.setSpacing(6)
        search_edit = QLineEdit()
        search_edit.setPlaceholderText('篩選鄉鎮、橋名或來源…')
        search_edit.setClearButtonEnabled(True)
        cb_only_fit = QCheckBox('只顯示多跨橋梁')
        cb_only_fit.setChecked(mode == 'span')
        cb_only_fit.setVisible(mode == 'span')
        cb_only_fit.setToolTip('防呆篩選：僅顯示符合分跨模式之多跨橋梁（單跨橋梁無法使用分跨）')
        btn_all = QPushButton('全選適用' if mode == 'span' else '全選顯示')
        btn_none = QPushButton('全不選')
        btn_import = QPushButton('匯入前期掃描 (.json)…')
        btn_online = QPushButton('從網站即時讀取單座橋…')
        btn_online.setToolTip('已登入 BMS2 時，輸入橋名或二代系統ID 唯讀讀取前期資料並加入清單')
        top_bar.addWidget(QLabel('篩選：'))
        top_bar.addWidget(search_edit, 1)
        top_bar.addWidget(cb_only_fit)
        top_bar.addWidget(btn_all)
        top_bar.addWidget(btn_none)
        top_bar.addWidget(btn_import)
        top_bar.addWidget(btn_online)
        layout.addLayout(top_bar)

        # 橋梁清單表格（鄉鎮在前、中間附跨數與下橋路徑匹配狀態）
        table = QTableWidget(0, 8)
        table.setHorizontalHeaderLabels(['選取', '鄉鎮', '橋梁名稱', '跨數', '下橋路徑', '前期日期', '缺失數', '來源位置'])
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        table.setAlternatingRowColors(True)
        table.verticalHeader().setVisible(False)
        table.verticalHeader().setDefaultSectionSize(30)
        hh = table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(6, QHeaderView.ResizeMode.Fixed)
        hh.setSectionResizeMode(7, QHeaderView.ResizeMode.Fixed)
        table.setColumnWidth(0, 46)
        table.setColumnWidth(1, 82)
        table.setColumnWidth(3, 114)
        table.setColumnWidth(5, 92)
        table.setColumnWidth(6, 64)
        table.setColumnWidth(7, 130)

        bold_font = QFont()
        bold_font.setBold(True)

        checked_keys = set()
        if cur_bridge:
            for e in entries:
                if e['bridge'] == cur_bridge and is_entry_allowed(e):
                    ok_strict, _ = check_mode_compatibility(e['is_multi'], mode)
                    if ok_strict:
                        checked_keys.add(str(e['path']))
                    break

        visible_entries = []
        status_lbl = QLabel('')
        status_lbl.setStyleSheet('color:#475569; font-size:9pt;')

        def update_count():
            matched_cnt = sum(1 for e in entries if any(resolve_entry_access(e)))
            if mode == 'span':
                fit_cnt = sum(1 for e in entries if e['is_multi'])
                status_lbl.setText(
                    f'共 {len(entries)} 筆已建檔前期資料（適用分跨之多跨 {fit_cnt} 座｜已匹配下橋路徑 {matched_cnt} 座），'
                    f'目前顯示 {len(visible_entries)} 座，已勾選 {len(checked_keys)} 座。'
                )
            else:
                status_lbl.setText(
                    f'共 {len(entries)} 筆已建檔前期資料（單跨、多跨皆適用｜已匹配下橋路徑 {matched_cnt} 座），'
                    f'目前顯示 {len(visible_entries)} 座，已勾選 {len(checked_keys)} 座。'
                )

        def populate_table():
            kw = search_edit.text().strip().lower()
            only_fit = cb_only_fit.isChecked()
            visible_entries.clear()
            table.blockSignals(True)
            table.setRowCount(0)
            for e in entries:
                if mode == 'span' and only_fit and not e['is_multi']:
                    continue
                hay = f"{e['township']} {e['bridge']} {e['date']} {e['source']}".lower()
                if kw and kw not in hay:
                    continue
                visible_entries.append(e)
                r = table.rowCount()
                table.insertRow(r)
                key = str(e['path'])
                allowed = is_entry_allowed(e)

                chk_item = QTableWidgetItem('')
                chk_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if allowed:
                    chk_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsSelectable)
                    chk_item.setCheckState(Qt.CheckState.Checked if key in checked_keys else Qt.CheckState.Unchecked)
                else:
                    checked_keys.discard(key)
                    chk_item.setFlags(Qt.ItemFlag.ItemIsSelectable)
                    chk_item.setCheckState(Qt.CheckState.Unchecked)
                    chk_item.setToolTip('防呆限制：單跨橋梁僅適用「建立前期資料(不分跨)」，不可選擇分跨')
                chk_item.setData(Qt.ItemDataRole.UserRole, key)
                table.setItem(r, 0, chk_item)

                it_town = QTableWidgetItem(e['township'] or '—')
                it_town.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if not allowed:
                    it_town.setForeground(QColor('#94a3b8'))
                table.setItem(r, 1, it_town)

                b_label = e['bridge'] + (' ★目前開啟' if cur_bridge and e['bridge'] == cur_bridge else '')
                it_name = QTableWidgetItem(b_label)
                it_name.setFont(bold_font)
                if not allowed:
                    it_name.setForeground(QColor('#94a3b8'))
                elif cur_bridge and e['bridge'] == cur_bridge:
                    it_name.setForeground(QColor('#00549e'))
                table.setItem(r, 2, it_name)

                if e['span_count']:
                    if not allowed:
                        span_txt = f"{e['span_count']} 跨（僅不分跨）"
                    else:
                        span_txt = f"{e['span_count']} 跨（{'多跨' if e['is_multi'] else '單跨'}）"
                else:
                    span_txt = '—'
                it_span = QTableWidgetItem(span_txt)
                it_span.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if not allowed:
                    it_span.setForeground(QColor('#b91c1c'))
                else:
                    it_span.setForeground(QColor('#0f4c81') if e['is_multi'] else QColor('#1b5e20'))
                table.setItem(r, 3, it_span)

                ap, ax = resolve_entry_access(e)
                it_acc = QTableWidgetItem(_short_access_preview(ap, ax))
                if not allowed:
                    it_acc.setForeground(QColor('#94a3b8'))
                elif ap or ax:
                    it_acc.setForeground(QColor('#1b5e20'))
                    tip_parts = []
                    if ap:
                        tip_parts.append(f'【下橋路徑】\n{ap}')
                    if ax:
                        tip_parts.append(f'【輔助設備】\n{ax}')
                    it_acc.setToolTip('\n\n'.join(tip_parts))
                else:
                    it_acc.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    it_acc.setForeground(QColor('#94a3b8'))
                table.setItem(r, 4, it_acc)

                it_date = QTableWidgetItem(e['date'] or '—')
                it_date.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if not allowed:
                    it_date.setForeground(QColor('#94a3b8'))
                table.setItem(r, 5, it_date)

                it_def = QTableWidgetItem(f"{e['defects']} 筆")
                it_def.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if not allowed:
                    it_def.setForeground(QColor('#94a3b8'))
                table.setItem(r, 6, it_def)

                it_src = QTableWidgetItem(e['source'])
                if not allowed:
                    it_src.setForeground(QColor('#94a3b8'))
                table.setItem(r, 7, it_src)
            table.blockSignals(False)
            update_count()

        def apply_lookup(lookup_dict):
            access_state['lookup'] = lookup_dict
            btn_clear_access.setEnabled(lookup_dict is not None)
            if lookup_dict is None:
                access_status.setText('尚未匯入前期總表（可匯入 Excel 或從目前總表帶入下橋路徑與輔助設備）')
                access_status.setStyleSheet('color:#475569; font-size:9pt;')
            else:
                hit = sum(1 for e in entries if any(lookup_access_for_scan(lookup_dict, e['scan'], e['basic'])))
                access_status.setText(
                    f"✓ 已載入《{lookup_dict['source']}》（含 {lookup_dict['with_access']} 筆下橋路徑，已匹配本清單 {hit}／{len(entries)} 座）"
                )
                access_status.setStyleSheet('color:#1b5e20; font-weight:bold; font-size:9pt;')
            populate_table()

        def import_prior_excel():
            start = str(getattr(self, 'output_dir', PRIOR_DOC_DIR).parent)
            chosen, _ = QFileDialog.getOpenFileName(dlg, '匯入前期總表 Excel（匹配下橋路徑與輔助設備）', start, 'Excel 檔 (*.xlsx)')
            if not chosen:
                return
            try:
                lk = load_access_lookup_from_excel(chosen)
            except PermissionError:
                QMessageBox.warning(dlg, '無法讀取 Excel', '檔案目前正在 Excel 中開啟，請先關閉 Excel 後再匯入。')
                return
            except Exception as err:
                QMessageBox.warning(dlg, '匯入失敗', f'無法解析前期總表 Excel：{err}')
                return
            if lk['with_access'] == 0:
                QMessageBox.information(dlg, '匯入前期總表', f'已讀取《{lk["source"]}》，但表中「下橋路徑／輔助設備」皆為空白。')
            apply_lookup(lk)

        def load_from_current_list():
            use_cloud = getattr(self, 'list_mode_google', None) is not None and self.list_mode_google.isChecked()
            try:
                if use_cloud:
                    client = self.google_client()
                    if client is None:
                        QMessageBox.information(dlg, '目前總表', '尚未設定 Google 試算表連線，請先到「⑥ 橋梁總表」設定。')
                        return
                    lk = load_access_lookup_from_google(client)
                else:
                    lpath = self.list_path() if hasattr(self, 'list_path') else None
                    if not lpath or not Path(lpath).is_file():
                        QMessageBox.information(dlg, '目前總表', '尚未選擇本機總表 Excel，請先使用左側「匯入前期總表 Excel」挑選檔案。')
                        return
                    lk = load_access_lookup_from_excel(lpath)
            except Exception as err:
                QMessageBox.warning(dlg, '讀取失敗', f'無法從目前總表讀取下橋路徑：{err}')
                return
            apply_lookup(lk)

        btn_import_excel.clicked.connect(import_prior_excel)
        btn_from_current_list.clicked.connect(load_from_current_list)
        btn_clear_access.clicked.connect(lambda: apply_lookup(None))

        def on_item_changed(item):
            if item.column() != 0:
                return
            r = item.row()
            if not (0 <= r < len(visible_entries)):
                return
            entry = visible_entries[r]
            if not is_entry_allowed(entry):
                table.blockSignals(True)
                item.setCheckState(Qt.CheckState.Unchecked)
                table.blockSignals(False)
                return
            key = item.data(Qt.ItemDataRole.UserRole)
            if item.checkState() == Qt.CheckState.Checked:
                checked_keys.add(key)
            else:
                checked_keys.discard(key)
            update_count()

        def on_double_click(row, _col):
            if not (0 <= row < len(visible_entries)):
                return
            entry = visible_entries[row]
            if not is_entry_allowed(entry):
                QMessageBox.information(
                    dlg, '跨數防呆提醒',
                    f'「{entry["bridge"]}」為單跨橋梁（{entry["span_count"] or 1} 跨），\n'
                    '依防呆規則僅適用「建立前期資料(不分跨)」，不可於分跨模式輸出。',
                )
                return
            it = table.item(row, 0)
            if it is not None:
                it.setCheckState(Qt.CheckState.Unchecked if it.checkState() == Qt.CheckState.Checked else Qt.CheckState.Checked)

        def select_visible(flag: bool):
            for e in visible_entries:
                if flag and not is_entry_allowed(e):
                    continue
                key = str(e['path'])
                if flag:
                    checked_keys.add(key)
                else:
                    checked_keys.discard(key)
            populate_table()

        def import_external_json():
            start = str(getattr(self, 'store_dir', PRIOR_DOC_DIR))
            paths, _ = QFileDialog.getOpenFileNames(dlg, '選擇前期掃描檔', start, '前期掃描檔 (*-前期.json *.json)')
            if not paths:
                return
            added, blocked = 0, []
            for raw_p in paths:
                p = Path(raw_p)
                try:
                    data = json.loads(p.read_text(encoding='utf-8'))
                except Exception as err:
                    QMessageBox.warning(dlg, '讀取失敗', f'{p.name}：{err}')
                    continue
                header = data.get('header') or {}
                bname = str(header.get('橋梁名稱') or p.stem).strip()
                pdate = str(header.get('檢測日期') or '').strip()
                basic = self._find_cached_basic(bname)
                is_multi, span_cnt = detect_multi_span(data, basic)
                township = _extract_clean_township(header, (p.parent.name,))
                ap, ax = self._local_saved_access(bname, pdate)
                defects = sum(
                    len([d for d in (r.get('defects') or []) if d.get('status') == '缺失' or d.get('deterioration')])
                    for r in (data.get('rows') or [])
                )
                key = str(p)
                entry = {
                    'path': p, 'township': township, 'bridge': bname, 'date': pdate,
                    'span_count': span_cnt, 'is_multi': is_multi,
                    'defects': defects, 'source': f'外部：{display_township(p.parent.name)}',
                    'scan': data, 'basic': basic, 'access_path': ap, 'access_aux': ax,
                }
                if not any(str(e['path']) == key for e in entries):
                    entries.insert(0, entry)
                if mode == 'span' and not is_multi:
                    blocked.append(bname)
                else:
                    checked_keys.add(key)
                added += 1
            if added:
                populate_table()
            if blocked:
                QMessageBox.warning(
                    dlg, '跨數防呆提醒',
                    '以下橋梁為單跨橋梁，依防呆規則僅能使用「建立前期資料(不分跨)」，未勾選：\n・'
                    + '\n・'.join(blocked),
                )

        def fetch_online_bridge():
            if getattr(self, 'busy', False):
                QMessageBox.information(dlg, '忙碌中', '目前正在執行其他掃描任務，請稍候再試。')
                return
            keyword, ok = QInputDialog.getText(
                dlg, '從網站即時讀取前期資料',
                '輸入橋名或二代系統ID（需已於左側登入 BMS2，全程唯讀）：',
                text=self.bridge_name.text().strip() if hasattr(self, 'bridge_name') else '',
            )
            if not ok or not keyword.strip():
                return
            self.set_busy(True)
            try:
                bridge = self.find_bridge(keyword.strip())
                if bridge is None:
                    return
                history = self.history_records(bridge.inventory_id)
                latest = history[0] if history else None
                prior_record = (
                    previous_inspection(history, latest.inspect_id, latest.date)
                    if latest and latest.date.startswith(self.this_year())
                    else latest
                )
                if prior_record is None:
                    QMessageBox.information(dlg, '無前期資料', f'{bridge.name} 目前在系統中沒有前期定期檢測紀錄。')
                    return
                scan_data, msg = self.cached_scan(prior_record, bridge.name)
                basic = self.fetch_basic_values(bridge.inventory_id, bridge.name, getattr(bridge, 'agency', ''), date=prior_record.date)
                self.log(f'建立前期資料（{mode_name}）：{bridge.name} — {msg}')
                is_multi, span_cnt = detect_multi_span(scan_data, basic)
                township = _extract_clean_township(scan_data.get('header') or {}, ())
                ap, ax = self._local_saved_access(bridge.name, prior_record.date)
                defects = sum(
                    len([d for d in (r.get('defects') or []) if d.get('status') == '缺失' or d.get('deterioration')])
                    for r in (scan_data.get('rows') or [])
                )
                virtual_key = f'online::{bridge.inventory_id}::{prior_record.date}'
                entries[:] = [e for e in entries if str(e['path']) != virtual_key]
                entries.insert(0, {
                    'path': virtual_key, 'township': township, 'bridge': bridge.name, 'date': prior_record.date,
                    'span_count': span_cnt, 'is_multi': is_multi,
                    'defects': defects, 'source': '網站即時讀取',
                    'scan': scan_data, 'basic': basic, 'access_path': ap, 'access_aux': ax,
                })
                if mode == 'span' and not is_multi:
                    QMessageBox.warning(
                        dlg, '跨數防呆提醒',
                        f'「{bridge.name}」為單跨橋梁（{span_cnt or 1} 跨），已讀取並存檔，\n'
                        '但依防呆規則僅適用「建立前期資料(不分跨)」，請改由不分跨功能輸出。',
                    )
                else:
                    checked_keys.add(virtual_key)
                populate_table()
            except (FetchError, PermissionError, ValueError, Stopped) as err:
                QMessageBox.warning(dlg, '讀取失敗', str(err))
            finally:
                self.set_busy(False)

        table.itemChanged.connect(on_item_changed)
        table.cellDoubleClicked.connect(on_double_click)
        search_edit.textChanged.connect(lambda _: populate_table())
        cb_only_fit.toggled.connect(lambda _: populate_table())
        btn_all.clicked.connect(lambda: select_visible(True))
        btn_none.clicked.connect(lambda: select_visible(False))
        btn_import.clicked.connect(import_external_json)
        btn_online.clicked.connect(fetch_online_bridge)

        populate_table()
        layout.addWidget(table, 1)
        layout.addWidget(status_lbl)

        # 輸出格式與排版選項卡片
        opt_card = QFrame()
        opt_card.setObjectName('BasicBar')
        opt_lay = QVBoxLayout(opt_card)
        opt_lay.setContentsMargins(12, 10, 12, 10)
        opt_lay.setSpacing(6)

        row_fmt = QHBoxLayout()
        cb_docx = QCheckBox('輸出 Word 檔 (.docx)')
        cb_docx.setChecked(True)
        cb_pdf = QCheckBox('輸出 PDF 檔 (.pdf)')
        cb_pdf.setChecked(False)
        cb_pdf.setToolTip('由 Word 檔轉成 PDF（需要電腦有 Microsoft Word 或 LibreOffice；多座批次會共用單一 Word 行程加速）')
        cb_xlsx = QCheckBox('輸出 Excel 檔 (.xlsx)')
        cb_xlsx.setChecked(False)
        cb_xlsx.setToolTip('純黑白標題加粗版 Excel 檔，方便平板篩選或二次彙整')
        cb_merge = QCheckBox('多座橋合併為單一檔案（每座自動換頁）')
        cb_merge.setChecked(False)
        row_fmt.addWidget(cb_docx)
        row_fmt.addWidget(cb_pdf)
        row_fmt.addWidget(cb_xlsx)
        row_fmt.addWidget(cb_merge)
        row_fmt.addStretch()
        opt_lay.addLayout(row_fmt)

        row_opt = QHBoxLayout()
        cb_defects_only = QCheckBox('僅輸出有缺失項目（隱藏良好 D=1／無法檢測 E=0）')
        cb_defects_only.setChecked(False)
        cb_check_col = QCheckBox('附加「現場核對」手寫欄（□維持 □異動）')
        cb_check_col.setChecked(False)
        cb_open_dir = QCheckBox('產出後自動開啟資料夾')
        cb_open_dir.setChecked(True)
        row_opt.addWidget(cb_defects_only)
        row_opt.addWidget(cb_check_col)
        row_opt.addWidget(cb_open_dir)
        row_opt.addStretch()
        opt_lay.addLayout(row_opt)

        out_dir_row = QHBoxLayout()
        out_dir_edit = QLineEdit(str(PRIOR_DOC_DIR))
        btn_pick_dir = QPushButton('變更資料夾…')
        btn_open_dir = QPushButton('開啟資料夾')

        def pick_dir():
            chosen = QFileDialog.getExistingDirectory(dlg, '選擇輸出資料夾', out_dir_edit.text() or str(PRIOR_DOC_DIR))
            if chosen:
                out_dir_edit.setText(chosen)

        def open_dir():
            target = Path(out_dir_edit.text().strip() or str(PRIOR_DOC_DIR))
            target.mkdir(parents=True, exist_ok=True)
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

        btn_pick_dir.clicked.connect(pick_dir)
        btn_open_dir.clicked.connect(open_dir)
        out_dir_row.addWidget(QLabel('輸出資料夾：'))
        out_dir_row.addWidget(out_dir_edit, 1)
        out_dir_row.addWidget(btn_pick_dir)
        out_dir_row.addWidget(btn_open_dir)
        opt_lay.addLayout(out_dir_row)

        layout.addWidget(opt_card)

        # 底部按鈕列
        btns = QHBoxLayout()
        btns.addStretch()
        btn_cancel = QPushButton('關閉')
        btn_run = QPushButton(f'▶ 產生前期資料（{mode_name}）')
        theme.primary(btn_run)
        btn_cancel.clicked.connect(dlg.reject)
        btns.addWidget(btn_cancel)
        btns.addWidget(btn_run)
        layout.addLayout(btns)

        def do_export():
            selected = [e for e in entries if str(e['path']) in checked_keys]
            if not selected:
                QMessageBox.information(dlg, f'建立前期資料（{mode_name}）', '請至少勾選一座適用本模式的橋梁，或點上方匯入／即時讀取。')
                return
            if mode == 'span':
                invalid_single = [e['bridge'] for e in selected if not e['is_multi']]
                if invalid_single:
                    QMessageBox.warning(
                        dlg, '跨數防呆攔截',
                        '單跨橋梁不可使用「建立前期資料(分跨)」，請改用「建立前期資料(不分跨)」：\n・'
                        + '\n・'.join(invalid_single),
                    )
                    return

            if not cb_docx.isChecked() and not cb_pdf.isChecked() and not cb_xlsx.isChecked():
                QMessageBox.information(dlg, f'建立前期資料（{mode_name}）', '請至少勾選一種輸出格式（Word、PDF 或 Excel）。')
                return

            out_dir = Path(out_dir_edit.text().strip() or str(PRIOR_DOC_DIR))
            out_dir.mkdir(parents=True, exist_ok=True)
            defects_only = cb_defects_only.isChecked()
            check_col = cb_check_col.isChecked()
            merge_all = cb_merge.isChecked() and len(selected) > 1

            plans = []
            for e in selected:
                ap, ax = resolve_entry_access(e)
                plans.append(
                    build_prior_plan(
                        e['scan'], e['basic'], mode=mode, defects_only=defects_only,
                        access_path=ap, access_aux=ax,
                    )
                )
            created: list[Path] = []
            safe = self.safe_name if hasattr(self, 'safe_name') else (lambda s: str(s).replace('/', '_'))
            stamp = datetime.now().strftime('%Y-%m-%d')

            try:
                if merge_all:
                    base_name = safe(f'{stamp}-前期資料彙整-{len(plans)}座({mode_name})')
                    if cb_docx.isChecked():
                        created.append(export_prior_docx(plans, out_dir / f'{base_name}.docx', include_check_col=check_col))
                    if cb_xlsx.isChecked():
                        created.append(export_prior_xlsx(plans, out_dir / f'{base_name}.xlsx', include_check_col=check_col))
                    if cb_pdf.isChecked():
                        created.append(export_prior_pdf(plans, out_dir / f'{base_name}.pdf', include_check_col=check_col))
                else:
                    pdf_jobs = []
                    for plan in plans:
                        prefix = f'{plan.prior_date}-' if plan.prior_date else ''
                        base_name = safe(f'{prefix}{plan.bridge_name}-前期資料({mode_name})')
                        if cb_docx.isChecked():
                            created.append(export_prior_docx(plan, out_dir / f'{base_name}.docx', include_check_col=check_col))
                        if cb_xlsx.isChecked():
                            created.append(export_prior_xlsx(plan, out_dir / f'{base_name}.xlsx', include_check_col=check_col))
                        if cb_pdf.isChecked():
                            pdf_jobs.append((plan, out_dir / f'{base_name}.pdf'))
                    if pdf_jobs:
                        created.extend(export_prior_pdfs(pdf_jobs, include_check_col=check_col))
            except PdfConvertError as err:
                if not created:
                    QMessageBox.warning(dlg, '無法輸出 PDF', str(err))
                    return
                QMessageBox.warning(dlg, '部分檔案未轉成 PDF', f'{err}\n\n已產出的檔案仍保留。')
            except OSError as err:
                QMessageBox.warning(dlg, '輸出失敗', f'無法寫入檔案（請確認檔案未被 Word 或 PDF 閱讀器開啟）：\n{err}')
                return

            self.log(f'建立前期資料（{mode_name}）：已產出 {len(created)} 個檔案至 {out_dir}')
            theme.show_toast(self, f'已產出 {len(created)} 份前期資料（{mode_name}）', 'success')
            if cb_open_dir.isChecked():
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(out_dir)))
            preview = '\n'.join(f'・{p.name}' for p in created[:15])
            if len(created) > 15:
                preview += f'\n…等共 {len(created)} 個檔案'
            QMessageBox.information(
                dlg, f'建立前期資料（{mode_name}）完成',
                f'已產出 {len(created)} 個檔案（共 {len(plans)} 座橋）：\n\n{preview}\n\n儲存位置：{out_dir}',
            )

        btn_run.clicked.connect(do_export)
        dlg.resize(960, 640)
        dlg.exec()
