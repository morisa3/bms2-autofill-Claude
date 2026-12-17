"""6.10.003：⑤ 淨高回推——板厚／大梁高度先回讀總表、實心版梁與一般梁橋防呆、欄位排版緊湊。"""
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
if os.name != 'nt':
    os.environ.setdefault('QTWEBENGINE_CHROMIUM_FLAGS', '--no-sandbox')

from bridgefill.core.list_fields import girder_kind, heights_index, verify_height_against_opinion  # noqa: E402


class GirderKindTests(unittest.TestCase):
    def test_kinds(self):
        self.assertEqual(girder_kind('實心板梁'), 'slab')
        self.assertEqual(girder_kind('實心版梁'), 'slab')
        self.assertEqual(girder_kind('T型梁'), 'girder')
        self.assertEqual(girder_kind('I型梁'), 'girder')
        self.assertEqual(girder_kind('箱型梁'), 'girder')
        self.assertEqual(girder_kind('T型梁，實心板梁'), 'mixed')
        self.assertEqual(girder_kind('暫無資料'), '')
        self.assertEqual(girder_kind(''), '')

    def test_slab_bridge_does_not_need_girder(self):
        op = '橋下淨高：H=4.50m'
        res = verify_height_against_opinion('5.80', '1.00', '0.30', '', op, has_girder=False, girder_required=False)
        self.assertEqual(res['status'], 'match')                     # 5.80－1.00－0.30＝4.50
        res = verify_height_against_opinion('5.80', '1.00', '0.30', '0.90', op, has_girder=False, girder_required=False)
        self.assertEqual(res['status'], 'match')                     # 實心版梁：誤填的大梁高度不重複扣
        res = verify_height_against_opinion('5.80', '1.00', '0.30', '', op)
        self.assertEqual((res['status'], res['missing']), ('incomplete', ['大梁高度']))   # 梁式橋：大梁高度必填

    def test_heights_index(self):
        idx = heights_index([(['二代系統ID', '橋梁名稱', '橋面板厚(m)', '大梁高度(m)', '欄杆高度(m)'],
                              [[23649, '馬西橋', 0.2, 0.9, 1.0], ['', '無ID橋', '0.25', '', '']])])
        self.assertEqual(idx[('id', '23649')], {'slab': '0.2', 'girder': '0.9', 'railing': '1.0'})
        self.assertEqual(idx[('name', '無ID橋')], {'slab': '0.25'})


class HeightUiTests(unittest.TestCase):
    def window(self, tmp, girder_type, list_path=None):
        from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget
        from bridgefill.ui.custom_fields_mixin import CustomFieldsMixin
        QApplication.instance() or QApplication([])

        class Win(QWidget, CustomFieldsMixin):
            def __init__(self):
                super().__init__()
                self.review_dir = Path(tmp)
                self.init_custom_schema(tmp)
                self.pairs = []
                self.inventory = '23649'
                self.current_header = {'橋梁名稱': '馬西橋', '總橋孔數': '1', '檢測員意見': ''}
                self.logs = []
                lay = QVBoxLayout(self)
                self.box = self.build_custom_box()
                lay.addWidget(self.box)
                lay.addWidget(self.build_height_verify_card())

            def basic_values_saved(self):
                return {'cad': {'主梁型式': girder_type}}

            def list_is_google(self):
                return False

            def list_path(self):
                return list_path

            def log(self, msg):
                self.logs.append(msg)

            def write_access_to_list(self):
                pass

            def _effective_access_bridge(self):
                return {'name': '馬西橋', 'date': '2026-12-10', 'standalone': False}
        return Win()

    def test_read_back_from_list_then_guard(self):
        from openpyxl import Workbook
        with tempfile.TemporaryDirectory() as tmp:
            book = Workbook()
            ws = book.active
            ws.append(['序號', '二代系統ID', '橋梁名稱', '橋面板厚(m)', '大梁高度(m)'])
            ws.append([1, 23649, '馬西橋', 0.3, 0.9])
            path = Path(tmp) / '總表.xlsx'
            book.save(path)
            w = self.window(tmp, 'T型梁', path)
            w._sync_height_inputs_from_values()
            self.assertEqual((w.height_slab_edit.text(), w.height_girder_edit.text()), ('0.3', '0.9'))   # 先回讀總表
            self.assertTrue(w.height_girder_edit.isEnabled())
            self.assertIn('大梁高度必填', w.height_girder_type_label.text())
            w.close()

            s = self.window(tmp, '實心板梁', None)                    # 沒有總表：留空給使用者填
            s._sync_height_inputs_from_values()
            self.assertEqual((s.height_slab_edit.text(), s.height_girder_edit.text()), ('', ''))
            self.assertFalse(s.height_girder_edit.isEnabled())       # 實心版梁：大梁高度鎖住
            self.assertIn('免填', s.height_girder_type_label.text())
            s.height_girder_edit.setText('0.9')
            from bridgefill.ui.custom_fields_mixin import HEIGHT_KEY_GIRDER
            s.custom_field_values[HEIGHT_KEY_GIRDER] = '0.9'
            self.assertNotIn('大梁高度(m)', s.export_custom_values_map())   # 實心版梁不寫大梁高度
            s.close()

    def test_slab_bridge_fills_zero_only_when_list_is_blank(self):
        from openpyxl import Workbook

        def book(tmp, girder):
            wb = Workbook()
            wb.active.append(['序號', '二代系統ID', '橋梁名稱', '橋面板厚(m)', '大梁高度(m)'])
            wb.active.append([1, 23649, '馬西橋', 0.3, girder])
            path = Path(tmp) / '總表.xlsx'
            wb.save(path)
            return path
        for kind, girder, expected in (('實心版梁', None, {'大梁高度(m)': '0'}),     # 空白：補 0
                                       ('實心版梁', 0.9, {}), ('實心版梁', 0, {}),    # 已有數字（含 0）：不動
                                       ('T型梁', None, {}), ('T型梁，實心板梁', None, {}), ('', None, {})):
            with self.subTest(kind=kind, girder=girder), tempfile.TemporaryDirectory() as tmp:
                w = self.window(tmp, kind, book(tmp, girder))
                w._sync_height_inputs_from_values()
                self.assertEqual(w.slab_girder_zero(), expected)
                w.close()
        with tempfile.TemporaryDirectory() as tmp:                  # 讀不到總表：不知道有沒有填過，不補
            w = self.window(tmp, '實心版梁', None)
            w._sync_height_inputs_from_values()
            self.assertEqual(w.slab_girder_zero(), {})
            w.close()

    def test_labels_sit_next_to_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            w = self.window(tmp, '')
            w.resize(1400, 600)
            w.show()
            from PySide6.QtWidgets import QApplication
            QApplication.processEvents()
            label = next(lb for lb in w.height_verify_card.findChildren(type(w.height_girder_type_label))
                         if lb.text() == '橋面板厚(m)')
            gap = w.height_slab_edit.mapTo(w, w.height_slab_edit.rect().topLeft()).x() - \
                label.mapTo(w, label.rect().topRight()).x()
            self.assertLess(gap, 20)                                  # 標籤緊貼輸入格（原本被第二列撐開很遠）
            w.close()


if __name__ == '__main__':
    unittest.main()
