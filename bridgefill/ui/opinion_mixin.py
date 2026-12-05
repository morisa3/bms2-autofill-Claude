"""③ 檢測員意見與檢測基本資料 Mixin。"""
import re
from dataclasses import asdict

from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QColor, QTextCursor
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QListWidgetItem, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout, QWidget,
)

from ..core.basic_info import NAMES as BASIC_NAMES, OPTIONS as BASIC_OPTIONS
from ..core.basic_info import changes as basic_changes, defaults as basic_defaults, options as basic_options
from ..core.fill import DONE, FillLog, fill_log_path
from ..core.inspection import supervisors
from ..core.opinion import (
    OpinionItem, STYLE_DETAILED, absorb, apply_choices, blanks, choice_label, choices, compose, generate, heights,
    numbering_ok, unresolved, upgrade_saved,
)
from . import theme
from .filler import FillError, SiteFiller
from .progress_ui import BusyProgressDialog


class OpinionMixin:
    def build_basic_box(self):
        group = QFrame()
        group.setObjectName('BasicBar')
        outer = QVBoxLayout(group)
        outer.setContentsMargins(8, 5, 8, 5)
        outer.setSpacing(4)

        head_row = QHBoxLayout()
        head_row.setContentsMargins(0, 0, 0, 0)
        self.basic_summary_label = QLabel('<b>檢測基本資料：</b>（尚未載入）')
        self.basic_summary_label.setWordWrap(True)
        self.basic_toggle_btn = QToolButton()
        self.basic_toggle_btn.setText('展開詳細基本設定')
        self.basic_toggle_btn.setCheckable(True)
        self.basic_toggle_btn.setChecked(False)
        self.basic_toggle_btn.setArrowType(Qt.ArrowType.RightArrow)
        self.basic_toggle_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.basic_toggle_btn.setStyleSheet('QToolButton { color: #0067c0; font-weight: bold; }')
        head_row.addWidget(self.basic_summary_label, 1)
        head_row.addWidget(self.basic_toggle_btn)
        outer.addLayout(head_row)

        self.basic_detail_box = QWidget()
        grid = QGridLayout(self.basic_detail_box)
        grid.setContentsMargins(2, 4, 2, 2)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(4)
        self.basic_inputs, self.basic_sources = {}, {}
        for number, name in enumerate(BASIC_NAMES):
            if name in BASIC_OPTIONS:
                widget = QComboBox()
                widget.currentTextChanged.connect(lambda _=None: self.basic_changed())
            else:
                widget = QLineEdit()
                widget.textChanged.connect(lambda _=None: self.basic_changed())
            widget.setMinimumWidth(50)                 # 不撐寬工作區
            if isinstance(widget, QComboBox):
                widget.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
                widget.setMinimumContentsLength(3)
            source = QLabel('')
            source.setStyleSheet('color:#888; font-size:11px;')
            row, col = number // 3, number % 3 * 3
            grid.addWidget(QLabel(name.replace('是否疑似鹽害橋梁', '疑似鹽害').replace('橋下有無堆放雜物', '橋下雜物')), row, col)
            grid.addWidget(widget, row, col + 1)
            widget.setToolTip(name)
            self.basic_inputs[name], self.basic_sources[name] = widget, source
        for col in (1, 4, 7):
            grid.setColumnStretch(col, 1)
        self.basic_note = QLabel('')
        self.basic_note.setStyleSheet('color:#666;')
        self.basic_note.setWordWrap(True)
        grid.addWidget(self.basic_note, 2, 0, 1, 9)
        self.basic_detail_box.setVisible(False)
        outer.addWidget(self.basic_detail_box)

        def toggle_basic(on):
            self.basic_detail_box.setVisible(on)
            self.basic_toggle_btn.setArrowType(Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow)
            self.basic_toggle_btn.setText('收合基本設定' if on else '展開詳細基本設定')
        self.basic_toggle_btn.toggled.connect(toggle_basic)
        return group

    def load_basic(self, saved=None):
        settings = supervisors(self.supervisor_path)
        values, sources = basic_defaults(self.current_header, self.prior_header, settings)
        values.update(saved or {})
        choices = basic_options(self.current_header)
        self.opinion_loading = True
        for name, widget in self.basic_inputs.items():
            if isinstance(widget, QComboBox):
                widget.clear()
                widget.addItems([''] + choices[name])
                widget.setCurrentText(values.get(name, ''))
            else:
                widget.setText(values.get(name, ''))
        self.opinion_loading = False
        self.basic_from = sources
        self.basic_changed(save=False)

    def basic_values(self):
        return {name: (w.currentText() if isinstance(w, QComboBox) else w.text()).strip()
                for name, w in self.basic_inputs.items()}

    def basic_changed(self, save=True):
        if self.opinion_loading:
            return
        values = self.basic_values()
        none = values.get('有無沖刷現象') == '無'
        self.basic_inputs['沖刷位置/備註'].setEnabled(not none)
        if none and values.get('沖刷位置/備註'):
            self.basic_inputs['沖刷位置/備註'].setText('')
            return
        diff = basic_changes(self.current_header, values)
        sources = getattr(self, 'basic_from', {})
        notes = [f'{k}：{sources[k]}' for k in BASIC_NAMES if sources.get(k) in ('沿用前期',) or
                 str(sources.get(k, '')).startswith('依管理機關')]
        missing = [k for k in BASIC_NAMES if not values.get(k) and not (k == '沖刷位置/備註' and none)]
        self.basic_note.setText(('將一併寫入：' + '、'.join(diff) if diff else '基本資料與網站相同') +
                                ('；' + '、'.join(notes) if notes else '') +
                                ('；尚未填寫：' + '、'.join(missing) if missing else ''))
        if getattr(self, 'basic_summary_label', None) is not None:
            short = [
                f"橋下雜物 [{values.get('橋下有無堆放雜物') or '未填'}]",
                f"疑似鹽害 [{values.get('是否疑似鹽害橋梁') or '未填'}]",
                f"沖刷 [{values.get('有無沖刷現象') or '未填'}]",
                f"主管 [{values.get('單位主管') or '未填'}]",
            ]
            warn_fg = theme.adapt_fg('#b45309')
            warn = f"　<span style='color:{warn_fg}; font-weight:bold;'>⚠ 尚缺：{'、'.join(missing)}</span>" if missing else ''
            self.basic_summary_label.setText('<b>基本資料：</b>' + '　'.join(short) + warn)
        if save:
            self.save_opinion()

    def edit_supervisors(self):
        """單位主管設定：主管姓名 → 負責機關（依管理機關自動帶入單位主管）。"""
        dialog = QDialog(self)
        dialog.setWindowTitle('單位主管設定')
        dialog.resize(680, 420)
        table = QTableWidget(0, 2)
        table.setHorizontalHeaderLabels(['主管姓名', '負責機關（以頓號「、」分隔）'])
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        for name, agencies in supervisors(self.supervisor_path).items():
            row = table.rowCount()
            table.insertRow(row)
            table.setItem(row, 0, QTableWidgetItem(name))
            table.setItem(row, 1, QTableWidgetItem('、'.join(agencies)))
        add, remove = QPushButton('新增一列'), QPushButton('刪除選取列')
        add.clicked.connect(lambda: table.insertRow(table.rowCount()))
        remove.clicked.connect(lambda: [table.removeRow(r) for r in sorted({i.row() for i in table.selectedIndexes()},
                                                                          reverse=True)])
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText('儲存')
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('取消')
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        row = QHBoxLayout()
        row.addWidget(add)
        row.addWidget(remove)
        row.addStretch()
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel('依管理機關自動帶入「單位主管」。一位主管可負責多個機關，以頓號分隔（例：南投縣政府、苗栗縣政府）。'))
        layout.addWidget(table)
        layout.addLayout(row)
        layout.addWidget(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None
        return self.save_supervisors(table)

    def save_supervisors(self, table):
        values = {}
        for r in range(table.rowCount()):
            name = (table.item(r, 0).text() if table.item(r, 0) else '').strip()
            agencies = [a.strip() for a in re.split(r'[、,，]', table.item(r, 1).text() if table.item(r, 1) else '')
                        if a.strip()]
            if name or agencies:
                values[name] = agencies
        try:
            saved = supervisors(self.supervisor_path, values)
        except ValueError as error:
            QMessageBox.warning(self, '單位主管設定', f'設定格式錯誤：{error}')
            return None
        self.log('已儲存單位主管設定：' + '；'.join(f"{k}（{'、'.join(v)}）" for k, v in saved.items()))
        if self.opinion_items:
            self.load_basic()
        return saved

    def opinion_style(self):
        return self.opinion_style_combo.currentData() or STYLE_DETAILED

    def opinion_style_changed(self, _index=0):
        style = self.opinion_style()
        self.remember_setting('opinion_style', style)
        if self.pairs and not self.busy:
            self.build_opinion(force=True)

    def _current_opinion_owner(self):
        """目前開啟橋梁的唯一識別鍵（防止換橋殘留將 A 橋意見寫入 B 橋）。"""
        bridge = (getattr(getattr(self, 'review', None), 'bridge', '') or
                  (getattr(self, 'current_header', None) or {}).get('橋梁名稱', '')).strip()
        date = (getattr(getattr(self, 'review', None), 'current_date', '') or
                (getattr(self, 'current_header', None) or {}).get('檢測日期', '')).strip()
        return (bridge, date, str(getattr(self, 'current_main', '') or '').strip())

    def reset_opinion_panel(self):
        """換橋時立即清空 ③ 填寫意見畫面並停用送出鈕，徹底防止 A 橋意見殘留誤寫入 B 橋。"""
        self.opinion_items = []
        self.opinion_values = {}
        self.height_line = ''
        self._opinion_owner = None
        self.opinion_loading = True
        try:
            if hasattr(self, 'opinion_edit'):
                self.opinion_edit.clear()
            if hasattr(self, 'opinion_list'):
                self.opinion_list.clear()
            if hasattr(self, 'site_opinion'):
                self.site_opinion.clear()
            if hasattr(self, 'prior_opinion'):
                self.prior_opinion.clear()
            if hasattr(self, 'opinion_status'):
                self.opinion_status.setText('切換橋梁後請切至本分頁重新載入意見')
                self.opinion_status.setStyleSheet('color:#64748b;')
            if hasattr(self, 'opinion_target_label'):
                bridge = (getattr(self, 'current_header', None) or {}).get('橋梁名稱', '')
                date = (getattr(self, 'current_header', None) or {}).get('檢測日期', '')
                self.opinion_target_label.setText(f'寫入對象：{bridge}（{date}）' if bridge else '')
            if hasattr(self, 'buttons') and 'opinion_write' in self.buttons:
                self.buttons['opinion_write'].setEnabled(False)
        finally:
            self.opinion_loading = False

    def build_opinion(self, force=False):
        """產生意見草稿；已有草稿（含勾選、選項與手動修改）時接續，除非 force（重新產生）。"""
        if not self.pairs or self.busy:
            return
        owner = self._current_opinion_owner()
        if self.opinion_items and not force and getattr(self, '_opinion_owner', None) == owner:
            return
        saved = {} if force else self.review.opinion
        girder = any(p.current is not None and p.current.component == '主梁' for p in self.pairs)
        if saved.get('items'):
            items, values = upgrade_saved([dict(i) for i in saved['items']], saved.get('values', {}))
            self.opinion_items = [OpinionItem(**item) for item in items]
            self.height_line = saved.get('height', '')
            self.opinion_values = values
        else:
            if not self.fill_items:
                self.build_fill_plan()
            # 認可已完成（跳過①②）模式：直接依網站目前實際填寫的資料產生檢測員意見，不套用未送出的規則修改
            use_planned = None if 'fix' in (getattr(self.review, 'skipped', {}) or {}) else self.planned_values
            self.opinion_items = generate(
                self.pairs, self.review, self.current_header, self.prior_header,
                use_planned, style=self.opinion_style(),
                current_scan=getattr(self, 'current_scan', None),
            )   # 用工作區本期欄「將填寫的值」，並由 current_scan 判讀其他構件是否含人行道
            self.height_line = heights(self.current_header, self.prior_header, girder)
            self.opinion_values = {}
        self._opinion_owner = owner
        if hasattr(self, 'opinion_target_label'):
            self.opinion_target_label.setText(f'寫入對象：{owner[0]}（{owner[1]}）' if owner[0] else '')
        for key in ('opinion_build', 'opinion_write'):
            self.buttons[key].setEnabled(True)
        self.site_opinion.setPlainText(self.current_header.get('檢測員意見', ''))
        self.prior_opinion.setPlainText(self.prior_header.get('檢測員意見', ''))
        self.fill_opinion_list()
        self.load_basic(None if force else saved.get('basic'))
        self.recompose()

    def fill_opinion_list(self):
        self.opinion_loading = True
        self.opinion_list.clear()
        for item in self.opinion_items:
            shown = item.custom or apply_choices(item.text, self.opinion_values)
            if item.kind == 'standard':
                name, _, state = item.note.partition('：')
                tag = '已帶入' if item.sources else '未偵測'
                label = f'【標準】{name}（{tag}）' + (f'\n{shown}' if item.checked else '')
            elif item.kind == 'review_e':
                label = f'【E≧3 需判斷】{shown}\n（{item.note}）'
            else:
                label = shown + ('（小面積，預設不寫）' if item.note.startswith('小面積') else '')
            row = QListWidgetItem(label)
            row.setFlags(row.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            row.setCheckState(Qt.CheckState.Checked if item.checked else Qt.CheckState.Unchecked)
            row.setToolTip(item.note or shown)
            row.setForeground(QColor(theme.tokens()['text']))
            if item.kind == 'standard':
                row.setBackground(QColor(theme.adapt_bg('#eef4fb')))
            elif item.kind == 'review_e':
                row.setBackground(QColor(theme.adapt_bg('#fce4d6')))
            elif item.kind == 'manual':
                row.setBackground(QColor(theme.adapt_bg('#fff2cc')))
            self.opinion_list.addItem(row)
        self.opinion_loading = False

    def fill_choice_panel(self):
        """勾選中的條目裡的【A／B】給下拉、【＿】給輸入框；採雙欄卡片置於意見預覽上方，全部填完自動收合。"""
        while self.choice_form.count():
            item = self.choice_form.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        self.opinion_inputs = {}
        text = '\n'.join(i.text for i in self.opinion_items if i.checked and not i.custom) + '\n' + self.height_line
        idx = 0
        for placeholder, options in choices(text).items():
            combo = QComboBox()
            places = self.member_places(placeholder)
            if places:                                   # 流心偏向【橋台AO／橋墩PO】：可選或直接輸入 橋台A1、橋墩P1~P2
                combo.setEditable(True)
                combo.addItems([''] + places)
                combo.lineEdit().setPlaceholderText('選擇或輸入，例：橋台A1、橋墩P1~P2')
                combo.setCurrentText(self.opinion_values.get(placeholder, ''))
            else:
                combo.addItems(['（未選）'] + options)
                if self.opinion_values.get(placeholder) in options:
                    combo.setCurrentText(self.opinion_values[placeholder])
            combo.setMinimumWidth(140)
            combo.currentTextChanged.connect(lambda value, p=placeholder: self.set_opinion_value(p, value))
            self.add_choice_row(idx, placeholder, combo)
            idx += 1
        for placeholder in blanks(text):
            line = QLineEdit(self.opinion_values.get(placeholder, ''))
            line.setPlaceholderText('請填寫')
            line.setMinimumWidth(120)
            line.textChanged.connect(lambda value, p=placeholder: self.set_opinion_value(p, value))
            self.add_choice_row(idx, placeholder, line)
            idx += 1
        if idx == 0:
            self.choice_form.addWidget(QLabel('（沒有待選或待填項目）'), 0, 0, 1, 4)
        self.choice_form.setColumnStretch(1, 1)
        self.choice_form.setColumnStretch(3, 1)
        self._choice_total = idx
        self._update_choice_card(expand_if_unresolved=True, text_override=apply_choices(text, self.opinion_values))

    def _update_choice_card(self, expand_if_unresolved=False, text_override=None):
        card = getattr(self, 'choice_card', None)
        if card is None:
            return
        total = getattr(self, '_choice_total', len(self.opinion_inputs))
        source_text = text_override if text_override is not None else (
            self.opinion_edit.toPlainText() if getattr(self, 'opinion_edit', None) else ''
        )
        left = unresolved(source_text)
        if total == 0:
            card.setVisible(False)
            return
        card.setVisible(True)
        head = getattr(self, 'choice_heading', None)
        toggle = getattr(self, 'choice_toggle_btn', None)
        scroll = getattr(self, 'choice_scroll', None)
        t = theme.tokens()
        card._skip_retheme = True
        if head is not None:
            head._skip_retheme = True
        if left:
            if head is not None:
                head.setText(f'★ 待選與待填【…】（尚有 {len(left)} 處未填，點選後下方意見即時更新）')
                head.setStyleSheet(f"color:{theme.adapt_fg('#9a4d00')}; font-weight:bold; border:none;")
            card.setStyleSheet(
                f"QFrame#ChoiceCard {{ background:{t['choice_bg']}; border:1.5px solid {t['choice_bd']}; border-radius:8px; }}"
            )
            if expand_if_unresolved and toggle is not None and not toggle.isChecked():
                toggle.setChecked(True)
            elif scroll is not None and toggle is not None:
                scroll.setVisible(toggle.isChecked())
        else:
            if head is not None:
                head.setText('✓ 【…】待選與待填已全部完成（已自動收合，可點右側展開修改）')
                head.setStyleSheet(f"color:{theme.adapt_fg('#1b5e20')}; font-weight:bold; border:none;")
            card.setStyleSheet(
                f"QFrame#ChoiceCard {{ background:{t['next_bg']}; border:1px solid {t['next_bd']}; border-radius:8px; }}"
            )
            if toggle is not None and toggle.isChecked():
                toggle.setChecked(False)

    def member_places(self, placeholder):
        """位置待選（【橋台AO／橋墩PO】、【橋墩PO】）的建議清單：橋台A1、A2，橋墩P1～Pn（依總橋孔數與本期缺失位置）；
        不是位置待選回傳 []。"""
        inner = placeholder.strip('【】')
        if not re.search(r'(?:橋台AO|橋墩PO)', inner):
            return []
        spans = int(re.sub(r'\D', '', str(self.current_header.get('總橋孔數') or '')) or 0)
        codes = {int(n) for p in self.pairs for d in (p.current, p.prior) if d is not None
                 for n in re.findall(r'(?<![A-Za-z])P0*(\d+)', f'{d.label} {d.remark}')}
        piers = max([spans - 1] + list(codes) + [0])
        places = ['橋台A1', '橋台A2'] if '橋台AO' in inner else []
        return places + [f'橋墩P{n}' for n in range(1, min(piers, 60) + 1)]

    def add_choice_row(self, index, placeholder, widget):
        row, col = index // 2, (index % 2) * 2
        label = QLabel(choice_label(placeholder))
        label.setWordWrap(True)
        label.setMaximumWidth(210)
        self.choice_form.addWidget(label, row, col)
        self.choice_form.addWidget(widget, row, col + 1)
        self.opinion_inputs[placeholder] = widget

    def set_opinion_value(self, placeholder, value):
        value = value.strip()
        if value and value != '（未選）':
            self.opinion_values[placeholder] = value
        else:
            self.opinion_values.pop(placeholder, None)
        self.recompose(panel=False)

    def recompose(self, panel=True):
        """依勾選、選項與手動修改重組右側意見（勾選增減即時同步）。"""
        if panel:
            self.fill_choice_panel()
        self.opinion_loading = True
        self.opinion_edit.setPlainText(compose(self.opinion_items, apply_choices(self.height_line, self.opinion_values),
                                               self.opinion_values))
        self.opinion_loading = False
        self.opinion_state()
        self.save_opinion()

    def opinion_state(self):
        left = unresolved(self.opinion_edit.toPlainText())
        self.opinion_status._skip_retheme = True
        if left:
            self.opinion_status.setText(f'⚠ 尚有 {len(left)} 處【…】未選填（請於右上方橘色卡片點選）')
            self.opinion_status.setStyleSheet(f"color:{theme.adapt_fg('#b45309')}; font-weight:bold;")
        else:
            self.opinion_status.setText('✓ 可以寫入網站。')
            self.opinion_status.setStyleSheet(f"color:{theme.adapt_fg('#1b5e20')}; font-weight:bold;")
        self._update_choice_card(expand_if_unresolved=False)

    def opinion_changed(self):
        if self.opinion_loading:
            return
        for item, index in zip(self.opinion_items, range(self.opinion_list.count())):
            item.checked = self.opinion_list.item(index).checkState() == Qt.CheckState.Checked
        self.recompose()

    def opinion_typed(self):
        """直接修改右側意見：每一條對回條目（保留修改），多出的行成為手動條目。"""
        if self.opinion_loading or not self.opinion_items:
            return
        count = len(self.opinion_items)
        checked = sum(i.checked for i in self.opinion_items)
        text = self.opinion_edit.toPlainText()
        self.height_line = absorb(self.opinion_items, text, self.opinion_values)
        self.fill_opinion_list()
        if len(self.opinion_items) != count or sum(i.checked for i in self.opinion_items) != checked:
            self.fill_choice_panel()
        if sum(i.checked for i in self.opinion_items) < checked or not numbering_ok(text):
            QTimer.singleShot(0, self.renumber_opinion)      # 刪掉條目：取消勾選並重新編號（雙向同步）
        self.opinion_state()
        self.save_opinion()

    def renumber_opinion(self):
        """意見框重新編號（保留每一條的修改），游標停在原本那一行。"""
        cursor = self.opinion_edit.textCursor()
        line = cursor.blockNumber()
        self.recompose(panel=False)
        block = self.opinion_edit.document().findBlockByNumber(min(line, self.opinion_edit.document().blockCount() - 1))
        cursor = QTextCursor(block)
        cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
        self.opinion_edit.setTextCursor(cursor)

    def insert_advice(self, advice):
        """游標所在的編號條目改成指定建議（沒有建議則補上）；不在條目上時插入在游標處。"""
        cursor = self.opinion_edit.textCursor()
        block = cursor.block()
        line = block.text()
        if re.match(r'^\s*\d+\s*[.．、]', line):
            body = re.sub(r'[，,]?\s*建議[^，,。]*。?$', '', line.rstrip()).rstrip('。')
            cursor.movePosition(QTextCursor.MoveOperation.StartOfBlock)
            cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
            cursor.insertText(f'{body}，{advice}。')
        else:
            cursor.insertText(advice)
        self.opinion_edit.setTextCursor(cursor)

    def save_opinion(self):
        if self.review_file is None or not self.opinion_items:
            return
        self.review.opinion = {'items': [asdict(i) for i in self.opinion_items], 'height': self.height_line,
                               'values': self.opinion_values, 'text': self.opinion_edit.toPlainText(),
                               'basic': self.basic_values()}
        self.review.save(self.review_file)

    def confirm_opinion(self, text):
        diff = basic_changes(self.current_header, self.basic_values())
        extra = ('\n\n基本資料一併寫入：' + '、'.join(f'{k}＝{v or "（空白）"}' for k, v in diff.items())) if diff else ''
        bridge, date, _ = self._current_opinion_owner()
        target_line = f'【目標橋梁】{bridge}（本期 {date}）\n\n' if bridge else ''
        return QMessageBox.question(self, '寫入檢測員意見', f'{target_line}將把下列意見寫入網站並送出：\n\n{text}{extra}\n\n確定？') \
            == QMessageBox.StandardButton.Yes

    def write_opinion(self):
        text = self.opinion_edit.toPlainText().strip()
        if self.busy or not text:
            return False
        owner = self._current_opinion_owner()
        if getattr(self, '_opinion_owner', None) != owner:
            self.log(f'⚠ 攔截意見誤寫：畫面意見所屬橋梁（{getattr(self, "_opinion_owner", None)}）與目前橋梁（{owner[0]}）不一致，已重新載入正確橋梁意見')
            self.build_opinion(force=False)
            QMessageBox.warning(
                self, '橋梁已切換，已攔截送出',
                f'偵測到意見編輯區尚未同步為目前開啟的橋梁「{owner[0]}」，為防止將前一座橋的意見誤寫入本橋，已取消本次送出並重新載入「{owner[0]}」的意見。\n\n請確認內容無誤後再按一次「寫入網站」。',
            )
            return False
        left = unresolved(text)
        if left:
            QMessageBox.information(self, '寫入檢測員意見', '還有未選定或未填寫的項目：\n' + '\n'.join(f'【{x}】' for x in left))
            return False
        if not self.confirm_opinion(text):
            return False
        if self.filler is None:
            self.filler = SiteFiller(self.profile, self, delay_ms=self.fetcher.delay_ms, rewrite=self.fetcher.rewrite)
            self.watch_loading(self.filler.page, '填寫')
        if self.fill_log is None:
            log_dir = self.review_file.parent if getattr(self, 'review_file', None) is not None else self.review_dir
            self.fill_log = FillLog(fill_log_path(log_dir, self.review.bridge, self.review.current_date))
        self.set_busy(True)
        try:
            basic = self.basic_values()
            if basic.get('有無沖刷現象') == '無':
                basic.pop('沖刷位置/備註', None)           # 無沖刷時網站會停用此欄
            # 空白且網站原值亦空白的基本資料欄位不必強塞進表單（避免下拉選單無空白選項時誤觸失敗）
            basic = {k: v for k, v in basic.items() if v or str(self.current_header.get(k, '') or '').strip()}
            force_submit = False
            while True:
                try:
                    with BusyProgressDialog(
                        self, '寫入檢測員意見與基本資料',
                        f'正在將「{owner[0]}」的意見與檢測基本資料寫入網站…',
                        detail='寫入完成後將自動回讀頁面核對，請稍候',
                    ):
                        message = self.filler.write_opinion(
                            self.current_main, self.current_header.get('檢測員意見', ''), text,
                            self.fill_log, basic,
                            {k: self.current_header.get(k, '') for k in basic},
                            expected_bridge=owner[0],
                            force=force_submit,
                        )
                    break
                except FillError as error:
                    # 同步網站最新的下拉選項清單，確保畫面下拉與網站一致
                    if getattr(error, 'live_options', None):
                        self.current_header['選項'] = dict(error.live_options)
                        self._sync_basic_dropdown_options(error.live_options)
                    kind = getattr(error, 'kind', '')
                    live_map = getattr(error, 'live', None) or {}
                    bad_fields = list(getattr(error, 'fields', None) or [])
                    if force_submit or kind not in ('changed', 'pending', 'mismatch', 'readback'):
                        self.log(f'寫入檢測員意見失敗：{error}')
                        QMessageBox.warning(self, '寫入檢測員意見', str(error))
                        return False
                    self.set_busy(False)
                    box = QMessageBox(self)
                    box.setIcon(QMessageBox.Icon.Warning)
                    box.setWindowTitle('寫入檢測員意見 — 異常處置')
                    retry_btn = None
                    skip_basic_btn = None
                    if kind == 'changed':
                        lines = [
                            f"・{k}：網站目前為「{live_map.get(k) or '空白'}」，畫面欲寫入「{(text if k == '檢測員意見' else basic.get(k, '')) or '空白'}」"
                            for k in bad_fields
                        ]
                        box.setText(f'{error}\n\n' + '\n'.join(lines) + '\n\n是否要以您目前畫面選擇的值覆寫送出？')
                        retry_btn = box.addButton('以目前設定覆寫送出', QMessageBox.ButtonRole.AcceptRole)
                        box.addButton('取消', QMessageBox.ButtonRole.RejectRole)
                    elif kind == 'pending':
                        box.setText(
                            f'{error}\n\n若您已確認畫面上的意見與基本資料無誤，可直接解除「待確認」鎖定並重新送出。'
                        )
                        retry_btn = box.addButton('我已確認，強制重新寫入', QMessageBox.ButtonRole.AcceptRole)
                        box.addButton('取消', QMessageBox.ButtonRole.RejectRole)
                    else:
                        only_basic_bad = bool(bad_fields) and all(k != '檢測員意見' for k in bad_fields)
                        box.setText(str(error))
                        if only_basic_bad:
                            skip_basic_btn = box.addButton(
                                f"略過異常欄位（{'、'.join(bad_fields)}），只寫入檢測員意見",
                                QMessageBox.ButtonRole.AcceptRole,
                            )
                        box.addButton('關閉（手動調整後重試）', QMessageBox.ButtonRole.RejectRole)
                    box.exec()
                    clicked = box.clickedButton()
                    if retry_btn is not None and clicked is retry_btn:
                        for k, v in live_map.items():
                            self.current_header[k] = v
                        force_submit = True
                        self.set_busy(True)
                        continue
                    if skip_basic_btn is not None and clicked is skip_basic_btn:
                        for k in bad_fields:
                            basic.pop(k, None)
                        force_submit = True
                        self.set_busy(True)
                        continue
                    self.log(f'寫入檢測員意見已取消：{error}')
                    return False
        finally:
            self.set_busy(False)
        self.current_header['檢測員意見'] = text
        self.current_header.update(basic)
        self.basic_changed(save=False)
        self.site_opinion.setPlainText(text)
        self.opinion_status.setText('✓ 已寫入網站：' + message)
        self.opinion_status._skip_retheme = True
        self.opinion_status.setStyleSheet(f"color:{theme.adapt_fg('#1b5e20')}; font-weight:bold;")
        self.log(f'寫入檢測員意見：{message}')
        self.update_step_badges()
        theme.show_toast(self, '✓ 檢測員意見已寫入網站')
        if self.view.isVisibleTo(self) and self.current_main:
            self.view.open(self.current_main)
        return True

    def _sync_basic_dropdown_options(self, live_options):
        """依即時讀回的網站下拉選項更新基本資料下拉選單（保留使用者目前選取的值）。"""
        if not isinstance(live_options, dict):
            return
        self.opinion_loading = True
        try:
            for name, opts in live_options.items():
                widget = getattr(self, 'basic_inputs', {}).get(name)
                if not isinstance(widget, QComboBox) or not opts:
                    continue
                cur = widget.currentText().strip()
                items = [''] + list(opts)
                if cur and cur not in items:
                    items.append(cur)
                widget.clear()
                widget.addItems(items)
                widget.setCurrentText(cur)
        finally:
            self.opinion_loading = False

    def written_opinion(self, header):
        """已寫入網站並回讀一致的檢測員意見與基本資料（填寫紀錄）。掃描檔是寫入前的網站內容，
        重新開啟、批次同步時以此為準，總表的淨高等才會用到寫入後的意見（3.0.001.0，平和橋淨高沒寫入）。"""
        bridge, date = header.get('橋梁名稱', ''), header.get('檢測日期', '')
        candidates = []
        if getattr(self, 'review_file', None) is not None:
            candidates.append(fill_log_path(self.review_file.parent, bridge, date))
        if hasattr(self, 'temp_folder'):
            candidates.append(fill_log_path(self.temp_folder('now-check', header.get('管理機關', ''), header=header), bridge, date))
        candidates.append(fill_log_path(self.review_dir, bridge, date))
        path = next((p for p in candidates if p.is_file()), None)
        if path is None:
            return {}
        entry = FillLog(path).get('檢測員意見') or {}
        return dict(entry.get('target') or {}) if entry.get('status') == DONE else {}
