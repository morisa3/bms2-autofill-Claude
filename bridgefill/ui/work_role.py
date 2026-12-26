"""使用模式：檢測員模式隱藏「工作進度」「工作月報」；主管模式開啟所有功能（獨立元件，不是 Mixin）。"""
from __future__ import annotations

from PySide6.QtCore import QObject
from PySide6.QtGui import QActionGroup

from .background_rescan import ON_KEY

KEY, LEAD, INSPECTOR = 'work_role', 'lead', 'inspector'
LEAD_PAGES = (2, 5)                              # 滑軌的段位：工作進度、工作月報
NAMES = ((INSPECTOR, '檢測員模式（預設，隱藏工作進度與工作月報）'), (LEAD, '主管模式（開啟所有功能）'))


class WorkRole(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.win, self.extra = window, []          # extra：只有主管模式顯示的其他按鈕

    def is_lead(self) -> bool:
        """還沒選過時是檢測員模式；選過主管模式才顯示全部功能。"""
        return self.win.layout_ratios().get(KEY) == LEAD

    def build_menu(self, settings_menu):
        menu = settings_menu.addMenu('使用模式')
        group, self.actions = QActionGroup(self), {}
        for key, text in NAMES:
            action = self.actions[key] = menu.addAction(text)
            action.setCheckable(True)
            group.addAction(action)
            action.triggered.connect(lambda _=False, k=key: self.choose(k))
        menu.addSeparator()
        self.background = menu.addAction('背景更新本期資料（主管模式）')
        self.background.setCheckable(True)
        self.background.setToolTip('總表有新的「系統填寫完成」日期時，在背景重新下載那座橋的本期資料；只讀取網站')
        self.background.triggered.connect(lambda on: self.win.background.set_enabled(on))
        menu.setToolTipsVisible(True)
        return menu

    def choose(self, role):
        win = self.win
        win.remember_setting(KEY, role)
        if role == LEAD and ON_KEY not in win.layout_ratios():
            win.remember_setting(ON_KEY, True)     # 第一次選主管模式：一併開啟背景更新，可在同一個選單關閉
        win.log('使用模式：' + ('主管模式，開啟所有功能' if role == LEAD else '檢測員模式，已隱藏工作進度與工作月報'))
        self.apply()

    def sync_menu(self):
        lead = self.is_lead()
        self.actions[LEAD if lead else INSPECTOR].setChecked(True)
        self.background.setEnabled(lead)
        self.background.setChecked(self.win.background.enabled())

    def apply(self):
        win, lead = self.win, self.is_lead()
        if not lead and win.mode_switch.current_index() in LEAD_PAGES:
            win.set_workspace_mode(0)
        for page in LEAD_PAGES:
            win.mode_switch.set_segment_visible(page, lead)
        for widget in self.extra:
            widget.setVisible(lead)
        win.background.apply()
