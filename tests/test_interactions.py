"""互動效果：復原、快速跳轉、右側滑出、按鈕標示、照片縮放與拖曳。"""
import os
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from types import SimpleNamespace
from unittest import mock

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QImage, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QPushButton, QVBoxLayout, QWidget

from bridgefill.core.review import Decision, Review
from bridgefill.ui import feedback
from bridgefill.ui.drawer import slide_from_right
from bridgefill.ui.own_photo_viewer import _Preview
from bridgefill.ui.quick_jump import Target, find
from bridgefill.ui.rule_writer import RuleWriter
from bridgefill.ui.undo import WINDOW_MS, Undo

app = QApplication.instance() or QApplication([])


class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.review = Review('甲橋', '2026-11-01')
        self.review.save = mock.Mock()
        self.review.decisions = {'a': Decision('新增'), 'b': Decision('沿用')}
        self.review.edits = {'a': {'amount': '1'}}
        self.index, self.review_file, self.busy, self.sending, self.pairs = 1, 'x.json', False, None, [1, 2, 3]
        self.save_pending_edit, self.build_fill_plan, self.show_card, self.log = (mock.Mock() for _ in range(4))
        self.resize(800, 600)
        self.rule_writer = mock.Mock(confirmed=[], forget=mock.Mock(return_value=True))
        self.apply_merged_rules, self.record_confirmed_rules = mock.Mock(), mock.Mock(return_value=False)
        self.confirmed = lambda pair: False
        self.undo = Undo(self)


class UndoTests(unittest.TestCase):
    def setUp(self):
        self.win = Window()

    def confirm(self):
        undo = self.win.undo
        self.pair = SimpleNamespace(key='a')
        undo.begin([self.pair])
        self.win.review.decisions['a'] = Decision('已維修')
        self.win.review.edits.pop('a')
        self.win.review.kept['a'] = '2026'
        self.win.index = 2
        undo.offer('已確認')

    def test_undo_restores_everything_and_withdraws_the_rule(self):
        self.confirm()
        self.assertTrue(self.win.undo.undo())
        review = self.win.review
        self.assertEqual((review.decisions['a'].kind, review.edits, review.kept, self.win.index), ('新增', {'a': {'amount': '1'}}, {}, 1))
        self.assertEqual(review.decisions['b'].kind, '沿用')
        self.win.rule_writer.forget.assert_called_once_with([self.pair])
        self.win.apply_merged_rules.assert_called_once()
        self.win.record_confirmed_rules.assert_not_called()          # 沒有其他已確認的項目需要這條規則
        self.assertFalse(self.win.undo.undo())                       # 只能復原一次

    def test_rule_is_kept_for_other_confirmed_items(self):
        self.confirm()
        other = SimpleNamespace(key='b')
        self.win.rule_writer.confirmed, self.win.confirmed = [other], lambda pair: pair is self.pair     # a 先前就確認過
        self.assertTrue(self.win.undo.undo())
        self.win.record_confirmed_rules.assert_called_once_with([other, self.pair])

    def test_kept_after_the_window_or_the_next_confirm(self):
        for passed in (lambda: self.win.undo.timer.timeout.emit(), lambda: self.win.undo.begin([SimpleNamespace(key='b')])):
            self.setUp()
            self.confirm()
            passed()
            self.win.rule_writer.forget.assert_not_called()
            self.assertEqual(self.win.review.decisions['a'].kind, '已維修')
        self.assertLess(WINDOW_MS, RuleWriter.SECONDS * 1000)        # 復原期間一定還沒寫入雲端

    def test_refused_while_sending_or_after_changing_bridge(self):
        for change in (lambda: setattr(self.win, 'busy', True), lambda: setattr(self.win, 'sending', {'bridge': '甲橋'}),
                       lambda: setattr(self.win, 'review', Review('乙橋', '2026-11-02'))):
            self.setUp()
            self.confirm()
            change()
            self.assertFalse(self.win.undo.undo())
            self.win.rule_writer.forget.assert_not_called()          # 確認結果保留，照常寫入


class SmallPartsTests(unittest.TestCase):
    def test_find(self):
        targets = [Target('頁面', '工作進度', None), Target('橋梁', '進安橋', None, '97101 斗六'), Target('缺失', '橋台 A1　剝落', None)]
        self.assertEqual([t.text for t in find(targets, '進')], ['進安橋', '工作進度'])       # 開頭符合的在前
        self.assertEqual([t.text for t in find(targets, '橋 a1')], ['橋台 A1　剝落'])
        self.assertEqual([t.text for t in find(targets, '97101')], ['進安橋'])
        self.assertEqual(len(find(targets, '')), 3)

    def test_drawer_docks_to_the_right_and_follows(self):
        host = QWidget()
        host.setGeometry(100, 80, 1000, 600)
        host.show()
        dialog = QDialog(host)
        QVBoxLayout(dialog).addWidget(QPushButton('內容'))
        slide_from_right(dialog, 400)
        with mock.patch('bridgefill.ui.drawer.animated', return_value=False):
            dialog.show()
        corner = host.mapToGlobal(QPoint(0, 0))
        self.assertEqual((dialog.x() + dialog.width(), dialog.y(), dialog.height()), (corner.x() + 1000, corner.y(), 600))
        host.resize(900, 500)
        app.processEvents()
        self.assertEqual((dialog.x() + dialog.width(), dialog.height()), (corner.x() + 900, 500))
        QTest.keyClick(dialog, Qt.Key.Key_Escape)
        self.assertFalse(dialog.isVisible())
        host.close()

    def test_mark_restores_text_unless_changed(self):
        button = QPushButton('重新整理')
        button.show()
        feedback.mark(button, 'done')
        feedback.mark(button, 'failed')
        self.assertEqual(button.text(), '✕ 失敗')
        button._mark_timer.timeout.emit()
        self.assertEqual(button.text(), '重新整理')
        feedback.mark(button, 'done')
        button.setText('作業中…')
        button._mark_timer.timeout.emit()
        self.assertEqual(button.text(), '作業中…')
        button.close()

    def test_photo_wheel_zoom_and_drag(self):
        view = _Preview()
        view.resize(400, 300)
        view.show()
        image = QImage(4000, 3000, QImage.Format.Format_RGB32)
        image.fill(0x336699)
        view.set_image(image)
        fit = view.effective_zoom()
        for _ in range(40):
            spot = QPointF(200, 150)
            view.wheelEvent(QWheelEvent(spot, view.mapToGlobal(spot), QPoint(), QPoint(0, 120), Qt.MouseButton.NoButton,
                                        Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False))
        self.assertGreater(view.effective_zoom(), fit)
        self.assertEqual(view.effective_zoom(), 8.0)
        self.assertTrue(view.label.pixmap().isNull())                 # 放大時不產生整張大圖
        self.assertFalse(view.grab().isNull())
        bar = view.horizontalScrollBar()
        before = bar.value()
        QTest.mousePress(view.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(200, 150))
        QTest.mouseMove(view.viewport(), QPoint(150, 150))
        QTest.mouseRelease(view.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(150, 150))
        self.assertEqual(bar.value() - before, 50)
        view.close()


class FoldMenuTests(unittest.TestCase):
    def setUp(self):
        from bridgefill.ui.fold_menu import FoldMenu
        self.menu, self.done = FoldMenu(), []
        self.menu.addAction('查詢')
        self.first, self.second = self.menu.section('設定與管理'), self.menu.section('開發人員選項')
        for section in (self.first, self.second):
            for text in ('甲', '乙'):
                section.addAction(section.title + text, lambda x=section.title + text: self.done.append(x))
        self.menu.popup(QPoint(0, 0))
        self.addCleanup(self.menu.deleteLater)

    def shown(self):
        return [s.is_open for s in (self.first, self.second)]

    def test_unfolds_on_hover_and_folds_when_reopened(self):
        self.assertEqual(self.shown(), [False, False])
        self.assertFalse(self.first.items[0].isVisible())
        low = self.menu.sizeHint().height()
        self.menu.hovered.emit(self.first.head)
        self.assertEqual(self.shown(), [False, False])               # 只是經過：還不展開
        self.menu.timer.timeout.emit()
        self.assertEqual(self.shown(), [True, False])
        self.assertGreater(self.menu.sizeHint().height(), low)
        place = self.menu.actionGeometry(self.second.head).top()
        self.menu.hovered.emit(self.second.head)
        self.menu.timer.timeout.emit()
        self.assertEqual(self.menu.actionGeometry(self.second.head).top(), place)      # 滑鼠指著的標題不移位
        self.menu.hovered.emit(self.first.items[0])
        self.menu.unfold(self.first)
        self.assertEqual(self.shown(), [True, False])
        self.menu.hide()
        self.menu.popup(QPoint(0, 0))
        self.assertEqual(self.shown(), [False, False])

    def test_click_on_title_toggles_without_closing(self):
        spot = self.menu.actionGeometry(self.first.head).center()
        for expected in (True, False, True):
            QTest.mouseClick(self.menu, Qt.MouseButton.LeftButton, pos=spot)
            self.assertEqual(self.first.is_open, expected)
            self.assertTrue(self.menu.isVisible())
        QTest.mouseClick(self.menu, Qt.MouseButton.LeftButton, pos=self.menu.actionGeometry(self.first.items[1]).center())
        self.assertEqual(self.done, ['設定與管理乙'])
        self.assertFalse(self.menu.isVisible())

    def test_keyboard(self):
        self.menu.setActiveAction(self.second.head)
        QTest.keyClick(self.menu, Qt.Key.Key_Return)
        self.assertTrue(self.second.is_open and self.menu.isVisible())

if __name__ == '__main__':
    unittest.main()
