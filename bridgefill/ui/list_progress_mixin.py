"""工作進度資料：本機／雲端總表進度計算、掃描網站檢測日期並寫回總表末欄。

（由 bridge_list_mixin.py 拆出；BridgeListMixin 繼承本類別，方法名稱與用法不變。）
"""
from datetime import datetime
from pathlib import Path
from PySide6.QtWidgets import QMessageBox
from ..core.errors import FILE_ERRORS, READ_ERRORS
from ..core import bridge_list, fill_done, paper_records, progress_tracker
from ..core.google_sync import GoogleSyncError
from ..core.local_files import BACKUP_DIR
from ..core.dashboard_metrics import compute_dashboard_metrics
from ..core.list_loader import load_list_bridges
from ..core.storage import safe_segment
from . import theme
from .progress_ui import BusyProgressDialog, run_with_progress
from .fetcher import SessionExpiredError
from .ui_constants import run_bg


class ListProgressMixin:
    def _metrics_to_legacy_stats(self, metrics: progress_tracker.DashboardMetrics, updated_at: str = '') -> dict:
        """將 DashboardMetrics 轉為向下相容之 stats dict（供狀態列文字與既有呼叫端使用）。"""
        return {
            'total': metrics.total,
            'active_total': metrics.active_total,
            'done': metrics.filled_bridges,
            'done_program': metrics.filled_program,
            'done_manual': metrics.filled_manual,
            'inspected': metrics.inspected_bridges,
            'backlog': metrics.backlog_bridges,
            'exempt': metrics.exempt,
            'with_path': metrics.with_path,
            'by_sheet': [
                {
                    'sheet': s['sheet'],
                    'total': s['total'],
                    'active_total': s['active_total'],
                    'done': s['filled'],
                    'done_program': s['filled_program'],
                    'done_manual': s['filled_manual'],
                    'inspected': s['inspected'],
                    'backlog': s['backlog'],
                    'exempt': s['exempt'],
                    'with_path': s['with_path'],
                }
                for s in metrics.by_sheet
            ],
            'at': updated_at,
            '_metrics': metrics,
            '_ts': datetime.now(),
        }

    def render_progress_thermometer(self, stats_or_metrics, *, source_label: str = ''):
        """將 DashboardMetrics（或相容之 stats dict）渲染至「工作進度」共用介面。"""
        dash = getattr(self, 'progress_dashboard', None)
        if dash is None:
            return
        if hasattr(dash, 'new_bridge_bar'):
            dash.new_bridge_bar.refresh()                # 每次重算進度都比對總表有沒有新橋
        if isinstance(stats_or_metrics, progress_tracker.DashboardMetrics):
            dash.render_metrics(stats_or_metrics, source_label=source_label)
            return
        if isinstance(stats_or_metrics, dict):
            metrics = stats_or_metrics.get('_metrics')
            ts = str(stats_or_metrics.get('at') or '')
            if isinstance(metrics, progress_tracker.DashboardMetrics):
                dash.render_metrics(metrics, source_label=source_label, updated_at=ts)
                return
            # 向下相容純 stats dict（例：舊單元測試或精簡統計）
            total = int(stats_or_metrics.get('total', 0) or 0)
            if total <= 0:
                dash.render_metrics(None, source_label=source_label)
                return
            ex = int(stats_or_metrics.get('exempt', 0) or 0)
            act = int(stats_or_metrics.get('active_total') if stats_or_metrics.get('active_total') is not None else max(total - ex, 0))
            done = int(stats_or_metrics.get('done', 0) or 0)
            man = int(stats_or_metrics.get('done_manual', 0) or 0)
            prog = int(stats_or_metrics.get('done_program') if stats_or_metrics.get('done_program') is not None else max(done - man, 0))
            insp = int(stats_or_metrics.get('inspected', done) or done)
            wp = int(stats_or_metrics.get('with_path', 0) or 0)
            by_s = []
            for s in stats_or_metrics.get('by_sheet') or []:
                if not isinstance(s, dict):
                    continue
                st = int(s.get('total', 0) or 0)
                sex = int(s.get('exempt', 0) or 0)
                sa = int(s.get('active_total') if s.get('active_total') is not None else max(st - sex, 0))
                sd = int(s.get('done', 0) or 0)
                sm = int(s.get('done_manual', 0) or 0)
                sp = int(s.get('done_program') if s.get('done_program') is not None else max(sd - sm, 0))
                si = int(s.get('inspected', sd) or sd)
                by_s.append({
                    'sheet': str(s.get('sheet') or ''),
                    'total': st, 'active_total': sa, 'exempt': sex,
                    'inspected': si, 'inspected_spans': si,
                    'filled': sd, 'filled_program': sp, 'filled_manual': sm, 'filled_spans': sd,
                    'backlog': max(si - sd, 0), 'total_spans': sa, 'with_path': int(s.get('with_path', 0) or 0),
                })
            compat = progress_tracker.DashboardMetrics(
                total=total, active_total=act, exempt=ex,
                inspected_bridges=insp, filled_bridges=done,
                filled_program=prog, filled_manual=man,
                backlog_bridges=max(insp - done, 0), remaining_bridges=max(act - insp, 0),
                with_path=wp, total_spans=act, inspected_spans=insp, filled_spans=done,
                remaining_spans=max(act - insp, 0), by_sheet=by_s,
            )
            dash.render_metrics(compat, source_label=source_label, updated_at=ts)
            return
        dash.render_metrics(None, source_label=source_label)

    def _compute_local_excel_stats(self, path: Path) -> dict:
        """從本機橋梁總表 Excel＋user_data\\schedule\\ 快取計算完整工作進度統計。"""
        catalog = load_list_bridges(local_path=path)
        cache = progress_tracker.load_schedule_cache(self._active_schedule_dir(), path.stem)
        fill_done.save_index(self._active_schedule_dir(), path.stem, catalog.get('bridges') or [], cache)   # 歷史紀錄標示已填寫用
        schema = self.active_sheet_schema() if hasattr(self, 'active_sheet_schema') else None
        metrics = compute_dashboard_metrics(catalog.get('bridges') or [], cache, schema=schema)
        return self._metrics_to_legacy_stats(metrics, updated_at=datetime.now().strftime('%H:%M'))

    def _format_cloud_status_text(self, client):
        """組合 Google 試算表狀態與快取的全案完成進度摘要（含同事手填與免檢／已拆除分類）。"""
        cache = self.__dict__.get('_cloud_stats_cache') or {}
        entry = cache.get(getattr(client, 'url', '')) if client else None
        if isinstance(entry, dict) and entry.get('total', 0) > 0:
            total = int(entry['total'])
            exempt = int(entry.get('exempt', 0))
            active_total = int(entry.get('active_total') if entry.get('active_total') is not None else max(total - exempt, 0))
            done = int(entry.get('done', 0))
            done_manual = int(entry.get('done_manual', 0))
            done_program = int(entry.get('done_program') if entry.get('done_program') is not None else max(done - done_manual, 0))
            wpath = int(entry.get('with_path', 0))
            denom = active_total or total
            pct = (done / denom * 100.0) if denom else 0.0
            ts = entry.get('at', '')
            by_sheet = entry.get('by_sheet') or []
            tip_lines = []
            for s in by_sheet:
                s_tot = int(s.get('total', 0))
                s_ex = int(s.get('exempt', 0))
                s_act = int(s.get('active_total') if s.get('active_total') is not None else max(s_tot - s_ex, 0))
                s_done = int(s.get('done', 0))
                s_man = int(s.get('done_manual', 0))
                s_prog = int(s.get('done_program') if s.get('done_program') is not None else max(s_done - s_man, 0))
                s_path = int(s.get('with_path', 0))
                if s_man > 0 or s_ex > 0:
                    extra = f'程式 {s_prog}＋手動填寫 {s_man}' + (f'，免檢 {s_ex}' if s_ex else '') + f'，下橋路徑 {s_path}'
                    tip_lines.append(f"{s['sheet']}：已完成 {s_done}／{s_act} 座（{extra}）")
                else:
                    tip_lines.append(f"{s['sheet']}：已完成 {s_done}／{s_tot} 座（已填下橋路徑 {s_path} 座）")
            tip = '\n'.join(tip_lines)
            if tip and hasattr(self, 'list_status'):
                self.list_status.setToolTip(tip)
            detail = f'；程式 {done_program}＋手動填寫 {done_manual}' if done_manual > 0 else ''
            ex_part = f'｜免檢／異動 {exempt} 座' if exempt > 0 else ''
            return (f'☁ 檢測進度：已完成 {done}／{denom} 座（{pct:.1f}%{detail}）{ex_part}｜已填下橋路徑 {wpath} 座'
                    + (f'（更新於 {ts}）' if ts else ''))
        return '☁ 多人共用模式：直接更新 Google 試算表單列，不鎖檔、不破壞版型；按「檢測進度計算」可繪製總體與各鄉鎮進度表。'

    def refresh_cloud_progress(self, force=False):
        """計算目前總表（Google 試算表或本機 Excel）的總體與各鄉鎮檢測進度並更新工作進度（Google 附 5 分鐘快取）。"""
        if not self.list_is_google():
            path = self.list_path()
            if not path or not path.is_file():
                if force:
                    QMessageBox.information(self, '檢測進度計算', '請先選擇本機 Excel 總表檔。')
                return None
            if hasattr(self, 'cloud_stats_banner'):
                self.cloud_stats_banner.start(f'正在計算本機總表「{path.name}」各鄉鎮檢測進度…')
            try:
                stats = run_bg(self._compute_local_excel_stats, path)
            except FILE_ERRORS as error:
                self.log(f'本機總表檢測進度計算失敗：{error}')
                if force:
                    QMessageBox.warning(self, '檢測進度計算', f'無法計算本機總表進度：\n{error}')
                return None
            finally:
                if hasattr(self, 'cloud_stats_banner'):
                    self.cloud_stats_banner.finish()
            saved = dict(stats, at=datetime.now().strftime('%H:%M'), _ts=datetime.now())
            self.__dict__.setdefault('_local_stats_cache', {})[str(path)] = saved
            self.render_progress_thermometer(saved, source_label=path.stem)
            if force:
                denom = int(saved.get('active_total') or saved.get('total') or 0)
                done = int(saved.get('done', 0))
                pct = (done / denom * 100.0) if denom else 0.0
                theme.show_toast(self, f'📊 檢測進度：{done}／{denom} 座（{pct:.1f}%）', kind='info')
            return saved

        client = self.google_client()
        if client is None:
            return None
        cache = self.__dict__.setdefault('_cloud_stats_cache', {})
        entry = cache.get(client.url)
        if not force and isinstance(entry, dict) and entry.get('_ts') and (datetime.now() - entry['_ts']).total_seconds() < 300:
            if hasattr(self, 'list_status'):
                self.list_status.setText(self._format_cloud_status_text(client))
            self.render_progress_thermometer(entry, source_label=self.google_active())
            return entry
        if hasattr(self, 'list_status'):
            self.list_status.setText('☁ 正在背景讀取 Google 試算表並計算工作進度…')
        if hasattr(self, 'cloud_stats_banner'):
            self.cloud_stats_banner.start('☁ 正在讀取 Google 試算表並計算工作進度…')
        book_name = self._active_book_name()
        sched_dir = self._active_schedule_dir()
        schema = self.active_sheet_schema() if hasattr(self, 'active_sheet_schema') else None
        try:
            def _load_cloud_dashboard():
                catalog = load_list_bridges(google_client=client)
                bridges = catalog.get('bridges') or []
                if bridges:
                    scache = progress_tracker.load_schedule_cache(sched_dir, book_name)
                    fill_done.save_index(sched_dir, book_name, bridges, scache)        # 歷史紀錄標示已填寫用
                    metrics = compute_dashboard_metrics(bridges, scache, schema=schema)
                    return self._metrics_to_legacy_stats(metrics, updated_at=datetime.now().strftime('%H:%M'))
                raw_stats = client.get_stats()
                return dict(raw_stats, at=datetime.now().strftime('%H:%M'), _ts=datetime.now())

            saved = run_bg(_load_cloud_dashboard)
        except GoogleSyncError as error:
            self.log(f'Google 試算表進度查詢失敗：{error}')
            dash = getattr(self, 'progress_dashboard', None)
            if dash is not None and hasattr(dash, 'show_scan_feedback'):
                dash.show_scan_feedback(f'⚠ Google 試算表進度查詢失敗：{error}', kind='error')
            if force:
                QMessageBox.warning(self, '檢測進度計算', f'無法取得雲端進度：\n{error}')
            return None
        finally:
            if hasattr(self, 'cloud_stats_banner'):
                self.cloud_stats_banner.finish()
        cache[client.url] = saved
        if hasattr(self, 'list_status'):
            self.list_status.setText(self._format_cloud_status_text(client))
        self.render_progress_thermometer(saved, source_label=self.google_active())
        if force:
            total = int(saved.get('total', 0))
            exempt = int(saved.get('exempt', 0))
            denom = int(saved.get('active_total') if saved.get('active_total') is not None else max(total - exempt, 0)) or total
            done = int(saved.get('done', 0))
            insp = int(saved.get('inspected', done))
            done_manual = int(saved.get('done_manual', 0))
            pct = (done / denom * 100.0) if denom else 0.0
            insp_pct = (insp / denom * 100.0) if denom else 0.0
            manual_note = f'（含手動填寫 {done_manual} 座）' if done_manual > 0 else ''
            theme.show_toast(
                self,
                f'☁ 外業檢測 {insp}/{denom}（{insp_pct:.1f}%）｜系統填寫 {done}/{denom}（{pct:.1f}%）{manual_note}',
                kind='info',
            )
        return saved

    def save_paper_records(self, book_name, found, bridges, end_date, full_dates, complete=True,
                           start_date='', government=''):
        """掃描結果另存一份含檢測人員的紀錄到 workspace\\paper（依縣市政府分資料夾），供工作月報使用。回傳是否順利。"""
        try:
            path = paper_records.save_scan(
                self.monthly_page.folders['paper'], book_name, found, bridges, scanned_to=end_date if complete else '',
                replace_from=min(full_dates) if full_dates and complete else '',
                scanned_from=start_date, government=government)
        except FILE_ERRORS as error:
            self.log(f'[進度掃描] 檢測紀錄（工作月報用）沒有存成：{error}')
            return False
        if path:
            self.log(f'[進度掃描] 檢測紀錄（含檢測人員）已存到 workspace\\paper\\{path.parent.name}\\{path.name}')
        return True

    def scan_site_inspect_dates(self, full_rescan: bool = False, *, paper_job=None):
        """從 BMS2 定期檢測進階查詢依日期區間增量掃描各橋檢測完成日期，寫入 user_data\\schedule\\ 與總表動態末欄。
        paper_job（工作月報）：同一次掃描另外補齊該縣市其他總表的檢測人員紀錄。"""
        dash = getattr(self, 'progress_dashboard', None)
        if dash is not None and hasattr(dash, 'clear_scan_feedback'):
            dash.clear_scan_feedback()

        def _notify_err(title: str, msg: str, *, kind: str = 'error', log_prefix: str = '[進度掃描錯誤]'):
            self.log(f'{log_prefix} {msg}')
            if dash is not None and hasattr(dash, 'show_scan_feedback'):
                dash.show_scan_feedback(f'⚠ {title}：{msg}', kind=kind)
            QMessageBox.warning(self, title, msg)

        if getattr(self, 'busy', False):
            QMessageBox.information(self, '掃描網站檢測日期', '目前有其他掃描或回填作業正在執行中，請稍候再試。')
            return
        is_cloud = self.list_is_google()
        client = self.google_client() if is_cloud else None
        local_path = self.list_path() if not is_cloud else None
        if is_cloud and client is None:
            _notify_err('掃描網站檢測日期', '請先設定並選擇目標 Google 試算表連線。', kind='warn')
            return
        if not is_cloud and (local_path is None or not local_path.is_file()):
            _notify_err('掃描網站檢測日期', '請先選擇本機 Excel 橋梁總表檔。', kind='warn')
            return
        fetcher = getattr(self, 'fetcher', None)
        if fetcher is None or not hasattr(fetcher, 'search_by_date_range'):
            _notify_err('掃描網站檢測日期', '內嵌網站讀取器尚未就緒，請先確認已開啟並登入 BMS2 網站。', kind='warn')
            return

        book_name = self._active_book_name()
        sched_dir = self._active_schedule_dir()

        # 1. 讀取目前總表橋梁目錄（Google 僅需 1 次呼叫，離線比對大幅省網路）
        try:
            catalog = run_with_progress(
                self,
                '讀取橋梁總表目錄',
                f'正在讀取「{book_name}」橋梁清單以建立比對索引…',
                lambda: load_list_bridges(local_path=local_path, google_client=client),
            )
        except FILE_ERRORS as err:
            _notify_err('讀取總表失敗', str(err))
            return

        bridges = catalog.get('bridges') or []
        if not bridges:
            _notify_err('掃描網站檢測日期', '總表中沒有可比對的橋梁資料列。', kind='warn')
            return

        try:
            cache = progress_tracker.load_schedule_cache(sched_dir, book_name, for_update=True)
        except OSError as err:
            _notify_err('掃描網站檢測日期', f'檢測日期紀錄檔目前讀不到（可能被其他程式使用中），為避免蓋掉舊紀錄先不掃描，請稍後再試：\n{err}')
            return
        start_date, end_date = progress_tracker.next_scan_window(
            cache, full_rescan=bool(full_rescan), work_year=self.this_year() if hasattr(self, 'this_year') else None)
        is_initial_scan = bool(full_rescan or not str(cache.get('last_scan_date') or '').strip())
        index = progress_tracker.build_bridge_index(bridges)
        others = {}                                      # 工作月報採用的其他總表：{名稱: (橋梁清單, 索引, 找到的紀錄)}
        if paper_job is not None:
            start_date = min(start_date, paper_job.since or start_date)
            others = {name: (rows, progress_tracker.build_bridge_index(rows), [])
                      for name, rows in paper_job.bridges.items() if rows and name != safe_segment(book_name)}
            missing = [name for name, rows in paper_job.bridges.items() if not rows and name != safe_segment(book_name)]
            if missing:
                self.log('[進度掃描] 這些總表還沒有橋梁清單，請先在「工作進度」選用並計算一次檢測進度：' + '、'.join(missing))

        if dash is not None and hasattr(dash, 'open_log'):
            dash.open_log()                              # 掃描中展開紀錄，順利完成後自動收回
        self.set_busy(True)
        self.stop_requested = False
        mode_note = '完整掃描並自動偵測開工第一天' if is_initial_scan else '增量掃描'
        self.log(
            f'[進度掃描] 開始掃描「{book_name}」網站檢測日期：{start_date} ～ {end_date}（{mode_note}，總表共 {len(bridges)} 座）'
        )
        dlg = BusyProgressDialog(
            self,
            '掃描網站檢測完成日期',
            f'查詢區間：{start_date} ～ {end_date}（{mode_note}）',
            total=0,
            detail='正在開啟 BMS2 定期檢測進階查詢頁並送出日期區間…',
            on_cancel=self.stop,
        )
        dlg.start()
        if hasattr(self, 'cloud_stats_banner'):
            self.cloud_stats_banner.start(f'正在掃描 BMS2 檢測日期（{start_date} ～ {end_date}）…')

        matched_by_key: dict[str, dict] = {}
        paper_found, paper_dates = [], []                # 另存含檢測人員的檢測紀錄（工作月報用）
        state = {'empty_streak': 0, 'matched_any': False, 'earliest_hit': '', 'early_stopped_first_day': False}

        def _on_page(page_num, total_pages, records, _info):
            page_hits, _unmatched = progress_tracker.match_search_records_to_bridges(records, index)
            paper_found.extend(paper_records.collect(records, index))
            other_hits = 0
            for _rows, other_index, found in others.values():
                hits = paper_records.collect(records, other_index)
                other_hits += len(hits)
                found.extend(hits)
            if page_hits or other_hits:
                state['matched_any'] = True
                state['empty_streak'] = 0
                for k, item in page_hits.items():
                    prev = matched_by_key.get(k)
                    if prev is None or str(item.get('inspect_date', '')) > str(prev.get('inspect_date', '')):
                        matched_by_key[k] = item
                    d_txt = str(item.get('inspect_date') or '')
                    if d_txt and (not state['earliest_hit'] or d_txt < state['earliest_hit']):
                        state['earliest_hit'] = d_txt
            elif state['matched_any']:
                state['empty_streak'] += 1

            hit_note = f'累計命中本總表 {len(matched_by_key)} 座' + (
                f'（最早檢測日 {state["earliest_hit"]}）' if state['earliest_hit'] else ''
            )
            eff_total = max(int(total_pages or 1), int(page_num))
            step_msg = f'正在讀取第 {page_num} / {eff_total} 頁（每頁 20 座）'
            dlg.set_step(step_msg, current=page_num, total=eff_total, detail=hit_note)
            if hasattr(self, 'cloud_stats_banner'):
                self.cloud_stats_banner.update_progress(f'{step_msg}｜{hit_note}', current=page_num, total=eff_total)

            # 每掃描完一頁立即寫入詳細紀錄，方便即時掌握掃描進度與日期範圍
            page_dates = sorted(
                str(getattr(r, 'date', '') or '').strip()[:10]
                for r in (records or [])
                if str(getattr(r, 'date', '') or '').strip()
            )
            paper_dates.extend(page_dates)
            date_span = (
                f'，本頁日期 {page_dates[0]} ～ {page_dates[-1]}'
                if len(page_dates) >= 2 and page_dates[0] != page_dates[-1]
                else (f'，本頁日期 {page_dates[0]}' if page_dates else '')
            )
            self.log(
                f'[進度掃描] 第 {page_num} / {eff_total} 頁掃描完成：'
                f'本頁讀取 {len(records or [])} 筆、命中本總表 {len(page_hits)} 座（累計 {len(matched_by_key)} 座{date_span}）'
            )

            # 初次掃描自動判讀第一天：命中過本總表橋梁後，連續多頁完全無命中即判定已早於開工第一天，自動停止省流量
            if is_initial_scan and state['matched_any'] and state['empty_streak'] >= progress_tracker.DEFAULT_EARLY_STOP_EMPTY_PAGES:
                state['early_stopped_first_day'] = True
                self.log(
                    f'[進度掃描] 連續 {state["empty_streak"]} 頁無本總表橋梁，判定已早於開工第一天（{state["earliest_hit"]}），自動停止後續翻頁'
                )
                return False
            return not self.stop_requested

        write_lines = []
        write_warn = ''
        try:
            try:
                scan_res = fetcher.search_by_date_range(
                    start_date, end_date,
                    on_page=_on_page,
                    max_pages=250,
                    stopped=lambda: self.stop_requested,
                )
            except SessionExpiredError as err:
                _notify_err('網站登入已逾時', str(err), kind='warn')
                return
            except READ_ERRORS as err:
                _notify_err('掃描網站檢測日期失敗', f'無法完成網站定期檢測列表掃描：\n{err}')
                return

            # 2. 更新並保存可遷移之 user_data\schedule\{book}.json 快取
            matched_updates = list(matched_by_key.values())
            complete = progress_tracker.scan_complete(
                scan_res, stop_requested=bool(self.stop_requested), reached_first_day=state['early_stopped_first_day'])
            paper_ok = self.save_paper_records(
                book_name, paper_found, bridges, end_date, paper_dates if full_rescan else [], complete, start_date,
                paper_job.government if paper_job is not None and safe_segment(book_name) in paper_job.books else '')
            for name, (rows, _index, found) in others.items():
                self.save_paper_records(name, found, rows, end_date, [], complete, start_date, paper_job.government)
            updated_cache, changed_cnt = progress_tracker.merge_schedule_records(
                cache, matched_by_key, scan_date=end_date, complete=complete and paper_ok,
            )
            cache_path = progress_tracker.save_schedule_cache(sched_dir, book_name, updated_cache)

            # 3. 寫入總表動態末欄「系統檢測完成日期」
            if matched_updates:
                write_msg = f'正在將 {len(matched_updates)} 座橋的「{progress_tracker.INSPECT_DATE_HEADER}」批次寫入總表末欄…'
                write_detail = (
                    'Google 試算表採用單次批次呼叫＋LockService 保護，不影響同事同時編輯'
                    if is_cloud else str(local_path.name)
                )
                dlg.set_step(write_msg, current=0, total=0, detail=write_detail)
                if hasattr(self, 'cloud_stats_banner'):
                    self.cloud_stats_banner.update_progress(write_msg, current=0, total=0)
                try:
                    if is_cloud:
                        wres = run_bg(client.batch_inspect_dates, matched_updates, progress_tracker.INSPECT_DATE_HEADER)
                    else:
                        wres = run_bg(
                            bridge_list.write_inspect_dates, local_path, matched_updates,
                            header=progress_tracker.INSPECT_DATE_HEADER, backup_dir=BACKUP_DIR,
                        )
                    write_lines = list(wres.get('report') or [])
                except GoogleSyncError as gerr:
                    if 'batch_inspect_dates' in str(gerr):
                        write_warn = (
                            '遠端 Google 試算表的 Code.gs 尚未升級至 v6.0.0，因此本次僅更新本機 user_data\\schedule\\ 快取與進度表，'
                            '尚未寫入雲端末欄「系統檢測完成日期」。\n'
                            '請將 templates\\scripts\\Code.gs（v6.0.0）重新貼入 Apps Script 並部署新版本後再掃描即可寫回雲端。'
                        )
                    else:
                        write_warn = f'寫回 Google 試算表末欄時發生錯誤（本機排程快取已保存）：\n{gerr}'
                except FILE_ERRORS as werr:
                    write_warn = f'寫回本機 Excel 末欄時發生錯誤（本機排程快取已保存）：\n{werr}'
        finally:
            dlg.finish()
            if hasattr(self, 'cloud_stats_banner'):
                self.cloud_stats_banner.finish()
            self.set_busy(False)

        # 4. 立即以最新 schedule 快取重算工作進度
        fill_done.save_index(sched_dir, book_name, bridges, updated_cache)
        schema = self.active_sheet_schema() if hasattr(self, 'active_sheet_schema') else None
        metrics = compute_dashboard_metrics(bridges, updated_cache, schema=schema)
        saved = self._metrics_to_legacy_stats(metrics, updated_at=datetime.now().strftime('%H:%M'))
        if is_cloud:
            self.__dict__.setdefault('_cloud_stats_cache', {})[client.url] = saved
            if hasattr(self, 'list_status'):
                self.list_status.setText(self._format_cloud_status_text(client))
        else:
            self.__dict__.setdefault('_local_stats_cache', {})[str(local_path)] = saved
        self.render_progress_thermometer(saved, source_label=book_name)
        self.refresh_list_status()

        first_d = updated_cache.get('first_inspect_date') or '—'
        summary_lines = [
            f'掃描區間：{start_date} ～ {end_date}（共掃描 {scan_res.get("pages_scanned", 0)} 頁，網站結果共 {scan_res.get("total_count", 0)} 筆）',
            f'命中本總表：{len(matched_updates)} 座（新增／更新快取 {changed_cnt} 座；已認定開工第一天：{first_d}）',
        ]
        if state['early_stopped_first_day']:
            summary_lines.append('⚡ 已偵測到早於開工第一天且連續無命中，自動提早停止以降低網站負擔。')
        if not (complete and paper_ok):
            reason = '這次沒有掃完' if not complete else '檢測紀錄（工作月報用）沒有存成'
            summary_lines.append(f'⚠ {reason}：已讀到的日期有保存，下次更新會從 {start_date} 重新掃，不會漏掉。')
        if write_lines:
            summary_lines.extend(write_lines[:6])
        summary_lines.append(f'排程快取已儲存：{cache_path.name}')
        for line in summary_lines:
            self.log(f'[進度掃描] {line}')

        if write_warn:
            if dash is not None and hasattr(dash, 'show_scan_feedback'):
                dash.show_scan_feedback('⚠ 掃描完成但寫回總表末欄失敗：' + write_warn.replace('\n', ' '), kind='warn')
            QMessageBox.warning(self, '掃描完成（總表寫回提醒）', '\n'.join(summary_lines) + '\n\n⚠ ' + write_warn)
        else:
            if dash is not None and hasattr(dash, 'show_scan_feedback'):
                dash.show_scan_feedback(
                    ('✓ 已完成掃描' if complete and paper_ok else '⚠ 沒有掃完，下次會重新掃這段日期') + f'（{start_date} ～ {end_date}，共 {scan_res.get("pages_scanned", 0)} 頁），'
                    f'命中 {len(matched_updates)} 座並更新工作進度（開工日 {first_d}）',
                    kind='ok' if complete and paper_ok else 'warn',
                )
            theme.show_toast(
                self,
                f'✓ 已更新 {len(matched_updates)} 座檢測日期並重繪工作進度（開工日 {first_d}）',
                kind='success',
            )
            QMessageBox.information(self, '掃描網站檢測日期完成', '\n'.join(summary_lines))

