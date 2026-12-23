"""v6.9.005.0 修正回歸測試：防閃退底層防護＋5 項實務 Bug 修正。"""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from bridgefill.core.fill import DONE, READY, SAME, FillLog, build_plan
from bridgefill.core.google_sync import SCRIPT_VERSION
from bridgefill.core.matching import Defect, Pair
from bridgefill.core.opinion import STYLE_COMPACT, STYLE_DETAILED
from bridgefill.core.review import Review


def _make_pair(amount='5', unit='公尺', remark='A1 漏水。(5m)', method='一般修補', price='100',
               deterioration='滲水', d_location='A1'):
    cur = Defect(
        period='本期',
        row=('橋台', '1'),
        component='橋台',
        label='A1',
        deru='2222',
        deterioration=deterioration,
        fields={
            'd': '2', 'e': '2', 'r': '2', 'u': '2',
            'deterioration': deterioration,
            'd_location': d_location,
            'method': method,
            'amount': amount,
            'unit': unit,
            'price': price,
            'remark': remark,
        },
        method_id='9001',
        der_id='1234',
        inspect_id='5678',
        options={'deterioration': ['滲水', '裂縫'], 'unit': ['公尺', '式', '處', '平方公尺']},
        context={'位置': 'A1'},
    )
    return Pair(kind='新增', prior=None, current=cur, confidence='高')


class TestBug2RefillAfterDone(unittest.TestCase):
    """Bug 2：已送出完成的缺失再度修改並重送（含改回掃描原值），不得誤判網站有他人異動而失敗。"""

    def test_build_plan_uses_last_written_baseline_for_re_edit(self):
        pair = _make_pair(amount='5', remark='A1 漏水。(5m)')
        review = Review('測試橋', '2026-12-10', '2024-11-01')
        review.sync([pair])
        with tempfile.TemporaryDirectory() as tmp:
            log = FillLog(Path(tmp) / 'fill.json')
            # 第一次送出：將數量從 5 改成 10 並標記 DONE
            t1 = dict(pair.current.fields, amount='10', remark='A1 漏水。(10m)')
            log.mark(pair.key, DONE, t1, '已送出並回讀核對一致')
            self.assertEqual(log.get(pair.key).get('written'), t1)

            # 使用者針對已送出的該筆缺失再做修正（改成 8）
            t2 = dict(t1, amount='8', remark='A1 漏水。(8m)')
            review.set_edit(pair, t2)
            items = build_plan([pair], review, rules=[], log=log)
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0].status, READY)
            # item.site 必須更新為上次實際寫入網站的 t1，避免重送時與網站現值比對失敗
            self.assertEqual(items[0].site['amount'], '10')
            self.assertEqual(items[0].target['amount'], '8')

            # 使用者把數量改回原本掃描值 5（與網站現值 10 不同）：仍須為 READY 且能寫回 5
            t3 = dict(pair.current.fields)
            review.set_edit(pair, t3, manual=True)
            items2 = build_plan([pair], review, rules=[], log=log)
            self.assertEqual(items2[0].status, READY)
            self.assertEqual(items2[0].site['amount'], '10')
            self.assertEqual(items2[0].target['amount'], '5')
            self.assertIn('amount', items2[0].changes)

    def test_build_plan_same_as_written_stays_done(self):
        pair = _make_pair(amount='5')
        review = Review('測試橋', '2026-12-10', '2024-11-01')
        review.sync([pair])
        with tempfile.TemporaryDirectory() as tmp:
            log = FillLog(Path(tmp) / 'fill.json')
            t1 = dict(pair.current.fields, amount='10')
            log.mark(pair.key, DONE, t1, '已送出並回讀核對一致')
            review.set_edit(pair, t1)
            items = build_plan([pair], review, rules=[], log=log)
            self.assertEqual(items[0].status, DONE)


class TestBug4CodeGsOnEdit(unittest.TestCase):
    """Bug 4：Code.gs 版本一致，並具備 onEdit(e) 手動補日期即時自動轉綠／黃底邏輯。"""

    def test_code_gs_has_on_edit_and_matching_version(self):
        gs_path = Path(__file__).resolve().parents[1] / 'templates' / 'scripts' / 'Code.gs'
        text = gs_path.read_text(encoding='utf-8')
        self.assertIn(f"const SCRIPT_VERSION = '{SCRIPT_VERSION}';", text)
        self.assertIn('function onOpen()', text)
        self.assertIn('function onEdit(e)', text)
        self.assertIn('function syncAllBridgeColors(', text)
        self.assertIn('function syncAllHeightFormulas(', text)
        self.assertIn('function backfillNoNewDefects(', text)
        self.assertIn('function upgradeExistingSheets(', text)
        self.assertIn('function isNonWaterBridge(', text)
        self.assertIn("const COLOR_DONE = '#93c47d'", text)
        self.assertIn("const COLOR_MAIN_DONE = '#d9ead3'", text)
        self.assertIn("const COLOR_CORE_ONLY = '#cfe2f3'", text)
        self.assertIn("const COLOR_CUSTOM_ONLY = '#efefef'", text)
        self.assertIn('setConditionalFormatRules', text)
        self.assertIn('function buildRailingToBedFormula(', text)
        self.assertIn('function buildHeightFromRailingFormula(', text)
        self.assertIn('COLOR_DONE', text)
        self.assertIn('COLOR_PATH', text)


class TestBidirectionalHeightAndOutsourcedCheck(unittest.TestCase):
    """v6.10.000.0：委外淨高回推檢核、多跨 P1/P2 修正與總表雙向公式測試。"""

    def test_compute_and_verify_multispan_height(self):
        from bridgefill.core.list_fields import compute_height_from_railing, verify_height_against_opinion
        # 護欄 1.10 + 板厚 0.20 + 大梁 0.90 = 2.20
        calc = compute_height_from_railing('P1=5.70、P2=5.60', '1.10', '0.20', '0.90')
        self.assertIsNotNone(calc)
        self.assertEqual(calc['opinion_values'], 'P1=3.50m、P2=3.40m')
        self.assertEqual(calc['sheet_text'], 'P01=3.50\nP02=3.40')
        self.assertEqual(calc['negative'], [])

        # 未填欄杆至河床高度 → 以檢測員意見為主
        r_none = verify_height_against_opinion('', '1.10', '0.20', '0.90', '梁下淨高：P1=3.50m、P2=3.40m')
        self.assertEqual(r_none['status'], 'no_rtb')

        # 缺大梁高度 → incomplete
        r_inc = verify_height_against_opinion('P1=5.70、P2=5.60', '1.10', '0.20', '', '梁下淨高：P1=3.50m')
        self.assertEqual(r_inc['status'], 'incomplete')
        self.assertIn('大梁高度', r_inc['missing'])

        # 四項齊全且一致 → match
        r_ok = verify_height_against_opinion('P1=5.70、P2=5.60', '1.10', '0.20', '0.90', '1.測試\n梁下淨高：P1=3.50m、P2=3.40m')
        self.assertEqual(r_ok['status'], 'match')

        # 四項齊全但不一致 → mismatch 並產出建議修正行
        r_bad = verify_height_against_opinion('P1=5.70、P2=5.60', '1.10', '0.20', '0.90', '1.測試\n梁下淨高：P1=3.80m、P2=3.40m')
        self.assertEqual(r_bad['status'], 'mismatch')
        self.assertEqual(r_bad['expected_opinion_line'], '梁下淨高：P1=3.50m、P2=3.40m')
        self.assertTrue(any('P1' in d for d in r_bad['diffs']))

    def test_add_formulas_supports_both_self_and_outsourced(self):
        from openpyxl import Workbook
        from bridgefill.core.list_template import add_formulas, template_heads
        wb = Workbook()
        ws = wb.active
        heads = template_heads(115)
        ws.append(heads)
        idx = {h: i + 1 for i, h in enumerate(heads)}
        # Row 2：自檢橋（填本期梁下淨高 3.50、欄杆至河床高度空白）
        r2 = [None] * len(heads)
        r2[idx['橋梁名稱'] - 1] = '自檢橋'
        r2[idx['本期梁下淨高(m)'] - 1] = 3.50
        r2[idx['欄杆高度(m)'] - 1] = 1.10
        r2[idx['橋面板厚(m)'] - 1] = 0.20
        r2[idx['大梁高度(m)'] - 1] = 0.90
        ws.append(r2)
        # Row 3：委外橋（填欄杆至河床高度 5.70、本期梁下淨高空白）
        r3 = [None] * len(heads)
        r3[idx['橋梁名稱'] - 1] = '委外橋'
        r3[idx['欄杆至河床高度(m)'] - 1] = 5.70
        r3[idx['欄杆高度(m)'] - 1] = 1.10
        r3[idx['橋面板厚(m)'] - 1] = 0.20
        r3[idx['大梁高度(m)'] - 1] = 0.90
        ws.append(r3)

        add_formulas(ws)
        # 自檢橋：本期淨高保留 3.50，欄杆至河床高度為正向加法公式
        self.assertEqual(ws.cell(2, idx['本期梁下淨高(m)']).value, 3.50)
        f_fwd = str(ws.cell(2, idx['欄杆至河床高度(m)']).value)
        self.assertTrue(f_fwd.startswith('='))
        self.assertIn('+(', f_fwd)

        # 委外橋：欄杆至河床高度保留 5.70，本期梁下淨高為反向減法公式
        self.assertEqual(ws.cell(3, idx['欄杆至河床高度(m)']).value, 5.70)
        f_rev = str(ws.cell(3, idx['本期梁下淨高(m)']).value)
        self.assertTrue(f_rev.startswith('='))
        self.assertIn('-(', f_rev)

    def test_custom_fields_height_ui_verify_and_fix_opinion(self):
        from PySide6.QtWidgets import QApplication, QLabel, QPlainTextEdit, QTabWidget, QWidget
        from bridgefill.ui.custom_fields_mixin import (
            CustomFieldsMixin, HEIGHT_KEY_GIRDER, HEIGHT_KEY_RAILING, HEIGHT_KEY_RTB, HEIGHT_KEY_SLAB,
        )
        QApplication.instance() or QApplication([])

        class DummyWin(QWidget, CustomFieldsMixin):
            def __init__(self, tmpdir):
                super().__init__()
                self.review_dir = Path(tmpdir)
                self.init_custom_schema(tmpdir)
                self.pairs = [_make_pair()]
                self.current_header = {'橋梁名稱': '古坑橋', '總橋孔數': '3', '檢測員意見': '梁下淨高：P1=3.80m、P2=3.40m'}
                self.opinion_items = [object()]
                self.opinion_edit = QPlainTextEdit('1.主梁裂縫。\n梁下淨高：P1=3.80m、P2=3.40m')
                self.height_line = '梁下淨高：P1=3.80m、P2=3.40m'
                self.opinion_status = QLabel('')
                self.tabs = QTabWidget()
                self.opinion_tab = QWidget()
                self.tabs.addTab(self.opinion_tab, '③')
                self.logs = []
                self.recomposed = False
                self.box = self.build_custom_box()
                self.build_height_verify_card()

            def _effective_access_bridge(self):
                return {'name': '古坑橋', 'date': '2026-12-10', 'standalone': False}

            def write_access_to_list(self):
                pass

            def recompose(self, panel=True):
                self.recomposed = True
                self.opinion_edit.setPlainText(f'1.主梁裂縫。\n{self.height_line}')

            def log(self, msg):
                self.logs.append(msg)

        with tempfile.TemporaryDirectory() as tmp:
            w = DummyWin(tmp)
            # 多跨範本自動帶出 P1=、P2=
            w._fill_rtb_multispan_template()
            self.assertEqual(w.height_rtb_edit.text(), 'P1=、P2=')

            # 填入護欄 1.10、板厚 0.20、大梁 0.90、欄杆至河床 P1=5.70、P2=5.60
            w.height_railing_edit.setText('1.10')
            w.height_slab_edit.setText('0.20')
            w.height_girder_edit.setText('0.90')
            w.height_rtb_edit.setText('P1=5.70、P2=5.60')
            w._on_height_input_edited()

            chk = w.current_height_check()
            self.assertEqual(chk['status'], 'mismatch')
            self.assertFalse(w.height_fix_opinion_btn.isHidden())

            # 匯出自訂欄位含板厚、大梁與正規化多跨欄杆至河床高度
            exported = w.export_custom_values_map()
            self.assertEqual(exported['橋面板厚(m)'], '0.20')
            self.assertEqual(exported['大梁高度(m)'], '0.90')
            self.assertEqual(exported['欄杆至河床高度(m)'], 'P01=5.70\nP02=5.60')

            # 點擊修正 ③ 意見淨高
            ok = w.apply_backcalculated_height_to_opinion()
            self.assertTrue(ok)
            self.assertEqual(w.height_line, '梁下淨高：P1=3.50m、P2=3.40m')
            self.assertEqual(w.current_height_check()['status'], 'match')
            self.assertTrue(w.height_fix_opinion_btn.isHidden())
            w.close()


class TestUiFixes(unittest.TestCase):
    """Qt UI 整合回歸測試：run_bg、Bug 1（式單位）、Bug 3（預設精簡版）、Bug 5（選錯總表警告）。"""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def test_run_bg_fast_return_and_exception(self):
        from bridgefill.ui.ui_constants import run_bg
        # 連續 30 次極速返回不觸發跨執行緒 QObject 競態閃退
        for i in range(30):
            self.assertEqual(run_bg(lambda x=i: x * 2), i * 2)
        with self.assertRaises(ValueError):
            run_bg(lambda: (_ for _ in ()).throw(ValueError('boom')))

    def test_bug1_apply_lump_sum_rule_preserves_remark_and_sets_amount_one(self):
        from bridgefill.ui.review_card import ReviewCard
        card = ReviewCard()
        pair = _make_pair(amount='5', unit='公尺', remark='A1 漏水。(5m)')
        rule = {
            'deterioration': '滲水',
            'pattern': '漏水',
            'method': '止水處理',
            'unit': '式',
            'price': '5000',
            'note': '',
        }
        review = Review('測試橋', '2026-12-10', '2024-11-01')
        review.sync([pair])
        card.set_rules([rule])
        card.show_pair(pair, review.decision(pair), '1／1')
        card.set_editing(True)

        # 套用單位為「式」的 Excel 規則
        card.apply_rule(rule)
        vals = card.values()
        self.assertEqual(vals['unit'], '式')
        self.assertEqual(vals['amount'], '1')
        self.assertEqual(vals['remark'], 'A1 漏水。(5m)')

        # 修改數量時（單位為「式」），備註仍保留 (5m) 絕不變成 (2式)
        card.editors['amount'].setText('2')
        card.amount_typed('2')
        self.assertEqual(card.values()['remark'], 'A1 漏水。(5m)')

        # 從公尺手動切換單位下拉為「式」：保留 (5m) 且數量歸 1
        card.editors['unit'].setCurrentText('公尺')
        card.editors['amount'].setText('5')
        card.editors['remark'].setText('A1 漏水。(5m)')
        card.editors['unit'].setCurrentText('式')
        card.unit_activated()
        self.assertEqual(card.values()['amount'], '1')
        self.assertEqual(card.values()['remark'], 'A1 漏水。(5m)')
        card.close()

    def test_bug3_opinion_style_defaults_to_compact(self):
        from bridgefill.ui.window_layout_mixin import WindowLayoutMixin
        from PySide6.QtWidgets import QComboBox
        # 直接檢查 combo 預設第 0 項即為 STYLE_COMPACT
        src = (Path(__file__).resolve().parents[1] / 'bridgefill' / 'ui' / 'window_layout_mixin.py').read_text(encoding='utf-8')
        idx_compact = src.find("addItem('精簡版")
        idx_detailed = src.find("addItem('詳細版")
        self.assertGreater(idx_compact, 0)
        self.assertGreater(idx_detailed, idx_compact)

    def test_bug5_format_list_sync_error_highlights_wrong_sheet(self):
        from bridgefill.ui.bridge_list_mixin import BridgeListMixin

        class Dummy(BridgeListMixin):
            def list_is_google(self):
                return True

            def google_active(self):
                return '115年南雲林橋梁總表'

            def list_path(self):
                return None

        d = Dummy()
        msg = d._format_list_sync_error('總表中找不到這座橋（二代系統ID 12345、茶例一號橋）', '茶例一號橋', '12345')
        self.assertIn('115年南雲林橋梁總表', msg)
        self.assertIn('茶例一號橋', msg)
        self.assertIn('忘了切換', msg)

    def test_entry_crash_handlers_install(self):
        import faulthandler
        from bridgefill.core import crash_guard
        with tempfile.TemporaryDirectory() as tmp:
            try:
                crash_guard.install_crash_handlers(base_dir=tmp)
                self.assertIsNotNone(crash_guard._CRASH_LOG_HANDLE)
                self.assertTrue((Path(tmp) / 'user_data' / 'log' / '崩潰紀錄.txt').exists())
            finally:
                faulthandler.disable()
                if crash_guard._CRASH_LOG_HANDLE is not None:
                    crash_guard._CRASH_LOG_HANDLE.close()
                    crash_guard._CRASH_LOG_HANDLE = None

    def test_web_messages_are_kept_out_of_the_crash_log(self):
        from bridgefill.core import crash_guard as cg
        url = 'https://www.google.com/recaptcha/api2/anchor?cb='
        cg._WEB_SEEN.clear()
        with tempfile.TemporaryDirectory() as tmp:
            for n in ('a', 'b'):                       # 只有網址參數不同：視為同一則
                cg.record_qt_message('QtCriticalMsg', 'js', url + n, 259, 'Permission denied.', tmp)
            cg.record_qt_message('QtCriticalMsg', 'js', '', 0, '[Report Only] violates Content Security Policy', tmp)
            log = Path(tmp) / 'user_data' / 'log'
            self.assertFalse((log / '崩潰紀錄.txt').exists())
            web = (log / '網頁訊息.txt').read_text(encoding='utf-8')
            self.assertEqual((web.count('====='), web.count('Permission denied')), (4, 1))
            self.assertNotIn('cb=', web)
            cg.record_qt_message('QtCriticalMsg', 'default', '', 0, 'QThread: Destroyed while running', tmp)
            cg.record_qt_message('QtFatalMsg', 'js', url, 1, '致命錯誤', tmp)     # 致命訊息一律進崩潰紀錄
            crash = (log / '崩潰紀錄.txt').read_text(encoding='utf-8')
            self.assertIn('QThread', crash)
            self.assertIn('致命錯誤', crash)
        cg._WEB_SEEN.clear()


if __name__ == '__main__':
    unittest.main()
