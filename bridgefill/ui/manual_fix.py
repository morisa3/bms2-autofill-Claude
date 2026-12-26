"""工作進度 → 總表工具 → 人工填寫校正：選橋、重新下載本期、比對、預覽，確認後才寫入總表三格（獨立元件，不是 Mixin）。

比對規則在 core/manual_fix.py，總表讀寫在 core/manual_fix_store.py；網站全程唯讀。
"""
from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton,
    QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from . import theme
from .fetcher import SessionExpiredError
from .progress_ui import run_with_progress
from ..core import manual_fix as mf
from ..core import manual_fix_store as store
from ..core.bridge_list import ListError
from ..core.errors import BATCH_ITEM_ERRORS, FILE_ERRORS, brief_trace
from ..core.local_files import BACKUP_DIR
from ..core.review import saved_sessions
from ..core.scheduler import display_township
from ..site.session import LOGIN_URL

TITLE = '人工填寫校正'
STATUS_COLOR = {mf.MISSED: '#b45309', mf.EXTRA: '#b91c1c', mf.REVIEWED: '#475569', mf.SAME: '#475569', mf.SKIPPED: '#64748b'}


def _table(heads, widths, stretch):
    table = QTableWidget(0, len(heads))
    table.setHorizontalHeaderLabels(heads)
    table.verticalHeader().setVisible(False)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    for col, width in enumerate(widths):
        table.setColumnWidth(col, width)
    table.horizontalHeader().setSectionResizeMode(stretch, QHeaderView.ResizeMode.Stretch)
    return table


class _PickTable:
    """第一欄可勾選的橋梁清單：依鄉鎮、文字與選項篩選；按鈕上的數字只算勾選的。"""

    def __init__(self, table, rows, allowed):
        self.table, self.rows, self.allowed = table, rows, allowed

    def fill(self, cells, checked, color=None):
        self.table.blockSignals(True)
        self.table.setRowCount(len(self.rows))
        for n, row in enumerate(self.rows):
            for col, text in enumerate(cells(row)):
                item = QTableWidgetItem(str(text or ''))
                item.setToolTip(str(text or ''))
                if color and color(row, col):
                    item.setForeground(QColor(color(row, col)))
                self.table.setItem(n, col, item)
            first = self.table.item(n, 0)
            flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
            if self.allowed(row):
                first.setFlags(flags | Qt.ItemFlag.ItemIsUserCheckable)
                first.setCheckState(Qt.CheckState.Checked if checked(row) else Qt.CheckState.Unchecked)
            else:
                first.setFlags(flags)
        self.table.blockSignals(False)

    def is_checked(self, n):
        return self.allowed(self.rows[n]) and self.table.item(n, 0).checkState() == Qt.CheckState.Checked

    def checked(self):
        return [row for n, row in enumerate(self.rows) if self.is_checked(n)]

    def check_visible(self, on):
        for n, row in enumerate(self.rows):
            if self.allowed(row) and not self.table.isRowHidden(n):
                self.table.item(n, 0).setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)


class SelectDialog(QDialog):
    """第一步：選橋。"""

    def __init__(self, win, book, rows):
        super().__init__(win)
        self.setWindowTitle(f'{TITLE}（{book}）')
        self.resize(900, 580)
        lay = QVBoxLayout(self)
        note = QLabel('列出網站已有本期檢測、總表不是由程式填寫完成的橋。程式依網站的前期與本期資料整理「本期新增劣化」三格，'
                      '再與總表原內容比對。<b>這一步只讀取網站，下一步預覽確認後才會寫入總表。</b>')
        note.setWordWrap(True)
        lay.addWidget(note)
        self.search = QLineEdit()
        self.search.setPlaceholderText('搜尋橋名或二代系統ID')
        self.town = QComboBox()
        self.town.addItem(f'全部鄉鎮（{len(rows)} 座）', '')
        for sheet in dict.fromkeys(r['sheet'] for r in rows):
            self.town.addItem(f"{display_township(sheet)}（{sum(r['sheet'] == sheet for r in rows)} 座）", sheet)
        every, none = QPushButton('全選'), QPushButton('全不選')
        top = QHBoxLayout()
        top.addWidget(self.search, 1)
        top.addWidget(self.town)
        top.addWidget(every)
        top.addWidget(none)
        lay.addLayout(top)
        self.table = _table(['橋梁名稱', '鄉鎮', '序號', '檢測日期', 'U=1', 'U=2', 'U≧3', '校正狀態'], (170, 90, 50, 92, 110, 0, 90, 90), 5)
        self.list = _PickTable(self.table, rows, lambda _r: True)
        self.list.fill(lambda r: (r['name'], display_township(r['sheet']), r['serial'], r['inspect_date'],
                                  *(' '.join(r['values'][c].split()) for c in mf.COLS),
                                  '待檢查' if r['pending'] else '已檢查' if r['reviewed'] else ''),
                       lambda r: not r['pending'] and not r['reviewed'])
        lay.addWidget(self.table, 1)
        self.download = QCheckBox('重新下載本期資料（不勾時，這台電腦已有掃描檔的橋直接使用）')
        self.download.setChecked(True)
        lay.addWidget(self.download)
        foot = QHBoxLayout()
        self.run = QPushButton('')
        theme.primary(self.run)
        cancel = QPushButton('關閉')
        foot.addStretch()
        foot.addWidget(cancel)
        foot.addWidget(self.run)
        lay.addLayout(foot)
        self.search.textChanged.connect(self._filter)
        self.town.currentIndexChanged.connect(self._filter)
        every.clicked.connect(lambda: self.list.check_visible(True))
        none.clicked.connect(lambda: self.list.check_visible(False))
        self.table.itemChanged.connect(self._count)
        self.run.clicked.connect(self.accept)
        cancel.clicked.connect(self.reject)
        self._count()

    def _filter(self, *_args):
        words, sheet = self.search.text().strip().lower(), self.town.currentData()
        for n, row in enumerate(self.list.rows):
            self.table.setRowHidden(n, bool(sheet and row['sheet'] != sheet)
                                    or words not in f"{row['name']} {row['inventory_id']}".lower())

    def _count(self, *_args):
        count = len(self.list.checked())
        self.run.setText(f'下載並比對（{count} 座）')
        self.run.setEnabled(count > 0)


class PreviewDialog(QDialog):
    """第二步：逐座看原內容與新內容，勾選要寫入的橋。rows：[(橋, Fix)]。"""

    def __init__(self, win, rows):
        super().__init__(win)
        self.setWindowTitle(f'{TITLE}：預覽')
        self.resize(1040, 680)
        lay = QVBoxLayout(self)
        counts = {s: sum(f.status == s for _b, f in rows) for s in dict.fromkeys(f.status for _b, f in rows)}
        note = QLabel('<b>還沒有寫入總表。</b>' + '、'.join(f'{s} {n} 座' for s, n in counts.items()) +
                      '。相符的已勾選；「同事漏寫」「網站對不上」請先看下方說明，再決定要不要勾選。')
        note.setWordWrap(True)
        lay.addWidget(note)
        self.kinds = QComboBox()
        self.kinds.addItem(f'全部（{len(rows)} 座）', '')
        for status, count in counts.items():
            self.kinds.addItem(f'{status}（{count} 座）', status)
        top = QHBoxLayout()
        top.addWidget(QLabel('顯示'))
        top.addWidget(self.kinds)
        top.addStretch()
        lay.addLayout(top)
        self.table = _table(['橋梁名稱', '鄉鎮', '結果', '說明'], (190, 100, 110, 0), 3)
        self.list = _PickTable(self.table, rows, lambda r: r[1].writable)
        self.list.fill(lambda r: (r[0]['name'], display_township(r[0]['sheet']), r[1].status, '；'.join(r[1].notes)),
                       lambda r: r[1].ready, lambda r, col: STATUS_COLOR.get(r[1].status) if col == 2 else None)
        lay.addWidget(self.table, 3)
        self.detail_title = QLabel('')
        self.detail_title.setStyleSheet('font-weight:bold;')
        lay.addWidget(self.detail_title)
        self.detail = _table(['', '總表原內容', '將寫入的內容'], (56, 400, 0), 2)
        self.detail.setRowCount(3)
        self.detail.setWordWrap(True)
        lay.addWidget(self.detail, 2)
        self.notes = QLabel('')
        self.notes.setWordWrap(True)
        self.notes.setStyleSheet('color:#b45309;')
        lay.addWidget(self.notes)
        foot = QHBoxLayout()
        foot.addWidget(QLabel('寫入後三格標淺黃底，原內容留在儲存格附註；不會填「系統填寫完成」日期。'))
        foot.addStretch()
        self.run = QPushButton('')
        theme.send(self.run)
        cancel = QPushButton('不寫入')
        foot.addWidget(cancel)
        foot.addWidget(self.run)
        lay.addLayout(foot)
        self.kinds.currentIndexChanged.connect(self._filter)
        self.table.itemChanged.connect(self._count)
        self.table.currentCellChanged.connect(self._detail)
        self.run.clicked.connect(self.accept)
        cancel.clicked.connect(self.reject)
        self._count()
        if rows:
            self.table.setCurrentCell(0, 0)

    def _filter(self, *_args):
        status = self.kinds.currentData()
        for n, (_bridge, fix) in enumerate(self.list.rows):
            self.table.setRowHidden(n, bool(status) and fix.status != status)

    def _count(self, *_args):
        count = len(self.list.checked())
        self.run.setText(f'寫入總表（{count} 座）')
        self.run.setEnabled(count > 0)

    def _detail(self, row, *_args):
        if not 0 <= row < len(self.list.rows):
            return
        bridge, fix = self.list.rows[row]
        self.detail_title.setText(f"{display_township(bridge['sheet'])} {bridge['name']}（ID {bridge['inventory_id']}）")
        for n, col in enumerate(mf.COLS):
            new = fix.values.get(col, '（不寫入）')
            for c, text in enumerate((mf.LABELS[col], fix.old.get(col) or '（空白）', new)):
                self.detail.setItem(n, c, QTableWidgetItem(text))
        self.detail.resizeRowsToContents()
        self.notes.setText('\n'.join(f'・{line}' for line in fix.notes))
        self.notes.setVisible(bool(fix.notes))


class ManualFix:
    """整個流程；由總表工具選單呼叫 open()。"""

    def __init__(self, window):
        self.win = window

    def open(self):
        win = self.win
        if win.busy:
            QMessageBox.information(win, TITLE, '程式正在處理其他工作，完成後再操作。')
            return
        cloud = win.list_is_google()
        client, path = (win.google_client(), None) if cloud else (None, win.list_ready(True))
        if cloud and client is None:
            QMessageBox.information(win, TITLE, '尚未設定 Google 試算表連線，請先按「同步設定」。')
        if client is None and path is None:
            return
        try:                                             # 先讀三格：Google 端版本太舊時馬上知道，不必等下載完
            cells = run_with_progress(win, TITLE, '正在讀取總表的本期新增劣化…',
                                      store.read_google if cloud else store.read_local, client if cloud else path)
            catalog = win._read_bridge_catalog(cloud, client, path, force_refresh=True)
        except (ListError, *FILE_ERRORS) as error:
            QMessageBox.warning(win, TITLE, str(error))
            return
        rows = mf.candidates(catalog.get('bridges'), cells)
        if not rows:
            QMessageBox.information(win, TITLE, '沒有需要校正的橋。\n只列出網站已有本期檢測、總表不是由程式填寫完成的橋；'
                                              '請先按「更新最新檢測進度」取得檢測日期。')
            return
        dialog = SelectDialog(win, win.list_book_name(), rows)
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        chosen, download = dialog.list.checked(), dialog.download.isChecked()
        dialog.deleteLater()
        if not accepted or not chosen:
            return
        fixes = self.compare(chosen, download)
        preview = PreviewDialog(win, fixes)
        accepted = preview.exec() == QDialog.DialogCode.Accepted
        picked = preview.list.checked()
        preview.deleteLater()
        if accepted and picked:
            self.write(picked, client, path)

    # ---------------------------------------------------------------- 下載與比對
    def _sessions(self):
        """這台電腦的本期掃描檔 {二代系統ID: 路徑}（同一座取最新一期）。"""
        latest = {}
        for item in saved_sessions(self.win.scan_dir, self.win.review_dir):
            ident, date = str(item.get('inventory_id') or ''), str(item.get('date') or '')
            if ident and self.win.is_this_period(date) and date > latest.get(ident, ('',))[0]:
                latest[ident] = (date, item['path'])
        return {ident: path for ident, (_date, path) in latest.items()}

    def compare(self, rows, download=True):
        """→ [(橋, Fix)]；停止或登入逾時：已下載完成的照常比對，其餘列為略過。"""
        have = self._sessions()
        todo = [r for r in rows if download or r['inventory_id'] not in have]
        failed = self._download(todo) if todo else {}
        have, out = self._sessions(), []
        for row in rows:
            old, ident = row['values'], row['inventory_id']
            if ident in failed:
                out.append((row, mf.Fix(mf.SKIPPED, old=old, notes=[failed[ident]])))
                continue
            try:
                if ident not in have:
                    raise ValueError('網站沒有本期檢測，或這台電腦沒有本期掃描檔')
                current = json.loads(Path(have[ident]).read_text(encoding='utf-8'))
                fix = mf.compare(self.win.prior_for_current(have[ident], current), current, old, self.win.rules, row['reviewed'])
            except BATCH_ITEM_ERRORS as error:               # 單座失敗不影響其他座
                self.win.log(f"{TITLE}：{row['name']}：{brief_trace(error)}")
                fix = mf.Fix(mf.SKIPPED, old=old, notes=[f'無法比對：{error}'])
            out.append((row, fix))
        return out

    def _download(self, rows):
        """逐座重新掃描（唯讀）；回傳 {二代系統ID: 沒有完成的原因}。"""
        win, failed, done, stopped = self.win, {}, 0, ''
        before = {k: getattr(win, k, '') for k in ('list_sheet', '_sheet_book', 'agency', 'place')}
        win.stop_requested = False
        win._begin_batch_progress(TITLE, len(rows))
        try:
            for number, row in enumerate(rows, 1):
                ident = row['inventory_id']
                stopped = stopped or ('已停止，沒有下載' if win.stop_requested else '')
                if stopped:
                    failed[ident] = stopped
                    continue
                win._update_batch_progress(number, len(rows), bridge=row['name'], done=done, failed=len(failed),
                                           detail=f"目前下載：{row['name']}（只讀取網站）")
                try:
                    reason = self._scan(row)
                except SessionExpiredError:
                    stopped = '網站登入已逾時，請重新登入後再比對'
                    reason = stopped
                    win.show_site(True)
                    win.view.open(LOGIN_URL)
                except BATCH_ITEM_ERRORS as error:
                    win.log(f"{TITLE}：{row['name']}：{brief_trace(error)}")
                    reason = f'下載失敗：{error}'
                if reason:
                    failed[ident] = reason
                else:
                    done += 1
        finally:
            for name, value in before.items():               # 目前開啟的橋：下載完還原
                setattr(win, name, value)
            win._batch_state.update(completed=len(rows), done=done, failed=len(failed))
            win._finish_batch_progress(f'{TITLE}：下載 {done}／{len(rows)} 座', stopped=bool(stopped))
        return failed

    def _scan(self, row) -> str:
        win = self.win
        win.list_sheet, win._sheet_book = row['sheet'], None
        win.set_busy(True)
        try:
            bridge = win.find_bridge(row['name'], unattended=True, inventory_id=row['inventory_id'], township=row['sheet'])
        finally:
            win.set_busy(False)
        if bridge is None:
            return '網站找不到這座橋'
        if str(bridge.inventory_id) != row['inventory_id']:
            return '網站查到的二代系統ID 不同，沒有下載'
        win.agency, win.place = bridge.agency or '', bridge.place or ''
        outcome = win.process_bridge(bridge, show=False, sheet=row['sheet'])
        return {'scanned': '', 'prebuilt': '網站還沒有本期檢測'}.get(outcome, '下載失敗（見紀錄）')

    # ---------------------------------------------------------------- 寫入
    def write(self, picked, client, path):
        win = self.win
        items = [{'sheet': b['sheet'], 'inventory_id': b['inventory_id'], 'values': f.values, 'old': f.old} for b, f in picked]
        results, trouble = [], ''
        win.set_busy(True)
        try:
            for at in range(0, len(items), store.BATCH if client else len(items)):
                part = items[at:at + store.BATCH] if client else items
                results += run_with_progress(
                    win, TITLE, f'正在寫入總表（{at + 1}～{at + len(part)}／{len(items)} 座）…',
                    *((store.write_google, client, part) if client else (store.write_local, path, part, BACKUP_DIR)))
        except (ListError, *FILE_ERRORS) as error:           # 不自動重送：後面的也不再寫
            trouble = str(error)
        finally:
            win.set_busy(False)
        done = sum(not r for r in results)
        failed = [f"・{b['name']}：{r}" for (b, _f), r in zip(picked, results) if r]
        if trouble:
            failed.append(f'・其餘 {len(picked) - len(results)} 座沒有確認寫入：{trouble}')
        summary = f'{TITLE}：已寫入 {done}／{len(picked)} 座'
        win.log(summary + ''.join(failed))
        if client:
            getattr(win, '_google_catalog_cache', {}).pop(client.url, None)
            if done:
                win._auto_add([win.google_active()])         # 背景重讀總表，更新進度與顏色
        elif done:
            win.refresh_list_status()
        QMessageBox.information(win, TITLE, summary + ('\n\n' + '\n'.join(failed[:20]) if failed else
                                                   '\n\n三格已標淺黃底；檢查後在總表清除底色即可，原內容在儲存格附註。'))
