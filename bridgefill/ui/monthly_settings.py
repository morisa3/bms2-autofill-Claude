"""工作月報的合約設定視窗。"""
from __future__ import annotations

from copy import deepcopy

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton, QSpinBox, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)

from ..core.errors import FILE_ERRORS
from ..core.monthly_profile import COUNT, DAILY, DURATION, SAME, TOWNS, WORKDAY, export_people, parse_day, read_people, roc_text, walk_log
from ..core.monthly_dispatch import BY_COUNT, BY_HAND, NUMERALS, SLOTS, by_dispatch
from . import theme

DATES = ('sign_date', 'start_date')


class MonthlySettingsDialog(QDialog):
    def __init__(self, parent, profile: dict, books: list[str], chosen: list[str], sheet_totals: dict[str, int], people=()):
        super().__init__(parent)
        self.setWindowTitle(f'{profile["county"]}工作月報：合約設定')
        self.resize(720, 750)
        self.profile, self.fields, self.people = deepcopy(profile), {}, sorted({*people, *profile['outsource']})
        tabs = QTabWidget()
        tabs.addTab(self._contract_tab(), '合約')
        tabs.addTab(self._rule_tab(), '人數與進度')
        self.dispatch_table = None
        if by_dispatch(profile):
            tabs.addTab(self._dispatch_tab(), '派工')
        tabs.addTab(self._text_tab(), '文字')
        tabs.addTab(self._tag_tab(), '快速標籤')
        tabs.addTab(self._town_tab(sheet_totals), '各鄉鎮應檢數')
        tabs.addTab(self._book_tab(books, chosen), '資料來源')
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText('儲存')
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('取消')
        theme.primary(buttons.button(QDialogButtonBox.StandardButton.Save))
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addWidget(tabs, 1)
        lay.addWidget(buttons)

    # ---------------------------------------------------------------- 各分頁
    def _line(self, form, key, label, hint=''):
        text = self.profile[key]
        edit = QLineEdit(roc_text(parse_day(text)) or text if key in DATES else text)
        edit.setPlaceholderText(hint)
        self.fields[key] = edit
        form.addRow(label, edit)

    def _number(self, form, key, label, top, suffix='', digits=0, hint=''):
        box = QDoubleSpinBox() if digits else QSpinBox()
        if digits:
            box.setDecimals(digits)
        box.setRange(0, top)
        box.setSuffix(suffix)
        box.setValue(self.profile[key] if digits else int(self.profile[key]))
        box.setToolTip(hint)
        self.fields[key] = box
        form.addRow(label, box)

    def _pick(self, form, key, label, choices):
        combo = QComboBox()
        for value, text in choices:
            combo.addItem(text, value)
        combo.setCurrentIndex(max(0, combo.findData(self.profile[key])))
        self.fields[key] = combo
        form.addRow(label, combo)

    def _contract_tab(self):
        page = QWidget()
        form = QFormLayout(page)
        self._line(form, 'title', '工程名稱')
        self._line(form, 'sign_label', '日期欄名稱', '簽訂約日期、訂約日期、開工日期')
        self._line(form, 'sign_date', '訂約（開工）日期', '例：115.7.1')
        self._line(form, 'start_date', '日曆天起算日', '例：115.9.11，這一天算第 1 天')
        self._number(form, 'duration', '工期', 5000, ' 日曆天', hint='預定進度＝累計日曆天 ÷ 工期；雲林附件也用來算出期限')
        self._number(form, 'total', '應檢車行橋', 99999, ' 座', hint='0：使用「各鄉鎮應檢數」的加總')
        self._number(form, 'walk_total', '應檢人行橋', 99999, ' 座', hint='0：使用「各鄉鎮應檢數」的加總；與車行橋合計為進度的分母')
        log = QPlainTextEdit(self.profile['walk_log'])
        log.setPlaceholderText('總表沒有的人行橋在這裡登記，每行一筆：日期 座數\n例：115.12.10 5')
        log.setMaximumHeight(84)
        self.fields['walk_log'] = log
        form.addRow('人行橋完成紀錄', log)
        self._line(form, 'term_text', '工程期限欄文字', '例：270日曆天；空白則不顯示這一格')
        self._line(form, 'contractor', '承包商')
        self._line(form, 'phone', '電話')
        note = QLabel('工程名稱、承包商與電話只存在這台電腦。累計日曆天由起算日逐日計算；遇到停工，直接在表格改復工當天的天數，後面會接著算。')
        note.setWordWrap(True)
        form.addRow(note)
        return page

    def _rule_tab(self):
        page = QWidget()
        form = QFormLayout(page)
        self._number(form, 'people', '工作日人數（上午、下午各）', 99, ' 人', hint='工作日的預設人數；當天檢測人員換算後較多時用換算的人數')
        self._number(form, 'team_size', '自行檢測：每個檢測人員姓名算', 20, ' 人', hint='網站通常只登錄一位，一組 2 人作業就填 2')
        self.outsource_list = QListWidget()
        self.outsource_list.setFixedHeight(120)
        self.outsource_list.setToolTip('勾選的人員每個姓名算 1 人')
        self._list_people(self.profile['outsource'])
        form.addRow('委外人員（勾選者每人算 1 人）', self.outsource_list)
        row = QHBoxLayout()
        for text, slot, tip in (('匯出人員設定…', self.export_people, '把委外勾選與每個姓名的人數存成檔案（含人名），給其他電腦匯入'),
                                ('匯入人員設定…', self.import_people, '帶入匯出的設定；按「儲存」才會套用')):
            button = QPushButton(text)
            button.setToolTip(tip)
            button.setAutoDefault(False)
            button.clicked.connect(slot)
            row.addWidget(button)
        row.addWidget(QLabel('' if self.people else '更新檢測進度後會列出檢測人員，也可以匯入'), 1)
        form.addRow('', row)
        self._number(form, 'holiday_people', '休假日人數', 99, ' 人', hint='休假日有出勤時，直接在表格改當天人數')
        self._number(form, 'carry_people', '前期彙計人數', 99999, ' 人', hint='程式沒有的更早月份，上午（下午）人數累計')
        if by_dispatch(self.profile):                      # 臺中：進度在「派工」分頁設定
            self._number(form, 'decimals', '進度小數位', 3, ' 位')
            return page
        self._pick(form, 'plan_mode', '預定進度', ((DURATION, '累計日曆天 ÷ 工期'), (DAILY, '每天增加'), (WORKDAY, '只在工作日增加')))
        self._number(form, 'plan_step', '每次增加', 100, ' %', 3)
        self._number(form, 'plan_first', '起算日的預定進度', 100, ' %', 3)
        self._pick(form, 'actual_mode', '實際進度', ((SAME, '同預定進度'), (COUNT, '依完成座數計算')))
        self._number(form, 'base', '基本進度', 100, ' %', 2, '開始檢測前的準備工作占比')
        self._number(form, 'weight', '檢測占比', 100, ' %', 2)
        self._number(form, 'field_share', '檢測占比中，上傳檢測資料占', 100, ' %', hint='其餘是系統填寫完成；預設各半')
        self._number(form, 'decimals', '進度小數位', 3, ' 位')
        plan = self.fields['plan_mode']
        for key in ('plan_step', 'plan_first'):            # 依工期計算時用不到
            plan.currentIndexChanged.connect(lambda _=0, box=self.fields[key]: box.setEnabled(plan.currentData() != DURATION))
            self.fields[key].setEnabled(plan.currentData() != DURATION)
        note = QLabel('依完成座數計算：實際進度＝基本進度＋（已上傳座數 × 上傳占比＋系統填寫完成座數 × 其餘占比）÷ 應檢座數 × 檢測占比。'
                      '座數含車行橋與人行橋；開始檢測前跟著預定進度走，最多到基本進度。')
        note.setWordWrap(True)
        form.addRow(note)
        return page

    def _list_people(self, outsource):
        self.outsource_list.clear()
        for name in self.people:
            item = QListWidgetItem(name, self.outsource_list)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if name in outsource else Qt.CheckState.Unchecked)

    def _outsource(self) -> list[str]:
        return [name for i, name in enumerate(self.people) if self.outsource_list.item(i).checkState() == Qt.CheckState.Checked]

    def export_people(self, _checked=False):
        path, _kind = QFileDialog.getSaveFileName(self, '匯出人員設定', f'{self.profile["county"]}檢測人員設定.json', '檢測人員設定 (*.json)')
        if not path:
            return
        current = {**self.profile, 'team_size': self.fields['team_size'].value(), 'outsource': self._outsource()}
        try:
            export_people(path if path.lower().endswith('.json') else path + '.json', current, self.people)
        except FILE_ERRORS as error:
            QMessageBox.warning(self, '匯出人員設定', f'沒有存成：{error}')

    def import_people(self, _checked=False):
        path, _kind = QFileDialog.getOpenFileName(self, '匯入人員設定', '', '檢測人員設定 (*.json)')
        if not path:
            return
        try:
            found = read_people(path)
        except FILE_ERRORS as error:
            QMessageBox.warning(self, '匯入人員設定', str(error))
            return
        self.people = sorted({*self.people, *found['people'], *found['outsource']})
        self._list_people(found['outsource'])
        self.fields['team_size'].setValue(found['team_size'])

    def _dispatch_tab(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        note = QLabel('依完成座數：進度＝（外業座數 × 外業占比＋內業座數 × 其餘占比）÷ 應檢座數，工作項目自動寫各區已檢測、已整理座數。\n'
                      '手動：在表格填進度，之後沿用到下次修改（例：錨座檢視、箱內檢視）。應檢座數空白時用總表座數。')
        note.setWordWrap(True)
        lay.addWidget(note)
        self.dispatch_table = QTableWidget(SLOTS, 6)
        self.dispatch_table.setHorizontalHeaderLabels(('派工', '進度', '開始日', '結束日', '應檢座數', '外業占比 %'))
        self.dispatch_table.verticalHeader().hide()
        self.dispatch_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        for row in range(SLOTS):
            plan = (self.profile['dispatch'] or {}).get(str(row + 1)) or {}
            title = QTableWidgetItem(f'第{NUMERALS[row]}次')
            title.setFlags(title.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.dispatch_table.setItem(row, 0, title)
            mode = QComboBox()
            for value, text in (('', '不使用'), (BY_COUNT, '依完成座數'), (BY_HAND, '手動')):
                mode.addItem(text, value)
            mode.setCurrentIndex(max(0, mode.findData(plan.get('mode', ''))))
            self.dispatch_table.setCellWidget(row, 1, mode)
            for column, value in enumerate((plan.get('start', ''), plan.get('end', ''), plan.get('total') or '', plan.get('field', 70)), 2):
                self.dispatch_table.setItem(row, column, QTableWidgetItem(str(value)))
        self.dispatch_table.verticalHeader().setDefaultSectionSize(36)
        lay.addWidget(self.dispatch_table, 1)
        check = QCheckBox('內業座數同外業（不看總表的系統填寫完成日期）')
        check.setChecked(bool(self.profile['indoor_same']))
        self.fields['indoor_same'] = check
        lay.addWidget(check)
        return page

    def _dispatch(self) -> dict:
        """派工設定；日期或數字不對時拋出 ValueError。"""
        plans = {}
        for row in range(SLOTS):
            mode = self.dispatch_table.cellWidget(row, 1).currentData()
            if not mode:
                continue
            start, end, total, share = (self.dispatch_table.item(row, c).text().strip() for c in range(2, 6))
            if any(day and parse_day(day) is None for day in (start, end)):
                raise ValueError(f'第{NUMERALS[row]}次派工的日期請寫成 115.7.1')
            if (total and not total.isdigit()) or (share and not (share.isdigit() and int(share) <= 100)):
                raise ValueError(f'第{NUMERALS[row]}次派工的應檢座數請填整數，外業占比請填 0～100')
            plans[str(row + 1)] = {'mode': mode, 'start': start, 'end': end, 'total': int(total or 0), 'field': int(share or 70)}
        return plans

    def _text_tab(self):
        page = QWidget()
        form = QFormLayout(page)
        self._line(form, 'holiday_word', '休假日文字')
        self._line(form, 'idle_text', '工作日沒有檢測與填寫時')
        dispatch = by_dispatch(self.profile)
        if dispatch:
            self._line(form, 'report_note', '檢測報表的派工說明', '例：第一、二次派工；寫在預計完成橋梁檢測數後面')
        else:
            self._line(form, 'fill_text', '有填寫系統時')
        for key, label, height in (('work_text', '有檢測時', 70), ('summary', '備註說明' if dispatch else '當月成果說明', 110)):
            if dispatch and key == 'work_text':
                continue
            edit = QPlainTextEdit(self.profile[key])
            edit.setMaximumHeight(height)
            self.fields[key] = edit
            form.addRow(label, edit)
        self._line(form, 'summary_idle', '整月沒有檢測時')
        note = QLabel('可用代號：{鄉鎮簡稱}、{鄉鎮全稱}（有檢測時、有填寫系統時）；{年}、{月}、{本月}、{累計}、{預定}、{實際}、{鄉鎮座數}、{鄉鎮座數括號}、{鄉鎮及}、{內業}（當月成果說明）。')
        note.setWordWrap(True)
        form.addRow(note)
        return page

    def _tag_tab(self):
        page = QWidget()
        form = QFormLayout(page)
        self._line(form, 'doc_word', '本公司發文字號', '例：測字第；空白時取以前備註裡最常用的')
        self._line(form, 'agency_word', '機關發文字號', '例：府工養字第')
        for key, label in (('work_tags', '主要工作項目'), ('remark_tags', '備註')):
            edit = QPlainTextEdit(self.profile[key])
            self.fields[key] = edit
            form.addRow(label, edit)
        note = QLabel('每行一個標籤，點選儲存格時出現。可用代號：{年}、{月}、{日}（那一列的日期）、{公司}、{機關}（上面的發文字號）；'
                      '「|」是點選後接著輸入的位置。檢測、填寫與常用內容的標籤由程式自動加入。')
        note.setWordWrap(True)
        form.addRow(note)
        return page

    def _town_tab(self, sheet_totals):
        page = QWidget()
        lay = QVBoxLayout(page)
        note = QLabel('應檢車行空白時使用總表座數（不含人行橋、免檢與異動橋）。異動簡述會寫進雲林附件。')
        note.setWordWrap(True)
        lay.addWidget(note)
        towns = TOWNS.get(self.profile['county'], [])
        self.town_table = QTableWidget(len(towns), 5)
        self.town_table.setHorizontalHeaderLabels(('鄉鎮', '總表座數', '應檢車行', '應檢人行', '異動簡述'))
        self.town_table.verticalHeader().hide()
        self.town_table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        for row, town in enumerate(towns):
            saved = self.profile['towns'].get(town) or {}
            for column, value in enumerate((town, sheet_totals.get(town, ''), saved.get('car', ''), saved.get('walk', ''),
                                            saved.get('note', ''))):
                item = QTableWidgetItem('' if value is None else str(value))
                if column < 2:
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.town_table.setItem(row, column, item)
        lay.addWidget(self.town_table, 1)
        return page

    def _book_tab(self, books, chosen):
        page = QWidget()
        lay = QVBoxLayout(page)
        note = QLabel('勾選這個合約使用的總表（同一縣市分成幾份總表時全部勾選）。清單來自「更新檢測進度」掃描過的總表。')
        note.setWordWrap(True)
        lay.addWidget(note)
        self.book_list, self._chosen = QListWidget(), list(chosen)
        for name in books:
            item = QListWidgetItem(name, self.book_list)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if name in chosen else Qt.CheckState.Unchecked)
        lay.addWidget(self.book_list, 1)
        if not books:
            lay.addWidget(QLabel('目前沒有這個縣市的檢測資料，請先按「更新檢測進度」。'))
        return page

    # ---------------------------------------------------------------- 儲存
    def values(self) -> dict:
        result = deepcopy(self.profile)
        for key, widget in self.fields.items():
            if isinstance(widget, QComboBox):
                result[key] = widget.currentData()
            elif isinstance(widget, QCheckBox):
                result[key] = widget.isChecked()
            elif isinstance(widget, (QSpinBox, QDoubleSpinBox)):
                result[key] = widget.value()
            else:
                result[key] = (widget.toPlainText() if isinstance(widget, QPlainTextEdit) else widget.text()).strip()
        towns = {}
        for row in range(self.town_table.rowCount()):
            town, _count, car, walk, note = (self.town_table.item(row, c).text().strip() for c in range(5))
            saved = {k: v for k, v in (('car', int(car) if car else None), ('walk', int(walk) if walk else None), ('note', note))
                     if v not in (None, '')}
            if saved:
                towns[town] = saved
        result['towns'] = towns
        if self.dispatch_table is not None:
            result['dispatch'] = self._dispatch()
        result['outsource'] = self._outsource()
        items = [self.book_list.item(i) for i in range(self.book_list.count())]
        picked = [i.text() for i in items if i.checkState() == Qt.CheckState.Checked]
        if picked != self._chosen:                         # 沒有改過就維持自動選擇（新年度的總表會自動換）
            result['books'] = picked
        return result

    def _accept(self):
        for key in DATES:
            text = self.fields[key].text().strip()
            if text and parse_day(text) is None:
                QMessageBox.warning(self, '日期格式', f'「{text}」不是有效日期，請寫成 115.7.1')
                return
        try:
            walk_log(self.fields['walk_log'].toPlainText())
            self.profile = self.values()
        except ValueError as error:
            text = str(error)
            QMessageBox.warning(self, '合約設定', text if '派工' in text or '人行橋' in text else '「各鄉鎮應檢數」的應檢車行與應檢人行只能填數字。')
            return
        self.accept()
