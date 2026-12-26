"""工作進度的「新橋建置」：總表新增或更換二代系統ID 的橋顯示提示列，可直接選橋掃描、寫回總表。

偵測在 core/new_bridges.py（只讀總表索引）；掃描沿用總表批次的讀取流程（唯讀網站），只寫入選取的橋那一列。
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QDialog, QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton,
    QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from . import theme
from .fetcher import SessionExpiredError
from .ui_constants import run_bg
from ..core import bridge_list, fill_done, new_bridges
from ..core.errors import BATCH_ITEM_ERRORS, FILE_ERRORS, brief_trace
from ..core.scheduler import display_township
from ..site.session import LOGIN_URL

TITLE = '新橋建置'
NO_ID = '缺二代系統ID'


class NewBridgeBar(QFrame):
    """工作進度頂部的提示列：有待建置的新橋才出現。"""

    def __init__(self, owner, parent=None):
        super().__init__(parent)
        self.owner, self.rows = owner, []
        self.setObjectName('NewBridgeBar')
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 7, 8, 7)
        self.label = QLabel('')
        self.label.setWordWrap(True)
        self.button = QPushButton('選橋掃描…')
        theme.primary(self.button)
        self.button.clicked.connect(self.open_dialog)
        lay.addWidget(self.label, 1)
        lay.addWidget(self.button)
        self.hide()

    def _where(self):
        return self.owner._active_schedule_dir(), self.owner._active_book_name()

    def refresh(self):
        """重新比對目前總表；這次才發現的新橋另外跳出提示並寫入紀錄。"""
        try:
            folder, book = self._where()
            self.rows, fresh = new_bridges.refresh(folder, book, fill_done.load_index(folder, book))
        except FILE_ERRORS:
            return
        self._show()
        if fresh:
            names = '、'.join(r['name'] or r['id'] for r in fresh[:5]) + ('…' if len(fresh) > 5 else '')
            self.owner.log(f'總表「{book}」發現 {len(fresh)} 座新橋尚未建置基本資料：{names}')
            if self.owner.work_role.is_lead():               # 檢測員模式沒有工作進度頁，只寫紀錄
                theme.show_toast(self.owner, f'總表有 {len(fresh)} 座新橋尚未建置：{names}（到「工作進度」選橋掃描）', kind='warn', ms=9000)

    def _show(self):
        dark = theme.is_dark()
        back, line, text = ('#451a03', '#f59e0b', '#fde68a') if dark else ('#fff4d6', '#e08a00', '#7a4100')
        self.setStyleSheet(f'QFrame#NewBridgeBar{{background:{back}; border:2px solid {line}; border-radius:6px;}}')
        self.label.setStyleSheet(f'color:{text}; font-weight:bold; border:none;')
        shown = '、'.join(f"{display_township(r['sheet'])} {r['name'] or r['id']}" for r in self.rows[:4])
        self.label.setText(f'總表有 {len(self.rows)} 座新橋尚未建置基本資料：{shown}' + ('…' if len(self.rows) > 4 else ''))
        self.setVisible(bool(self.rows))

    def open_dialog(self):
        win = self.owner
        if win.busy:
            QMessageBox.information(win, TITLE, '程式正在處理其他工作，完成後再操作。')
            return
        folder, book = self._where()
        index = fill_done.load_index(folder, book)
        if not index.get('bridges'):
            QMessageBox.information(win, TITLE, '還沒有讀過這份總表的橋梁清單，請先按「檢測進度計算」。')
            return
        dialog = NewBridgeDialog(win, book, self.rows, index)
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        chosen, basic, ignore = dialog.chosen(), dialog.basic_only.isChecked(), dialog.ignore
        dialog.deleteLater()
        if not accepted or not chosen:
            return
        if ignore:
            self._handled(chosen, '不是新橋')
            return
        self.show_result(build_bridges(win, chosen, basic, index))

    def _handled(self, rows, how):
        folder, book = self._where()
        try:
            new_bridges.mark_handled(folder, book, rows, how)
        except FILE_ERRORS as error:
            self.owner.log(f'{TITLE}：處理狀態沒有存成：{error}')
        self.refresh()

    def show_result(self, results):
        done = [r for r, text in results if text == '完成']
        if done:
            self._handled(done, '已建置')
        failed = [f"・{r['name'] or r['id']}：{text}" for r, text in results if text != '完成']
        summary = f'{TITLE}：完成 {len(done)}／{len(results)} 座'
        self.owner.log(summary + ('；' + '、'.join(line[1:] for line in failed) if failed else ''))
        win = self.owner
        if done and win.list_is_google() and hasattr(win, '_auto_add'):
            win._auto_add([win.google_active()])         # 背景重讀總表，更新跨數與進度
        QMessageBox.information(win, TITLE, summary + ('\n\n未完成（仍保留在新橋提示中）：\n' + '\n'.join(failed[:20]) if failed else
                                                   '\n\n基本資料與前期資料已寫入總表，可直接掃描這些橋的本期。'))


class NewBridgeDialog(QDialog):
    """選橋：預設列出待建置的新橋（已勾選），也可以改列總表全部橋梁。"""

    def __init__(self, win, book, pending, index):
        super().__init__(win)
        self.setWindowTitle(f'{TITLE}（{book}）')
        self.resize(760, 520)
        self.ignore = False
        waiting = {(r['id'], r['sheet'], r['name']) for r in pending}
        others = [{'id': b.get('id', ''), 'name': b.get('name', ''), 'sheet': b.get('sheet', ''), 'reason': ''}
                  for b in index.get('bridges') or []
                  if not b.get('exempt') and (b.get('id', ''), b.get('sheet', ''), b.get('name', '')) not in waiting]
        self.rows = [dict(r) for r in pending] + others
        lay = QVBoxLayout(self)
        note = QLabel('讀取網站的基本資料、前期檢測與維修紀錄（唯讀），寫入總表這座橋的那一列。已有的人工內容不覆寫，'
                      '與系統不同的標橘底。沒有前期檢測的新橋，前期欄會寫「' + bridge_list.NEW_BRIDGE_TEXT + '」。')
        note.setWordWrap(True)
        lay.addWidget(note)
        top = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText('搜尋橋名、二代系統ID 或鄉鎮')
        self.show_all = QCheckBox('列出總表全部橋梁')
        self.show_all.setChecked(not pending)
        top.addWidget(self.search, 1)
        top.addWidget(self.show_all)
        lay.addLayout(top)
        self.table = QTableWidget(len(self.rows), 4)
        self.table.setHorizontalHeaderLabels(['橋梁名稱', '鄉鎮', '二代系統ID', '說明'])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        head = self.table.horizontalHeader()
        for col, width in enumerate((210, 110, 120)):
            self.table.setColumnWidth(col, width)
        head.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        for n, row in enumerate(self.rows):
            text = row['reason'] if row['id'] else (row['reason'] + '；' if row['reason'] else '') + f'{NO_ID}，請先在總表補上'
            for col, value in enumerate((row['name'], display_township(row['sheet']), row['id'], text)):
                self.table.setItem(n, col, QTableWidgetItem(value))
            first = self.table.item(n, 0)
            first.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable)
            first.setCheckState(Qt.CheckState.Checked if row['reason'] and row['id'] else Qt.CheckState.Unchecked)
        lay.addWidget(self.table, 1)
        self.basic_only = QCheckBox('只核對基本資料（不建立前期劣化與維修紀錄）')
        lay.addWidget(self.basic_only)
        foot = QHBoxLayout()
        self.skip = QPushButton('不是新橋，不再提示')
        self.run = QPushButton('')
        theme.primary(self.run)
        cancel = QPushButton('關閉')
        foot.addWidget(self.skip)
        foot.addStretch()
        foot.addWidget(cancel)
        foot.addWidget(self.run)
        lay.addLayout(foot)
        self.search.textChanged.connect(self._filter)
        self.show_all.toggled.connect(self._filter)
        self.table.itemChanged.connect(self._count)
        self.skip.clicked.connect(self._ignore)
        self.run.clicked.connect(self.accept)
        cancel.clicked.connect(self.reject)
        self._filter()
        self._count()

    def _checked(self):
        return [r for n, r in enumerate(self.rows) if self.table.item(n, 0).checkState() == Qt.CheckState.Checked]

    def chosen(self):
        """不再提示：勾選的新橋（缺 ID 的也可以）；掃描：一定要有 ID。"""
        return [r for r in self._checked() if (r['reason'] if self.ignore else r['id'])]

    def _filter(self, *_args):
        words = self.search.text().strip().lower()
        for n, row in enumerate(self.rows):
            text = f"{row['name']} {row['id']} {row['sheet']}".lower()
            checked = self.table.item(n, 0).checkState() == Qt.CheckState.Checked      # 已勾選的一定看得到
            self.table.setRowHidden(n, not checked and (words not in text or not (row['reason'] or words or self.show_all.isChecked())))

    def _count(self, *_args):
        rows = self._checked()
        ready = sum(1 for r in rows if r['id'])
        self.run.setText(f'掃描並寫入總表（{ready} 座）')
        self.run.setEnabled(ready > 0)
        self.skip.setEnabled(any(r['reason'] for r in rows))

    def _ignore(self):
        self.ignore = True
        self.accept()


def build_bridges(win, rows, basic, index):
    """逐座掃描並寫入總表。已填寫完成的橋只核對基本資料，不動本期內容。回傳 [(橋, 結果)]。"""
    filled = index.get('by_id') or {}
    jobs = [(row, basic or row['id'] in filled) for row in rows]
    before = getattr(win, 'list_sheet', ''), getattr(win, '_sheet_book', None)      # 目前開啟的橋：掃描完還原
    try:
        return _to_google(win, jobs) if win.list_is_google() else _to_excel(win, jobs)
    finally:
        win.list_sheet, win._sheet_book = before


def _to_excel(win, jobs):
    """本機 Excel：每座橋各跑一次總表批次（只在這座橋的工作表找列）。"""
    path, results = win.list_ready(True), []
    if path is None:
        return [(row, '沒有寫入') for row, _basic in jobs]
    win.stop_requested = False
    for row, basic in jobs:
        if win.stop_requested:
            results.append((row, '已停止'))
            continue
        try:
            book = bridge_list.open_book(path)
            missing = row['sheet'] not in book.sheetnames or bridge_list.find_row(book, row['id'], only=row['sheet'])[0] is None
        except bridge_list.ListError as error:
            results.append((row, f'失敗：{error}'))
            continue
        if missing:                                       # 不改用橋名找列：改建新橋與舊橋同名時會寫到舊橋
            results.append((row, '總表找不到這個二代系統ID，請重新計算檢測進度後再試'))
            continue
        found = win.run_list_batch([(row['id'], row['name'])], f"{TITLE}（{row['name'] or row['id']}）", False, path,
                                   book, row['sheet'], basic)
        results.append((row, next(iter(found.values()), '總表無法開啟或存檔，請關閉 Excel 後再試')))
    win.refresh_list_status()
    return results


def _to_google(win, jobs):
    """Google 試算表：只用二代系統ID 找列寫入。單座失敗不影響其他座；登入逾時或按停止就結束。"""
    client = win.google_client()
    if client is None:
        return [(row, '尚未設定 Google 試算表連線') for row, _basic in jobs]
    results, done, stopped = [], 0, False
    win.stop_requested = False
    win._begin_batch_progress(TITLE, len(jobs))
    try:
        for number, (row, basic) in enumerate(jobs, 1):
            label = row['name'] or row['id']
            if win.stop_requested or stopped:
                results.append((row, '已停止'))
                continue
            win._update_batch_progress(number, len(jobs), bridge=label, done=done, failed=len(results) - done,
                                       detail=f'目前處理：{label}（讀取網站資料中…）')
            win.set_busy(True)
            win.list_sheet, win._sheet_book = row['sheet'], None      # 存放資料夾依工作表分開
            try:
                sources = win.list_sources(row['id'], row['name'], basic)
                site = str(sources.basic.get('bridge_name') or '')
                if '已拆除' in site:
                    raise ValueError(f'系統名稱是「{site}」，請確認總表的二代系統ID 是不是舊橋的')
                for line in run_bg(client.sync_bridge, sources, sheet=row['sheet'], id_only=True):
                    win.log(f'橋梁總表：{line}')
                results.append((row, '完成'))
                done += 1
            except SessionExpiredError:
                stopped = True
                results.append((row, '網站登入已逾時，請重新登入後再掃描'))
                win.show_site(True)
                win.view.open(LOGIN_URL)
            except BATCH_ITEM_ERRORS as error:            # 單座失敗記錄後繼續下一座
                results.append((row, f'失敗：{error}'))
                win.log(f'{TITLE}：{label}：{brief_trace(error)}')
            finally:
                win.set_busy(False)
    finally:
        win._batch_state['completed'] = len(results)
        win._batch_state.update(done=done, failed=len(results) - done)
        win._finish_batch_progress(f'{TITLE}：完成 {done}／{len(jobs)} 座', stopped=bool(win.stop_requested or stopped))
        getattr(win, '_google_catalog_cache', {}).pop(client.url, None)
    return results
