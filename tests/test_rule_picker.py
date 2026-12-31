"""「★ 套用樣態／Excel 規則」選擇視窗：規則很多時不超出螢幕、可搜尋，點選後套用。"""
import unittest

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton

from bridgefill.ui.rule_picker import HEIGHT, WIDTH, RulePicker, grouped


def rule(pattern, method='混凝土修復', unit='處', price='500'):
    return dict(pattern=pattern, method=method, unit=unit, price=price)


RULES = [rule('混凝土剝落'), rule('混凝土剝落', unit='平方公尺', price='3200'), rule('草本植物生長', '其他(清除植生)'),
         *(rule(f'樣態{n}', unit=u) for n in range(40) for u in ('處', '式'))]


class RulePickerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.done = []
        self.anchor = QPushButton('套用')
        self.anchor.show()
        self.addCleanup(self.anchor.close)
        self.picker = RulePicker(self.anchor, lambda p: self.done.append(p), lambda r: self.done.append((r['pattern'], r['unit'])))
        self.picker.set_rules(RULES, '其他損傷')

    def test_search(self):
        self.assertEqual([(p, len(r), o) for p, r, o in grouped(RULES, '剝落')], [('混凝土剝落', 2, True)])
        self.assertEqual([(p, len(r), o) for p, r, o in grouped(RULES, '剝落 3200')], [('混凝土剝落', 1, True)])   # 只列符合的那條
        self.assertEqual([p for p, _r, _o in grouped(RULES, '植生')], ['草本植物生長'])                            # 工法也找得到
        self.assertEqual(len(grouped(RULES)), 42)
        steel = [rule('鋼筋外露', '鋼筋銹蝕處理', u, p) for u, p in (('處', '800'), ('平方公尺', '4000'))]
        self.assertEqual([[r['unit'] for r in items] for _p, items, _o in grouped(steel, '鋼筋 處')], [['處']])   # 不含「處理」
        self.assertEqual(grouped(RULES, '沒有這個'), [])

    def test_size_stays_inside_screen(self):
        area = self.anchor.screen().availableGeometry()
        for place in (area.topLeft(), area.bottomRight()):
            self.anchor.move(place)
            self.picker.popup()
            self.assertTrue(self.picker.width() <= WIDTH and self.picker.height() <= HEIGHT)
            self.assertTrue(area.contains(self.picker.geometry()), (area, self.picker.geometry()))

    def test_click_and_keyboard(self):
        self.picker.popup()
        top = self.picker.tree.topLevelItem(0)
        self.assertFalse(top.isExpanded())
        self.picker.tree.itemClicked.emit(top, 0)
        self.assertEqual((self.done, self.picker.isVisible()), (['混凝土剝落'], False))
        self.picker.popup()
        QTest.keyClicks(self.picker.edit, '3200')
        QTest.keyClick(self.picker.edit, Qt.Key.Key_Down)
        QTest.keyClick(self.picker.edit, Qt.Key.Key_Return)
        self.assertEqual(self.done[-1], ('混凝土剝落', '平方公尺'))
        self.picker.popup()                                    # 再開一次：搜尋字清掉
        self.assertEqual(self.picker.edit.text(), '')
        self.picker.edit.setText('沒有這個')
        QTest.keyClick(self.picker.edit, Qt.Key.Key_Return)      # 沒有結果：不動作
        self.assertEqual(len(self.done), 2)

    def test_arrow_only_expands(self):
        self.picker.popup()
        tree = self.picker.tree
        rect = tree.visualItemRect(tree.topLevelItem(0))
        QTest.mouseClick(tree.viewport(), Qt.MouseButton.LeftButton, pos=rect.topLeft() - type(rect.topLeft())(10, -rect.height() // 2))
        self.assertTrue(tree.topLevelItem(0).isExpanded())
        self.assertEqual(self.done, [])
        self.picker.expand.setChecked(True)
        self.assertTrue(all(tree.topLevelItem(i).isExpanded() for i in range(tree.topLevelItemCount())))


if __name__ == '__main__':
    unittest.main()
