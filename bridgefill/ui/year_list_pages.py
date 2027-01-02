"""「建立新年度總表」六個步驟的畫面。每一頁只負責顯示與收集選擇，讀網站、存檔由 year_list.YearListDialog 處理。

每頁：load() 依目前進度重畫；keep() 把畫面上的選擇存回 state（離開這一步時呼叫，回傳 False 表示還不能往下）。"""
from __future__ import annotations

from collections import Counter

from PySide6.QtCore import QDate, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDateEdit, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QProgressBar, QPushButton, QRadioButton, QSizePolicy, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from ..core import year_list as yl
from .review_card import WheelSafeCombo

KIND_TEXT = {'id': ('ID不同', '#8a4b00'), 'name': ('橋名不同', '#8a4b00'), 'exempt': ('舊總表標示異動', '#b3261e'),
             'old': ('只有舊總表有', '#b3261e')}
MONTHS = (24, 12)


def note(text='', color='#475569'):
    label = QLabel(text)
    label.setWordWrap(True)
    label.setStyleSheet(f'color:{color};')
    return label


def title(text=''):
    label = QLabel(text)
    label.setWordWrap(True)
    label.setStyleSheet('font-size:13pt; font-weight:bold; color:#0f2c4c;')
    return label


def table(heads, stretch=1):
    view = QTableWidget(0, len(heads))
    view.setHorizontalHeaderLabels(heads)
    view.verticalHeader().setVisible(False)
    view.verticalHeader().setDefaultSectionSize(34)
    view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    view.setAlternatingRowColors(True)
    view.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    view.horizontalHeader().setSectionResizeMode(stretch, QHeaderView.ResizeMode.Stretch)
    return view


def fill(view, rows, colors=None):
    view.setRowCount(len(rows))
    for r, row in enumerate(rows):
        for c, value in enumerate(row):
            item = QTableWidgetItem(str(value if value is not None else ''))
            if colors and c == 0 and colors[r]:
                item.setForeground(colors[r])
            view.setItem(r, c, item)


def combo(options, current, changed):
    """表格內的下拉：options [(代號, 文字)]；滾輪不會誤改。"""
    box = WheelSafeCombo()
    for code, text in options:
        box.addItem(text, code)
    box.setCurrentIndex(max(box.findData(current), 0))
    box.currentIndexChanged.connect(lambda _n: changed(box.currentData()))
    return box


class Page(QWidget):
    def __init__(self, dialog):
        super().__init__()
        self.dialog = dialog
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(22, 18, 22, 14)
        self.lay.setSpacing(10)
        self.build()

    @property
    def state(self):
        return self.dialog.state

    def build(self):
        raise NotImplementedError

    def load(self):
        pass

    def keep(self) -> bool:
        return True

    def cards(self, options):
        """並排的單選卡片：options [(代號, 標題, 說明)]，回傳 {代號: 單選鈕}。"""
        host, group, made = QWidget(), QButtonGroup(self), {}
        host.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        row = QHBoxLayout(host)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)
        for code, head, text in options:
            frame = QFrame()
            frame.setObjectName('BasicBar')
            box = QVBoxLayout(frame)
            button = QRadioButton(head)
            button.setStyleSheet('font-weight:bold;')
            group.addButton(button)
            box.addWidget(button)
            box.addWidget(note(text))
            box.addStretch()
            row.addWidget(frame, 1)
            made[code] = button
        self.lay.addWidget(host)
        return made


class SourcePage(Page):
    """第1步：年度、建立方式、查詢期間與舊總表。"""

    def build(self):
        self.lay.addWidget(title('要怎麼建立？'))
        self.modes = self.cards((
            ('site', '從網站查詢建立（建議）', '查出指定期間檢測過的橋，依區鄉分工作表，再抓前期資料。'),
            ('old', '用指定的舊總表建立', '橋梁名單與工作表都照你選的舊總表。標示免檢、已拆除等異動的橋不帶入。'),
            ('blank', '建立空白總表', '只產生欄位格式，橋名自己填。')))
        form = QGridLayout()
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(10)
        form.setColumnStretch(1, 1)
        self.year = QComboBox()
        for year in self.dialog.years:
            self.year.addItem(f'{year}年（{year + 1911}）', year)
        self.start, self.end = (QDateEdit(calendarPopup=True, displayFormat='yyyy-MM-dd') for _ in range(2))
        self.extra = QCheckBox()
        self.old = QLineEdit(readOnly=True)
        self.old.setPlaceholderText('沒有舊總表可以留空')
        self.pick, self.clear = QPushButton('選擇檔案…'), QPushButton('清除')
        self.sheets = QLineEdit()
        self.sheets.setPlaceholderText('例：西螺、莿桐（不填就只有一個「橋梁總表」）')
        self.schema = QLabel()
        self.edit_schema = QPushButton('編輯欄位…')

        def line(*widgets):
            host = QWidget()
            lay = QHBoxLayout(host)
            lay.setContentsMargins(0, 0, 0, 0)
            for w in widgets:
                lay.addWidget(w, 1 if isinstance(w, QLineEdit) else 0)
            if not any(isinstance(w, QLineEdit) for w in widgets):
                lay.addStretch()
            return host
        self.rows = {}
        for n, (name, text, host) in enumerate((
                ('year', '新總表年度', line(self.year)),
                ('range', '查詢期間', line(self.start, QLabel('～'), self.end)),
                ('extra', '', line(self.extra)),
                ('old', '舊總表', line(self.old, self.pick, self.clear)),
                ('sheets', '工作表名稱', line(self.sheets)),
                ('schema', '總表欄位', line(self.schema, self.edit_schema)))):
            label = QLabel(f'<b>{text}</b>')
            form.addWidget(label, n, 0)
            form.addWidget(host, n, 1)
            self.rows[name] = (label, host)
        self.lay.addLayout(form)
        self.hint = note()
        self.lay.addWidget(self.hint)
        self.lay.addStretch()
        self.year.currentIndexChanged.connect(self.year_changed)
        for button in self.modes.values():
            button.toggled.connect(self.refresh)
        self.pick.clicked.connect(self.dialog.pick_old)
        self.clear.clicked.connect(lambda: self.old.setText(''))
        self.edit_schema.clicked.connect(self.dialog.edit_schema)

    def mode(self):
        return next((k for k, b in self.modes.items() if b.isChecked()), 'site')

    def year_changed(self):
        year = self.year.currentData()
        self.start.setDate(QDate(year + 1909, 1, 1))
        self.end.setDate(QDate(year + 1909, 12, 31))
        self.refresh()

    def refresh(self):
        mode, year = self.mode(), self.year.currentData()
        shown = {'site': ('year', 'range', 'extra', 'old', 'schema'), 'old': ('year', 'old', 'schema'),
                 'blank': ('year', 'sheets', 'schema')}[mode]
        for name, pair in self.rows.items():
            for widget in pair:
                widget.setVisible(name in shown)
        self.extra.setText(f'另查{year - 1}年，補上{year - 2}年沒有的12個月檢測一次的橋')
        self.hint.setText({
            'site': f'需要先登入網站。查到的範圍依登入帳號的管理機關，一次建立一個縣市。{year - 2}年的舊總表用來比對增減、帶入'
                    '下橋路徑與淨高；舊總表在 Google 試算表時，先按「輸出Excel檔…」存成 Excel 再選。',
            'old': '不查詢網站的橋梁名單；前期要用哪一期在第4步選。', 'blank': '建立後用 Excel 填入橋名，再做第6步。'}[mode])
        self.dialog.show_rail()

    def load(self):
        s = self.state['settings']
        for widget in (self.year, *self.modes.values()):
            widget.blockSignals(True)
        self.year.setCurrentIndex(max(self.year.findData(s['year']), 0))
        self.modes[s['mode']].setChecked(True)
        for widget in (self.year, *self.modes.values()):
            widget.blockSignals(False)
        self.start.setDate(QDate.fromString(s['start'], 'yyyy-MM-dd'))
        self.end.setDate(QDate.fromString(s['end'], 'yyyy-MM-dd'))
        self.extra.setChecked(s['extra'])
        self.old.setText(s['old_path'])
        self.sheets.setText(s['sheets'])
        self.schema.setText(self.dialog.schema_text())
        self.refresh()

    def values(self):
        return {'year': self.year.currentData(), 'mode': self.mode(), 'start': self.start.date().toString('yyyy-MM-dd'),
                'end': self.end.date().toString('yyyy-MM-dd'), 'extra': self.extra.isChecked(), 'old_path': self.old.text().strip(),
                'sheets': self.sheets.text().strip()}

    def keep(self):
        new = self.values()
        if new['mode'] == 'site' and new['start'] > new['end']:
            return self.dialog.tell('查詢期間的開始日期比結束日期晚，請修改。')
        if new['mode'] == 'old' and not new['old_path']:
            return self.dialog.tell('請先選擇舊總表。')
        return self.dialog.change_settings(new)


class SearchPage(Page):
    """第2步：查詢進度、各工作表座數與週期待確認的橋。"""

    def build(self):
        self.head, self.bar, self.detail = title(), QProgressBar(), note()
        self.sums = table(['工作表', '檢測週期', '座數'], 0)
        self.ask = QLabel()
        self.ask.setStyleSheet('font-weight:bold; color:#b3261e;')
        self.list = table(['橋梁', '二代系統ID', '所在區鄉', '原因', '檢測週期'], 0)
        self.retry = QPushButton('重新讀取失敗的橋')
        self.retry.clicked.connect(self.dialog.retry)
        for widget, stretch in ((self.head, 0), (self.bar, 0), (self.detail, 0), (self.sums, 3), (self.ask, 0), (self.list, 2)):
            self.lay.addWidget(widget, stretch)
        self.lay.addWidget(self.retry, 0, Qt.AlignmentFlag.AlignLeft)

    def load(self):
        state, todo = self.state, self.dialog.todo()
        sites = yl.site_bridges(state)
        done = self.dialog.searched() and not todo
        self.head.setText(f'查詢完成，共 {len(sites)} 座' if done else '還沒查詢完' if state['records'] else '還沒開始查詢')
        self.bar.setRange(0, max(len(state['records']), 1))
        self.bar.setValue(len(state['records']) - len(todo))
        extra = [r for r in state['records'].values() if r['extra']]
        text = (f"指定期間查到 {len(state['records']) - len(extra)} 座；"
                            + (f"{state['settings']['year'] - 1}年另有 {len(extra)} 座，其中 {sum(r['id'] in sites for r in extra)} 座"
                               '是12個月檢測一次，已加入。' if extra else '')
                            + (f'還有 {len(todo)} 座沒讀到基本資料。' if todo else ''))
        self.detail.setText(text if state['records'] else '按右下角的按鈕開始。只讀取網站，中途停止後可以接續。')
        unsure = yl.unknown_cycles(state, self.dialog.more) if not todo else []
        self.retry.setVisible(any((state['basics'].get(i) or {}).get('error') for i in unsure))
        towns, months = Counter(), {}
        for ident, record in sites.items():
            length = yl.cycle(state, ident)
            if not length:
                continue
            name = yl.STRONG if length <= yl.STRONG_MONTHS else record['town'] or yl.NO_TOWN
            towns[name] += 1
            months.setdefault(name, set()).add(length)
        names = sorted(towns, key=lambda t: (t == yl.STRONG, -towns[t]))
        fill(self.sums, [(t, '、'.join(f'{m}月/次' for m in sorted(months[t])), towns[t]) for t in names])
        self.ask.setVisible(bool(unsure))
        self.list.setVisible(bool(unsure))
        self.ask.setText(f'{len(unsure)} 座沒有讀到檢測週期，請確認：')
        old_names = {r['id']: r for r in self.dialog.old}
        rows = [state['records'].get(i) or old_names.get(i) or {'name': i, 'town': ''} for i in unsure]
        fill(self.list, [(r['name'], i, r['town'], (state['basics'].get(i) or {}).get('error') or '網站沒有填寫', '')
                         for i, r in zip(unsure, rows)])
        for n, ident in enumerate(unsure):
            self.list.setCellWidget(n, 4, combo([(0, '請選擇'), *((m, f'{m}月/次') for m in MONTHS)], 0,
                                                lambda value, i=ident: self.picked.__setitem__(i, value)))
        self.picked = {}

    def keep(self):
        if not self.dialog.searched() or self.dialog.todo():
            return self.dialog.tell('還沒查詢完，請先完成查詢。')
        self.state['cycles'].update({k: v for k, v in self.picked.items() if v})
        left = yl.unknown_cycles(self.state, self.dialog.more)
        if left:
            self.load()
            return self.dialog.tell(f'還有 {len(left)} 座沒有確認檢測週期。')
        return True


class ComparePage(Page):
    """第3步：網站與舊總表的差異。"""

    def build(self):
        self.head, self.sum = title(), note()
        top = QHBoxLayout()
        self.kind = QComboBox()
        for code, text in (('', '全部差異'), *((k, t) for k, (t, _c) in KIND_TEXT.items())):
            self.kind.addItem(text, code)
        self.add, self.skip = QPushButton('選取的改為加入'), QPushButton('選取的改為不加入')
        for widget in (QLabel('顯示'), self.kind):
            top.addWidget(widget)
        top.addStretch()
        for widget in (self.add, self.skip):
            top.addWidget(widget)
        self.list = table(['情形', '橋梁', '網站', '舊總表', '處理方式'], 1)
        self.lay.addWidget(self.head)
        self.lay.addWidget(self.sum)
        self.lay.addLayout(top)
        self.lay.addWidget(self.list, 1)
        self.kind.currentIndexChanged.connect(self.show_list)
        self.add.clicked.connect(lambda: self.set_all('add'))
        self.skip.clicked.connect(lambda: self.set_all('skip'))

    def load(self):
        self.pairs = yl.compare(yl.site_bridges(self.state), self.dialog.old)
        count = Counter(p['kind'] for p in self.pairs)
        asks = sum(count[k] for k in KIND_TEXT)
        self.head.setText(f'有 {asks} 座需要你確認' if asks else '沒有差異需要確認')
        self.sum.setText(f"兩邊都有且相同 {count['both']} 座；只有網站有 {count['site']} 座（會加入，橋名加註「新增」）"
                         + (f"；舊總表重複的 ID {count['repeat']} 列（只用一列）" if count['repeat'] else '')
                         + '。「只有舊總表有」與「標示異動」的預設不加入。')
        self.show_list()

    def show_list(self):
        want = self.kind.currentData()
        self.shown = [p for p in self.pairs if p['kind'] in KIND_TEXT and (not want or p['kind'] == want)]
        rows, colors = [], []
        for p in self.shown:
            site, old, text = p['site'], p['old'], KIND_TEXT[p['kind']]
            mine = f"{site['name']}（{site['id']}）" if site else '—'
            theirs = f"{old['sheet']}：{old['name']}（{old['id'] or '沒有ID'}）" + (f"，{old['reason']}" if old['reason'] else '')
            rows.append((text[0], (site or old)['name'], mine, theirs, ''))
            colors.append(QColor(text[1]))
        fill(self.list, rows, colors)
        for n, p in enumerate(self.shown):
            self.list.setCellWidget(n, 4, combo(yl.CHOICES[p['kind']], yl.choice(self.state, p),
                                                lambda value, pair=p: self.put(pair, value)))

    def put(self, pair, value):
        self.state['choices'][f"{pair['kind']}:{pair['key']}"] = value

    def set_all(self, value):
        """選取的列裡，只有「加入／不加入」的那幾種會改。"""
        rows = {i.row() for i in self.list.selectedIndexes()}
        picked = [self.shown[r] for r in rows if self.shown[r]['kind'] in ('exempt', 'old')]
        if not picked:
            self.dialog.tell('請先選取「只有舊總表有」或「舊總表標示異動」的列（可以按住 Shift 或 Ctrl 多選）。')
            return
        for pair in picked:
            self.put(pair, value)
        self.show_list()


class PriorPage(Page):
    """第4步：前期用哪一期，以及要從舊總表帶入的欄位。"""

    def build(self):
        self.lay.addWidget(title('前期要用哪一期？'))
        self.modes = self.cards((('auto', '自動（建議）', '每座橋用新年度以前最新的一期。'),
                                 ('year', '指定年度', '每座橋都用這一年的檢測；那一年沒有檢測的橋會列為需處理。'),
                                 ('old', '指定舊總表', '直接用第1步那份舊總表的前期觀測，加上當年的新增劣化，不重新掃描網站。')))
        line = QHBoxLayout()
        self.year_label, self.year = QLabel('指定年度'), QComboBox()
        self.warn = note('', '#8a4b00')
        line.addWidget(self.year_label)
        line.addWidget(self.year)
        line.addWidget(self.warn, 1)
        self.lay.addLayout(line)
        top = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText('搜尋橋名、ID 或工作表')
        self.search.setClearButtonEnabled(True)
        self.only = QCheckBox('只看已另外指定的')
        self.rule, self.apply = QComboBox(), QPushButton('套用到選取的橋')
        top.addWidget(self.search, 1)
        for widget in (self.only, QLabel('選取的橋改用'), self.rule, self.apply):
            top.addWidget(widget)
        self.lay.addLayout(top)
        self.list = table(['工作表', '橋梁', '二代系統ID', '檢測週期', '網站上最近的檢測', '使用的前期'], 1)
        self.lay.addWidget(self.list, 1)
        self.old_box = QWidget()
        grid = QGridLayout(self.old_box)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.addWidget(QLabel('<b>從舊總表帶入</b>'), 0, 0)
        self.fields = {}
        for n, (code, text) in enumerate(yl.FIELDS):
            self.fields[code] = QCheckBox(text)
            grid.addWidget(self.fields[code], n // 3, n % 3 + 1)
        self.lay.addWidget(self.old_box)
        for button in self.modes.values():
            button.toggled.connect(self.mode_changed)
        self.year.currentIndexChanged.connect(self.mode_changed)
        self.search.textChanged.connect(self.show_list)
        self.only.toggled.connect(self.show_list)
        self.apply.clicked.connect(self.set_rule)

    def load(self):
        state, year = self.state, self.state['settings']['year']
        self.items = self.dialog.items()
        prior, has_old = state['prior'], bool(self.dialog.old)
        widgets = (self.year, *self.modes.values())
        for widget in widgets:
            widget.blockSignals(True)
        self.year.clear()
        self.rule.clear()
        self.rule.addItem('自動（最新一期）', 'auto')
        for n in range(1, 9):
            self.year.addItem(f'{year - n}年', year - n + 1911)
            self.rule.addItem(f'{year - n}年的檢測', str(year - n + 1911))
        self.year.setCurrentIndex(max(self.year.findData(prior['year']), 0))
        self.modes['old'].setEnabled(has_old)
        self.modes[prior['mode'] if has_old or prior['mode'] != 'old' else 'auto'].setChecked(True)
        for widget in widgets:
            widget.blockSignals(False)
        self.old_box.setVisible(has_old)
        for code, box in self.fields.items():
            box.setChecked(code in state['fields'])
        self.mode_changed()

    def mode_changed(self, *_args):
        prior = self.state['prior']
        prior['mode'] = next((k for k, b in self.modes.items() if b.isChecked()), 'auto')
        prior['year'] = self.year.currentData()
        for widget in (self.year_label, self.year):
            widget.setVisible(prior['mode'] == 'year')
        strong = sum((i['cycle'] or 99) <= yl.STRONG_MONTHS for i in self.items)
        self.warn.setText(f'有 {strong} 座12個月檢測一次的橋，去年可能有更新的檢測；要用最新的，請搜尋「{yl.STRONG}」選取後改成自動。'
                          if strong and prior['mode'] != 'auto' else '')
        self.show_list()

    def used(self, item):
        """(使用的前期文字, 是否另外指定)。"""
        prior, auto = self.state['prior'], yl.auto_date(self.state, item)
        rule = prior['picks'].get(item['id'])
        if rule and rule != 'auto':
            return f'{int(rule) - 1911}年（已指定）', True
        if rule or prior['mode'] == 'auto':
            return (auto or '建檔時用最新一期') + ('（已指定自動）' if rule else ''), bool(rule)
        return (f"{prior['year'] - 1911}年" if prior['mode'] == 'year' else '舊總表' if item['old'] else '舊總表沒有，改用最新一期'), False

    def show_list(self):
        text, rows, self.shown = yl.plain(self.search.text()), [], []
        for item in self.items:
            used, picked = self.used(item)
            if text and text not in yl.plain(f"{item['sheet']} {item['name']} {item['id']}") or self.only.isChecked() and not picked:
                continue
            self.shown.append(item)
            rows.append((item['sheet'], item['name'], item['id'], f"{item['cycle']}月/次" if item['cycle'] else '',
                         next(iter((item['record'] or {}).get('dates', [])), ''), used))
        fill(self.list, rows)

    def set_rule(self):
        picked = [self.shown[r]['id'] for r in {i.row() for i in self.list.selectedIndexes()} if self.shown[r]['id']]
        if not picked:
            self.dialog.tell('請先在清單選取橋梁（可以按住 Shift 或 Ctrl 多選）。')
            return
        prior, rule = self.state['prior'], self.rule.currentData()
        for ident in picked:
            prior['picks'][ident] = rule
            if rule == 'auto' and prior['mode'] == 'auto':
                prior['picks'].pop(ident)
        self.show_list()

    def keep(self):
        if self.dialog.old:
            self.state['fields'] = [code for code, box in self.fields.items() if box.isChecked()]
        return self.dialog.save_priors()


class CreatePage(Page):
    """第5步：各工作表座數與存檔位置。"""

    def build(self):
        self.head, self.detail = title(), note()
        self.sums = table(['工作表', '座數', '新增', '沒有ID'], 0)
        line = QHBoxLayout()
        self.path, self.change = QLineEdit(readOnly=True), QPushButton('變更…')
        for widget, stretch in ((QLabel('<b>儲存位置</b>'), 0), (self.path, 1), (self.change, 0)):
            line.addWidget(widget, stretch)
        self.again = QPushButton('重新產生這份總表…')
        self.again.clicked.connect(lambda: self.dialog.create(again=True))
        self.change.clicked.connect(self.dialog.pick_output)
        self.lay.addWidget(self.head)
        self.lay.addWidget(self.detail)
        self.lay.addWidget(self.sums, 1)
        self.lay.addLayout(line)
        self.lay.addWidget(note('產生新檔，不會修改舊總表，也不會寫入網站。完成後，「工作進度」會切換成這份本機總表。', '#0b5a0b'))
        self.lay.addWidget(self.again, 0, Qt.AlignmentFlag.AlignLeft)

    def load(self):
        items, made = self.dialog.items(), self.dialog.created()
        groups = {}
        for item in items:
            groups.setdefault(item['sheet'], []).append(item)
        blank = self.state['settings']['mode'] == 'blank'
        self.head.setText('已產生新總表' if made else '建立空白總表' if blank else f'即將建立 {len(items)} 座橋')
        self.detail.setText('前面的步驟有修改時，按「重新產生這份總表」才會反映。' if made else '')
        self.detail.setVisible(made)
        self.sums.setVisible(not blank)
        fill(self.sums, [(t, len(g), sum(i['added'] for i in g) or '', sum(not i['id'] for i in g) or '') for t, g in groups.items()]
             + [('合計', len(items), sum(i['added'] for i in items) or '', sum(not i['id'] for i in items) or '')])
        self.path.setText(str(self.dialog.output()))
        self.change.setEnabled(not made)
        self.again.setVisible(made)


class BuildPage(Page):
    """第6步：逐座寫入基本資料與前期檢測資料。"""

    def build(self):
        self.head, self.bar, self.detail = title(), QProgressBar(), note()
        self.list = table(['需處理的橋', '原因'], 1)
        line = QHBoxLayout()
        self.open, self.fix = QPushButton('開啟 Excel'), QPushButton('單筆資料修正…')
        for widget in (self.open, self.fix):
            line.addWidget(widget)
        line.addStretch()
        self.open.clicked.connect(self.dialog.open_output)
        self.fix.clicked.connect(self.dialog.fix_one)
        for widget, stretch in ((self.head, 0), (self.bar, 0), (self.detail, 0), (self.list, 1)):
            self.lay.addWidget(widget, stretch)
        self.lay.addLayout(line)
        self.lay.addWidget(note('完成後先用 Excel 檢查，再上傳成 Google 試算表供多人使用。建檔期間請不要用 Excel 開啟這個檔案。'))

    def load(self):
        total, built = self.dialog.built()
        failed = self.state.get('failed') or {}
        self.bar.setRange(0, max(total, 1))
        self.bar.setValue(built)
        self.head.setText('前期資料都已建立' if total and built >= total else f'前期資料已建立 {built}／{total} 座')
        self.detail.setText('總表還沒有橋，請先用 Excel 填入橋名或二代系統ID。' if not total else
                            '逐座讀取網站的前期、維修紀錄與基本資料後寫入總表，每10座存檔一次，中斷後可以接續。')
        fill(self.list, list(failed.items()))


PAGES = ((SourcePage, '設定來源', '選年度與建立方式'), (SearchPage, '查詢網站', '讀取橋梁與檢測週期'),
         (ComparePage, '比對舊總表', '確認增減與改ID的橋'), (PriorPage, '指定前期', '選前期與帶入的舊資料'),
         (CreatePage, '產生總表', '確認後存成新檔'), (BuildPage, '前期建檔', '寫入基本與前期資料'))
