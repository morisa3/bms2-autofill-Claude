"""使用模式：檢測模式隱藏「工作進度」「工作月報」；完整功能全部開啟（獨立元件，不是 Mixin）。"""
from __future__ import annotations

from PySide6.QtCore import QObject
from PySide6.QtWidgets import QPushButton

from . import icons, theme
from .background_rescan import ON_KEY

KEY, LEAD, INSPECTOR = 'work_role', 'lead', 'inspector'       # 設定檔沿用舊代碼，更新後不必重選
LEAD_PAGES = (2, 5)                              # 滑軌的段位：工作進度、工作月報
NAMES = {INSPECTOR: '檢測模式', LEAD: '完整功能'}
ICONS = {INSPECTOR: 'edit', LEAD: 'grid'}


class WorkRole(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.win, self.extra = window, []          # extra：只有完整功能顯示的其他按鈕
        self.button = QPushButton(NAMES[LEAD])     # 頂欄切換鈕，寫的是按下去會換成哪一種
        self.button.clicked.connect(self.toggle)

    def is_lead(self) -> bool:
        """還沒選過時是檢測模式；選過完整功能才顯示全部功能。"""
        return self.win.layout_ratios().get(KEY) == LEAD

    def add_background_action(self, menu):
        """menu：其他功能的「設定與管理」分類。"""
        menu.addSeparator()
        self.background = menu.addAction('背景更新本期資料')
        self.background.setCheckable(True)
        self.background.setToolTip('總表有新的「系統填寫完成」日期時，在背景重新下載那座橋的本期資料；只讀取網站（完整功能才能使用）')
        self.background.triggered.connect(lambda on: self.win.background.set_enabled(on))

    def toggle(self):
        role = INSPECTOR if self.is_lead() else LEAD
        self.choose(role)
        if self.win.isVisible():
            theme.show_toast(self.win, f'已切換為{NAMES[role]}', kind='info')

    def choose(self, role):
        win = self.win
        win.remember_setting(KEY, role)
        if role == LEAD and ON_KEY not in win.layout_ratios():
            win.remember_setting(ON_KEY, True)     # 第一次選完整功能：一併開啟背景更新，可在「設定與管理」關閉
        win.log('使用模式：' + ('完整功能' if role == LEAD else '檢測模式，已隱藏工作進度與工作月報'))
        self.apply()

    def refresh_button(self):
        """更新按鈕文字、圖示與說明。"""
        now, other = (LEAD, INSPECTOR) if self.is_lead() else (INSPECTOR, LEAD)
        self.button.setText(NAMES[other])
        self.button.setIcon(icons.icon(ICONS[other], theme.tokens()['text']))
        self.button.setToolTip(f'目前是{NAMES[now]}；按一下切換為{NAMES[other]}'
                               + ('（隱藏工作進度與工作月報）' if other == INSPECTOR else '（顯示工作進度與工作月報）'))

    def sync_menu(self):
        self.refresh_button()
        self.background.setEnabled(self.is_lead())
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
