"""排程掃描、總表選橋與監看時段輪詢 Mixin。"""
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QDateTime
from PySide6.QtWidgets import QMessageBox

from .list_picker_mixin import ListPickerMixin
from .schedule_dialog_mixin import ScheduleDialogMixin
from ..core import batch_report
from ..core.review import saved_sessions
from ..core.scheduler import STATUS_DONE, disambiguate_bridge, display_township, page_fingerprint
from ..core.list_loader import load_list_bridges
from ..site.pages import group_bridges, needs_choice, parse_history, parse_inspection, previous_inspection
from ..site.scan import RebuiltBridge, Stopped, history_url
from ..site.session import LOGIN_URL
from . import theme
from .open_bridge import keep_open_bridge
from .progress_ui import run_with_progress
from .fetcher import FetchError, SessionExpiredError
from .ui_constants import BridgeChoice, KEEP_ALIVE_SECONDS, SEARCH_URL, is_bridge_id


class ScheduleMixin(ListPickerMixin, ScheduleDialogMixin):
    def find_bridge(self, name, unattended=False, inventory_id='', township=''):
        """查詢一座橋：
        1. 若提供總表二代系統ID（inventory_id），優先以 ID 查並檢核是否標註「已拆除」；
        2. 否則以橋名查，再用 disambiguate_bridge 依「排除已拆除 → 鄉鎮市區 → 2年一檢週期（防改建新舊橋誤判）」分流；
        3. 仍無法確定時：排程模式（unattended）保守略過並標記需人工確認，互動模式彈出選單。"""
        target_id = str(inventory_id or '').strip()
        if target_id and target_id.isdigit():
            by_id = self.bridges_for(target_id)
            if by_id:
                res = disambiguate_bridge(by_id, wanted_name=name, inventory_id=target_id,
                                          township=township, current_year=int(self.this_year()))
                if res.bridge is not None and not res.ambiguous:
                    return res.bridge
                if unattended:
                    raise BridgeChoice(res.reason or res.warning or f'ID {target_id} 需人工確認', name or target_id, by_id)
                return self.choose_bridge(name or target_id, by_id)

        bridges = self.bridges_for(name)
        if not bridges:
            raise BridgeChoice(f'查無「{name}」的定期檢測資料', name, [])
        if not self.needs_pick(bridges, name):
            res = disambiguate_bridge(bridges, wanted_name=name, inventory_id=target_id,
                                      township=township, current_year=int(self.this_year()))
            if res.bridge is not None and not res.ambiguous:
                return res.bridge
            if unattended:
                raise BridgeChoice(res.reason or res.warning, name, bridges)
            return self.choose_bridge(name, bridges)

        res = disambiguate_bridge(bridges, wanted_name=name, inventory_id=target_id,
                                  township=township, current_year=int(self.this_year()))
        if res.bridge is not None and not res.ambiguous and (unattended or target_id or township or res.method == 'exclude_demolished'):
            self.log(f'自動分流「{name}」→ {res.bridge.name}（ID {res.bridge.inventory_id}）：{res.reason}')
            return res.bridge
        if unattended:
            raise BridgeChoice(res.reason or f'「{name}」查到 {len(bridges)} 座相似的橋，無法自動選擇（請人工確認）',
                               name, bridges)
        return self.choose_bridge(name, bridges)

    def bridges_for(self, text):
        """橋名 → 查詢結果中的橋；二代系統ID（純數字）→ 該 ID 的歷史定期檢測紀錄（只讀，不用查詢表單）。"""
        text = str(text or '').strip()
        if is_bridge_id(text):
            bridges = [b for b in group_bridges(parse_history(self.fetcher.get(history_url(text))))
                       if not b.inventory_id or b.inventory_id == text]
            for bridge in bridges:
                bridge.inventory_id = bridge.inventory_id or text
                bridge.name = bridge.name or next((r.bridge for r in bridge.records if r.bridge), '') or text
            return bridges[:1]
        return group_bridges(parse_history(self.fetcher.search(text)))

    @staticmethod
    def needs_pick(bridges, text):
        """用 ID 查到一座就直接使用；橋名照舊（只有一座且同名才直接使用）。"""
        if is_bridge_id(text):
            return len(bridges) != 1
        return needs_choice(bridges, text)

    def run_batch(self, names, unattended=False):
        """多座橋依序掃描（不需逐座確認；橋名需完全相同，相似時詢問或略過）。每座的結果存成掃描檔，
        之後從「歷史紀錄」逐座開啟審查。單座失敗不影響其他座。回傳 {橋名: 結果}。"""
        if self.busy:
            return {}
        results, self.scan_gaps = {}, []
        self.stop_requested = False                        # 之前按過的「停止」不影響這次（排程時間到也走這裡）
        self.log(f"開始{'排程' if unattended else '多橋'}掃描（{len(names)} 座）：{batch_report.names_text(names)}")
        paused = False
        for number, name in enumerate(names, 1):
            if self.stop_requested:
                results[name] = '已停止'
                continue
            self.statusBar().showMessage(f'多橋掃描 {number}／{len(names)}：{name}')
            self.set_busy(True)
            try:
                bridge = self.find_bridge(name, unattended)
            except SessionExpiredError:
                self.pause_for_session_expired('batch_names', remaining=names[number - 1:], context=f'多橋掃描（剩餘 {len(names) - number + 1} 座）')
                paused = True
                break
            except (FetchError, PermissionError, ValueError) as error:
                self.log(f'多橋掃描：{name}：{error}')
                results[name] = f'失敗：{error}'
                continue
            finally:
                self.set_busy(False)
            if bridge is None:
                results[name] = '已取消'
                continue
            self.agency, self.place = bridge.agency or '', bridge.place or ''
            try:
                outcome = self.process_bridge(bridge, show=False)
            except SessionExpiredError:
                self.pause_for_session_expired('batch_names', remaining=names[number - 1:], context=f'多橋掃描（剩餘 {len(names) - number + 1} 座）')
                paused = True
                break
            results[name] = {'scanned': '已掃描', 'prebuilt': f'沒有{self.this_year()}年紀錄，前期已建檔',
                             'failed': '已停止' if self.stop_requested else '失敗（見紀錄）'}[outcome]
        if paused:
            return results
        summary = batch_report.brief(results)
        self.log(f'多橋掃描完成：{batch_report.log_text(results)}{batch_report.gaps_text(self.scan_gaps)}')
        self.statusBar().showMessage('多橋掃描完成', 8000)
        scanned = [n for n, v in results.items() if v == '已掃描']
        sessions = saved_sessions(self.scan_dir, self.review_dir)
        first = next((i for i in sessions if scanned and i['bridge'] == scanned[0]), None)
        if first is not None:
            self.resume(first['path'])                 # 先打開第一座，其他從歷史紀錄開啟
        self.summary.setText(f'多橋掃描完成：{summary}。從「歷史紀錄」點選橋名開始審查。')
        if not unattended:
            QMessageBox.information(self, '多橋掃描', '多橋掃描完成：' + batch_report.body(results) + batch_report.gaps_text(self.scan_gaps)
                                    + '\n\n第一座已開啟；其他從「歷史紀錄」點選開始審查。')
        return results

    def get_scheduled_bridges(self):
        """回傳目前排程掃描（模式 A 已加入清單＋模式 B 監看佇列）中的橋梁清單，供建立前期資料優先勾選。"""
        out, seen = [], set()
        for item in getattr(getattr(self, 'watch_queue', None), 'items', None) or ():
            key = (str(getattr(item, 'inventory_id', '') or '').strip(), str(getattr(item, 'name', '') or '').strip())
            if not any(key) or key in seen:
                continue
            seen.add(key)
            out.append({
                'sheet': getattr(item, 'sheet', '') or '',
                'township': display_township(getattr(item, 'sheet', '') or getattr(item, 'township', '') or ''),
                'serial': str(getattr(item, 'serial', '') or '').strip(),
                'name': str(getattr(item, 'name', '') or '').strip(),
                'inventory_id': str(getattr(item, 'inventory_id', '') or '').strip(),
                'spans': str(getattr(item, 'spans', '') or '').strip(),
                'source': '監看排程',
            })
        for e in getattr(self, '_schedule_mode_a_entries', None) or ():
            key = (str(e.get('inventory_id') or '').strip(), str(e.get('name') or '').strip())
            if not any(key) or key in seen:
                continue
            seen.add(key)
            out.append({
                'sheet': e.get('sheet', ''),
                'township': e.get('township') or display_township(e.get('sheet', '')),
                'serial': str(e.get('serial') or '').strip(),
                'name': str(e.get('name') or '').strip(),
                'inventory_id': str(e.get('inventory_id') or '').strip(),
                'spans': str(e.get('spans') or '').strip(),
                'source': '排程掃描',
            })
        return out

    def _read_bridge_catalog(self, use_cloud, client, local_path, force_refresh=False, parent=None):
        """讀取橋梁總表目錄；以彈窗進度條＋背景執行緒呼叫（Google 附 5 分鐘快取），避免畫面卡頓凍結。"""
        host = parent or self
        if not use_cloud:
            fname = Path(local_path).name if local_path else 'Excel 總表'
            return run_with_progress(
                host, '讀取橋梁總表', f'正在讀取本機總表「{fname}」…',
                load_list_bridges, local_path=local_path, google_client=None,
                detail='讀取各鄉鎮工作表與填報狀態，請稍候',
            )
        cache = self.__dict__.setdefault('_google_catalog_cache', {})
        url = getattr(client, 'url', '') or ''
        entry = cache.get(url)
        if not force_refresh and isinstance(entry, dict):
            age = (datetime.now() - entry['ts']).total_seconds()
            if age < 300:
                return entry['data']
        if hasattr(self, 'statusBar'):
            self.statusBar().showMessage('☁ 正在背景讀取 Google 試算表橋梁清單…')
        data = run_with_progress(
            host, '讀取 Google 試算表總表', '正在連線 Google 試算表讀取橋梁清單…',
            load_list_bridges, local_path=None, google_client=client,
            detail='第一次讀取約需數秒，完成後將自動快取 5 分鐘',
        )
        cache[url] = {'ts': datetime.now(), 'data': data}
        if hasattr(self, 'statusBar'):
            self.statusBar().showMessage(f"☁ 已載入 Google 試算表（共 {len(data.get('bridges') or [])} 座）", 4000)
        return data

    def run_batch_entries(self, entries, unattended=False):
        """依總表勾選清單（含橋名、鄉鎮工作表、二代系統ID）依序掃描；自動防同名誤判並開啟第一座掃描結果。"""
        if self.busy or not entries:
            return {}
        results, self.scan_gaps = {}, []
        labels = batch_report.unique_labels(
            [str(e.get('name') or e.get('inventory_id') or '').strip() for e in entries],
            [display_township(str(e.get('sheet') or '')) for e in entries])
        label_of = {id(e): label for e, label in zip(entries, labels)}       # 同名橋分開記，補掃後蓋掉同一座的結果
        scanned = []                                                         # 掃描成功的 (橋名, 二代系統ID)
        self.log(f"開始依總表掃描（{len(entries)} 座）：{batch_report.names_text(labels)}")
        self.stop_requested = False
        paused = False
        retry_entries = []
        with keep_open_bridge(self):
            def _pause(left):                              # 前面連線失敗的也留著，續跑時一起補掃
                nonlocal paused
                paused = True
                self.pause_for_session_expired('batch_entries', remaining=left, context=f'依總表掃描（剩餘 {len(left)} 座）')

            def _scan_one_pass(pass_entries, pass_tag=''):
                pass_failed = []
                for number, entry in enumerate(pass_entries, 1):
                    name = str(entry.get('name') or entry.get('inventory_id') or '').strip()
                    label = label_of[id(entry)]
                    inv = str(entry.get('inventory_id') or '').strip()
                    sheet, book = str(entry.get('sheet') or '').strip(), str(entry.get('book') or '')
                    self.list_sheet = sheet
                    self._sheet_book = (sheet, book) if sheet and book else None
                    if self.stop_requested:
                        results[label] = '已停止'
                        continue
                    self.statusBar().showMessage(f'依總表掃描{pass_tag} {number}／{len(pass_entries)}：{name}')
                    self.set_busy(True)
                    try:
                        bridge = self.find_bridge(name, unattended=unattended, inventory_id=inv, township=sheet)
                    except SessionExpiredError:
                        _pause(pass_failed + pass_entries[number - 1:])
                        break
                    except FetchError as error:
                        self.log(f'依總表掃描{pass_tag}：{name} 連線逾時／失敗：{error}')
                        results[label] = f'失敗：{error}'
                        pass_failed.append(entry)
                        continue
                    except (PermissionError, ValueError) as error:
                        self.log(f'依總表掃描{pass_tag}：{name}：{error}')
                        results[label] = f'失敗：{error}'
                        continue
                    finally:
                        self.set_busy(False)
                    if bridge is None:
                        results[label] = '已取消'
                        continue
                    self.agency, self.place = bridge.agency or '', bridge.place or ''
                    try:
                        outcome = self.process_bridge(bridge, show=False, sheet=sheet or None, book=book)
                    except SessionExpiredError:
                        _pause(pass_failed + pass_entries[number - 1:])
                        break
                    if outcome == 'failed' and self.stop_requested:
                        results[label] = '已停止'
                        continue
                    if outcome == 'failed':
                        pass_failed.append(entry)
                    elif outcome == 'scanned':
                        scanned.append((bridge.name or name, str(bridge.inventory_id or '')))
                    results[label] = {
                        'scanned': '已掃描',
                        'prebuilt': f'沒有{self.this_year()}年紀錄，前期已建檔',
                        'failed': '失敗（見紀錄）',
                    }[outcome]
                return pass_failed

            retry_entries = _scan_one_pass(entries)
            if retry_entries and not paused and not self.stop_requested:
                retry_names = [label_of[id(e)] for e in retry_entries]
                self.log(f'依總表掃描：有 {len(retry_entries)} 座連線逾時或失敗（{batch_report.names_text(retry_names)}），3 秒後自動進行尾段補掃…')
                if hasattr(self, 'fetcher') and hasattr(self.fetcher, 'pause'):
                    self.fetcher.pause(3000)
                retry_entries = _scan_one_pass(retry_entries, pass_tag='（自動重試）')
        if paused:
            return results
        halted = self.stop_requested
        if halted:                                         # 停止：還沒掃的也保留
            retry_entries = [e for e in entries if str(results.get(label_of[id(e)], '')).startswith(('已停止', '失敗'))]
        if retry_entries:
            self._schedule_mode_a_entries = list(retry_entries)
        summary = batch_report.brief(results)
        self.log(f'依總表掃描完成：{batch_report.log_text(results)}{batch_report.gaps_text(self.scan_gaps)}')
        self.statusBar().showMessage('依總表掃描完成', 8000)
        sessions = saved_sessions(self.scan_dir, self.review_dir)
        first = next((i for i in sessions if scanned and i['bridge'] == scanned[0][0]
                      and str(i.get('inventory_id') or scanned[0][1]) == scanned[0][1]), None)
        if first is not None:
            self.resume(first['path'])
        self.summary.setText(f'依總表掃描完成：{summary}。從「歷史紀錄」點選橋名開始審查。')
        theme.show_toast(self, f'✓ 依總表掃描完成（已掃描 {len(scanned)}/{len(entries)} 座）')
        if not unattended:
            msg_box = QMessageBox(self)
            msg_box.setIcon(QMessageBox.Icon.Warning if retry_entries else QMessageBox.Icon.Information)
            msg_box.setWindowTitle('依總表掃描完成')
            body = '依總表掃描完成：' + batch_report.body(results) + batch_report.gaps_text(self.scan_gaps)
            if retry_entries:
                body += f'\n\n⚠ {"已停止，還有" if halted else "經自動補掃後仍有"} {len(retry_entries)} 座未完成（已自動保留於模式 A 清單，免重新挑橋）。'
            elif first is not None:
                body += '\n\n第一座已自動開啟；其餘可從「歷史紀錄」點選開始核對。'
            msg_box.setText(body)
            retry_btn = msg_box.addButton(f'🔄 {"繼續掃描剩下" if halted else "僅重掃失敗"}的 {len(retry_entries)} 座', QMessageBox.ButtonRole.AcceptRole) if retry_entries else None
            msg_box.addButton('關閉', QMessageBox.ButtonRole.RejectRole)
            msg_box.exec()
            if retry_btn is not None and msg_box.clickedButton() is retry_btn:
                return self.run_batch_entries(list(retry_entries), unattended=False)
        return results

    def set_schedule(self, names, when, keep_alive=True):
        """加入一筆排程（累加）：今天的時間已過則為明天；同一時間的排程合併橋名（不重複）。回傳是否加入。"""
        names = [n for n in dict.fromkeys(names) if n]
        if not names:
            return False
        now = QDateTime.currentDateTime()
        target = QDateTime(now.date(), when)
        if target <= now:
            target = target.addDays(1)
        same = next((job for job in self.schedules if job['at'] == target), None)
        if same is not None:
            same['names'] = list(dict.fromkeys(same['names'] + names))
        else:
            self.schedules.append({'at': target, 'names': names})
            self.schedules.sort(key=lambda job: job['at'].toMSecsSinceEpoch())
        self.schedule_alive = keep_alive
        self.last_alive = now
        self.schedule_timer.start(30 * 1000)
        self.update_schedule_label()
        self.log(f"加入排程：{target.toString('MM/dd HH:mm')} 掃描 {'、'.join(names)}")
        return True

    def pause_for_session_expired(self, kind, remaining=None, context=''):
        """批次或監看中途偵測到 BMS2 登入逾時：立刻暫停不將剩餘橋梁標記為失敗，保留續跑清單並自動載入登入頁。"""
        old, remaining = getattr(self, '_paused_session', None) or {}, list(remaining or [])
        watch = kind == 'watch' or bool(old.get('watch'))
        if old.get('remaining'):                           # 還有上次沒做完的：一起留著，不可以被這次蓋掉
            context = context if remaining else old['context']
            if kind == old['kind']:
                remaining = old['remaining'] + [r for r in remaining if r not in old['remaining']]
            elif kind == 'watch':
                kind, remaining = old['kind'], old['remaining']
            else:                                          # 一邊是總表勾選的橋、一邊是橋名：統一成總表格式
                kind, remaining = 'batch_entries', [r if isinstance(r, dict) else {'name': r} for r in old['remaining'] + remaining]
        self._paused_session = {'kind': kind, 'remaining': remaining, 'context': context, 'watch': watch}
        if watch:
            self.watch_queue.enabled = False
        self.log(f'⚠ BMS2 網站登入已逾時，已暫停{context or "批次作業"}（保留未完成項目，請重新登入後按「繼續剩餘排程」）')
        if hasattr(self, 'show_site'):
            self.show_site(True)
        if hasattr(self, 'view'):
            self.view.open(LOGIN_URL)
        self.run_schedule_now_btn.setText('▶ 重新登入後繼續剩餘排程')
        self.run_schedule_now_btn.setVisible(True)
        self.schedule_label.setText(f'⚠ 網站已登出，已暫停{context or "排程"}（請在左側重新登入後按右側繼續）')
        self.statusBar().showMessage('⚠ BMS2 網站已登出：已暫停排程並開啟登入頁，登入後請按右側「繼續剩餘排程」', 15000)
        theme.show_toast(self, '⚠ BMS2 登入逾時：已暫停排程，請重新登入後按右下繼續', kind='warn', ms=5000)

    def update_schedule_label(self):
        paused = getattr(self, '_paused_session', None)
        watch_pending = self.watch_queue.pending_items()
        has_active = bool(self.schedules or (self.watch_queue.enabled and watch_pending))
        if paused:
            self.run_schedule_now_btn.setText('▶ 重新登入後繼續剩餘排程')
            self.run_schedule_now_btn.setVisible(True)
            self.schedule_label.setText(f"⚠ 網站已登出，已暫停{paused.get('context') or '排程'}（重新登入後按右側繼續）")
            return
        self.run_schedule_now_btn.setText('▶ 立即掃描剩餘排程')
        self.run_schedule_now_btn.setVisible(bool(self.schedules or watch_pending))
        if not has_active and not self.watch_queue.items:
            self.schedule_timer.stop()
            self.schedule_label.setText('')
            return
        parts = []
        if self.watch_queue.items:
            st = self.watch_queue.start_time.strftime('%H:%M')
            et = self.watch_queue.end_time.strftime('%H:%M')
            parts.append(f"監看 {st}～{et}（{self.watch_queue.status_summary()}）")
        if self.schedules:
            parts.extend(f"{job['at'].toString('MM/dd HH:mm')} {'、'.join(job['names'])}" for job in self.schedules)
        if not has_active:
            self.schedule_timer.stop()
        self.schedule_label.setText('排程：' + '；'.join(parts) + ('（保持登入中）' if has_active and self.schedule_alive else ''))

    @property
    def schedule_names(self):
        """所有排程中的橋名（依時間先後）。"""
        return [name for job in self.schedules for name in job['names']]

    def cancel_schedule(self):
        self._paused_session = None
        self.schedules = []
        self.watch_queue.clear()
        self.watch_queue.enabled = False
        self.update_schedule_label()
        self.log('已取消全部排程與監看掃描')

    def run_remaining_schedule_now(self):
        """提早收工、手動觸發，或 BMS2 登入逾時暫停後重新登入續跑剩餘排程。"""
        if self.busy:
            QMessageBox.information(self, '立即掃描剩餘排程', '程式目前正在執行其他工作，請稍候再試。')
            return
        self.stop_requested = False                          # 先前按過的停止不影響這次；這次執行中再按才算
        paused = getattr(self, '_paused_session', None)
        if paused:
            self._paused_session = None
            kind = paused.get('kind')
            remaining = paused.get('remaining') or []
            if paused.get('watch'):
                self.watch_queue.enabled = True
                if not self.schedule_timer.isActive():
                    self.schedule_timer.start(30 * 1000)
            self.update_schedule_label()
            if kind == 'batch_entries' and remaining:
                self.run_batch_entries(remaining, unattended=False)
                return
            if kind == 'batch_names' and remaining:
                self.run_batch(remaining, unattended=True)
                return
            if kind == 'watch':
                self.run_watch_pass(force_immediate=False)
                self.update_schedule_label()
                return
        if self.schedules:
            names = list(dict.fromkeys(name for job in self.schedules for name in job['names']))
            self.schedules = []
            self.update_schedule_label()
            self.run_batch(names, unattended=True)
        if self.watch_queue.pending_items() and not getattr(self, '_paused_session', None) and not self.stop_requested:
            self.run_watch_pass(force_immediate=True)
        self.update_schedule_label()

    def run_watch_pass(self, force_immediate=False):
        with keep_open_bridge(self):
            return self._run_watch_pass(force_immediate)

    def _run_watch_pass(self, force_immediate):
        """執行一輪監看掃描：輕量探測本期是否上傳與筆數穩定，達標即自動掃描並可同步總表。"""
        pending = self.watch_queue.pending_items()
        if not pending or self.busy:
            return {}
        now = datetime.now()
        self.watch_queue.last_check = now
        results = {}
        self.stop_requested = False
        year = self.this_year()
        for item in pending:
            if self.stop_requested:
                break
            label = item.name or item.inventory_id
            self.statusBar().showMessage(f'監看掃描檢查：{label}')
            self.set_busy(True)
            try:
                bridge = self.find_bridge(item.name or item.inventory_id, unattended=True,
                                          inventory_id=item.inventory_id, township=item.sheet)
                history = parse_history(self.fetcher.get(history_url(bridge.inventory_id))) or bridge.records
                latest = history[0] if history else None
                has_current = bool(latest and latest.date[:4] >= year and latest.edit_url)
                html, fp, deru_rows, defect_count = '', '', None, 0
                if has_current:
                    html = self.fetcher.get(latest.edit_url)
                    page = parse_inspection(html)
                    fp, deru_rows, defect_count = page_fingerprint(page)
                should_scan = self.watch_queue.evaluate_probe(
                    item, has_current, defect_count=defect_count, now=datetime.now(),
                    force_immediate=force_immediate, fingerprint=fp, deru_rows=deru_rows)
            except SessionExpiredError:
                self.pause_for_session_expired('watch', context='監看自動輪詢')
                break
            except BridgeChoice as error:
                self.watch_queue.mark_ambiguous(item, str(error))
                self.log(f'監看掃描需人工確認：{label}：{error}')
                continue
            except FetchError as error:
                will_retry = self.watch_queue.mark_timeout(item, str(error))
                self.log(f'監看掃描{"逾時（下輪自動重試）" if will_retry else "連續逾時已暫停"}：{label}：{error}')
                continue
            except (PermissionError, ValueError) as error:
                self.watch_queue.mark_failed(item, str(error))
                self.log(f'監看掃描失敗：{label}：{error}')
                continue
            finally:
                self.set_busy(False)

            if not should_scan:
                self.log(f'監看掃描：{item.display}')
                self.update_schedule_label()
                continue

            self.agency, self.place = bridge.agency or '', bridge.place or ''
            try:
                self.list_sheet = item.sheet or self.sheet_of(bridge)
                self._sheet_book = (item.sheet, item.book) if item.sheet and item.book else None
                ok = self.run_pipeline(html, show=False)
            except SessionExpiredError:
                self.watch_queue.mark_waiting(item, '登入逾時沒有掃完，重新登入後再掃描')
                self.pause_for_session_expired('watch', context='監看自動輪詢')
                break
            if ok:
                self.watch_queue.mark_done(item, now=datetime.now(), fingerprint=fp)
                results[bridge.name] = '已掃描'
                self.log(f'監看掃描完成：{bridge.name}（ID {bridge.inventory_id}）')
            elif self.stop_requested:
                self.watch_queue.mark_waiting(item, '已停止，下一輪再掃描')
                results[bridge.name] = '已停止'
            else:
                will_retry = self.watch_queue.mark_timeout(item, '掃描中斷或逾時（見紀錄）')
                results[bridge.name] = '逾時待自動重試' if will_retry else '失敗（見紀錄）'
            self.update_schedule_label()

        self.update_schedule_label()
        return results

    def check_watch_drift(self):
        """掃後二次覆核：針對已掃完的監看橋梁輕量比對最新主頁指紋，若網站端又有新上傳則標記 STATUS_DRIFT。"""
        done_items = [i for i in self.watch_queue.items if i.status == STATUS_DONE and i.scanned_fingerprint]
        if not done_items or self.busy:
            return []
        changed = []
        year = self.this_year()
        for item in done_items:
            label = item.name or item.inventory_id
            self.statusBar().showMessage(f'檢查網站新上傳：{label}')
            self.set_busy(True)
            try:
                bridge = self.find_bridge(label, unattended=True, inventory_id=item.inventory_id, township=item.sheet)
                history = parse_history(self.fetcher.get(history_url(bridge.inventory_id))) or bridge.records
                latest = history[0] if history else None
                if latest and latest.date[:4] >= year and latest.edit_url:
                    page = parse_inspection(self.fetcher.get(latest.edit_url))
                    fp, _deru_rows, defect_count = page_fingerprint(page)
                    if self.watch_queue.check_drift(item, fp, defect_count=defect_count):
                        changed.append(item.name or item.inventory_id)
                        self.log(f'監看覆核：{item.display}')
            except (FetchError, PermissionError, ValueError) as error:
                self.log(f'檢查網站新上傳失敗（{label}）：{error}')
            finally:
                self.set_busy(False)
        self.update_schedule_label()
        if changed:
            theme.show_toast(self, f'⚠ 偵測到 {len(changed)} 座橋網站有新上傳，可按「立即掃描剩餘排程」重掃', kind='warn', ms=4000)
        else:
            theme.show_toast(self, '✓ 所有已掃橋梁與網站最新資料一致，無新增上傳', kind='info')
        return changed

    def schedule_tick(self):
        """每 30 秒檢查：單次定時排程、監看時段輪詢，以及等待期間每 30 分鐘保持登入。"""
        has_timed = bool(self.schedules)
        has_watch = self.watch_queue.enabled and bool(self.watch_queue.pending_items())
        if not has_timed and not has_watch:
            return
        now = QDateTime.currentDateTime()
        due = [job for job in self.schedules if job['at'] <= now]
        if due:
            if self.busy:
                return                                   # 正在處理別的事：等下一次檢查
            self.schedules = [job for job in self.schedules if job['at'] > now]
            self.update_schedule_label()
            names = list(dict.fromkeys(name for job in due for name in job['names']))
            self.run_batch(names, unattended=True)   # 取消掃描後自動同步總表（未核對的資料易誤會）
            return
        if has_watch and self.watch_queue.is_due(datetime.now()) and not self.busy:
            self.run_watch_pass(force_immediate=False)
            return
        if self.schedule_alive and self.last_alive and self.last_alive.secsTo(now) >= KEEP_ALIVE_SECONDS and not self.busy:
            self.keep_alive()

    def keep_alive(self):
        """讀一次網站（定期檢測查詢頁，唯讀）重設網站的閒置計時；發現已被登出就立即暫停排程並提示。"""
        self.last_alive = QDateTime.currentDateTime()
        try:
            self.fetcher.get(SEARCH_URL)
        except SessionExpiredError:
            self.pause_for_session_expired('watch', context='監看自動輪詢')
            return False
        except (FetchError, PermissionError) as error:
            self.log(f'保持登入：讀取網站失敗：{error}')
            return False
        if '/public/public/login' in self.fetcher.page.url().toString():
            self.pause_for_session_expired('watch', context='監看自動輪詢')
            return False
        self.log('保持登入：已讀取網站')
        return True

    def prescan_priors(self, names):
        """排程加入橋梁後先掃描前期建檔（不等排程時間）：時間到只需掃描本期；沒有本期紀錄則只存前期。
        回傳 {橋名: 結果}。"""
        if self.busy:
            self.log('排程：程式正在處理其他工作，前期改在排程時間一併掃描')
            return {}
        results = {}
        self.stop_requested = False
        for name in names:
            if self.stop_requested:
                break
            self.statusBar().showMessage(f'排程：先掃描前期 {name}')
            self.set_busy(True)
            try:
                bridge = self.find_bridge(name, unattended=True)
                with keep_open_bridge(self):               # 前期存到這座橋的鄉鎮，不是目前開著的那座
                    item = next((i for i in self.watch_queue.items if name in (i.inventory_id, i.name)), None)
                    self.list_sheet = item.sheet if item is not None and item.sheet else self.sheet_of(bridge)
                    self._sheet_book = (item.sheet, item.book) if item is not None and item.sheet and item.book else None
                    results[name] = self.prescan_prior(bridge)
            except (FetchError, PermissionError, ValueError) as error:
                results[name] = f'失敗：{error}'
            except Stopped as error:
                results[name] = str(error)
            finally:
                self.set_busy(False)
            self.log(f'排程前期建檔：{name}：{results[name]}')
        self.statusBar().showMessage('排程：前期建檔完成，等待排程時間', 8000)
        return results

    def prescan_prior(self, bridge):
        """一座橋的前期：最新一期是本年度 → 前一期；不是 → 最新一期（本期尚未建立）。已建檔過不重掃。"""
        history = parse_history(self.fetcher.get(history_url(bridge.inventory_id))) or bridge.records
        if not history:
            raise ValueError('查無歷史定期檢測紀錄')
        latest, picked = history[0], self.chosen_prior(bridge.inventory_id, history)
        if picked is not None:
            record = picked
        elif latest.date[:4] >= self.this_year():
            record = previous_inspection(history, latest.inspect_id, latest.date)
            if record is None:
                return '第一次檢測（沒有前期），本期掃描時依 Excel 規則修正'
        else:
            record = latest
        try:
            return self.cached_scan(record, bridge.name, inventory=bridge.inventory_id)[1]
        except RebuiltBridge as error:
            return f'{error}，本期掃描時依 Excel 規則修正'
