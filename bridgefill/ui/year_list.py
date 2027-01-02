"""「建立新年度總表」視窗：左側六個步驟、右側目前這一步。畫面在 year_list_pages，資料處理在 core/year_list。

- 網站只讀取：定期檢測查詢、基本資料，以及沿用「建立前期劣化資料」的唯讀掃描。
- 每一步的結果都存檔，停止、登入逾時或關閉視窗後可以從「總表工具 → 接續上次未完成的建立」接著做。
- 非強制視窗：左側網站要能登入。讀取期間主視窗是「作業中」，其他掃描與送出不能同時進行。"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QDialog, QFileDialog, QHBoxLayout, QLabel, QMessageBox, QPushButton, QStackedWidget, QVBoxLayout, QWidget

from ..core import prior_choice, year_list as yl
from ..core.custom_schema import schema_columns
from ..core.errors import FILE_ERRORS
from ..core.local_files import EXPORTED_LISTS_DIR
from ..site.pages_basic import parse_basic_data
from ..site.scan import basic_urls
from ..site.session import LOGIN_URL
from . import theme
from .fetcher import FetchError, SessionExpiredError
from .progress_ui import run_with_progress
from .year_list_pages import PAGES

TITLE = '建立新年度總表'
SIZE = (1180, 760)
SAVE_EVERY = 10                                        # 讀幾座存一次進度
MAX_FAILS = 5                                          # 連續幾座讀不到就停（多半是網站或帳號的問題）
MAX_PAGES = 1000
STEPS = {'site': (0, 1, 2, 3, 4, 5), 'old': (0, 3, 4, 5), 'blank': (0, 4, 5)}
NEXT = ('下一步', '下一步', '下一步：指定前期', '下一步：產生總表', '建立總表並繼續', '開始建立前期')


def resume_text(win) -> str:
    """選單「接續上次未完成的建立」右邊的說明；沒有可以接續的回傳空白。"""
    state = yl.load(win._active_schedule_dir())
    if not yl.unfinished(state):
        return ''
    return f"{state['settings']['year']}年，第{state['step'] + 1}步"


def open_dialog(win, resume=False):
    """同一時間只開一個；有沒做完的先問要接續還是重新開始。"""
    dialog = getattr(win, '_year_list', None)
    if dialog is not None and dialog.isVisible():
        dialog.raise_()
        dialog.activateWindow()
        return dialog
    if dialog is not None:
        dialog.deleteLater()
    state = yl.load(win._active_schedule_dir())
    if yl.unfinished(state) and not resume:
        box = QMessageBox(QMessageBox.Icon.Question, TITLE, f"上次的 {state['settings']['year']}年總表還沒建立完"
                          f"（第{state['step'] + 1}步），要接續嗎？\n\n重新開始會清掉上次的查詢結果與選擇，已產生的 Excel 不會刪除。", parent=win)
        go = box.addButton('接續上次', QMessageBox.ButtonRole.AcceptRole)
        again = box.addButton('重新開始', QMessageBox.ButtonRole.DestructiveRole)
        box.addButton('取消', QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() not in (go, again):
            return None
        resume = box.clickedButton() is go
    win._year_list = YearListDialog(win, state if resume and state else None)
    win._year_list.show()
    return win._year_list


class YearListDialog(QDialog):
    def __init__(self, win, state=None):
        super().__init__(win, Qt.WindowType.Window)
        self.win, self.job, self.closing = win, '', False
        this = datetime.now().year - 1911
        self.years = [this + 1, this, this - 1]
        self.state = state or yl.new_state(this)
        if self.state['settings']['year'] not in self.years:
            self.years.append(self.state['settings']['year'])
        self.old, self.more = [], []
        self.setWindowTitle(TITLE)
        self.setMinimumSize(760, 560)
        screen = win.screen().availableGeometry() if win.screen() else None
        self.resize(min(SIZE[0], screen.width() - 40) if screen else SIZE[0], min(SIZE[1], screen.height() - 60) if screen else SIZE[1])
        self._build()
        self.timer = QTimer(self)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self.show_batch)
        step = self.state['step'] if self.load_old() else 0
        self.go(step)

    def _build(self):
        rail = QWidget()
        rail.setFixedWidth(236)
        side = QVBoxLayout(rail)
        side.setContentsMargins(10, 14, 10, 10)
        self.rail = []
        for n, (_page, head, text) in enumerate(PAGES):
            button = QPushButton()
            button.setMinimumHeight(58)
            button.clicked.connect(lambda _=False, i=n: self.jump(i))
            button.setToolTip(text)
            side.addWidget(button)
            self.rail.append((button, head, text))
        side.addStretch()
        self.stack = QStackedWidget()
        self.pages = [page(self) for page, _head, _text in PAGES]
        for page in self.pages:
            self.stack.addWidget(page)
        self.back, self.forward = QPushButton('上一步'), QPushButton()
        self.forward.setMinimumWidth(190)
        for button in (self.back, self.forward):
            button.setMinimumHeight(36)
            button.setAutoDefault(False)
        self.back.clicked.connect(self.go_back)
        self.forward.clicked.connect(self.next)
        self.status = QLabel('進度會自動保存，關閉後可以接續')
        self.status.setWordWrap(True)
        self.status.setStyleSheet('color:#475569;')
        foot = QHBoxLayout()
        foot.setContentsMargins(16, 8, 16, 12)
        foot.addWidget(self.back)
        foot.addWidget(self.status, 1, Qt.AlignmentFlag.AlignCenter)
        foot.addWidget(self.forward)
        body = QHBoxLayout()
        body.setSpacing(0)
        body.addWidget(rail)
        body.addWidget(self.stack, 1)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(body, 1)
        lay.addLayout(foot)

    # ---------------------------------------------------------------- 換步驟
    def steps(self):
        page = self.pages[0]
        mode = page.mode() if self.stack.currentWidget() is page and page.year.count() else self.state['settings']['mode']
        has_old = bool(page.old.text()) if self.stack.currentWidget() is page else bool(self.old)
        return [s for s in STEPS[mode] if s != 2 or has_old]

    def show_rail(self):
        now, used = self.stack.currentIndex(), self.steps()
        for n, (button, head, text) in enumerate(self.rail):
            done = n in used and (n < now or self.state['finished'])
            button.setText(f"{'✓' if done else n + 1}　{head}\n　　{text if n in used else '這次不需要'}")
            button.setEnabled(not self.job and n in used and n <= max(self.state['step'], now))
            back, ink = ('#e3effb', '#00407a') if n == now else ('transparent', '#0b6a0b' if done else '#334155' if n in used else '#64748b')
            button.setStyleSheet(f'QPushButton{{text-align:left; border:none; border-radius:6px; padding:6px 10px; background:{back};'
                                 f' color:{ink}; font-weight:{"bold" if n == now else "normal"};}}')

    def show_buttons(self):
        now = self.stack.currentIndex()
        text = NEXT[now]
        if now == 0 and self.pages[0].mode() == 'site':
            text = '下一步：查詢網站'
        elif now == 1 and not (self.searched() and not self.todo()):
            text = '接續查詢' if self.state['records'] else '開始查詢'
        elif now == 4 and self.created():
            text = '下一步：前期建檔'
        elif now == 5:
            total, built = self.built()
            text = '重新檢查總表' if not total else '完成並關閉' if built >= total else '接續建立前期' if built else NEXT[5]
        self.forward.setText('停止' if self.job else text)
        (theme.danger if self.job else theme.primary)(self.forward)
        self.back.setEnabled(not self.job and now > 0)
        self.stack.currentWidget().setEnabled(not self.job)
        self.show_rail()

    def go(self, step):
        """切到某一步並重畫；state['step'] 記做到最遠的一步。"""
        self.stack.setCurrentIndex(step)
        self.pages[step].load()
        self.state['step'] = max(self.state['step'], step)
        self.save()
        self.status.setText('進度會自動保存，關閉後可以接續')
        self.show_buttons()

    def go_back(self):
        used = self.steps()
        now = self.stack.currentIndex()
        self.go(max([s for s in used if s < now], default=0))

    def jump(self, step):
        """點左側：往回直接切換；往後要先確認目前這一步。"""
        now = self.stack.currentIndex()
        if self.job or step == now or (step > now and not self.pages[now].keep()):
            self.show_buttons()
            return
        if now == 2 and step > now and not self.read_more():
            return
        if step > self.state['step']:                      # 改了設定，後面的步驟要重做
            step = [s for s in self.steps() if s > now][0]
        self.go(step if step in self.steps() else 0)

    def next(self):
        now = self.stack.currentIndex()
        if self.job:
            self.status.setText('停止中，完成目前這一頁後停止…')
            self.win.stop()
            return
        if now == 1 and not (self.searched() and not self.todo()):
            self.search()
            return
        if now == 4:
            if self.created() or self.create():
                self.go(5)
            return
        if now == 5:
            self.build_prior()
            return
        if not self.pages[now].keep():
            self.show_buttons()
            return
        if now == 2 and not self.read_more():
            return
        following = [s for s in self.steps() if s > now][0]
        self.go(following)
        if following == 1 and not (self.searched() and not self.todo()):
            self.search()

    def tell(self, text) -> bool:
        QMessageBox.information(self, TITLE, text)
        return False

    def save(self):
        try:
            yl.save(self.win._active_schedule_dir(), self.state)
        except FILE_ERRORS as error:
            self.win.log(f'{TITLE}：進度沒有存成：{error}')

    # ---------------------------------------------------------------- 第1步
    def change_settings(self, new) -> bool:
        s, state = self.state['settings'], self.state
        if new['year'] != s['year']:
            state['output'], state['made'], state['failed'] = '', False, {}
            state['prior'].update(year=new['year'] + 1909, picks={})
        if any(new[k] != s[k] for k in ('year', 'mode', 'start', 'end')):
            state.update(records={}, searched=[], step=0, finished=False)
        elif s['extra'] and not new['extra']:
            state['records'] = {i: r for i, r in state['records'].items() if not r['extra']}
            state['searched'] = [x for x in state['searched'] if x != 'extra']
        if new['old_path'] != s['old_path']:
            state['choices'], self.old = {}, []
        state['settings'] = new
        return self.load_old()

    def load_old(self) -> bool:
        """讀舊總表（只讀）；檔案不在或讀不到時回到第1步。"""
        path = self.state['settings']['old_path']
        if not path or self.state['settings']['mode'] == 'blank':
            self.old = []
        elif not self.old:
            try:
                self.old = run_with_progress(self.win, TITLE, '正在讀取舊總表…', yl.read_old, path)
            except FILE_ERRORS as error:
                return self.tell(f'讀不到舊總表：{path}\n{error}\n\n請重新選擇檔案。')
            if not self.old:
                return self.tell('這個檔案找不到有「橋梁名稱」欄的工作表，請確認是不是橋梁總表。')
        self.more = yl.more_ids(self.state, self.old)
        return True

    def pick_old(self):
        name, _ = QFileDialog.getOpenFileName(self, '選擇舊總表', str(EXPORTED_LISTS_DIR), 'Excel 檔 (*.xlsx)')
        if name:
            self.pages[0].old.setText(name)
            self.show_rail()

    def edit_schema(self):
        self.win.custom_schema_dialog()
        self.pages[0].schema.setText(self.schema_text())

    def schema_text(self) -> str:
        schema = self.win.active_sheet_schema()
        return f'{schema.name}（{len(schema_columns(schema))}欄）'

    # ---------------------------------------------------------------- 第2步：查詢網站
    def searched(self) -> bool:
        done = self.state['searched']
        return 'main' in done and (not self.state['settings']['extra'] or 'extra' in done)

    def todo(self) -> list:
        return yl.unread(self.state, self.more)

    def begin(self, job) -> bool:
        if self.win.busy:
            return self.tell('程式正在處理其他工作，完成後再試。')
        self.job, self.win.stop_requested = job, False
        self.win.set_busy(True)
        self.show_buttons()
        return True

    def end(self):
        self.job = ''
        self.win.set_busy(False)
        self.save()
        if self.closing:
            self.close()
            return
        self.pages[self.stack.currentIndex()].load()
        self.show_buttons()

    def retry(self):
        for ident in yl.unknown_cycles(self.state, self.more):
            if self.state['basics'][ident].get('error'):
                del self.state['basics'][ident]
        self.search()

    def search(self):
        """查詢還沒查過的期間，再逐座讀基本資料。"""
        if not self.begin('search'):
            return
        problem = ''
        try:
            s = self.state['settings']
            spans = [('main', s['start'], s['end'])]
            if s['extra']:
                spans.append(('extra', f"{s['year'] + 1910}-01-01", f"{s['year'] + 1910}-12-31"))
            for name, start, end in spans:
                if name not in self.state['searched'] and not self.win.stop_requested:
                    self.search_range(name, start, end)
            if self.searched():
                problem = self.read_basics(self.todo())
        except SessionExpiredError:
            problem = self.logged_out()
        except (FetchError, PermissionError, ValueError) as error:
            problem = f'查詢沒有完成：{error}'
        finally:
            self.end()
        if problem:
            self.win.log(f'{TITLE}：{problem}')
            self.tell(problem)

    def search_range(self, name, start, end):
        page = self.pages[1]

        def show(number, total, _records, _info):
            page.bar.setRange(0, max(total, number))
            page.bar.setValue(number)
            page.head.setText(f'正在查詢 {start} ～ {end}')
            page.detail.setText(f'第 {number}／{total} 頁')
        found = self.win.fetcher.search_by_date_range(start, end, on_page=show, max_pages=MAX_PAGES, stopped=lambda: self.win.stop_requested)
        if self.win.stop_requested:
            return                                         # 這段期間沒讀完：不採用，下次重查
        got, total = len({r.inspect_id for r in found['records']}), found['total_count']
        self.win.log(f'{TITLE}：{start}～{end} 網站 {total} 筆，讀到 {got} 筆')
        if got < total and QMessageBox.question(
                self, TITLE, f'網站顯示 {total} 筆，只讀到 {got} 筆，可能會漏掉橋梁。\n\n建議按「否」停下來再查一次。仍要使用讀到的資料嗎？') \
                != QMessageBox.StandardButton.Yes:
            raise FetchError(f'{start} ～ {end} 只讀到 {got}／{total} 筆，沒有採用')
        yl.add_records(self.state, found['records'], extra=name == 'extra')
        self.state['searched'].append(name)
        self.save()

    def read_basics(self, idents) -> str:
        """逐座讀基本資料頁；單座失敗記下原因繼續，連續失敗就停。回傳要告訴使用者的問題（沒有回傳空白）。"""
        page, state, failed = self.pages[1], self.state, []
        names = {**{r['id']: r['name'] for r in self.old}, **{i: r['name'] for i, r in state['records'].items()}}
        for number, ident in enumerate(idents, 1):
            if self.win.stop_requested:
                break
            text = f'正在讀取基本資料 {number}／{len(idents)}：{names.get(ident, ident)}'
            page.head.setText('正在讀取檢測週期與基本資料')
            page.detail.setText(text)
            self.status.setText(text)
            page.bar.setRange(0, len(idents))
            page.bar.setValue(number - 1)
            try:
                values = parse_basic_data(self.win.fetcher.get(basic_urls(ident)['basic'])).values
                if not values.get('site_fields'):
                    raise ValueError('讀到的不是基本資料頁')
                state['basics'][ident], failed = yl.basic_entry(values), []
            except SessionExpiredError:
                raise
            except (FetchError, PermissionError, ValueError) as error:
                if self.win.stop_requested:
                    break
                state['basics'][ident] = {'cycle': None, 'town': '', 'values': {}, 'error': str(error)}
                failed.append(ident)
                self.win.log(f'{TITLE}：{names.get(ident, ident)}（ID {ident}）基本資料讀取失敗：{error}')
                if len(failed) >= MAX_FAILS:
                    for one in failed:
                        del state['basics'][one]           # 當成還沒讀，接續時重讀
                    return f'連續 {MAX_FAILS} 座讀不到基本資料，已停止。請確認網站能開啟、登入的是這個縣市的帳號，再按「接續查詢」。'
            if number % SAVE_EVERY == 0:
                self.save()
        return ''

    def logged_out(self) -> str:
        self.win.show_site(True)
        self.win.view.open(LOGIN_URL)
        return '網站登入已逾時，進度已保存。請在主視窗左側重新登入，再接續。'

    # ---------------------------------------------------------------- 第3～5步
    def read_more(self) -> bool:
        """選擇加入、但查詢結果沒有的橋：補讀基本資料；有週期不明的回第2步確認。回傳能不能往下。"""
        self.more, problem = yl.more_ids(self.state, self.old), ''
        if self.todo():
            if not self.begin('more'):
                return False
            try:
                problem = self.read_basics(self.todo())
            except SessionExpiredError:
                problem = self.logged_out()
            finally:
                self.end()
            if problem or self.todo():
                return self.tell(problem) if problem else False
        if yl.unknown_cycles(self.state, self.more):
            self.go(1)
            return self.tell('新加入的橋有檢測週期不明的，請在這一頁確認。')
        return True

    def items(self) -> list:
        return [] if self.state['settings']['mode'] == 'blank' else yl.compose(self.state, self.old)

    def save_priors(self) -> bool:
        """總表已經產生時，改過的指定前期馬上生效；還沒產生的等建立時再存。"""
        if self.created():
            self.store_priors()
        return True

    def store_priors(self):
        items = self.items()
        prior_choice.save(self.win._active_schedule_dir(), self.state['settings']['year'] + 1911,
                          yl.prior_rules(self.state, items), [i['id'] for i in items if i['id']])

    def output(self) -> Path:
        """存檔位置；沒選過時用「年度＋表單名稱」，同名檔案已存在就加編號。"""
        if self.state['output']:
            return Path(self.state['output'])
        base = self.win.safe_name(f"{self.state['settings']['year']}年度{self.win.active_sheet_schema().name}")
        names = [EXPORTED_LISTS_DIR / f'{base}{tail}.xlsx' for tail in ('', *(f'-{n}' for n in range(2, 100)))]
        return next((p for p in names if not p.exists()), names[-1])

    def created(self) -> bool:
        return bool(self.state['made'] and self.state['output'] and Path(self.state['output']).is_file())

    def pick_output(self):
        name, _ = QFileDialog.getSaveFileName(self, '儲存新總表', str(self.output()), 'Excel 檔 (*.xlsx)')
        if name:
            year = self.state['settings']['year']
            if f'{year}年' not in Path(name).stem:
                self.tell(f'檔名沒有「{year}年」，程式會用它判斷哪一期是本期。請在檔名加上年度。')
                return
            self.state['output'] = str(Path(name).with_suffix('.xlsx'))
            self.pages[4].load()

    def create(self, again=False) -> bool:
        if self.win.busy:
            return self.tell('程式正在處理其他工作，完成後再試。')
        path = self.output()
        if again and QMessageBox.question(self, TITLE, f'會覆蓋這份總表，已經寫入的前期資料要重新建立：\n{path}\n\n要重新產生嗎？') \
                != QMessageBox.StandardButton.Yes:
            return False
        items = self.items()
        try:
            run_with_progress(self, TITLE, f'正在產生新總表（{len(items)} 座）…', yl.write, self.state, items,
                              self.win.active_sheet_schema(), path)
            self.store_priors()
        except FILE_ERRORS as error:
            return self.tell(f'新總表沒有產生：{error}\n\n檔案如果正在 Excel 開啟，請先關閉。')
        self.state.update(output=str(path), made=True, failed={}, finished=False)
        self.save()
        self.win.log(f'{TITLE}：已產生 {path}（{len(items)} 座）')
        self.use_output()
        if again:
            self.go(4)
        return True

    def use_output(self):
        """「工作進度」改用這份本機總表（存放資料夾、作業年度都依它）。"""
        if str(self.win.list_path() or '') != self.state['output'] or self.win.list_is_google():
            self.win.remember_setting('list_mode', 'local')
            self.win.use_list_file(self.state['output'])

    # ---------------------------------------------------------------- 第6步
    def built(self):
        """(座數, 前期已建檔座數)。"""
        if not self.created():
            return 0, 0
        if str(self.win.list_path() or '') != self.state['output']:
            self.use_output()
        total, _ids, built = self.win.list_status_counts() or (0, 0, 0)
        return total, built

    def build_prior(self):
        total, built = self.built()
        if not total:
            self.tell('總表還沒有橋，或檔案正在 Excel 開啟。請確認後再試。')
            return
        if built >= total:
            self.state['finished'] = True
            self.save()
            self.close()
            return
        if self.win.busy:
            self.tell('程式正在處理其他工作，完成後再試。')
            return
        self.use_output()
        self.job = 'build'
        self.show_buttons()
        self.timer.start()
        self.win.building_year = str(self.state['settings']['year'] + 1911)
        try:
            results = self.win.batch_prior_only('（全部工作表）', ask=False)
        finally:
            self.win.building_year = ''
            self.timer.stop()
            self.job = ''
        self.state['failed'] = {name: text for name, text in results.items() if text not in ('完成', '已停止')}
        self.save()
        if self.closing:
            self.close()
            return
        self.pages[5].load()
        self.show_buttons()
        if not results:
            self.tell('沒有寫入總表。檔案如果正在 Excel 開啟，請先關閉再試。')

    def show_batch(self):
        now = getattr(self.win, '_batch_state', None) or {}
        if self.job == 'build' and now.get('active'):
            page = self.pages[5]
            page.bar.setRange(0, max(now['total'], 1))
            page.bar.setValue(now['completed'])
            page.head.setText(f"正在建立前期資料：{now['completed']}／{now['total']} 座")
            page.detail.setText(f"目前：{now.get('current_bridge') or ''}　失敗 {now['failed']} 座")

    def open_output(self):
        if self.created():
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.state['output']))

    def fix_one(self):
        """重建一座橋的前期（同選單的「單筆資料修正」），作業年度以這份總表為準。"""
        if not self.created() or self.win.busy:
            return
        self.use_output()
        self.win.building_year = str(self.state['settings']['year'] + 1911)
        try:
            done = self.win.rebuild_prior()
        finally:
            self.win.building_year = ''
        for name, text in done.items():
            self.state['failed'].pop(name, None)
            if text != '完成':
                self.state['failed'][name] = text
        self.save()
        self.pages[5].load()
        self.show_buttons()

    # ---------------------------------------------------------------- 關閉
    def reject(self):
        self.close()

    def closeEvent(self, event):
        if self.job:                                       # 讀取途中：先停止，停好再關
            self.closing = True
            self.win.stop()
            self.status.setText('停止中，停好後會自動關閉…')
            event.ignore()
            return
        now = self.stack.currentIndex()
        if now == 0 and self.state['step'] == 0:           # 第1步還沒按下一步：選擇也留著
            self.state['settings'].update(self.pages[0].values())
        self.save()
        event.accept()
