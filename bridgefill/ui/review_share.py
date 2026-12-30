"""核對紀錄共用：核對完在背景上傳，開橋時在背景查詢並帶回同事的核對結果（獨立元件，不是 Mixin）。

- 沒有設定這份總表的連線時什麼都不做，其他功能照常。
- 只讀寫自己的「核對紀錄」試算表與本機檔案，不碰 BMS2 網站。
- 這台電腦有自己的核對結果、雲端又是別人的：先問要用哪一份，不自動覆蓋。
"""
from __future__ import annotations

import hashlib
import json
import shutil
import threading
import time
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, QThread, QTimer
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QToolButton

from ..core import fill_done, review_share as share
from ..core.errors import FILE_ERRORS
from ..core.google_sync import script_version_warning
from ..core.review import Review
from ..core.review_names import pick_nickname
from ..core.storage import atomic_write_json
from . import credentials, theme

LINKS, PERSON, NICKNAME, REMOVED = 'review_links', 'review_person', 'review_nickname', 'review_removed'
TICK, POLL, WAIT = 15_000, 120, 2_000              # 毫秒：檢查有沒有新的核對結果、等背景結果、使用者正在作業時稍後再試
RETRY = (60, 300, 900)                             # 秒：連不上時的重試間隔
LIST_EVERY = 60                                    # 秒：開歷史紀錄時，多久內不重讀摘要


def _key(ident, date):
    return f'{ident}|{date}'


class ReviewShare(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.win, self.closed = window, False
        self.jobs, self.job = [], None             # job：{'work': 函式, 'done': 函式(結果, 錯誤)}，一次一件
        self.outbox = []                           # 等待上傳：{'scan', 'check', 'book', 'data'（檔案不在固定位置時）}
        self.fails, self.retry_at, self.error = 0, 0.0, ''
        self.asked, self._stamp, self._listed = set(), None, {}
        self.found = None                          # 查到的紀錄，等使用者手邊的作業告一段落再套用
        self.bulk = None                           # 補傳的統計
        self._state, self._checked = None, set()
        self.timer, self.poll, self.later = QTimer(self), QTimer(self), QTimer(self)
        self.timer.setInterval(TICK)
        self.timer.timeout.connect(self.tick)
        self.poll.setInterval(POLL)
        self.poll.timeout.connect(self._check_job)
        self.later.setSingleShot(True)
        self.later.setInterval(WAIT)
        self.later.timeout.connect(self._offer)
        self.button = QToolButton()                # 狀態列：沒有設定時隱藏
        self.button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.button.setAutoRaise(True)
        menu = QMenu(self.button)
        self.up_action = menu.addAction('立即上傳這座橋', lambda: self.consider(self.current(), force=True))
        self.down_action = menu.addAction('讀取雲端的核對結果', lambda: self.lookup(ask=True))
        menu.addSeparator()
        menu.addAction('核對紀錄共用設定…', self.settings)
        self.button.setMenu(menu)
        self.button.hide()

    # ---------------------------------------------------------------- 設定與狀態檔
    def links(self):
        return {k: v for k, v in (self.win.layout_ratios().get(LINKS) or {}).items() if isinstance(v, dict)}

    def link(self, book=None):
        """這份總表的核對紀錄連線；沒有設定回傳 None。"""
        links = self.links()
        if not links:
            return None
        book = book or self.win.list_book() or self.win.list_book_name()
        profile = self.win.google_profiles().get(book) or {}
        return share.link_for(links, book, str(profile.get('url') or '').strip())

    def _name(self, target, setting):
        """存在 Windows 的優先；設定檔裡的（舊版存的，或沒有認證管理員）搬進 Windows。"""
        found, local = credentials.read_name(target), str(self.win.layout_ratios().get(setting) or '').strip()
        if local and credentials.available() and (found or credentials.write_name(target, local)):
            self.win.remember_setting(setting, '')
        return found or local

    def person(self):
        """自己填的姓名。"""
        return self._name(credentials.PERSON, PERSON)

    def nickname(self):
        """自動分派的暱稱；還沒分派回傳空白。"""
        return self._name(credentials.NICKNAME, NICKNAME)

    def set_person(self, name):
        self._store(credentials.PERSON, PERSON, name)

    def _store(self, target, setting, name):
        self.win.remember_setting(setting, '' if credentials.write_name(target, name) else name)

    def _identity(self, url):
        """上傳用的姓名：沒填姓名時用暱稱，第一次避開同事用過的並記住。"""
        name = self.person() or self.nickname()
        if not name:
            used = {p for r in (self.state['seen'].get(url) or {}).values() for p in str(r.get('person') or '').split('、')}
            name = pick_nickname(used)
            self._store(credentials.NICKNAME, NICKNAME, name)
            self.win.log(f'核對紀錄：沒有填姓名，已分派暱稱「{name}」')
            theme.show_toast(self.win, f'核對紀錄會以「{name}」顯示您的核對結果。\n要改用姓名：其他功能 → 設定與管理 → 核對紀錄共用…', ms=8000)
        return name

    def client(self, link):
        return share.ReviewCloudClient(link['url'], link.get('token', ''))

    def settings(self):
        from .review_share_dialog import ReviewShareDialog
        ReviewShareDialog(self.win, self).exec()
        self.show_state()

    def _state_file(self):
        return self.win._active_schedule_dir() / 'review_share' / 'state.json'

    @property
    def state(self):
        """{'known': {網址: {橋: {rev, digest}}}, 'seen': {網址: {橋: 摘要}}, 'outbox': […], 'order': {網址: 指紋}}"""
        if self._state is None:
            try:
                data = json.loads(self._state_file().read_text(encoding='utf-8'))
            except FILE_ERRORS:
                data = {}
            data = data if isinstance(data, dict) else {}
            self._state = {k: data[k] if isinstance(data.get(k), dict) else {} for k in ('known', 'seen', 'order')}
            self.outbox = [i for i in data.get('outbox') or [] if isinstance(i, dict) and i.get('scan')]
        return self._state

    def _save(self):
        try:
            atomic_write_json(self._state_file(), {**self.state, 'outbox': [
                {k: i.get(k, '') for k in ('scan', 'book')} for i in self.outbox if i.get('scan')]}, indent=None)
        except OSError as error:
            self.win.log(f'核對紀錄：狀態沒有存成：{error}')

    def _known(self, url, key):
        return self.state['known'].setdefault(url, {}).get(key) or {}

    # ---------------------------------------------------------------- 開關程式
    def start(self):
        """程式開啟後呼叫：補傳上次沒傳完的，並讀取摘要給歷史紀錄用。"""
        self.state                                             # 讀出上次沒傳完的
        self.timer.start()
        self.refresh_list()
        self._upload()
        self.show_state()

    def close(self):
        """關閉程式前：還沒上傳的記下來，下次開啟補傳。"""
        if self.links():
            self.consider(self.current(), send=False)
        self.closed = True
        for timer in (self.timer, self.poll, self.later):
            timer.stop()

    def tick(self):
        """目前這座橋的核對檔有更新，且停手一段時間後，看看要不要上傳。"""
        if self.link() is None:
            self.show_state()
            return
        here = self.current()
        if here is not None and not self.win.busy:
            try:
                stamp = tuple(p.stat().st_mtime for p in (Path(here['check']), share.fill_file_of(here['check'])) if p.is_file())
            except OSError:
                stamp = ()
            if stamp and stamp != self._stamp and time.time() - max(stamp) > TICK / 2000:
                self._stamp = stamp
                self.consider(here)
        self._arrange()
        self._upload()

    # ---------------------------------------------------------------- 背景工作
    def _run(self, work, done):
        self.jobs.append({'work': work, 'done': done, 'ready': threading.Event()})
        self._next_job()

    def _next_job(self):
        if self.job is not None or not self.jobs or self.closed:
            return
        job = self.job = self.jobs.pop(0)

        def run():
            try:
                job['value'] = job['work']()
            except FILE_ERRORS as error:
                job['error'] = error
            finally:
                job['ready'].set()

        threading.Thread(target=run, daemon=True).start()
        self.poll.start()
        self.show_state()

    def _check_job(self):
        job = self.job
        if job is None or not job['ready'].is_set():
            return
        self.poll.stop()
        self.job = None
        try:
            job['done'](job.get('value'), job.get('error'))
        finally:
            self._next_job()
            self.show_state()

    def _failed(self, what, error):
        """失敗只寫紀錄與狀態列，不跳視窗、不擋作業。"""
        text = str(error)
        if text != self.error:
            self.win.log(f'核對紀錄：{what}沒有完成：{text}（不影響核對與送出，稍後自動再試）')
        self.error = text

    # ---------------------------------------------------------------- 目前的橋
    def current(self):
        """目前開著的橋；沒有開橋回傳 None。"""
        win = self.win
        ident, date = str(getattr(win, 'inventory', '') or ''), str(win.review.current_date or '')
        if not win.pairs or win.review_file is None or not ident or not date:
            return None
        check = Path(win.review_file)
        scan = check.parent.parent / share.NOW_DATA_FOLDER / check.name.replace('-核對.json', '-本期.json')
        item = {'check': str(check), 'scan': str(scan) if scan.is_file() else '', 'book': win.list_book() or win.list_book_name(),
                'id': ident, 'date': date, 'name': win.review.bridge, 'town': win.list_sheet}
        if not item['scan']:
            item['data'] = win.current_scan
        return item

    def _content(self, item):
        """→（內容, ID, 日期, 橋名）"""
        if item.get('data') is not None:
            return share.local_content(item['check'], item['data']), item['id'], item['date'], item['name']
        return share.read_local(item['scan'])

    def opened(self):
        """開啟一座橋之後呼叫。"""
        self._stamp, self.found = None, None
        self.later.stop()
        if self.link() is not None:
            self.lookup()
        self.show_state()

    # ---------------------------------------------------------------- 上傳
    def consider(self, item, force=False, send=True):
        """核對完或送出後：內容和上次上傳的不同就排入上傳。"""
        link = self.link(item['book']) if item else None
        if link is None:
            return False
        try:
            content, ident, date, _name = self._content(item)
        except FILE_ERRORS as error:
            if force:
                theme.show_toast(self.win, f'核對紀錄讀不到：{error}', kind='warn')
            return False
        if not share.has_work(content) or not (force or share.worth_sharing(content)):
            if force:
                theme.show_toast(self.win, '這座橋還沒有核對內容，不用上傳', kind='info')
            return False
        if share.digest(content) == self._known(link['url'], _key(ident, date)).get('digest'):
            if force:
                theme.show_toast(self.win, '雲端已是最新的核對結果', kind='info')
            return False
        self._queue(item)
        self._save()
        if force:
            self.retry_at = 0
        if send:
            self._upload()
        return True

    def _queue(self, item):
        same = item.get('scan') or item['check']
        self.outbox = [i for i in self.outbox if (i.get('scan') or i.get('check')) != same] + [item]

    def _upload(self):
        if not self.outbox or self.closed or time.monotonic() < self.retry_at or any(j.get('put') for j in (self.job, *self.jobs) if j):
            return
        link, batch = None, []
        for item in list(self.outbox):
            found = self.link(item.get('book'))
            if found is None:                                  # 連線已移除
                self.outbox.remove(item)
            elif link is None or found['url'] == link['url']:
                link = link or found
                batch.append(item)
        batch = batch[:share.BATCH]
        if not batch:
            return
        known, client = dict(self.state['known'].get(link['url']) or {}), self.client(link)
        person = self.person() or self.nickname()              # 空白：先讀雲端已有的核對人，再分派沒人用過的暱稱
        places = {}                                            # 先在主執行緒讀出總表的鄉鎮與序號
        for item in batch:
            book = item.get('book') or ''
            if book not in places:
                places[book] = fill_done.load_index(self.win._active_schedule_dir(), book) if book else {}
        check_version = link['url'] not in self._checked

        def work():
            warn = script_version_warning(client.ping(), 'ReviewCode.gs', share.REVIEW_SCRIPT_VERSION) if check_version else ''
            records, sent, skipped = [], {}, 0
            for item in batch:
                try:
                    content, ident, date, name = self._content(item)
                except FILE_ERRORS:                            # 檔案已清除或損壞：不擋其他橋
                    skipped += 1
                    continue
                key, mark = _key(ident, date), share.digest(content)
                if not ident or not date or not share.has_work(content) or key in sent or mark == (known.get(key) or {}).get('digest'):
                    skipped += 1
                    continue
                sheet, serial, listed = share.place_in(places[item.get('book') or ''], ident)
                town = item.get('town') or (Path(item['scan']).parent.parent.name if item.get('scan') else '')
                records.append(share.make_record(content, ident=ident, date=date, name=name, person=person,
                                                 place=(sheet or town, serial, listed),
                                                 rev=(known.get(key) or {}).get('rev', 0), book=item.get('book') or ''))
                sent[key] = (mark, records[-1])
            return {'results': client.put(records) if records else [], 'sent': sent, 'skipped': skipped, 'warn': warn}

        if not person:
            self.jobs.append({'work': client.listing, 'done': lambda rows, error: self._named(link, rows, error), 'ready': threading.Event(), 'put': True})
            self._next_job()
            return
        self.jobs.append({'work': work, 'done': lambda value, error: self._uploaded(link, batch, value, error),
                          'ready': threading.Event(), 'put': True})
        self._next_job()

    def _wait(self, error):
        self.retry_at = time.monotonic() + RETRY[min(self.fails, len(RETRY) - 1)]
        self.fails += 1
        self._failed('上傳', error)

    def _named(self, link, rows, error):
        """第一次上傳而且沒填姓名：知道同事用了哪些暱稱之後才分派。"""
        if error is not None:
            self._wait(error)
            return
        self._got_list(link['url'], rows, None)
        self._identity(link['url'])
        self._upload()

    def _uploaded(self, link, batch, value, error):
        if error is not None:
            self._wait(error)
            return
        self._checked.add(link['url'])
        if value['warn']:
            self.win.log(f'⚠ {value["warn"]}')
        self.fails, self.retry_at, self.error = 0, 0.0, ''
        self.outbox = [i for i in self.outbox if not any(i is b for b in batch)]
        known, seen = self.state['known'].setdefault(link['url'], {}), self.state['seen'].setdefault(link['url'], {})
        done, others = 0, []
        for result in value['results']:
            key = _key(result.get('id'), result.get('date'))
            mark, record = value['sent'].get(key, ('', {}))
            if result.get('conflict'):
                others.append(f"{record.get('name')}（{result['conflict'].get('last')}）")
                seen[key] = result['conflict']
            elif result.get('error'):
                self.win.log(f"核對紀錄：{record.get('name')} 沒有上傳：{result['error']}")
            else:
                done += 1
                known[key] = {'rev': result['rev'], 'digest': mark}
                old = seen.get(key) or {}
                people = [p for p in str(old.get('person') or '').split('、') if p]
                seen[key] = {**{k: record[k] for k in ('id', 'date', 'name', 'status', 'count', 'left')}, 'rev': result['rev'],
                             'person': '、'.join(dict.fromkeys([*people, record['person']])), 'last': record['person'],
                             'at': datetime.now().strftime('%Y-%m-%d %H:%M')}
        self._save()
        if done:
            self.win.log(f'核對紀錄：已上傳 {done} 座')
        if others:
            self.win.log(f'核對紀錄：雲端已有別人的核對結果，沒有覆蓋：{"、".join(others)}（開啟該橋時可選擇要用哪一份）')
        if self.bulk is not None:
            self.bulk['done'] += done
            self.bulk['others'] += len(others)
            self.bulk['skipped'] += value['skipped']
        if self.outbox:
            self._upload()
        elif self.bulk is not None:
            bulk, self.bulk = self.bulk, None
            text = f"核對紀錄補傳完成：上傳 {bulk['done']} 座" + (f"，{bulk['others']} 座雲端已有別人的結果、沒有覆蓋" if bulk['others'] else '')
            self.win.log(text + (f"，{bulk['skipped']} 座不用上傳或讀不到" if bulk['skipped'] else ''))
            theme.show_toast(self.win, text, kind='warn' if bulk['others'] else 'success', ms=6000)
        here = self.current()
        if here is not None and others and any(_key(here['id'], here['date']) == _key(r.get('id'), r.get('date'))
                                               for r in value['results'] if r.get('conflict')):
            self.lookup()

    def upload_old(self, group):
        """補傳：這一組（縣市）的總表以前核對過的橋全部排入上傳，已上傳過且沒變動的會略過。回傳排入的座數。"""
        link, count = self.links().get(group), 0
        if not (link or {}).get('url'):
            return 0
        sessions, _current = self.win.history_sessions()
        for item in sessions:
            if item.get('pending') is None or not item.get('path') or not item.get('book') \
                    or (self.link(item['book']) or {}).get('url') != link['url']:
                continue
            try:
                content, ident, date, _name = share.read_local(item['path'])
            except FILE_ERRORS:
                continue
            if share.worth_sharing(content) and share.digest(content) != self._known(link['url'], _key(ident, date)).get('digest'):
                self._queue({'scan': str(item['path']), 'book': item['book']})
                count += 1
        if count:
            self.bulk = {'done': 0, 'others': 0, 'skipped': 0}
            self.retry_at = 0
            self._save()
            self._upload()
        return count

    # ---------------------------------------------------------------- 帶回
    def lookup(self, ask=False):
        """背景查詢目前這座橋的雲端紀錄。ask：使用者自己按的，沒有紀錄也要說。"""
        here = self.current()
        link = self.link(here['book']) if here else None
        if link is None:
            return
        client, key = self.client(link), _key(here['id'], here['date'])
        self._run(lambda: client.get(here['id'], here['date']),
                  lambda value, error: self._looked(link, key, value, error, ask))

    def _looked(self, link, key, record, error, ask):
        if error is not None:
            self._failed('查詢', error)
            if ask:
                theme.show_toast(self.win, f'讀不到核對紀錄：{error}', kind='warn', ms=6000)
            return
        self.error = ''
        here = self.current()
        if here is None or _key(here['id'], here['date']) != key:
            return                                             # 已換橋
        if not record:
            if self.state['known'].get(link['url'], {}).pop(key, None):
                self._save()                                   # 雲端已刪除：之後可以重新上傳
            if ask:
                theme.show_toast(self.win, '雲端還沒有這座橋的核對結果', kind='info')
            return
        self.state['seen'].setdefault(link['url'], {})[key] = {k: v for k, v in record.items() if k != 'data'}
        self.found = {'link': link, 'key': key, 'record': record, 'ask': ask, 'seq': getattr(self.win, '_load_seq', 0)}
        self._offer()

    def _offer(self):
        """套用查到的紀錄；使用者正在作業、有視窗開著時稍後再試。"""
        found, win = self.found, self.win
        if found is None or self.closed:
            return
        if found['seq'] != getattr(win, '_load_seq', 0):
            self.found = None
            return
        if win.busy or win.sending or getattr(win, '_loading_pairs', False) or QApplication.activeModalWidget() is not None \
                or QThread.currentThread().loopLevel() > 1:
            self.later.start()
            return
        self.found = None
        here, record, url = self.current(), found['record'], found['link']['url']
        if here is None:
            return
        win.save_pending_edit()
        try:
            content, cloud = share.local_content(here['check'], win.current_scan), share.unpack(record.get('data'))
        except FILE_ERRORS as error:
            self._failed('讀取', error)
            return
        known, mine = self._known(url, found['key']), share.digest(content)
        rev = int(record.get('rev') or 0)
        worked = share.has_work(content)
        if worked and mine == share.digest(cloud):
            self._remember(url, found['key'], rev, mine)
            if found['ask']:
                theme.show_toast(win, '這台電腦的核對結果和雲端相同', kind='info')
            return
        if worked and rev == known.get('rev') and not found['ask']:
            return                                             # 雲端沒有新的；這台改過的照平常的時機上傳
        if worked and (found['ask'] or mine != known.get('digest')):
            if (found['key'], rev) in self.asked and not found['ask']:
                return
            self.asked.add((found['key'], rev))
            choice = self._choose(record)
            if choice == 'mine':
                self._remember(url, found['key'], rev, '')     # 以雲端目前的版次為基準，用這台的內容更新
                self.consider(here, force=True)
            if choice != 'cloud':
                return
        self._apply(here, record, cloud, url, found['key'], rev)

    def _choose(self, record):
        """→ 'cloud'／'mine'／''（先不處理）。"""
        box = QMessageBox(self.win)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle('兩邊都有核對結果')
        box.setText(f"「{record.get('name')}」在這台電腦和雲端都有核對結果，而且內容不同。\n\n"
                    f"雲端：{record.get('last')}，{record.get('at')}（{record.get('status')}，{record.get('count')} 筆）\n\n"
                    '用雲端的：這台電腦的核對結果先備份，再換成雲端的。\n保留這台的：雲端換成這台電腦的核對結果。')
        cloud = box.addButton('用雲端的', QMessageBox.ButtonRole.AcceptRole)
        mine = box.addButton('保留這台的', QMessageBox.ButtonRole.ActionRole)
        later = box.addButton('先不處理', QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(later)
        box.setEscapeButton(later)
        box.exec()
        return 'cloud' if box.clickedButton() is cloud else 'mine' if box.clickedButton() is mine else ''

    def _remember(self, url, key, rev, mark):
        self.state['known'].setdefault(url, {})[key] = {'rev': rev, 'digest': mark}
        self._save()

    def _apply(self, here, record, cloud, url, key, rev):
        win, check = self.win, Path(here['check'])
        fill = share.fill_file_of(check)
        try:
            review, sent, changed = share.adopt(cloud, win.current_scan)
            old = win.review
            review.update(bridge=old.bridge, current_date=old.current_date, prior_date=old.prior_date)
            if old.opinion.get('text') and not (review.get('opinion') or {}).get('text'):
                review['opinion'] = old.opinion
            fresh = Review.from_dict(review)
            self._backup(check, fill)
            atomic_write_json(fill, {'version': 1, 'entries': sent})
            fresh.save(check)
        except FILE_ERRORS as error:
            self._failed('帶回', error)
            theme.show_toast(win, f'核對結果沒有帶回：{error}', kind='warn', ms=6000)
            return
        self._remember(url, key, rev, share.digest(share.local_content(check, win.current_scan)))
        page = win.tabs.currentIndex()
        win.load_pairs(win.prior_scan, win.current_scan)       # 重新整理畫面；會再查一次，版次相同就結束
        win.tabs.setCurrentIndex(page)
        text = f"已帶回 {record.get('last')} 於 {record.get('at')} 的核對結果（{record.get('status')}）"
        win.log(f"核對紀錄：{record.get('name')} {text}" + (f'；{changed} 筆網站之後又改過，請重新核對' if changed else ''))
        theme.show_toast(win, text + (f'\n{changed} 筆網站之後又改過，請重新核對' if changed else ''), kind='warn' if changed else 'success', ms=6000)

    def _backup(self, *files):
        """換掉之前先留一份：user_data\\backup\\核對紀錄。"""
        found = [f for f in files if f.is_file()]
        folder = self.win.review_dir.parent / 'backup' / '核對紀錄'
        if found:
            folder.mkdir(parents=True, exist_ok=True)
        for file in found:
            shutil.copy2(file, folder / f'{datetime.now():%Y%m%d-%H%M%S}-{file.name}')

    # ---------------------------------------------------------------- 歷史紀錄與排列
    def refresh_list(self):
        """讀取目前總表的核對摘要，更新歷史紀錄。"""
        link = self.link()
        if link is None or time.monotonic() - self._listed.get(link['url'], -LIST_EVERY) < LIST_EVERY:
            return
        self._listed[link['url']] = time.monotonic()
        client = self.client(link)
        self._run(client.listing, lambda value, error: self._got_list(link['url'], value, error))

    def _got_list(self, url, rows, error):
        if error is not None:
            self._failed('讀取清單', error)
            return
        self.error = ''
        seen = {_key(r.get('id'), r.get('date')): r for r in rows if isinstance(r, dict)}
        if seen == self.state['seen'].get(url):
            return
        self.state['seen'][url] = seen
        self._save()
        panel = getattr(self.win, '_history_panel', None)
        if panel is not None and panel.isVisible():
            panel.keep_place(self.win.refresh_history_panel)

    def mark(self, items):
        """歷史紀錄：標上雲端的核對摘要（item['shared']）。"""
        if not self.links():
            return
        by_book = {}
        for item in items:
            book = item.get('book') or ''
            if book not in by_book:
                link = self.link(book) if book else None
                by_book[book] = self.state['seen'].get(link['url']) or {} if link else {}
            found = by_book[book].get(_key(item.get('inventory_id'), item.get('date')))
            if found:
                item['shared'] = found

    def _arrange(self):
        """總表的鄉鎮、序號有變動：請雲端把核對紀錄重新排列。"""
        book = self.win._active_book_name()
        link = self.link(book)
        if link is None or not self.state['seen'].get(link['url']):
            return
        path = fill_done.index_path(self.win._active_schedule_dir(), book)
        try:
            stamp = path.stat().st_mtime_ns
        except OSError:
            return
        if self._listed.get(('order', link['url'], book)) == stamp:
            return
        self._listed[('order', link['url'], book)] = stamp
        order = share.order_of(fill_done.load_index(self.win._active_schedule_dir(), book))
        mark = hashlib.sha256(json.dumps(order, ensure_ascii=False).encode('utf-8')).hexdigest()[:24]
        place = f"{link['url']}|{book}"                           # 同一份核對紀錄有好幾份總表：各自記住排過的順序
        if not order or self.state['order'].get(place) == mark:
            return
        client = self.client(link)
        self._run(lambda: client.arrange(share.book_segment(book), order), lambda value, error: self._arranged(link['url'], book, mark, value, error))

    def _arranged(self, url, book, mark, value, error):
        if error is not None:
            if '不支援的操作' in str(error):                    # 雲端還是 v1.0.0：這次開啟程式期間不再試，上傳與帶回照常
                self.win.log('核對紀錄：Google 端的程式版本太舊，不能依總表重新排列；請用新的 ReviewCode.gs 重新部署')
                return
            self._listed.pop(('order', url, book), None)
            self._failed('重新排列', error)
            return
        self.state['order'][f'{url}|{book}'] = mark
        self._save()
        if value.get('moved') or value.get('updated'):
            self.win.log(f"核對紀錄：已依總表重新排列（移動 {value.get('moved')} 座、更新 {value.get('updated')} 座）")

    # ---------------------------------------------------------------- 狀態列
    def show_state(self):
        link = self.link() if not self.closed else None
        self.button.setVisible(link is not None)
        if link is None:
            return
        here = self.current()
        meta = (self.state['seen'].get(link['url']) or {}).get(_key(here['id'], here['date'])) if here else None
        if any(j and j.get('put') for j in (self.job, *self.jobs)):
            text = f'上傳中（{len(self.outbox)} 座）'
        elif self.error:
            text = f'連線失敗，待傳 {len(self.outbox)} 座' if self.outbox else '連線失敗'
        elif self.outbox:
            text = f'待傳 {len(self.outbox)} 座'
        elif meta:
            text = f"{meta.get('last')} {meta.get('status')}"
        else:
            text = '尚無紀錄' if here else '已連線'
        self.button.setText(f'核對紀錄：{text}')
        tip = '核對完或送出後自動上傳；開啟同事核對過的橋會自動帶回結果'
        if meta:
            tip = f"核對人：{meta.get('person')}\n最後更新：{meta.get('last')}，{meta.get('at')}\n{meta.get('count')} 筆，未確認 {meta.get('left')} 筆\n\n" + tip
        self.button.setToolTip((f'⚠ {self.error}\n\n' if self.error else '') + tip)
        self.up_action.setEnabled(here is not None)
        self.down_action.setEnabled(here is not None)
