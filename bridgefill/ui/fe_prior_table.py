"""資料下載頁「現場檢測資料(前期)」的橋梁清單：鄉鎮、跨數、分跨切換、下橋路徑、前期日期、缺失數（獨立元件）。

加入橋梁後自動補資料：總表的跨數與下橋路徑、本機已建檔的前期（輸出檢測資料時直接沿用，不查網站）。"""
from __future__ import annotations

from PySide6.QtGui import QColor
from PySide6.QtWidgets import QButtonGroup, QHBoxLayout, QPushButton, QTableWidgetItem, QWidget

from ..core.errors import FILE_ERRORS
from ..core.prior_sheet import detect_multi_span
from ..core.scheduler import display_township
from .fe_runner import DONE, FAILED, GOING, NONE, PART, WAIT
from .ui_constants import run_bg

HEADS = ('鄉鎮', '橋梁名稱', '跨數', '檢測資料', '下橋路徑', '前期日期', '缺失數', '狀態')
MODE_COL, PATH_COL = 3, 4
MODES = (('span', '分跨'), ('flat', '不分跨'))
WORST = (GOING, FAILED, PART, WAIT, DONE, NONE)             # 一座橋多個項目：狀態欄顯示最需要注意的
LOCAL_YEARS = 3                                             # 兩年一檢：更早的本機前期可能不是最近一期，改查網站


def span_number(text) -> int:
    text = str(text or '').strip()
    return int(text) if text.isdigit() else 0


def list_info(row) -> dict:
    """總表一座橋（選橋清單或總表目錄的一筆）→ 表格要用的資料。"""
    return {'listed': True, 'town': display_township(row.get('sheet') or ''), 'spans': span_number(row.get('spans')),
            'path': str(row.get('access_path') or '').strip(), 'aux': str(row.get('access_aux') or '').strip()}


def only_match(rows, job, name_key, town_key):
    """依二代系統ID 找；清單的橋沒有 ID 時用橋名（有鄉鎮就一起比），剛好一座才算。"""
    if job.inventory_id:
        return next((r for r in rows if str(r.get('inventory_id') or '') == job.inventory_id), None)
    found = [r for r in rows if r.get(name_key) == job.name
             and (not job.sheet or display_township(r.get(town_key) or '')[:2] == display_township(job.sheet)[:2])]
    return found[0] if len(found) == 1 else None


class PriorTable:
    def __init__(self, page):
        self.page, self.win, self._filling = page, page.win, False

    # ---------------------------------------------------------------- 補資料
    def fill_info(self):
        """清單有新加入的橋時補上本機前期與總表資料；讀不到只提示，不影響下載。"""
        if self._filling or self.page.running:
            return
        self._filling = True
        try:
            self._fill_local([j for j in self.page.jobs if 'local' not in j.info])
            self._fill_list([j for j in self.page.jobs if 'listed' not in j.info])
        finally:
            self._filling = False

    def _fill_local(self, jobs):
        if not jobs:
            return
        try:
            entries = run_bg(self.win._discover_prior_entries)
            oldest = int(self.win.this_year()) - LOCAL_YEARS
        except FILE_ERRORS as error:
            self.win.log(f'資料下載：本機前期清單讀不到：{error}')
            return
        for job in jobs:
            entry = only_match(entries, job, 'bridge', 'township')
            year = str((entry or {}).get('date') or '')[:4]
            fresh = year.isdigit() and int(year) >= oldest
            job.info['local'] = fresh
            if fresh and job.bridge is None:
                job.local, job.dates['prior'] = entry, entry.get('date') or ''
                job.name = job.name or entry.get('bridge') or ''

    def _fill_list(self, jobs):
        """輸入橋名、ID 或從排程帶入的橋：到目前總表找跨數與下橋路徑（Google 試算表 5 分鐘內沿用快取）。"""
        win = self.win
        if not jobs or not hasattr(win, '_read_bridge_catalog'):
            return
        google = win.list_is_google()
        client, path = win.google_client() if google else None, None if google else win.list_path()
        rows = []
        if client is not None or (path and path.is_file()):
            try:
                rows = win._read_bridge_catalog(google, client, path, parent=self.page).get('bridges') or []
            except FILE_ERRORS as error:
                win.log(f'資料下載：總表讀不到，下橋路徑先留空：{error}')
                self.page.message.setText('總表讀不到，下橋路徑先留空；下載時會再試一次')
                return
        taken = {j.inventory_id for j in self.page.jobs}
        for job in jobs:
            row = only_match(rows, job, 'name', 'sheet')
            if row is None:
                job.info['listed'] = False
                continue
            job.info.update(list_info(row))
            job.name, job.sheet = job.name or row['name'], job.sheet or row.get('sheet') or ''
            if not job.inventory_id and row.get('inventory_id') not in taken:
                job.inventory_id = str(row.get('inventory_id') or '')

    # ---------------------------------------------------------------- 一座橋的資料
    def spans(self, job) -> tuple[bool | None, int]:
        """→ (是否多跨, 跨數)；還不知道時 (None, 0)。已下載的以檢測資料為準。"""
        if 'prior' in job.scans:
            return detect_multi_span(*job.scans['prior'])
        local = job.local or {}
        count = max(int(job.info.get('spans') or 0), int(local.get('span_count') or 0))
        if local.get('is_multi') or count >= 2:
            return True, count
        return (False, count) if count else (None, 0)

    def defects(self, job):
        if 'prior' not in job.scans:
            return (job.local or {}).get('defects')
        return sum(1 for row in job.scans['prior'][0].get('rows') or [] for d in row.get('defects') or []
                   if d.get('status') == '缺失' or d.get('deterioration'))

    def texts(self, job) -> list[str]:
        multi, count = self.spans(job)
        spans = '待下載' if multi is None else f"{count or '多'} 跨（{'多跨' if multi else '單跨'}）"
        path, aux = self.page.prior.access_of(job)
        found = self.defects(job)
        town = job.info.get('town') or display_township(job.sheet) or (job.local or {}).get('township') or '—'
        return [town, job.name or job.inventory_id, spans, '', ' '.join((path or aux).split()) or '—',
                job.dates.get('prior') or '待下載', '—' if found is None else f'{found} 筆', '']

    # ---------------------------------------------------------------- 顯示
    def draw_row(self, y):
        from .fe_page import SHORT, STATE_TEXT, state_colors
        page, table = self.page, self.page.table
        job, items = page.jobs[y], page.chosen()
        states = [job.state('prior', i) for i in items]
        worst = next((s for s in WORST if s in states), WAIT)
        for x, value in enumerate(self.texts(job)):
            cell = QTableWidgetItem(STATE_TEXT[worst] if x == len(HEADS) - 1 else value)
            if x == 1:
                cell.setToolTip(f'二代系統ID：{job.inventory_id or "待查詢"}')
            elif x == PATH_COL:
                path, aux = page.prior.access_of(job)
                cell.setToolTip('\n'.join(t for t in (path, f'輔助設備：{aux}' if aux else '') if t) or '總表沒有填這座橋的下橋路徑')
            elif x == 5 and job.local is not None:
                cell.setToolTip('這台電腦已有這一期的前期資料，直接沿用；要重新查網站請按「全部重新下載」')
            elif x == len(HEADS) - 1:
                cell.setToolTip('\n'.join(f"{SHORT[i]}：{STATE_TEXT[s]} {job.notes.get(('prior', i), '')}".rstrip()
                                          for i, s in zip(items, states)))
                if worst in state_colors():
                    cell.setForeground(QColor(state_colors()[worst]))
            table.setItem(y, x, cell)
        self._draw_mode(y, job)

    def _draw_mode(self, y, job):
        """分跨／不分跨的切換鈕；單跨橋沒有分跨版面，固定不分跨。"""
        multi, _count = self.spans(job)
        box = QWidget()
        lay = QHBoxLayout(box)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(0)
        group = QButtonGroup(box)
        current = 'flat' if multi is False else job.mode or 'span'
        for key, text in MODES:
            button = QPushButton(text)
            button.setObjectName('ModeCell')
            button.setCheckable(True)
            button.setChecked(key == current)
            button.setEnabled(multi is not False and not self.page.running)
            button.setAccessibleName(f'{job.name}：{text}')
            button.setToolTip('單跨橋固定用不分跨' if multi is False else '這座橋的檢測資料版面')
            button.clicked.connect(lambda _=False, j=job, k=key: self.set_mode(j, k))
            group.addButton(button)
            lay.addWidget(button)
        self.page.table.setCellWidget(y, MODE_COL, box)

    def set_mode(self, job, mode):
        job.mode = mode
        self.page.draw_all_mode()

    def switchable(self):
        """可以選分跨的橋（還不知道跨數的也算，下載後是單跨會自動用不分跨）。"""
        return [j for j in self.page.jobs if self.spans(j)[0] is not False]

    def switch_all(self):
        jobs = self.switchable()
        mode = 'flat' if any((j.mode or 'span') == 'span' for j in jobs) else 'span'
        for job in jobs:
            job.mode = mode
        for y in range(len(self.page.jobs)):
            self._draw_mode(y, self.page.jobs[y])
        self.page.draw_all_mode()

    def switch_text(self) -> str:
        any_span = any((j.mode or 'span') == 'span' for j in self.switchable())
        return '多跨橋全部改為不分跨' if any_span else '多跨橋全部改為分跨'
