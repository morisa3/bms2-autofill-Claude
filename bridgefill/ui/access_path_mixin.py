"""⑤ 下橋路徑與輔助設備：選橋、等級與細項、讀寫總表、匯出文字。

（由 photo_export_mixin.py 拆出；PhotoExportMixin 繼承本類別，方法名稱與用法不變。）
"""
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
    QPlainTextEdit, QPushButton, QRadioButton, QSizePolicy, QVBoxLayout,
)
from .widgets import AutoHideLabel
from ..core import access as access_mod, bridge_list
from ..core.google_sync import GoogleSyncError
from . import theme
from .progress_ui import run_with_progress
from .review_card import WheelSafeCombo
from .ui_constants import run_bg, start_bg


class AccessPathMixin:
    def build_access_box(self):
        """⑤ 區塊一：下橋路徑與輔助設備（可獨立選橋並單獨寫入總表，或整合目前掃描橋梁隨比對輸出）。"""
        box = QGroupBox('一、下橋路徑與輔助設備（可單獨操作並寫入總表，或隨下方比對資料一併輸出）')
        outer = QVBoxLayout(box)
        outer.setContentsMargins(10, 9, 10, 6)
        outer.setSpacing(6)

        # ── 第 1 列：目標橋梁（獨立選橋／切回掃描橋）＋總表讀寫按鈕 ──
        self.access_pick_btn = QPushButton('從總表選橋…')
        self.access_pick_btn.setToolTip('不需掃描：直接從本機 Excel 或 Google 橋梁總表選擇橋梁填寫下橋路徑')
        self.access_pick_btn.clicked.connect(self.access_choose_from_list)
        self.access_bridge_label = QLabel('尚未選擇橋梁（掃描後自動帶入，或按「從總表選橋…」獨立編輯）')
        self.access_bridge_label.setStyleSheet('font-weight:bold; color:#1f2937;')
        self.access_bridge_label.setWordWrap(True)
        self.access_back_btn = QPushButton('切回掃描橋')
        self.access_back_btn.setToolTip('切回目前掃描中的橋梁')
        self.access_back_btn.clicked.connect(self.access_reset_to_scanned)
        self.access_back_btn.hide()
        self.access_read_btn = QPushButton('從總表讀取')
        self.access_read_btn.setToolTip('從本機 Excel 或 Google 橋梁總表讀取這座橋已填的下橋路徑與輔助設備')
        self.access_read_btn.clicked.connect(lambda: self.load_access_from_list(ask=True))
        self.access_write_btn = QPushButton('單獨寫入總表')
        self.access_write_btn.setToolTip('只將這座橋的「下橋路徑(ABCD)」與「輔助設備(A/B)」直接寫入本機 Excel 或 Google 橋梁總表，不影響其他欄位')
        self.access_write_btn.clicked.connect(self.write_access_to_list)
        theme.send(self.access_write_btn)
        for btn in (self.access_pick_btn, self.access_back_btn, self.access_read_btn, self.access_write_btn):
            btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        head_row = QHBoxLayout()
        head_row.setSpacing(6)
        head_row.addWidget(QLabel('目標橋梁'))
        head_row.addWidget(self.access_pick_btn)
        head_row.addWidget(self.access_bridge_label, 1)
        head_row.addWidget(self.access_back_btn)
        head_row.addWidget(self.access_read_btn)
        head_row.addWidget(self.access_write_btn)
        outer.addLayout(head_row)

        # ── 第 2 區：ABCD 等級選擇 ＋ 內嵌 ABCD 判定標準說明卡 ──
        self.access_level = QButtonGroup(box)
        levels = QHBoxLayout()
        levels.setSpacing(12)
        levels.addWidget(QLabel('<b>下橋等級</b>'))
        for index, level in enumerate(('',) + access_mod.LEVELS):
            label_txt = level if level == access_mod.UNKNOWN_LEVEL else (f'{level} 級' if level else '未設定')
            button = QRadioButton(label_txt)
            button.setToolTip(access_mod.LEVEL_NAMES.get(level, '尚未設定下橋路徑'))
            self.access_level.addButton(button, index)
            levels.addWidget(button)
        levels.addStretch()
        self.access_level.button(0).setChecked(True)
        outer.addLayout(levels)

        guide = QFrame()
        guide.setObjectName('BasicBar')
        g_lay = QGridLayout(guide)
        g_lay.setContentsMargins(10, 6, 10, 6)
        g_lay.setHorizontalSpacing(14)
        g_lay.setVerticalSpacing(3)
        self.access_guide_labels = {}
        short_desc = (
            ('A', 'A 級（間接檢測）', '須配合無人飛行器（空拍機）、水下攝影機等'),
            ('B', 'B 級（直接檢測）', '須搭載橋檢車、高空作業車或工作船'),
            ('C', 'C 級（直接檢測）', '須搭設移動梯（一～三截梯）到達橋下'),
            ('D', 'D 級（直接檢測）', '檢測人員可徒步或經既有檢修梯到達橋下'),
        )
        for idx, (lv, head, desc) in enumerate(short_desc):
            lbl = QLabel(f'<b>{head}</b>：{desc}')
            lbl.setWordWrap(True)
            lbl.setStyleSheet('color:#475569; font-size:8.5pt;')
            g_lay.addWidget(lbl, idx // 2, idx % 2)
            self.access_guide_labels[lv] = (lbl, head, desc)
        unk_lbl = QLabel(f'<b>未知（委外代檢核）</b>：自動填入「{access_mod.UNKNOWN_TEXT}」')
        unk_lbl.setWordWrap(True)
        unk_lbl.setStyleSheet('color:#475569; font-size:8.5pt;')
        g_lay.addWidget(unk_lbl, 2, 0, 1, 2)
        self.access_guide_labels[access_mod.UNKNOWN_LEVEL] = (
            unk_lbl, '未知（委外代檢核）', f'自動填入「{access_mod.UNKNOWN_TEXT}」',
        )
        outer.addWidget(guide)

        # ── 第 3 區：依等級動態顯示的細項選項 ──
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(6)
        self.access_positions = {p: QCheckBox(p) for p in access_mod.POSITIONS}
        where = QHBoxLayout()
        where.setSpacing(10)
        for widget in self.access_positions.values():
            where.addWidget(widget)
        where.addStretch()
        self.access_method = WheelSafeCombo()
        self.access_method.setMinimumWidth(160)
        self.access_water = {w: QCheckBox(w) for w in access_mod.WATER}
        water = QHBoxLayout()
        water.setSpacing(10)
        water.addWidget(QLabel('水深需要'))
        for widget in self.access_water.values():
            water.addWidget(widget)
        water.addStretch()
        self.access_equipment = {e: QCheckBox(e) for names in access_mod.EQUIPMENT.values() for e in names}
        equipment = QHBoxLayout()
        equipment.setSpacing(10)
        for widget in self.access_equipment.values():
            equipment.addWidget(widget)
        equipment.addStretch()
        self.access_note = QLineEdit()
        self.access_note.setPlaceholderText('補充備註（有填寫時將同步寫入「其他檢測特殊情形」，例：水深無法檢測、上下游有爬梯）')
        self.access_rows = {}
        rows = (('下橋位置', where), ('下橋方式', self.access_method), ('水深裝備', water),
                ('需用設備', equipment), ('補充備註', self.access_note))
        for row, (label, item) in enumerate(rows):
            title = QLabel(label)
            title.setMinimumWidth(62)
            grid.addWidget(title, row, 0)
            if isinstance(item, QHBoxLayout):
                grid.addLayout(item, row, 1)
            else:
                grid.addWidget(item, row, 1)
            self.access_rows[label] = (title, item)
        grid.setColumnStretch(1, 1)
        outer.addLayout(grid)

        # ── 第 4 區：總表兩格結果預覽（可手改；依字數比例 7 : 3 配置寬度） ──
        preview = QHBoxLayout()
        preview.setSpacing(10)
        left_p = QVBoxLayout()
        left_p.setSpacing(3)
        left_p.addWidget(QLabel('<b>下橋路徑(ABCD)</b> <span style="color:#64748b; font-size:8.5pt;">（依上方選項自動組合，可直接微調）</span>'))
        self.access_path_edit = QPlainTextEdit()
        self.access_path_edit.setFixedHeight(72)
        self.access_path_edit.setPlaceholderText('選擇等級與細項後自動產生，亦可直接輸入…')
        left_p.addWidget(self.access_path_edit)

        right_p = QVBoxLayout()
        right_p.setSpacing(3)
        right_p.addWidget(QLabel('<b>輔助設備(A/B)</b> <span style="color:#64748b; font-size:8.5pt;">（僅 A／B 級）</span>'))
        self.access_aux_edit = QPlainTextEdit()
        self.access_aux_edit.setFixedHeight(72)
        self.access_aux_edit.setPlaceholderText('C／D 級留空')
        right_p.addWidget(self.access_aux_edit)

        preview.addLayout(left_p, 7)
        preview.addLayout(right_p, 3)
        outer.addLayout(preview)

        self.access_status = AutoHideLabel('')
        self.access_status.setWordWrap(True)
        outer.addWidget(self.access_status)

        self.access_loading = False
        self.access_level.idClicked.connect(lambda _id: self.access_level_changed())
        for widget in [*self.access_positions.values(), *self.access_water.values(), *self.access_equipment.values()]:
            widget.toggled.connect(lambda _on: self.access_changed())
        self.access_method.currentTextChanged.connect(lambda _t: self.access_changed())
        self.access_note.textChanged.connect(lambda _t: (self.access_changed(), self.refresh_export_custom_option() if hasattr(self, 'refresh_export_custom_option') else None))
        for edit in (self.access_path_edit, self.access_aux_edit):
            edit.textChanged.connect(self.access_text_edited)
        self.access_level_changed(save=False)
        self._refresh_access_bridge_label()
        return box

    def _effective_access_bridge(self):
        """目前下橋路徑區塊正在編輯的目標橋梁（獨立選橋優先，否則為目前掃描橋）。"""
        if getattr(self, 'access_bridge', None):
            return self.access_bridge
        if self.review.bridge:
            return {
                'name': self.review.bridge,
                'inventory': self.inventory or '',
                'code': (self.current_header or {}).get('橋梁編號', ''),
                'sheet': '',
                'date': self.review.current_date or '',
                'standalone': False,
            }
        return None

    def _refresh_access_bridge_label(self):
        if not hasattr(self, 'access_bridge_label'):
            return
        info = self._effective_access_bridge()
        if not info:
            self.access_bridge_label.setText('尚未選擇橋梁（掃描後自動帶入，或按「從總表選橋…」獨立編輯）')
            self.access_bridge_label.setStyleSheet('font-weight:bold; color:#64748b;')
            self.access_back_btn.setVisible(False)
            self.access_write_btn.setEnabled(False)
            self.access_read_btn.setEnabled(False)
            return
        inv = info.get('inventory') or '—'
        tag = '獨立編輯' if info.get('standalone') else '目前掃描橋'
        sheet_part = f"（{info['sheet']}）" if info.get('sheet') else ''
        self.access_bridge_label.setText(f"{info.get('name', '')}{sheet_part}｜ID {inv}（{tag}）")
        self.access_bridge_label.setStyleSheet(
            'font-weight:bold; color:#00549e;' if info.get('standalone') else 'font-weight:bold; color:#1f2937;'
        )
        self.access_back_btn.setVisible(bool(info.get('standalone') and self.review.bridge))
        self.access_write_btn.setEnabled(True)
        self.access_read_btn.setEnabled(True)

    def access_choose_from_list(self):
        """⑤ 下橋路徑獨立模式：從本機 Excel 或 Google 試算表挑選橋梁並載入下橋路徑。"""
        if self.busy:
            return
        picked = self.pick_from_bridge_list(self, single=True, title='從橋梁總表選擇橋梁（⑤ 下橋路徑）')
        if not picked:
            return
        entry = picked[0]
        if len(picked) > 1:
            self.log(f"下橋路徑從總表選橋：共勾選 {len(picked)} 座，先開啟第一座「{entry['name']}」")
        name = entry.get('name') or ''
        inv = str(entry.get('inventory_id') or '').strip()
        same_scanned = bool(self.review.bridge and (
            (inv and inv == str(self.inventory or '').strip()) or (name and name == self.review.bridge)
        ))
        self.access_bridge = {
            'name': name,
            'inventory': inv,
            'code': str(entry.get('code') or '').strip(),
            'sheet': str(entry.get('sheet') or '').strip(),
            'date': self.review.current_date if same_scanned else '',
            'standalone': not same_scanned,
        }
        self._refresh_access_bridge_label()
        self.access_status.setText('')
        # 依序嘗試：本機暫存 → 總表現有值 → 空白
        inv = self.access_bridge['inventory']
        saved = access_mod.load(self.review_dir, name, self.access_bridge['date'], inv)
        if saved is None and self.access_bridge['date']:
            saved = access_mod.load(self.review_dir, name, '', inv)
        if saved is not None:
            dt = self.access_bridge['date'] if access_mod.load(self.review_dir, name, self.access_bridge['date'], inv) else ''
            p_txt, a_txt = access_mod.saved_texts(self.review_dir, name, dt, inv)
            self.show_access(saved, p_txt, a_txt)
            self.access_status.setText(f'已載入本機暫存紀錄：{name}')
            self.access_status.setStyleSheet('color:#00549e;')
        elif not self.load_access_from_list(ask=False):
            self.show_access(access_mod.Access())
            self.access_status.setText(f'已選擇「{name}」（總表目前尚未填寫下橋路徑）')
            self.access_status.setStyleSheet('color:#64748b;')
        if hasattr(self, 'load_custom_for_access'):
            self.load_custom_for_access()
        theme.show_toast(self, f'✓ 下橋路徑目標已切換：{name}', kind='info')

    def access_reset_to_scanned(self):
        """切回目前掃描中的橋梁。"""
        self.access_bridge = None
        self.access_status.setText('')
        self.load_access()

    def access_value(self):
        level = ('',) + access_mod.LEVELS
        return access_mod.Access(level[max(self.access_level.checkedId(), 0)],
                                 [p for p, w in self.access_positions.items() if w.isChecked()],
                                 self.access_method.currentText() if self.access_method.isEnabled() else '',
                                 [w for w, b in self.access_water.items() if b.isChecked()],
                                 [e for e, b in self.access_equipment.items()
                                  if b.isChecked() and e in access_mod.EQUIPMENT.get(level[max(self.access_level.checkedId(), 0)], ())],
                                 self.access_note.text())

    def access_level_changed(self, save=True):
        """依等級顯示對應選項並反藍標示目前選中的 ABCD 說明。"""
        level = (('',) + access_mod.LEVELS)[max(self.access_level.checkedId(), 0)]
        self.access_loading = True
        current = self.access_method.currentText()
        self.access_method.clear()
        self.access_method.addItems(access_mod.METHODS.get(level, ()))
        if current in access_mod.METHODS.get(level, ()):
            self.access_method.setCurrentText(current)
        self.access_loading = False
        ground = level in ('C', 'D')
        for label in ('下橋位置', '下橋方式', '水深裝備'):
            for widget in self.access_rows[label]:
                self.set_access_row_visible(widget, ground)
        for widget in self.access_rows['需用設備']:
            self.set_access_row_visible(widget, level in access_mod.EQUIPMENT)
        for name, box in self.access_equipment.items():
            box.setVisible(name in access_mod.EQUIPMENT.get(level, ()))
            if name not in access_mod.EQUIPMENT.get(level, ()):
                box.setChecked(False)
        self.access_method.setEnabled(ground)
        for lv, (lbl, head, desc) in getattr(self, 'access_guide_labels', {}).items():
            if lv == level:
                lbl.setStyleSheet('color:#00549e; background:#e3f0ff; border-radius:4px; padding:1px 4px; font-size:8.5pt;')
            else:
                lbl.setStyleSheet('color:#475569; padding:1px 4px; font-size:8.5pt;')
        if save:
            self.access_changed()

    @staticmethod
    def set_access_row_visible(item, visible):
        if isinstance(item, QHBoxLayout):
            for i in range(item.count()):
                widget = item.itemAt(i).widget()
                if widget is not None:
                    widget.setVisible(visible)
        else:
            item.setVisible(visible)

    def access_changed(self):
        """選項改變：重新組合兩格文字並存檔，同時保留使用者先前直接寫在文字框內的自定義說明。"""
        if self.access_loading:
            return
        value = self.access_value()
        new_auto_path = access_mod.path_text(value)
        new_auto_aux = access_mod.aux_text(value)
        prev_path = self.access_path_edit.toPlainText()
        prev_aux = self.access_aux_edit.toPlainText()
        prev_auto_path = getattr(self, '_last_auto_access_path', '')
        prev_auto_aux = getattr(self, '_last_auto_access_aux', '')
        merged_path = access_mod.merge_manual_edits(prev_path, prev_auto_path, new_auto_path)
        merged_aux = access_mod.merge_manual_edits(prev_aux, prev_auto_aux, new_auto_aux) if new_auto_aux else ''
        self._last_auto_access_path = new_auto_path
        self._last_auto_access_aux = new_auto_aux
        self.access_loading = True
        self.access_path_edit.setPlainText(merged_path)
        self.access_aux_edit.setPlainText(merged_aux)
        self.access_loading = False
        self.save_access()

    def access_text_edited(self):
        if not self.access_loading:
            self.save_access()                             # 文字框手動修改：以手動文字為準

    def save_access(self):
        info = self._effective_access_bridge()
        if not info or not info.get('name'):
            return
        access_mod.save(self.review_dir, info['name'], info.get('date', ''), self.access_value(),
                        self.access_path_edit.toPlainText().strip(), self.access_aux_edit.toPlainText().strip(),
                        inventory=info.get('inventory') or '')

    def show_access(self, value, path='', aux=''):
        """把選項帶入畫面（不存檔）；path、aux 為實際輸出的文字（手動改過的以存檔文字為準）。"""
        self.access_loading = True
        levels = ('',) + access_mod.LEVELS
        self.access_level.button(levels.index(value.level) if value.level in levels else 0).setChecked(True)
        self.access_loading = False
        self.access_level_changed(save=False)
        self.access_loading = True
        for name, box in self.access_positions.items():
            box.setChecked(name in value.positions)
        if value.method:
            self.access_method.setCurrentText(value.method)
        for name, box in self.access_water.items():
            box.setChecked(name in value.water)
        for name, box in self.access_equipment.items():
            box.setChecked(name in value.equipment)
        self.access_note.setText(value.note)
        self._last_auto_access_path = access_mod.path_text(value)
        self._last_auto_access_aux = access_mod.aux_text(value)
        self.access_path_edit.setPlainText(path or self._last_auto_access_path)
        self.access_aux_edit.setPlainText(aux if path else self._last_auto_access_aux)
        self.access_loading = False

    def load_access(self):
        """開啟橋梁時：自動對齊目前掃描橋，依序讀取本機存檔（含未掃描前獨立存檔）→ 橋梁總表 → 未設定。"""
        self.access_bridge = None
        self._refresh_access_bridge_label()
        bridge, date = self.review.bridge, self.review.current_date
        if not bridge:
            self.show_access(access_mod.Access())
            return
        inv = getattr(self, 'inventory', '')
        saved = access_mod.load(self.review_dir, bridge, date, inv)
        if saved is not None:
            path, aux = access_mod.saved_texts(self.review_dir, bridge, date, inv)
            self.show_access(saved, path, aux)
            return
        standalone_saved = access_mod.load(self.review_dir, bridge, '', inv)
        if standalone_saved is not None:
            path, aux = access_mod.saved_texts(self.review_dir, bridge, '', inv)
            self.show_access(standalone_saved, path, aux)
            return
        if not self.load_access_from_list(ask=False):
            self.show_access(access_mod.Access())
        if hasattr(self, 'load_custom_for_access'):
            self.load_custom_for_access()

    def load_access_from_list(self, ask=False):
        """從橋梁總表（本機 Excel 或 Google 試算表）讀取目標橋梁的下橋路徑與輔助設備帶入選項。"""
        info = self._effective_access_bridge()
        if not info:
            if ask:
                QMessageBox.information(self, '從總表讀取', '請先掃描橋梁，或按「從總表選橋…」選擇目標橋梁。')
            return False
        inv, code, name, sheet_name = info.get('inventory', ''), info.get('code', ''), info.get('name', ''), info.get('sheet', '')
        found = None
        if self.list_is_google():
            client = self.google_client()
            if client is not None:
                try:
                    if ask:
                        data = run_with_progress(
                            self, '從總表讀取下橋路徑', f'正在從 Google 試算表讀取「{name or inv}」的下橋路徑…',
                            client.list_bridges, sheet=sheet_name,
                            detail='請稍候，完成後將自動帶入選項',
                        )
                    elif getattr(self, '_loading_pairs', False):     # 換橋：不等 Google，先開橋再補上
                        self._fetch_access_later(client, inv, code, name, sheet_name)
                        return False
                    else:
                        data = run_bg(client.list_bridges, sheet=sheet_name)
                    found = self._access_in_list(data, inv, code, name)
                except GoogleSyncError as error:
                    if ask:
                        QMessageBox.warning(self, '從 Google 試算表讀取', str(error))
                    return False
        else:
            path = self.list_path()
            if path and path.is_file():
                try:
                    book = bridge_list.open_book(path)
                    sheet, row, heads = bridge_list.find_row(book, inv, code, name, only=sheet_name or None)
                    if sheet is not None:
                        cols = [heads.get(bridge_list.key(bridge_list.COLUMNS[k])) for k in ('path', 'aux')]
                        found = tuple(str(sheet.cell(row, c).value or '').strip() if c else '' for c in cols)
                except bridge_list.ListError:
                    found = None
        if not found or not any(found):
            if ask:
                QMessageBox.information(self, '從橋梁總表讀取', f'總表中「{name or inv}」尚未填寫下橋路徑或輔助設備（或尚未設定總表）。')
            return False
        self._apply_list_access(found, name or inv)
        return True

    @staticmethod
    def _access_in_list(data, inv, code, name):
        """ID 相符優先；兩邊都有 ID 而不同時是另一座橋，不因橋名或編號相同就採用。"""
        items = (data or {}).get('bridges') or []
        same = bridge_list.same_value
        found = next((i for i in items if inv and same(i.get('id', ''), inv)), None) or \
            next((i for i in items if not (inv and str(i.get('id') or '').strip())
                  and ((code and same(i.get('code', ''), code)) or (name and same(i.get('name', ''), name)))), None)
        return (str(found.get('access_path') or '').strip(), str(found.get('access_aux') or '').strip()) if found else None

    def _fetch_access_later(self, client, inv, code, name, sheet_name):
        """換橋時在背景讀 Google 總表的下橋路徑；回來時已換別座橋、改選別座目標或使用者已自己填，就不套用。"""
        seq = self._load_seq
        target = (self.review.bridge, self.review.current_date)

        def done(data):
            found = self._access_in_list(data, inv, code, name)
            if seq != self._load_seq or self.access_bridge is not None or not found or not any(found):
                return
            if access_mod.load(self.review_dir, *target, inv) is not None or self.access_path_edit.toPlainText().strip():
                return
            self._apply_list_access(found, name or inv)

        def failed(error):
            if seq == self._load_seq:
                self.log(f'背景讀取總表下橋路徑失敗（可按「從總表讀取」重試）：{error}')
        start_bg(self, lambda: client.list_bridges(sheet=sheet_name), done, failed)

    def _apply_list_access(self, found, label):
        self.show_access(access_mod.parse(*found), *found)
        self.save_access()
        first_line = found[0].splitlines()[0] if found[0] else ''
        self.log(f'下橋路徑：從橋梁總表讀取「{label}」{first_line}')
        if hasattr(self, 'access_status'):
            self.access_status.setText(f'✓ 已從總表讀取「{label}」的下橋路徑與輔助設備')
            self.access_status.setStyleSheet('color:#00549e;')

    def write_access_to_list(self):
        """將目前目標橋梁的「下橋路徑(ABCD)」與「輔助設備(A/B)」單獨寫入本機 Excel 或 Google 橋梁總表。"""
        if self.busy:
            return False
        info = self._effective_access_bridge()
        if not info or not (info.get('name') or info.get('inventory')):
            QMessageBox.information(self, '單獨寫入總表', '請先掃描橋梁，或按「從總表選橋…」選擇要寫入的橋梁。')
            return False
        path_txt, aux_txt = self.access_texts()
        extra_fields = dict(self.export_custom_values_map()) if hasattr(self, 'export_custom_values_map') else {}
        note_txt = self.access_note.text().strip() if hasattr(self, 'access_note') else ''
        if note_txt:
            extra_fields[bridge_list.COLUMNS['special_note']] = note_txt
        if not path_txt and not aux_txt and not extra_fields:
            ans = QMessageBox.question(
                self, '單獨寫入總表',
                f"「{info.get('name') or info.get('inventory')}」目前下橋路徑與自訂項目皆為空白，確定要清空總表下橋路徑這兩格嗎？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return False
        if not info.get('standalone') and hasattr(self, 'guard_height_mismatch_before_write'):
            if not self.guard_height_mismatch_before_write('單獨寫入總表'):
                return False
        self.save_access()
        if hasattr(self, 'save_custom_for_access'):
            self.save_custom_for_access()
        if not info.get('standalone') and hasattr(self, 'slab_girder_zero'):
            extra_fields.update(self.slab_girder_zero())
        inv, code, name, sheet_name = info.get('inventory', ''), info.get('code', ''), info.get('name', ''), info.get('sheet', '')
        if self.list_is_google():
            client = self.google_client()
            if client is None:
                QMessageBox.information(self, '單獨寫入總表', '目前設定為 Google 試算表模式，請先至「⑥ 橋梁總表」設定雲端連線。')
                return False
            self.set_busy(True)
            try:
                report = run_with_progress(
                    self, '單獨寫入 Google 試算表', f'正在將「{name or inv}」的下橋路徑與自訂項目寫入雲端…',
                    client.sync_access_only, inv, name, path_txt, aux_txt,
                    code=code, sheet=sheet_name, extra_fields=extra_fields,
                    detail='透過 Apps Script 單列更新，請稍候',
                )
            except GoogleSyncError as error:
                self.log(f'下橋路徑寫入 Google 試算表失敗：{error}')
                msg = self._format_list_sync_error(error, name, inv) if hasattr(self, '_format_list_sync_error') else str(error)
                QMessageBox.warning(self, '單獨寫入總表失敗（請檢查目標總表）', msg)
                return False
            finally:
                self.set_busy(False)
            summary = '；'.join(report)
            self.log(f'下橋路徑／自訂項目單獨寫入 Google 試算表：{summary}')
            self.access_status.setText(f'✓ 已寫入 Google 試算表：{summary}')
            self.access_status.setStyleSheet('color:#1b5e20; font-weight:bold;')
            theme.show_toast(self, f'✓ 已寫入下橋路徑與自訂項目至 Google 試算表（{name or inv}）')
            return True

        list_file = self.list_path()
        if list_file is None or not list_file.is_file():
            QMessageBox.information(self, '單獨寫入總表', '尚未選擇本機 Excel 橋梁總表檔，請先至「⑥ 橋梁總表」選擇總表。')
            return False
        self.set_busy(True)
        try:
            summary = run_with_progress(
                self, '單獨寫入本機總表', f'正在將「{name or inv}」的下橋路徑寫入 {list_file.name}…',
                bridge_list.write_access_only,
                list_file, inv, code, name, path_txt, aux_txt,
                only=sheet_name or None, backup_dir=self.review_dir.parent / 'backup',
                extra_fields=extra_fields,
                detail='寫入前會自動備份，請稍候',
            )
        except bridge_list.ListError as error:
            self.log(f'下橋路徑寫入 Excel 總表失敗：{error}')
            msg = self._format_list_sync_error(error, name, inv) if hasattr(self, '_format_list_sync_error') else str(error)
            QMessageBox.warning(self, '單獨寫入總表失敗（請檢查目標總表）', msg)
            return False
        finally:
            self.set_busy(False)
        self.log(f'下橋路徑單獨寫入 Excel 總表：{summary}')
        self.access_status.setText(f'✓ 已寫入本機總表：{summary}')
        self.access_status.setStyleSheet('color:#1b5e20; font-weight:bold;')
        theme.show_toast(self, f'✓ 已單獨寫入下橋路徑至總表（{name or inv}）')
        return True

    def access_texts(self):
        """目前畫面上「下橋路徑與輔助設備」的 (下橋路徑, 輔助設備) 文字。"""
        return self.access_path_edit.toPlainText().strip(), self.access_aux_edit.toPlainText().strip()

    def export_access_texts(self):
        """匯出比對 Excel 時使用的 (下橋路徑, 輔助設備)：若上方正在獨立編輯他橋，則取目前掃描橋的存檔文字。"""
        if getattr(self, 'access_bridge', None) and self.access_bridge.get('standalone'):
            p_txt, a_txt = access_mod.saved_texts(self.review_dir, self.review.bridge, self.review.current_date, self.inventory)
            if not p_txt and not a_txt:
                p_txt, a_txt = access_mod.saved_texts(self.review_dir, self.review.bridge, '', self.inventory)
            return p_txt, a_txt
        return self.access_texts()

