"""換橋、⑤ 輸出前的提醒：本機已確認或已修改、但還沒寫入網站的內容（獨立元件，不是 Mixin）。"""
from PySide6.QtWidgets import QMessageBox

from ..core.fill import FAILED, PENDING, READY
from ..core.opinion_state import KEY, draft_differs


class UnsentGuard:
    def __init__(self, window):
        self.win = window
        self._later = None                 # 選過「稍後再送」的內容；內容沒變就不重複問

    def _fill_lines(self):
        win = self.win
        if 'fix' in (win.review.skipped or {}):
            return []
        if win.sending and win.same_bridge((win.sending['bridge'], win.sending['date'])):
            return []                      # 這座正在背景送出
        ready = [i for i in win.fill_items if i.status == READY and win.confirmed(i.pair)]
        lines = [f'② 有 {len(ready)} 筆已確認、還沒送出'] if ready else []
        for status, text in ((PENDING, '送出結果待確認'), (FAILED, '送出失敗')):
            count = sum(i.status == status for i in win.fill_items)
            if count:
                lines.append(f'② 有 {count} 筆{text}')
        return lines

    def _opinion_line(self):
        win = self.win
        if 'opinion' in (win.review.skipped or {}):
            return ''
        entry = win.fill_log.get(KEY) if win.fill_log else {}
        return '③ 檢測員意見的草稿和網站內容不同，還沒寫入' if draft_differs(
            win.current_header.get(KEY, ''), entry, win.review.opinion) else ''

    def allow(self, action, parent=None):
        """有未送出的內容時詢問；回傳是否繼續 action（換橋、輸出…）。"""
        win = self.win
        if not win.pairs or (win.busy and not win.sending):
            return True
        fills, opinion = self._fill_lines(), self._opinion_line()
        if not fills and not opinion:
            return True
        content = (win._current_opinion_owner(), tuple(fills), win.review.opinion.get('text') if opinion else '')
        if content == self._later:
            return True
        name = win.current_header.get('橋梁名稱', '')
        box = QMessageBox(QMessageBox.Icon.Warning, '還有內容沒寫入網站',
                          f'「{name}」還有內容只存在這台電腦，BMS2 網站仍是舊資料：\n\n'
                          + '\n'.join(f'・{line}' for line in [*fills, *([opinion] if opinion else [])])
                          + f'\n\n要先處理，還是繼續{action}？', parent=parent or win)
        role = QMessageBox.ButtonRole
        go_fill = box.addButton('前往 ② 送出', role.ActionRole) if fills else None
        go_opinion = box.addButton('前往 ③ 寫入', role.ActionRole) if opinion else None
        accept = box.addButton('③ 網站內容正確，不用寫入', role.ActionRole) if opinion and not fills \
            and str(win.current_header.get(KEY, '') or '').strip() else None
        later = box.addButton(f'稍後再送，繼續{action}', role.AcceptRole)
        box.setEscapeButton(box.addButton('取消', role.RejectRole))
        box.setDefaultButton(go_fill or go_opinion)
        box.exec()
        clicked = box.clickedButton()
        if clicked is later:
            self._later = content
            win.log(f'{name}：{"；".join(fills + ([opinion] if opinion else []))}（選擇稍後再送，繼續{action}）')
            return True
        if accept is not None and clicked is accept:
            win.skip_step('opinion', ask=False)
            return True
        page = win.fill_tab if clicked is go_fill and go_fill else win.opinion_tab if clicked is go_opinion and go_opinion else None
        if page is not None:
            win.set_workspace_mode(0)
            win.tabs.setCurrentWidget(page)
            win.raise_()
            win.activateWindow()
        return False
