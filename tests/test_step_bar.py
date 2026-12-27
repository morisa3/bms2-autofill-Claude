"""步驟進度列與狀態數字卡（ui/step_bar.py）。"""
import os
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from bridgefill.ui.step_bar import BAD, DONE, GO, PLAIN, WAIT, CardGrid, StatusCard, StepBar, StepTabs, split_step
from bridgefill.ui.ui_constants import STEPS

app = QApplication.instance() or QApplication([])


class StepTextTests(unittest.TestCase):
    def test_every_badge_form(self):
        for index, text, want in (
            (0, '① 核對缺失', ('核對缺失', '', PLAIN)),
            (0, '① 核對缺失 (9)', ('核對缺失', '9 筆待確認', WAIT)),
            (0, '① 核對缺失 ✓', ('核對缺失', '已完成', DONE)),
            (1, '② 回填網站 (3)', ('回填網站', '3 筆可送出', GO)),
            (1, '② 回填網站 (⚠2)', ('回填網站', '2 筆送出異常', BAD)),
            (2, '③ 填寫意見 (未送)', ('填寫意見', '尚未送出', WAIT)),
            (3, '④ 基本照片 (2/6)', ('基本照片', '已上傳 2／6', WAIT)),
            (3, '④ 基本照片 ✓認可', ('基本照片', '已認可完成', DONE)),
            (4, '⑤ 下橋路徑／匯出', ('下橋路徑／匯出', '', PLAIN)),
        ):
            self.assertEqual(split_step(index, text), want, text)

    def test_click_and_keys_switch_tabs(self):
        tabs = StepTabs()
        for name in STEPS:
            tabs.addTab(QWidget(), name)
        bar = StepBar(tabs)
        bar.resize(500, bar.HEIGHT)
        QTest.mouseClick(bar, Qt.MouseButton.LeftButton, pos=QPoint(350, 20))
        self.assertEqual(tabs.currentIndex(), 3)
        QTest.keyClick(bar, Qt.Key.Key_Left)
        self.assertEqual(tabs.currentIndex(), 2)
        tabs.setTabText(0, '① 核對缺失 (4)')
        self.assertIn('4 筆待確認', bar.accessibleDescription())


class CardGridTests(unittest.TestCase):
    def test_wraps_without_overlap(self):
        host = QWidget()
        grid = CardGrid(host)
        cards = []
        for i in range(9):
            card = StatusCard('')
            card.show_count('程式建議(待確認)', i, '#107c41')
            grid.addWidget(card)
            cards.append(card)
        for width in (1500, 700, 420):
            height = grid.heightForWidth(width)
            host.resize(width, height)
            grid.setGeometry(host.rect())
            rects = [c.geometry() for c in cards]
            self.assertTrue(all(host.rect().contains(r) for r in rects), width)
            self.assertFalse(any(a.intersects(b) for i, a in enumerate(rects) for b in rects[i + 1:]), width)
        self.assertEqual(cards[3].text(), '程式建議(待確認) 3')


if __name__ == '__main__':
    unittest.main()
