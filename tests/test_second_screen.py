"""8.8：並排檢核、照片核對移到副螢幕——同一視窗分頁切換、滑軌該段隱藏、跟著目前橋梁更新。"""
import unittest
from unittest import mock

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication, QMainWindow, QStackedWidget

from bridgefill.core.side_compare import SideCompareModel
from bridgefill.ui import side_compare_dialog
from bridgefill.ui.dialogs_mixin import DialogsMixin
from bridgefill.ui.own_photos_mixin import OwnPhotosMixin
from bridgefill.ui.second_screen import COMPARE, PHOTOS
from bridgefill.ui.side_compare_dialog import ModeSliderSwitch, SideCompareWidget

ALL = ('填報作業', '並排檢核', '工作進度', '照片核對', '資料下載', '工作月報')


class Host(DialogsMixin, OwnPhotosMixin, QMainWindow):
    busy = False

    def __init__(self):
        super().__init__()
        self.settings, self.logs = {}, []
        self.prior_scan, self.current_scan = {'name': '甲橋'}, {'name': '甲橋'}
        self.current_header = {'橋梁名稱': '甲橋'}
        self.mode_switch = ModeSliderSwitch(ALL, parent=self)
        self.mode_switch.modeChanged.connect(self.set_workspace_mode)
        self.mode_stack = QStackedWidget(self)
        self.splitter, self.summary, self.current_bridge_bar = QStackedWidget(), QStackedWidget(), QStackedWidget()
        self.mode_stack.addWidget(self.splitter)
        self.side_compare_view = SideCompareWidget(self)
        self.side_compare_page = self.make_second_page(COMPARE, self.side_compare_view)
        self.mode_stack.addWidget(self.side_compare_page)
        self.mode_stack.addWidget(self.build_own_photo_page())

    def layout_ratios(self):
        return dict(self.settings)

    def remember_setting(self, key, value):
        self.settings[key] = value

    def log(self, text):
        self.logs.append(text)


def fake_build(_prior, current, **_kw):
    return SideCompareModel(current['name'], '1', '2024-01-01', '2026-01-01', [], {})


class SecondScreenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        patcher = mock.patch.object(side_compare_dialog, 'build_side_compare', fake_build)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.host = Host()
        self.addCleanup(self.host.deleteLater)
        self.addCleanup(self.host.close_own_photos)

    def test_both_share_one_window_with_tabs(self):
        host = self.host
        host.set_workspace_mode(1)
        host.side_compare_view.detach_btn.setChecked(True)
        window = host.second_window
        self.assertIs(host.side_compare_view.window(), window)
        self.assertFalse(window.tabs.tabBar().isVisible())                 # 只有一項：不顯示分頁列
        self.assertTrue(host.side_compare_view.back_btn.isHidden())
        host.own_photo_viewer.detach_btn.setChecked(True)
        self.assertIs(host.second_window, window)
        self.assertEqual([window.tabs.tabText(i) for i in range(2)], ['⇄ 並排檢核', '📷 照片核對'])
        self.assertTrue(window.tabs.tabBar().isVisible())
        self.assertIs(window.tabs.currentWidget(), host.own_photo_viewer)
        self.assertIn('並排檢核＋照片核對', window.windowTitle())
        host.side_compare_view.detach_btn.setChecked(False)                # 收回一項，另一項留著
        self.assertIs(host.second_window, window)
        self.assertIsNotNone(host.own_photo_window)
        self.assertIs(host.side_compare_page.currentWidget(), host.side_compare_view)
        self.assertFalse(host.side_compare_view.back_btn.isHidden())
        host.move_to_second(COMPARE, True)
        self.assertEqual(window.tabs.indexOf(host.side_compare_view), 0)   # 後加入仍排在前面
        window.close()                                                     # 按 ×：全部收回
        self.assertIsNone(host.second_window)
        self.assertIs(host.side_compare_page.currentWidget(), host.side_compare_view)
        self.assertIs(host.own_photo_page.currentWidget(), host.own_photo_viewer)
        self.assertEqual(host.own_photo_viewer.detach_btn.text(), '⇱ 移到副螢幕')

    def test_segment_hidden_while_on_second_screen(self):
        host, switch = self.host, self.host.mode_switch
        full = switch.width()
        host.set_workspace_mode(1)
        host.move_to_second(COMPARE, True)
        self.assertEqual(switch.visible_labels(), ('資料下載', '填報作業', '照片核對', '工作進度', '工作月報'))
        self.assertLess(switch.width(), full)
        self.assertEqual(switch.current_index(), 0)                        # 原本停在該頁：切回填報作業
        self.assertIs(host.mode_stack.currentWidget(), host.splitter)
        host.move_to_second(PHOTOS, True)
        self.assertEqual(switch.visible_labels(), ('資料下載', '填報作業', '工作進度', '工作月報'))
        picked = []
        switch.modeChanged.disconnect()
        switch.modeChanged.connect(picked.append)
        for x in range(4, switch.width() - 3, 3):                          # 點不到隱藏的段位
            switch.mousePressEvent(QMouseEvent(QMouseEvent.Type.MouseButtonPress, QPointF(x, 15), QPointF(x, 15),
                                               Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                                               Qt.KeyboardModifier.NoModifier))
        self.assertEqual(picked, [4, 0, 2, 5])                              # 由左到右點，送出的是頁面編號
        switch.grab()
        host.set_workspace_mode(1)                                         # 程式叫用：只切副螢幕分頁
        self.assertEqual(switch.current_index(), 5)
        self.assertIs(host.second_window.tabs.currentWidget(), host.side_compare_view)
        with mock.patch.object(host.own_photo_viewer, 'edit_roots'):
            host.open_own_photos()
        self.assertIs(host.second_window.tabs.currentWidget(), host.own_photo_viewer)
        host.reattach_all()
        self.assertEqual(switch.visible_labels(), ('資料下載', '填報作業', '並排檢核', '照片核對', '工作進度', '工作月報'))
        self.assertEqual(switch.width(), full)

    def test_follows_current_bridge(self):
        host, view = self.host, self.host.side_compare_view
        host.queue_second_sync()
        self.assertIsNone(host._second_timer)                              # 沒用副螢幕：不做事
        host.set_workspace_mode(1)
        host.move_to_second(COMPARE, True)
        host.move_to_second(PHOTOS, True)
        self.assertEqual(view.model.bridge, '甲橋')
        host.queue_second_sync()
        self.assertTrue(host._second_timer.isActive())
        with mock.patch.object(view, 'render_view') as drawn:
            host.sync_second_screen()
            drawn.assert_not_called()                                      # 內容沒變不重畫
        view.set_model(fake_build(None, {'name': '另載橋'}), source_mode='file')
        host.sync_second_screen()
        self.assertEqual(view.model.bridge, '另載橋')                        # 自己載入的橋不被蓋掉
        host.prior_scan, host.current_scan = {'name': '乙橋'}, {'name': '乙橋'}
        host.current_header = {'橋梁名稱': '乙橋'}
        host.busy = True
        host.sync_second_screen()
        self.assertEqual(view.model.bridge, '另載橋')                        # 批次作業中先不更新
        host.busy = False
        host.sync_second_screen()
        self.assertEqual(view.model.bridge, '乙橋')
        self.assertIn('乙橋', host.own_photo_viewer.bridge_label.text())

    def test_moving_before_first_view_loads_current_bridge(self):
        self.host.move_to_second(COMPARE, True)
        self.assertEqual(self.host.side_compare_view.model.bridge, '甲橋')


if __name__ == '__main__':
    unittest.main()
