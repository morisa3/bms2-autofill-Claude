"""8.10：③ 以內容判斷是否已寫入；換橋、⑤ 輸出前提醒還沒寫入網站的內容。"""
import unittest
from types import SimpleNamespace
from unittest import mock

from PySide6.QtWidgets import QApplication, QMessageBox, QWidget

from bridgefill.core.fill import DONE, FAILED, PENDING, READY
from bridgefill.core.opinion_state import KEY, MISSING, UNSENT, opinion_left
from bridgefill.ui.unsent_guard import UnsentGuard


class OpinionLeftTests(unittest.TestCase):
    def test_content_decides(self):
        done = {'status': DONE, 'target': {KEY: '1.甲\n2.乙'}}
        for site, entry, draft, expected in (
                ('', {}, {}, MISSING),
                ('1.舊意見', {}, {}, ''),                                      # 沒開過 ③，網站已有意見
                ('1.舊意見', {}, {'text': '1.新意見'}, UNSENT),                  # 先前誤判完成的情況
                ('1.舊意見', {'status': PENDING}, {'text': '1.新意見'}, UNSENT),
                ('1.甲 2.乙', {'status': PENDING}, {'text': '1.甲\n2.乙'}, ''),   # 逾時後回讀一致；換行、空白不計
                ('1.舊意見', done, {'text': '1.甲\n2.乙'}, ''),
                ('1.甲\n2.乙', done, {'text': '1.甲\n2.丙'}, UNSENT),            # 寫入後又改
                ('1.甲', done, {'text': '1.甲（新用語）', 'same': '1.甲（新用語）'}, ''),
                ('1.甲', done, {'text': '1.丙', 'same': '1.甲（新用語）'}, UNSENT)):
            self.assertEqual(opinion_left(site, entry, draft), expected, (site, entry, draft))


class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.pairs, self.busy, self.sending = [object()], False, None
        self.review = SimpleNamespace(skipped={}, opinion={})
        self.fill_items, self.fill_log = [], {}
        self.current_header = {'橋梁名稱': '甲橋', KEY: '1.舊意見'}
        self.fill_tab, self.opinion_tab, self.went, self.logs = 'fill', 'opinion', [], []
        self.tabs = SimpleNamespace(setCurrentWidget=self.went.append)

    def confirmed(self, pair):
        return pair != '未確認'

    def same_bridge(self, bridge):
        return bridge[0] == '甲橋'

    def _current_opinion_owner(self):
        return ('甲橋', '2026-11-30', '')

    def skip_step(self, step, ask=True):
        self.review.skipped[step] = 'now'

    def set_workspace_mode(self, _mode):
        pass

    def log(self, text):
        self.logs.append(text)


def item(status, pair='已確認'):
    return SimpleNamespace(status=status, pair=pair)


class GuardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.win = Window()
        self.addCleanup(self.win.deleteLater)
        self.guard = UnsentGuard(self.win)
        self.texts = []

    def ask(self, choice):
        """按下文字含 choice 的按鈕；choice=None 表示不應該詢問。"""
        clicked = []

        def run(box):
            self.assertIsNotNone(choice, '不應該詢問')
            self.texts.append(box.text())
            clicked[:] = [b for b in box.buttons() if choice in b.text()]
            self.assertTrue(clicked, [b.text() for b in box.buttons()])
        with mock.patch.object(QMessageBox, 'exec', run), \
                mock.patch.object(QMessageBox, 'clickedButton', lambda _box: clicked[0]):
            return self.guard.allow('換橋')

    def test_silent_when_nothing_left(self):
        self.win.fill_items = [item(DONE), item(READY, '未確認')]
        self.assertTrue(self.ask(None))

    def test_silent_while_this_bridge_is_sending_or_scanning(self):
        self.win.fill_items = [item(READY)]
        self.win.sending, self.win.busy = {'bridge': '甲橋', 'date': ''}, True
        self.assertTrue(self.ask(None))
        self.win.sending = None
        self.assertTrue(self.ask(None))

    def test_go_to_fill(self):
        self.win.fill_items = [item(READY), item(READY), item(FAILED)]
        self.assertFalse(self.ask('前往 ②'))
        self.assertEqual(self.win.went, ['fill'])
        self.assertIn('2 筆已確認、還沒送出', self.texts[0])
        self.assertIn('1 筆送出失敗', self.texts[0])

    def test_opinion_go_later_and_changed_again(self):
        self.win.review.opinion = {'text': '1.新意見'}
        self.assertFalse(self.ask('前往 ③'))
        self.assertEqual(self.win.went, ['opinion'])
        self.assertFalse(self.ask('取消'))
        self.assertTrue(self.ask('稍後再送'))
        self.assertTrue(self.ask(None))                       # 內容沒變：不重複問
        self.win.review.opinion = {'text': '1.又改了'}
        self.assertTrue(self.ask('稍後再送'))

    def test_site_opinion_is_right(self):
        self.win.review.opinion = {'text': '1.自動草稿'}
        self.assertTrue(self.ask('不用寫入'))
        self.assertIn('opinion', self.win.review.skipped)
        self.assertTrue(self.ask(None))


if __name__ == '__main__':
    unittest.main()
