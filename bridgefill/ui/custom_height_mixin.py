"""橋下淨高檢核卡：輸入、收合、反算與寫入前比對（含跨距範本、主梁型式防呆）。

（由 custom_fields_mixin.py 拆出；CustomFieldsMixin 繼承本類別，方法名稱與用法不變。）
"""
import re
from decimal import Decimal, InvalidOperation
from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QSizePolicy, QToolButton, QVBoxLayout,
    QWidget,
)
from ..core.errors import FILE_ERRORS
from ..core import bridge_list
from . import theme
from .ui_constants import run_bg, start_bg


HEIGHT_KEY_RAILING = '_height_railing'
HEIGHT_KEY_SLAB = '_height_slab'
HEIGHT_KEY_GIRDER = '_height_girder'
HEIGHT_KEY_RTB = '_height_rtb'
HEIGHT_RESERVED_KEYS = (HEIGHT_KEY_RAILING, HEIGHT_KEY_SLAB, HEIGHT_KEY_GIRDER, HEIGHT_KEY_RTB)


class CustomHeightMixin:
    def build_height_verify_card(self):
        """建立「結構尺寸與淨高回推」可收合卡片（置於 ③ 檢測員意見的目前／前期意見上方）。"""
        class _RtbClickFilter(QObject):
            def __init__(self, on_click, parent=None):
                super().__init__(parent)
                self._on_click = on_click

            def eventFilter(self, obj, event):
                if event.type() == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                    self._on_click()
                    return True
                return False

        self.height_verify_card = QFrame()
        self.height_verify_card.setObjectName('BasicBar')
        self.height_verify_card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        hv_lay = QVBoxLayout(self.height_verify_card)
        hv_lay.setContentsMargins(10, 6, 10, 6)
        hv_lay.setSpacing(6)

        hv_head = QHBoxLayout()
        hv_head.setSpacing(8)
        self.height_card_heading = QLabel('<b>📏 結構尺寸與淨高回推</b>')
        self.height_card_heading.setStyleSheet('color:#00549e; font-size:9pt;')
        self.height_card_heading.setWordWrap(True)

        self.height_fix_opinion_btn = QPushButton('✨ 套用回推淨高至意見')
        self.height_fix_opinion_btn.setToolTip('將回推計算之正確梁下淨高自動套用到 ③ 檢測員意見')
        self.height_fix_opinion_btn.clicked.connect(self.apply_backcalculated_height_to_opinion)
        theme.primary(self.height_fix_opinion_btn)
        self.height_fix_opinion_btn.hide()

        self.height_card_toggle_btn = QToolButton()
        self.height_card_toggle_btn.setText('收合')
        self.height_card_toggle_btn.setCheckable(True)
        self.height_card_toggle_btn.setChecked(True)
        self.height_card_toggle_btn.setArrowType(Qt.ArrowType.DownArrow)
        self.height_card_toggle_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.height_card_toggle_btn.toggled.connect(lambda on: self.set_height_card_collapsed(not on))

        hv_head.addWidget(self.height_card_heading, 1)
        hv_head.addWidget(self.height_fix_opinion_btn)
        hv_head.addWidget(self.height_card_toggle_btn)
        hv_lay.addLayout(hv_head)

        self.height_card_body = QWidget()
        body_lay = QVBoxLayout(self.height_card_body)
        body_lay.setContentsMargins(0, 2, 0, 0)
        body_lay.setSpacing(6)

        self.height_railing_edit = QLineEdit()
        self.height_railing_edit.setPlaceholderText('例 1.10')
        self.height_railing_edit.setFixedWidth(72)
        self.height_railing_edit.setToolTip('護欄／欄杆高度（單位：公尺 m）；會自動嘗試由本期掃描帶入，可手動微調')

        self.height_slab_edit = QLineEdit()
        self.height_slab_edit.setPlaceholderText('例 0.20')
        self.height_slab_edit.setFixedWidth(72)
        self.height_slab_edit.setToolTip('橋面板厚（單位：公尺 m）；填寫後會一併寫入總表「橋面板厚(m)」欄')

        self.height_girder_edit = QLineEdit()
        self.height_girder_edit.setPlaceholderText('例 0.90')
        self.height_girder_edit.setFixedWidth(72)
        self.height_girder_edit.setToolTip('大梁高度（單位：公尺 m）；委外檢測提供時可直接補填並同步寫入總表「大梁高度(m)」欄')

        self.height_rtb_edit = QLineEdit()
        self.height_rtb_edit.setPlaceholderText('點擊開啟單跨(H)／多跨(P1, P2…)填寫視窗（含副螢幕照片核對）')
        self.height_rtb_edit.setToolTip('點擊開啟獨立填寫視窗（單跨 H=／多跨 P1=, P2=…，並可於副螢幕開啟照片核對）')
        self.height_rtb_edit.setCursor(Qt.CursorShape.PointingHandCursor)
        self._rtb_click_filter = _RtbClickFilter(self.open_rtb_height_dialog, self.height_rtb_edit)
        self.height_rtb_edit.installEventFilter(self._rtb_click_filter)

        for ed in (self.height_railing_edit, self.height_slab_edit, self.height_girder_edit, self.height_rtb_edit):
            ed.textEdited.connect(self._on_height_input_edited)
        for ed in (self.height_railing_edit, self.height_slab_edit, self.height_girder_edit):
            ed.editingFinished.connect(self._maybe_collapse_height_card)

        # 第一列：護欄高度／橋面板厚／大梁高度（標籤緊貼輸入格，右側顯示主梁型式防呆提示）
        hv_row1 = QHBoxLayout()
        hv_row1.setSpacing(4)
        for n, (text, ed) in enumerate((('護欄高度(m)', self.height_railing_edit), ('橋面板厚(m)', self.height_slab_edit),
                                        ('大梁高度(m)', self.height_girder_edit))):
            if n:
                hv_row1.addSpacing(12)
            hv_row1.addWidget(QLabel(text))
            hv_row1.addWidget(ed)
        self.height_girder_type_label = QLabel('')
        self.height_girder_type_label.setStyleSheet('color:#64748b; font-size:8.6pt;')
        hv_row1.addSpacing(12)
        hv_row1.addWidget(self.height_girder_type_label, 1)
        body_lay.addLayout(hv_row1)

        # 第二列：欄杆至河床高度（點擊即開啟獨立填寫小窗）
        hv_row2 = QHBoxLayout()
        hv_row2.setSpacing(6)
        hv_row2.addWidget(QLabel('欄杆至河床高度(m)'))
        hv_row2.addWidget(self.height_rtb_edit, 1)
        body_lay.addLayout(hv_row2)

        self.height_verify_label = QLabel('未填欄杆至河床高度：以 ③ 檢測員意見所輸入淨高為主（補填板厚／大梁高度仍會寫入總表）')
        self.height_verify_label.setWordWrap(True)
        self.height_verify_label.setStyleSheet('color:#64748b; font-size:8.6pt;')
        body_lay.addWidget(self.height_verify_label)

        hv_lay.addWidget(self.height_card_body)
        self._rtb_height_dialog = None
        return self.height_verify_card

    def _height_fields_complete(self) -> bool:
        """所有必填結構尺寸與欄杆至河床高度皆已有值（實心版梁免填大梁高度）。"""
        if not hasattr(self, 'height_rtb_edit'):
            return False
        railing = self.height_railing_edit.text().strip()
        slab = self.height_slab_edit.text().strip()
        girder = self.height_girder_edit.text().strip()
        rtb = self.height_rtb_edit.text().strip()
        girder_ok = bool(girder) or getattr(self, '_girder_kind', '') == 'slab'
        return bool(railing and slab and rtb and girder_ok)

    def set_height_card_collapsed(self, collapsed: bool):
        """收合／展開 ③ 結構尺寸與淨高回推卡片；收合時於標題列顯示單行摘要。"""
        body = getattr(self, 'height_card_body', None)
        btn = getattr(self, 'height_card_toggle_btn', None)
        if body is None or btn is None:
            return
        expanded = not bool(collapsed)
        body.setVisible(expanded)
        btn.blockSignals(True)
        btn.setChecked(expanded)
        btn.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow)
        btn.setText('收合' if expanded else '展開修改')
        btn.blockSignals(False)
        self._update_height_card_heading()

    def _update_height_card_heading(self):
        head = getattr(self, 'height_card_heading', None)
        body = getattr(self, 'height_card_body', None)
        if head is None or body is None:
            return
        if body.isVisible():
            head.setText('<b>📏 結構尺寸與淨高回推</b>')
            head.setStyleSheet(f"color:{theme.adapt_fg('#00549e')}; font-size:9pt;")
            return
        parts = []
        r = self.height_railing_edit.text().strip()
        s = self.height_slab_edit.text().strip()
        g = self.height_girder_edit.text().strip()
        rtb = self.height_rtb_edit.text().strip()
        if r:
            parts.append(f'護欄 {r}')
        if s:
            parts.append(f'板厚 {s}')
        if getattr(self, '_girder_kind', '') == 'slab':
            parts.append('實心版(免大梁)')
        elif g:
            parts.append(f'大梁 {g}')
        if rtb:
            parts.append(f'欄杆至河床 {rtb}')
        summary = ' · '.join(parts) if parts else '尚未填寫'
        res = self.current_height_check()
        st = res.get('status')
        if st == 'mismatch':
            head.setText(f'<b>⚠ 結構尺寸｜{summary}（回推與意見不一致）</b>')
            head.setStyleSheet(f"color:{theme.adapt_fg('#b91c1c')}; font-size:9pt;")
        elif self._height_fields_complete():
            head.setText(f'<b>✓ 結構尺寸｜{summary}</b>')
            head.setStyleSheet(f"color:{theme.adapt_fg('#1b5e20')}; font-size:9pt;")
        else:
            head.setText(f'<b>📏 結構尺寸｜{summary}</b>')
            head.setStyleSheet(f"color:{theme.adapt_fg('#00549e')}; font-size:9pt;")

    def _maybe_collapse_height_card(self):
        if not self._height_fields_complete():
            return
        card = getattr(self, 'height_verify_card', None)
        fw = card.window().focusWidget() if card is not None and card.window() is not None else None
        if fw is not None and card is not None and card.isAncestorOf(fw):
            return
        self.set_height_card_collapsed(True)

    def _bridge_span_count(self) -> int:
        from ..core.opinion import number as _op_num
        header = getattr(self, 'current_header', None) or {}
        spans = _op_num(header.get('總橋孔數'))
        if spans <= 0:
            basic = self.basic_values_saved() if hasattr(self, 'basic_values_saved') else {}
            spans = _op_num((basic or {}).get('總橋孔數') or (basic or {}).get('跨數'))
        return spans

    def open_rtb_height_dialog(self):
        """點擊「欄杆至河床高度(m)」開啟獨立小視窗（單跨 H=／多跨 P1=, P2=…，並可副螢幕開啟照片核對）。"""
        from .height_dialog import RtbHeightDialog
        existing = getattr(self, '_rtb_height_dialog', None)
        if existing is not None:
            try:
                if existing.isVisible():
                    existing.raise_()
                    existing.activateWindow()
                    existing.refresh_photo_btn()
                    return existing
            except RuntimeError:
                pass
            self._rtb_height_dialog = None
        header = getattr(self, 'current_header', None) or {}
        bname = str(header.get('橋梁名稱') or '').strip()
        opener = getattr(self, 'open_own_photos_detached', None)
        is_det = (lambda: getattr(self, 'own_photo_window', None) is not None) if opener is not None else None
        dlg = RtbHeightDialog(
            bname,
            spans=self._bridge_span_count(),
            current_text=self.height_rtb_edit.text().strip(),
            railing=self.height_railing_edit.text().strip(),
            slab=self.height_slab_edit.text().strip(),
            girder=self.height_girder_edit.text().strip(),
            girder_required=getattr(self, '_girder_kind', '') != 'slab',
            own_photo_opener=opener,
            is_photo_detached=is_det,
            parent=self,
        )

        def on_applied(text):
            self.height_rtb_edit.setText(text)
            self._on_height_input_edited()
            if self._height_fields_complete():
                self.set_height_card_collapsed(True)

        def on_closed(_=0):
            if getattr(self, '_rtb_height_dialog', None) is dlg:
                self._rtb_height_dialog = None

        dlg.applied.connect(on_applied)
        dlg.finished.connect(on_closed)
        self._rtb_height_dialog = dlg
        dlg.open()
        return dlg

    def _refresh_rtb_dialog_photo_btn(self):
        dlg = getattr(self, '_rtb_height_dialog', None)
        if dlg is not None:
            try:
                dlg.refresh_photo_btn()
            except RuntimeError:
                self._rtb_height_dialog = None

    def _prefill_known_bridge_heights(self):
        """自動帶入既有護欄高度、橋面板厚與大梁高度（不覆蓋使用者已填的值）：
        先回讀總表這座橋已填的值，沒有再用本期掃描／網站讀到的基本資料（橋面板厚），都沒有才留空給使用者填。"""
        railing_val = ''
        slab_val = ''
        girder_val = ''
        current_scan = getattr(self, 'current_scan', None)
        if isinstance(current_scan, dict):
            railing_val = bridge_list.railing_height(current_scan)
        # 先回讀總表這座橋已有的橋面板厚／大梁高度／欄杆高度（本機 Excel 或 Google 試算表），沒有再用網站讀到的基本資料
        listed = self.list_heights_for_bridge()
        slab_val = listed.get('slab', '')
        girder_val = listed.get('girder', '')
        railing_val = railing_val or listed.get('railing', '')
        basic = self.basic_values_saved() if hasattr(self, 'basic_values_saved') else {}
        if isinstance(basic, dict):
            if not slab_val:
                slab_val = str(basic.get('橋面板厚(m)') or basic.get('橋面板厚') or '').strip()
            if not girder_val:
                girder_val = str(basic.get('大梁高度(m)') or basic.get('大梁高度') or '').strip()
            if not railing_val:
                railing_val = str(basic.get('欄杆高度(m)') or basic.get('護欄高度(m)') or '').strip()
        return railing_val, slab_val, girder_val

    def guard_railing_fallback(self):
        """同步總表「護欄高度不足」：本期掃描沒有護欄高度時的備用值與來源。
        依序：⑤ 淨高回推填的護欄高度 → 總表這座橋的欄杆高度(m) → 網站基本資料 → 前期掃描；都沒有回傳 ('', '')。"""
        def clean(value):
            text = str(value or '').strip()
            try:
                return text if text and Decimal(text) > 0 else ''
            except InvalidOperation:
                return ''
        vals = getattr(self, 'custom_field_values', None) or {}
        found = clean(vals.get(HEIGHT_KEY_RAILING))
        if found:
            return found, '⑤ 淨高回推'
        found = clean(self.list_heights_for_bridge().get('railing'))
        if found:
            return found, '總表欄杆高度'
        basic = self.basic_values_saved() if hasattr(self, 'basic_values_saved') else {}
        if isinstance(basic, dict):
            found = clean(basic.get('欄杆高度(m)') or basic.get('護欄高度(m)'))
            if found:
                return found, '基本資料'
        found = clean(bridge_list.railing_height(getattr(self, 'prior_scan', None)))
        if found:
            return found, '前期掃描'
        return '', ''

    def list_heights_for_bridge(self):
        """這座橋在目前同步的總表裡已填的橋面板厚／大梁高度／欄杆高度（依二代系統ID，其次橋名）；讀不到回傳空 dict。
        本機 Excel 依檔案修改時間快取；Google 試算表沿用一次匯出、快取 10 分鐘（切換橋梁不重複連線）。"""
        from datetime import datetime as _dt
        from ..core.list_fields import heights_index
        header = getattr(self, 'current_header', None) or {}
        ident = str(getattr(self, 'inventory', '') or '').strip()
        name = re.sub(r'\s+', '', str(header.get('橋梁名稱') or ''))
        if not ident and not name:
            return {}
        try:
            cloud = self.list_is_google() if hasattr(self, 'list_is_google') else False
            if cloud:
                client = self.google_client()
                if client is None:
                    return {}
                cache_key = ('google', client.url)
            else:
                path = self.list_path() if hasattr(self, 'list_path') else None
                if not path or not path.is_file():
                    return {}
                cache_key = ('excel', str(path), path.stat().st_mtime)
            cached = getattr(self, '_heights_index_cache', None)
            fresh = cached and cached[0] == cache_key and (cache_key[0] == 'excel' or (_dt.now() - cached[1]).total_seconds() < 600)
            if not fresh and cloud and getattr(self, '_loading_pairs', False):
                self._fetch_heights_later(client, cache_key)     # 換橋：不等 Google，先開橋再補上
                return {}
            if not fresh:
                if cloud:
                    exported = run_bg(client.export_all) or {}
                    sheets = [(sh.get('headers') or [], sh.get('rows') or []) for sh in exported.get('sheets') or []]
                else:
                    from openpyxl import load_workbook
                    book = load_workbook(path, read_only=True, data_only=True)
                    try:
                        sheets = []
                        for ws in book.worksheets:
                            rows = list(ws.iter_rows(values_only=True))
                            if rows:
                                sheets.append((list(rows[0]), [list(r) for r in rows[1:]]))
                    finally:
                        book.close()
                cached = (cache_key, _dt.now(), heights_index(sheets))
                self._heights_index_cache = cached
        except FILE_ERRORS as error:                         # 讀不到總表不影響填寫，只是不預帶
            if hasattr(self, 'log'):
                self.log(f'⑤ 淨高回推：讀取總表板厚／大梁高度失敗（{error}），請手動填寫')
            return {}
        index = cached[2]
        return dict(index.get(('id', ident)) or index.get(('name', name)) or {})

    def _fetch_heights_later(self, client, cache_key):
        """換橋時在背景讀 Google 總表的板厚／大梁／欄杆高度（整份一次，快取 10 分鐘），回來後補進目前這座橋的空格。"""
        from datetime import datetime as _dt
        from ..core.list_fields import heights_index
        if getattr(self, '_heights_fetching', None) == cache_key:
            return                                         # 已經在讀同一份：讀完會補目前開著的橋
        self._heights_fetching = cache_key

        def fetch():
            exported = client.export_all() or {}
            return heights_index([(sh.get('headers') or [], sh.get('rows') or []) for sh in exported.get('sheets') or []])

        def done(index):
            self._heights_fetching = None
            self._heights_index_cache = (cache_key, _dt.now(), index)
            if not (getattr(self, 'access_bridge', None) or {}).get('standalone'):
                self._sync_height_inputs_from_values()     # 使用者已填的值優先，只補空格

        def failed(error):
            self._heights_fetching = None
            self.log(f'⑤ 淨高回推：背景讀取總表板厚／大梁高度失敗（{error}），請手動填寫')
        start_bg(self, fetch, done, failed)

    def _sync_height_inputs_from_values(self):
        """切換橋梁或重載自訂資料時，同步填入 ⑤ 淨高／板厚／大梁／欄杆至河床高度輸入格並更新檢核。"""
        if not hasattr(self, 'height_rtb_edit'):
            return
        vals = getattr(self, 'custom_field_values', None) or {}
        auto_r, auto_s, auto_g = self._prefill_known_bridge_heights()
        mapping = (
            (self.height_railing_edit, str(vals.get(HEIGHT_KEY_RAILING) or auto_r or '').strip()),
            (self.height_slab_edit, str(vals.get(HEIGHT_KEY_SLAB) or auto_s or '').strip()),
            (self.height_girder_edit, str(vals.get(HEIGHT_KEY_GIRDER) or auto_g or '').strip()),
            (self.height_rtb_edit, str(vals.get(HEIGHT_KEY_RTB) or '').strip()),
        )
        for ed, txt in mapping:
            if ed.text() == txt:
                continue
            ed.blockSignals(True)
            ed.setText(txt)
            ed.blockSignals(False)
        self.apply_girder_guard()
        self.refresh_height_verification()
        self.set_height_card_collapsed(self._height_fields_complete())

    def main_girder_type(self):
        """本橋主梁型式（網站基本資料；6.9 起基本資料 json 的 cad／site_fields 才有）；讀不到回傳空白。"""
        try:
            basic = self.basic_values_saved() if hasattr(self, 'basic_values_saved') else {}
        except FILE_ERRORS:                                  # 讀不到基本資料不影響填寫
            basic = {}
        basic = basic or {}
        return str((basic.get('cad') or {}).get('主梁型式') or (basic.get('site_fields') or {}).get('主梁型式')
                   or basic.get('主梁型式') or '').strip()

    def apply_girder_guard(self):
        """實心版梁／一般梁橋防呆：實心版梁鎖住大梁高度（版即梁，計算不重複扣）；一般梁橋大梁高度為必填（缺則檢核顯示尚缺）。"""
        from ..core.list_fields import girder_kind
        if not hasattr(self, 'height_girder_edit'):
            return ''
        kind_text = self.main_girder_type()
        kind = girder_kind(kind_text)
        self._girder_kind = kind
        ed, label = self.height_girder_edit, getattr(self, 'height_girder_type_label', None)
        ed.setEnabled(kind != 'slab')
        ed.setPlaceholderText('實心版免填' if kind == 'slab' else '例 0.90')
        if label is not None:
            if kind == 'slab':
                note = f'主梁型式：{kind_text}（版即梁，大梁高度免填，淨高回推只扣護欄高度＋橋面板厚；總表空白時同步自動補 0）'
                if ed.text().strip().strip('0.'):
                    note += '；已填的大梁高度不列入計算、不寫入總表'
            elif kind == 'girder':
                note = f'主梁型式：{kind_text}（梁式橋，大梁高度必填）'
            elif kind == 'mixed':
                note = f'主梁型式：{kind_text}（含實心版與梁式構件：大梁高度請依量測淨高那一跨的型式填寫）'
            else:
                note = '主梁型式：未讀到（重新比對基本資料後顯示；未判斷前不鎖定）'
            label.setText(note)
            label.setStyleSheet('color:%s; font-size:8.6pt;' % ('#b45309' if kind in ('slab', 'mixed') else '#64748b'))
        return kind

    def _on_height_input_edited(self, *_):
        """使用者編輯護欄高度／板厚／大梁高度／欄杆至河床高度：即時存檔並重新回推檢核 ③ 意見淨高。"""
        if not hasattr(self, 'height_rtb_edit'):
            return
        pairs = (
            (HEIGHT_KEY_RAILING, self.height_railing_edit.text().strip()),
            (HEIGHT_KEY_SLAB, self.height_slab_edit.text().strip()),
            (HEIGHT_KEY_GIRDER, self.height_girder_edit.text().strip()),
            (HEIGHT_KEY_RTB, self.height_rtb_edit.text().strip()),
        )
        for k, v in pairs:
            if v:
                self.custom_field_values[k] = v
            else:
                self.custom_field_values.pop(k, None)
        self.save_custom_for_access()
        self.refresh_height_verification()
        self.refresh_export_custom_option()

    def _fill_rtb_multispan_template(self):
        """依本橋跨數自動帶入多跨欄杆至河床高度輸入範本（例：3 跨 → P1=、P2=；單跨 → H=）。"""
        if not hasattr(self, 'height_rtb_edit'):
            return
        from ..core.opinion import number as _op_num
        header = getattr(self, 'current_header', None) or {}
        spans = _op_num(header.get('總橋孔數'))
        if spans <= 0:
            basic = self.basic_values_saved() if hasattr(self, 'basic_values_saved') else {}
            spans = _op_num((basic or {}).get('總橋孔數') or (basic or {}).get('跨數'))
        if spans > 1:
            tpl = '、'.join(f'P{i}=' for i in range(1, spans))
        else:
            tpl = 'H='
        self.height_rtb_edit.setText(tpl)
        self.height_rtb_edit.setFocus()
        self._on_height_input_edited()

    def _current_opinion_text_for_height_check(self):
        """取得目前 ③ 檢測員意見最新文字（優先畫面編輯框，其次 height_line，其次網站現有意見）。"""
        if hasattr(self, 'opinion_edit') and getattr(self, 'opinion_items', None):
            txt = self.opinion_edit.toPlainText().strip()
            if txt:
                return txt
        hl = str(getattr(self, 'height_line', '') or '').strip()
        if hl:
            return hl
        header = getattr(self, 'current_header', None) or {}
        return str(header.get('檢測員意見') or '').strip()

    def current_height_check(self):
        """依目前 ⑤ 欄位與 ③ 檢測員意見執行淨高回推與一致性檢核。"""
        from ..core.list_fields import verify_height_against_opinion
        if hasattr(self, 'height_rtb_edit'):
            rtb = self.height_rtb_edit.text().strip()
            railing = self.height_railing_edit.text().strip()
            slab = self.height_slab_edit.text().strip()
            girder = self.height_girder_edit.text().strip()
        else:
            vals = getattr(self, 'custom_field_values', None) or {}
            rtb = str(vals.get(HEIGHT_KEY_RTB) or '').strip()
            railing = str(vals.get(HEIGHT_KEY_RAILING) or '').strip()
            slab = str(vals.get(HEIGHT_KEY_SLAB) or '').strip()
            girder = str(vals.get(HEIGHT_KEY_GIRDER) or '').strip()
        pairs = getattr(self, 'pairs', None) or []
        has_girder = any(p.current is not None and p.current.component == '主梁' for p in pairs) if pairs else True
        kind = getattr(self, '_girder_kind', '')
        if kind == 'slab':
            has_girder = False                               # 實心版梁：淨高寫「橋下淨高」、不扣大梁高度
        op_txt = self._current_opinion_text_for_height_check()
        return verify_height_against_opinion(rtb, railing, slab, girder, op_txt, has_girder=has_girder,
                                             girder_required=kind != 'slab')

    def refresh_height_verification(self):
        """更新 ⑤ 頁淨高回推檢核狀態列與「修正 ③ 意見淨高並前往確認」按鈕。"""
        if not hasattr(self, 'height_verify_label'):
            return
        res = self.current_height_check()
        st = res['status']
        self.height_verify_label.setText(res['message'])
        if st == 'no_rtb':
            self.height_verify_label.setStyleSheet('color:#64748b; font-size:8.6pt;')
        elif st == 'match':
            self.height_verify_label.setStyleSheet('color:#1b5e20; font-weight:bold; font-size:8.6pt;')
        elif st in ('incomplete', 'invalid'):
            self.height_verify_label.setStyleSheet('color:#b45309; font-weight:bold; font-size:8.6pt;')
        else:  # mismatch
            self.height_verify_label.setStyleSheet('color:#b91c1c; font-weight:bold; font-size:8.8pt;')
        if hasattr(self, 'height_fix_opinion_btn'):
            self.height_fix_opinion_btn.setVisible(st == 'mismatch' and bool(res.get('expected_opinion_line')))
        self._update_height_card_heading()

    def apply_backcalculated_height_to_opinion(self):
        """將由 ⑤ 欄杆至河床高度回推的梁下淨高自動套用到 ③ 檢測員意見並導引使用者確認送出。"""
        res = self.current_height_check()
        new_line = res.get('expected_opinion_line') or ''
        if not new_line:
            return False
        if not getattr(self, 'pairs', None):
            QMessageBox.information(self, '修正檢測員意見淨高', '尚未開啟掃描橋梁，無法套用到 ③ 檢測員意見。')
            return False
        if not getattr(self, 'opinion_items', None) and hasattr(self, 'load_opinion'):
            self.load_opinion()
        # 保留既有標題（梁下淨高 vs 橋下淨高）
        old_line = str(getattr(self, 'height_line', '') or '').strip()
        if old_line.startswith('橋下淨高') and new_line.startswith('梁下淨高'):
            new_line = '橋下淨高' + new_line[4:]
        elif old_line.startswith('梁下淨高') and new_line.startswith('橋下淨高'):
            new_line = '梁下淨高' + new_line[4:]
        self.height_line = new_line
        if hasattr(self, 'recompose'):
            self.recompose(panel=True)
        if hasattr(self, 'tabs') and hasattr(self, 'opinion_tab'):
            self.tabs.setCurrentWidget(self.opinion_tab)
        if hasattr(self, 'opinion_status'):
            self.opinion_status._skip_retheme = True
            self.opinion_status.setText(f'⚠ 已依 ⑤ 欄杆至河床高度自動修正淨高為「{new_line}」，請核對下方意見無誤後按「寫入網站」！')
            self.opinion_status.setStyleSheet(f"color:{theme.adapt_fg('#b45309')}; font-weight:bold;")
        self.refresh_height_verification()
        self.log(f'委外淨高回推修正 ③ 意見淨高：{new_line}')
        theme.show_toast(self, f'✓ 已自動修正 ③ 意見淨高（{new_line}），請於 ③ 核對後按「寫入網站」', kind='info', ms=5200)
        return True

    def guard_height_mismatch_before_write(self, action_label='輸出 Excel'):
        """輸出 Excel 或寫入總表前檢核：若 ⑤ 欄杆至河床高度回推淨高與 ③ 意見不一致，彈出導引視窗。回傳 True 才繼續。"""
        if not self.isVisible():
            return True
        res = self.current_height_check()
        if res['status'] != 'mismatch':
            return True
        detail = '\n'.join(f'・{d}' for d in res['diffs'][:8])
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(f'{action_label}前 — 淨高回推檢核不一致')
        box.setText(
            f'偵測到「⑤ 欄杆至河床高度」回推之淨高與「③ 檢測員意見」不一致：\n\n'
            f'{detail}\n\n'
            f'建議修正為：{res["expected_opinion_line"]}\n\n'
            '是否立即自動修正 ③ 檢測員意見並前往確認？'
        )
        btn_fix = box.addButton('✨ 修正 ③ 意見淨高並前往確認（推薦）', QMessageBox.ButtonRole.AcceptRole)
        btn_skip = box.addButton(f'略過，直接{action_label}', QMessageBox.ButtonRole.DestructiveRole)
        box.addButton('取消', QMessageBox.ButtonRole.RejectRole)
        box.exec()
        clicked = box.clickedButton()
        if clicked is btn_fix:
            self.apply_backcalculated_height_to_opinion()
            return False
        return clicked is btn_skip

