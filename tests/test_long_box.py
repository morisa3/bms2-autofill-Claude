"""長文字確認視窗：文字再長，按鈕也留在螢幕內。"""
import os
import unittest
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from bridgefill.ui import long_box
from bridgefill.ui.fill_mixin import FillMixin
from bridgefill.ui.opinion_mixin import OpinionMixin

LINE = '橋台A1混凝土剝落鋼筋外露，建議以環氧樹脂砂漿修補並做防鏽處理，後續列入定期追蹤觀察。'


def opinion(count):
    return '\n'.join(f'{n}. {LINE}' for n in range(1, count + 1))


class LongBoxTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def answer(self, call, act):
        """執行 call，視窗開啟後交給 act(視窗)；act 沒關掉視窗時自動取消，測試不會卡住。"""
        seen = []

        def step():
            box = QApplication.activeModalWidget()
            seen.append(box)
            try:
                act(box)
            finally:
                if box.isVisible():
                    box.reject()
        QTimer.singleShot(50, step)
        result = call()
        self.assertTrue(seen)
        return result

    def check_reachable(self, box):
        room = box.screen().availableGeometry()
        self.assertLessEqual(box.height(), room.height() * long_box.SCREEN_PART + 1)
        for button in box.buttons.buttons():
            corner = button.mapTo(box, QPoint(0, 0))
            self.assertGreaterEqual(corner.y(), 0)
            self.assertLessEqual(corner.y() + button.height(), box.height(), button.text())
            self.assertLessEqual(corner.x() + button.width(), box.width(), button.text())

    def test_buttons_stay_on_screen(self):
        heights = {}
        for count in (1, 8, 200):
            def look(box, count=count):
                self.check_reachable(box)
                heights[count] = box.height()
                bar = box.body.verticalScrollBar()
                self.assertEqual(bar.maximum() > 0, count == 200, f'{count} 條：捲動範圍 {bar.maximum()}')
                self.assertEqual(box.body.toPlainText(), opinion(count))
                QTest.mouseClick(box.buttons.buttons()[0], Qt.MouseButton.LeftButton)
            self.assertTrue(self.answer(lambda c=count: long_box.ask(None, '寫入', '將寫入：', opinion(c)), look))
        self.assertLess(heights[1], heights[8])

    def test_only_ok_counts(self):
        call = lambda: long_box.ask(None, '寫入', '', opinion(3))
        self.assertFalse(self.answer(call, lambda box: box.buttons.buttons()[1].click()))
        self.assertFalse(self.answer(call, lambda box: QTest.keyClick(box, Qt.Key.Key_Escape)))
        self.assertFalse(self.answer(call, lambda box: box.close()))
        self.assertTrue(self.answer(call, lambda box: QTest.keyClick(box, Qt.Key.Key_Return)))

    def test_opinion_and_fill_use_it(self):
        window = QWidget()
        window.current_header, window.basic_values = {'最大沖刷深度': '1'}, lambda: {'最大沖刷深度': '2.5'}
        window._current_opinion_owner = lambda: ('甲橋', '2026-12-28', '')
        text = opinion(60)

        def look(box):
            self.check_reachable(box)
            self.assertIn(text, box.body.toPlainText())
            self.assertIn('寫入網站', [b.text() for b in box.buttons.buttons()])
            box.buttons.buttons()[0].click()
        self.assertTrue(self.answer(lambda: OpinionMixin.confirm_opinion(window, text), look))
        item = SimpleNamespace(pair=SimpleNamespace(current=SimpleNamespace(component='橋台', label='A1')), method_id='1',
                               describe=lambda: LINE * 8)
        self.assertFalse(self.answer(lambda: FillMixin.confirm_fill(window, [item] * 12), self.check_reachable))

    def test_text_is_shown_as_is(self):
        """內容照原文顯示，不當成網頁標籤處理。"""
        with mock.patch.object(long_box.LongBox, 'exec', lambda box: 0):
            box = long_box.LongBox(None, 'x', '', '寬度<b>0.3</b>mm')
            box.run()
            self.assertEqual(box.body.toPlainText(), '寬度<b>0.3</b>mm')


if __name__ == '__main__':
    unittest.main()
