"""⑤ 區塊二「其他自訂項目填寫」、縣市自訂總表編輯器（產出至 sheet\\）與 ④ 照片狀態同步 Mixin。"""
from pathlib import Path

from PySide6.QtWidgets import QFrame, QGroupBox, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from .custom_height_mixin import (  # noqa: F401  淨高欄位鍵沿用舊匯入位置
    HEIGHT_KEY_GIRDER, HEIGHT_KEY_RAILING, HEIGHT_KEY_RTB, HEIGHT_KEY_SLAB,
    CustomHeightMixin,
)
from .custom_schema_mixin import CustomSchemaMixin
from ..core import bridge_list
from ..core.custom_schema import SheetSchema, load_custom_values, load_schema_store, save_custom_values
from ..core.google_sync import GoogleSyncError
from ..core.scheduler import SPECIAL_STATUSES, find_exempt_reason, special_status_of, with_special_status
from . import theme
from .review_card import WheelSafeCombo
from .ui_constants import run_bg


class CustomFieldsMixin(CustomHeightMixin, CustomSchemaMixin):
    def init_custom_schema(self, base_dir):
        self.schema_path = Path(base_dir) / 'custom_sheet_schemas.json'
        self.schema_store = load_schema_store(self.schema_path)
        self.custom_field_values = {}          # {field_key: str}
        self._active_custom_key = ''
        self._manual_custom_keys = set()       # 目前橋梁被使用者手動編輯過之自訂欄位鍵（避免自動帶入覆蓋）
        self._auto_urgent_keys = set()         # 本次由已確認 U≧3 自動帶入的自訂欄位鍵（供膠囊提示）
        self._memorized_urgent = None          # (bridge_key, members_txt, advice_txt)

    def active_sheet_schema(self):
        store = getattr(self, 'schema_store', None)
        if not store:
            return SheetSchema()
        return store['schemas'].get(store.get('active')) or next(iter(store['schemas'].values()))

    def apply_active_schema(self):
        """切換或修改縣市自訂總表設定後，即時更新 ④ 照片同步開關、⑤ 區塊二膠囊按鈕與 ⑤ 區塊三匯出勾選。"""
        schema = self.active_sheet_schema()
        if hasattr(self, 'photo_panel') and hasattr(self.photo_panel, 'sync_list_check'):
            self.photo_panel.sync_list_check.setVisible(bool(schema.include_photos))
        if hasattr(self, 'custom_schema_badge'):
            u1_txt = '含 U=1' if schema.include_u1 else '不含 U=1'
            self.custom_schema_badge.setText(f'目前表單：{schema.name}（{schema.year} 年｜{u1_txt}｜{len(schema.custom_fields)} 項自訂）')
        self.rebuild_custom_pills()
        self.refresh_export_custom_option()

    def refresh_export_custom_option(self):
        """⑤ 區塊三：偵測到設定有自訂項目或下橋路徑補充備註時，顯示「其他自訂項目」工作表勾選框。"""
        cb = getattr(self, 'export_options', {}).get('其他自訂項目')
        if cb is None:
            return
        schema = self.active_sheet_schema()
        has_height_custom = any(str((getattr(self, 'custom_field_values', None) or {}).get(k) or '').strip()
                                for k in (HEIGHT_KEY_SLAB, HEIGHT_KEY_GIRDER, HEIGHT_KEY_RTB))
        has_custom = bool(schema.custom_fields) or has_height_custom or bool(
            getattr(self, 'access_note', None) and self.access_note.text().strip()
        )
        cb.setVisible(has_custom)

    def build_custom_box(self):
        """⑤ 區塊二：其他自訂項目填寫（緊湊膠囊按鈕列＋點選原地展開單一編輯卡，節省版面消耗）。"""
        box = QGroupBox('二、其他自訂項目填寫（點選下方按鈕原地展開填寫，減少版面消耗；可隨下方匯出或寫入總表）')
        outer = QVBoxLayout(box)
        outer.setContentsMargins(12, 12, 12, 10)
        outer.setSpacing(8)

        # 頂部目前縣市表單摘要 ＋ 統一「單獨寫入總表」按鈕（縣市總表與自訂欄位設定已移至 ⑥ 橋梁總表初始化步驟 1）
        top = QHBoxLayout()
        top.setSpacing(8)
        self.custom_schema_badge = QLabel('')
        self.custom_schema_badge.setStyleSheet('color:#00549e; font-weight:bold; font-size:9pt;')
        btn_write_custom = QPushButton('單獨寫入總表')
        btn_write_custom.setToolTip('將上方下橋路徑、補充備註（其他檢測特殊情形）與目前填寫的自訂項目一併寫入本機 Excel 或 Google 試算表')
        btn_write_custom.clicked.connect(self.write_access_to_list)
        theme.send(btn_write_custom)
        top.addWidget(self.custom_schema_badge, 1)
        top.addWidget(btn_write_custom)
        outer.addLayout(top)
        outer.addLayout(self.build_special_status_row())

        # 膠囊按鈕容器（FlowLayout 自動換行，每個自訂欄位一顆按鈕即時顯示已填值）
        self.custom_pills_host = QWidget()
        self.custom_pills_host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        self.custom_pills_flow = theme.FlowLayout(self.custom_pills_host, hspacing=6, vspacing=6)
        self.custom_pill_buttons = {}
        outer.addWidget(self.custom_pills_host)

        # 原地展開的單一編輯卡（點選任一膠囊即顯示對應控制項，再點收合）
        self.custom_editor_card = QFrame()
        self.custom_editor_card.setObjectName('BasicBar')
        self.custom_editor_card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        self.custom_editor_layout = QVBoxLayout(self.custom_editor_card)
        self.custom_editor_layout.setContentsMargins(12, 10, 12, 10)
        self.custom_editor_layout.setSpacing(6)
        self.custom_editor_card.hide()
        outer.addWidget(self.custom_editor_card)

        self.apply_active_schema()
        return box

    def build_special_status_row(self):
        """橋梁特殊情況清單（已拆除、重複建檔、待移交…）：選了寫在「其他檢測特殊情形」（補充備註）最前面，
        用字與免檢判斷一致，總表、工作進度與歷史紀錄就會把這座橋當免檢／異動、不列入進度。"""
        row = QHBoxLayout()
        row.setSpacing(8)
        title = QLabel('橋梁特殊情況')
        title.setToolTip('寫入「其他檢測特殊情形」；選了已拆除、改建、重複建檔、移交等，這座橋不列入工作進度')
        self.special_status = WheelSafeCombo()
        self.special_status.addItem('無', '')            # 沒選：同步時「其他檢測特殊情形」寫「無」（有補充備註就寫備註）
        for status in SPECIAL_STATUSES:
            self.special_status.addItem(status, status)
        self.special_status.setMinimumWidth(120)
        self.special_status.setToolTip(title.toolTip())
        self.special_status.activated.connect(lambda _i: self.choose_special_status(self.special_status.currentData()))
        self.special_status_hint = QLabel('')
        self.special_status_hint.setStyleSheet('color:#64748b;')
        row.addWidget(title)
        row.addWidget(self.special_status)
        row.addWidget(self.special_status_hint, 1)
        note = getattr(self, 'access_note', None)
        if note is not None:
            note.textChanged.connect(lambda _t: self.sync_special_status())
        self.sync_special_status()
        return row

    def choose_special_status(self, status):
        """使用者選了橋梁特殊情況：放到補充備註（其他檢測特殊情形）最前面，原本的其他備註保留。"""
        note = getattr(self, 'access_note', None)
        if note is None:
            return
        note.setText(with_special_status(note.text(), status))

    def sync_special_status(self):
        """補充備註改了（或換橋）：下拉選單跟著顯示目前的橋梁特殊情況。"""
        combo = getattr(self, 'special_status', None)
        note = getattr(self, 'access_note', None)
        if combo is None or note is None:
            return
        text = note.text()
        status = special_status_of(text)
        combo.blockSignals(True)
        combo.setCurrentIndex(max(0, combo.findData(status)))
        combo.blockSignals(False)
        other = '' if status else find_exempt_reason(text)
        self.special_status_hint.setText(f'備註已標示「{other}」，不列入進度' if other else
                                         ('不列入工作進度（免檢／異動）' if status else ''))

    def _clear_layout(self, layout):
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
            elif item.layout() is not None:
                self._clear_layout(item.layout())

    def rebuild_custom_pills(self):
        if not hasattr(self, 'custom_pills_flow'):
            return
        self._clear_layout(self.custom_pills_flow)
        self.custom_pill_buttons = {}
        schema = self.active_sheet_schema()
        if not schema.custom_fields:
            empty = QLabel('目前表單未設定自訂填寫項目（可至「⑥ 橋梁總表 → 初始化 → 1. 編輯縣市總表與自訂欄位…」新增）。')
            empty.setStyleSheet('color:#64748b;')
            self.custom_pills_flow.addWidget(empty)
            self.custom_editor_card.hide()
            return
        for cf in schema.custom_fields:
            key = cf.get('key') or cf.get('label')
            btn = QPushButton('')
            btn.setCheckable(True)
            btn.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            btn.clicked.connect(lambda _=False, k=key: self.toggle_custom_editor(k))
            self.custom_pills_flow.addWidget(btn)
            self.custom_pill_buttons[key] = (btn, cf)
        self.refresh_custom_pill_labels()
        if self._active_custom_key in self.custom_pill_buttons:
            self._open_custom_editor(self._active_custom_key)
        else:
            self._active_custom_key = ''
            self.custom_editor_card.hide()

    def refresh_custom_pill_labels(self):
        for key, (btn, cf) in getattr(self, 'custom_pill_buttons', {}).items():
            label = str(cf.get('label') or key)
            short = label if len(label) <= 10 else label[:9] + '…'
            val = ' '.join(str(self.custom_field_values.get(key) or '').split())   # 多行內容：膠囊上併成一行
            active = (key == self._active_custom_key)
            btn.blockSignals(True)
            btn.setChecked(active)
            if val:
                val_short = val if len(val) <= 12 else val[:11] + '…'
                btn.setText(f'{short}：{val_short} ✓')
                btn.setStyleSheet(
                    'QPushButton { background:#e3f0ff; color:#00549e; border:1.5px solid #0067c0; font-weight:bold; }'
                    if active else
                    'QPushButton { background:#e8f5e9; color:#1b5e20; border:1px solid #81c784; font-weight:bold; }'
                )
            else:
                btn.setText(f'{short}：未填')
                btn.setStyleSheet(
                    'QPushButton { background:#e3f0ff; color:#00549e; border:1.5px solid #0067c0; font-weight:bold; }'
                    if active else ''
                )
            btn.setToolTip(f'{label}\n目前值：{val or "（未填寫）"}\n點選展開或收合編輯區')
            btn.blockSignals(False)
        if hasattr(self, 'custom_pills_flow') and hasattr(self, 'custom_pills_host'):
            self.custom_pills_flow.invalidate()
            self.custom_pills_host.updateGeometry()
            self.custom_pills_host.update()

    def toggle_custom_editor(self, field_key):
        if self._active_custom_key == field_key and self.custom_editor_card.isVisible():
            self._active_custom_key = ''
            self.custom_editor_card.hide()
            self.refresh_custom_pill_labels()
            return
        self._open_custom_editor(field_key)

    def _set_custom_value(self, field_key, value, *, manual=True):
        val = str(value or '').strip()
        if manual:
            if not hasattr(self, '_manual_custom_keys'):
                self._manual_custom_keys = set()
            if not hasattr(self, '_auto_urgent_keys'):
                self._auto_urgent_keys = set()
            self._manual_custom_keys.add(field_key)
            self._auto_urgent_keys.discard(field_key)
        if val:
            self.custom_field_values[field_key] = val
        else:
            self.custom_field_values.pop(field_key, None)
        self.save_custom_for_access()
        self.refresh_custom_pill_labels()
        self.refresh_export_custom_option()

    @staticmethod
    def _urgent_field_role(cf: dict) -> str:
        """辨識自訂欄位是否屬於「應維修構件」('members') 或「應維修處理建議」('advice')。"""
        key = str(cf.get('key') or '').strip()
        label = str(cf.get('label') or cf.get('header') or '').replace('\n', '').strip()
        if key == 'repair_members' or '應維修構件' in label or '待維修構件' in label:
            return 'members'
        if key == 'repair_advice' or '應維修處理建議' in label or '待維修處理建議' in label:
            return 'advice'
        return ''

    def memorize_confirmed_urgent(self) -> tuple[str, str] | None:
        """依 ①② 已確認之本期缺失記憶 U≧3 應維修構件與處理建議（供切入 ⑤ 頁自動帶入）。"""
        pairs = getattr(self, 'pairs', None) or []
        review = getattr(self, 'review', None)
        if not pairs or review is None or not getattr(review, 'bridge', ''):
            return None
        from ..core.list_fields import extract_urgent_summary
        from ..core.opinion import entries_from

        planned = getattr(self, 'planned_values', None)
        entries = entries_from(pairs, review, planned)
        members_txt, advice_txt = extract_urgent_summary(entries)
        bkey = (str(review.bridge or '').strip(), str(review.current_date or '').strip())
        self._memorized_urgent = (bkey, members_txt, advice_txt)
        return members_txt, advice_txt

    def auto_fill_urgent_custom_fields(self, *, force: bool = False) -> bool:
        """將已記憶／已確認之本期 U≧3 構件與建議自動帶入 ⑤ 頁自訂項目（不覆蓋使用者手動修改）。"""
        info = self._effective_access_bridge() if hasattr(self, '_effective_access_bridge') else None
        if not info or info.get('standalone'):
            return False
        review = getattr(self, 'review', None)
        if review is None or not getattr(review, 'bridge', ''):
            return False
        cur_bkey = (str(review.bridge or '').strip(), str(review.current_date or '').strip())
        res = self.memorize_confirmed_urgent()
        if res is None:
            mem = getattr(self, '_memorized_urgent', None)
            if not mem or mem[0] != cur_bkey:
                return False
            members_txt, advice_txt = mem[1], mem[2]
        else:
            members_txt, advice_txt = res

        schema = self.active_sheet_schema()
        if not hasattr(self, '_manual_custom_keys'):
            self._manual_custom_keys = set()
        if not hasattr(self, '_auto_urgent_keys'):
            self._auto_urgent_keys = set()

        changed = False
        for cf in schema.custom_fields or ():
            role = self._urgent_field_role(cf)
            if not role:
                continue
            key = cf.get('key') or cf.get('label')
            if not force:
                if key in self._manual_custom_keys:
                    continue
                # 已有先前存檔（非本次自動帶入）且非空時保留人工既有值
                existing = str(self.custom_field_values.get(key) or '').strip()
                if existing and key not in self._auto_urgent_keys:
                    continue
            no_text = str(cf.get('no_text') or '無')
            target_val = (members_txt if role == 'members' else advice_txt) or no_text
            if str(self.custom_field_values.get(key) or '').strip() != target_val:
                self.custom_field_values[key] = target_val
                changed = True
            self._auto_urgent_keys.add(key)
            if force:
                self._manual_custom_keys.discard(key)

        if changed:
            self.save_custom_for_access()
        self.refresh_custom_pill_labels()
        if self._active_custom_key in getattr(self, 'custom_pill_buttons', {}) and self.custom_editor_card.isVisible():
            self._open_custom_editor(self._active_custom_key)
        self.refresh_export_custom_option()
        return changed

    def save_custom_for_access(self):
        info = self._effective_access_bridge()
        if not info or not info.get('name'):
            return
        save_custom_values(self.review_dir, info['name'], info.get('date', ''), self.custom_field_values,
                           info.get('inventory') or '')

    def load_custom_for_access(self):
        info = self._effective_access_bridge()
        self._manual_custom_keys = set()
        self._auto_urgent_keys = set()
        if not info or not info.get('name'):
            self.custom_field_values = {}
        else:
            vals = load_custom_values(self.review_dir, info['name'], info.get('date', ''), info.get('inventory') or '')
            if not vals and info.get('date'):
                vals = load_custom_values(self.review_dir, info['name'], '', info.get('inventory') or '')
            self.custom_field_values = dict(vals)
            if not info.get('standalone'):
                self.auto_fill_urgent_custom_fields(force=False)
                self._sync_height_inputs_from_values()
                return
        self._sync_height_inputs_from_values()
        self.refresh_custom_pill_labels()
        if self._active_custom_key in getattr(self, 'custom_pill_buttons', {}) and self.custom_editor_card.isVisible():
            self._open_custom_editor(self._active_custom_key)
        self.refresh_export_custom_option()

    def slab_girder_zero(self):
        """同步總表時，實心版梁（版即梁、沒有大梁）且總表大梁高度空白 → 要補的 {'大梁高度(m)': '0'}，否則空 dict。
        總表的欄杆至河床高度公式要護欄、板厚、大梁三格都有數字才會計算，空白會算不出來。
        寫入前重新讀一次總表確認真的空白；讀不到就不補，避免蓋掉人工填的數字。"""
        if getattr(self, '_girder_kind', '') != 'slab':
            return {}
        if self.list_heights_for_bridge().get('girder'):
            return {}
        self._heights_index_cache = None
        listed = self.list_heights_for_bridge()
        if getattr(self, '_heights_index_cache', None) is None or listed.get('girder'):
            return {}
        self.log('實心版梁：總表大梁高度空白，自動補 0')
        return {'大梁高度(m)': '0'}

    def export_custom_values_map(self, for_export_bridge=False):
        """回傳 {總表表頭: 填寫值} 供同步總表（本機 Excel／Google 試算表）使用（含板厚、大梁高度、委外欄杆至河床高度）。"""
        schema = self.active_sheet_schema()
        if for_export_bridge and getattr(self, 'access_bridge', None) and self.access_bridge.get('standalone'):
            vals = load_custom_values(self.review_dir, self.review.bridge, self.review.current_date, self.inventory)
            if not vals:
                vals = load_custom_values(self.review_dir, self.review.bridge, '', self.inventory)
        else:
            vals = self.custom_field_values
        out = {}
        for cf in schema.custom_fields or ():
            key = cf.get('key') or cf.get('label')
            head = str(cf.get('header') or cf.get('label') or '').strip()
            val = str(vals.get(key) or '').strip()
            if head and val:
                out[head] = val
        # 補填之橋面板厚、大梁高度與委外欄杆至河床高度同步寫入總表對應標準欄
        slab = str(vals.get(HEIGHT_KEY_SLAB) or '').strip()
        girder = str(vals.get(HEIGHT_KEY_GIRDER) or '').strip()
        rtb_raw = str(vals.get(HEIGHT_KEY_RTB) or '').strip()
        if slab:
            out['橋面板厚(m)'] = slab
        if girder and getattr(self, '_girder_kind', '') != 'slab':     # 實心版梁沒有大梁：不寫大梁高度
            out['大梁高度(m)'] = girder
        if rtb_raw:
            from ..core.list_fields import parse_height_map
            parsed = parse_height_map(rtb_raw)
            if parsed:
                if len(parsed) == 1 and parsed[0][0] == 'H':
                    out['欄杆至河床高度(m)'] = f'{parsed[0][1]:.2f}'
                else:
                    out['欄杆至河床高度(m)'] = '\n'.join(
                        f'P{int(k[1:]):02d}={v:.2f}' if k.startswith('P') and k[1:].isdigit() else f'{k}={v:.2f}'
                        for k, v in parsed
                    )
            else:
                out['欄杆至河床高度(m)'] = rtb_raw
        return out

    def export_custom_sheet_rows(self):
        """⑤ 區塊三輸出比對 Excel 時「其他自訂項目」工作表列清單 [(項目名稱, 內容)]。"""
        rows = []
        note = self.access_note.text().strip() if hasattr(self, 'access_note') else ''
        if note and not (getattr(self, 'access_bridge', None) and self.access_bridge.get('standalone')):
            rows.append(('其他檢測特殊情形', note))
        for head, val in self.export_custom_values_map(for_export_bridge=True).items():
            rows.append((head.replace('\n', ''), val))
        return rows

    def sync_photo_flag_to_list(self, bridge):
        """④ 基本照片六張齊全時自動同步「六張基本照片拍攝 → 是」到本機 Excel 或 Google 試算表；若已為「是」則不重複寫入。"""
        schema = self.active_sheet_schema()
        if not schema.include_photos:
            return False
        if not hasattr(self, 'photo_panel') or not self.photo_panel.sync_list_check.isChecked():
            return False
        inv = str((bridge or {}).get('inventory') or self.inventory or '').strip()
        name = str((bridge or {}).get('name') or '').strip()
        if not (inv or name):
            return False
        # 同一工作階段同一座橋已同步成「是」：不再呼叫；同步進行中（背景執行）也不重入
        synced = self.__dict__.setdefault('_photo_flag_synced', set())
        if (inv, name) in synced or getattr(self, '_photo_flag_syncing', False):
            return False
        self._photo_flag_syncing = True
        try:
            done = self._sync_photo_flag(inv, name)
        finally:
            self._photo_flag_syncing = False
        if done is not None:
            synced.add((inv, name))
        return bool(done)

    def _sync_photo_flag(self, inv, name):
        """寫入總表（Google Apps Script 或本機 Excel）改在背景執行緒，畫面不凍結；
        回傳 True／False＝已同步（有無變更），None＝失敗或無法同步（下次可再試）。"""
        if self.list_is_google():
            client = self.google_client()
            if client is None:
                return None
            try:
                report = run_bg(client.sync_photos_only, inv, name)
            except GoogleSyncError as error:
                self.log(f'基本照片同步 Google 試算表失敗：{error}')
                t_desc = self._current_list_target_desc() if hasattr(self, '_current_list_target_desc') else 'Google 試算表'
                theme.show_toast(self, f'⚠ {t_desc}同步基本照片失敗（{name}）：{error}', kind='warn', ms=6000)
                return None
            self.log('基本照片同步 Google 試算表：' + '；'.join(report))
            theme.show_toast(self, f'✓ 已同步總表「六張基本照片拍攝 → 是」（{name}）', kind='info')
            return True
        list_file = self.list_path()
        if list_file is None or not list_file.is_file():
            return None
        try:
            changed, summary = run_bg(bridge_list.write_photos_only, list_file, inv, '', name,
                                      backup_dir=self.review_dir.parent / 'backup')
        except bridge_list.ListError as error:
            self.log(f'基本照片同步 Excel 總表失敗：{error}')
            theme.show_toast(self, f'⚠ 總表（{list_file.name}）同步基本照片失敗（{name}）：{error}', kind='warn', ms=6000)
            return None
        self.log(f'基本照片同步 Excel 總表：{summary}')
        if changed:
            theme.show_toast(self, f'✓ 已同步總表「六張基本照片拍攝 → 是」（{name}）', kind='info')
        return changed

