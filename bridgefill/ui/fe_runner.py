"""資料下載頁的下載流程：查橋 → 基本資料 zip → 六張基本照片 → 檢測資料 → 缺失照片。

全程唯讀：只開歷史紀錄、基本資料、照片簿、檢測檢視頁，以及「輸出Word檔案」；不送出、不修改、不刪除網站資料。
單座、單項失敗不影響其他項目；已完成的項目記在 FeJob 內，重試時只補沒完成的。
"""
from __future__ import annotations

import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

from ..core import fe_store
from ..core.bridge_photos import parse_photo_list, photo_list_url
from ..core.fe_basic import extract_word_zip, latest_six, load_sheets, main_values, site_bridge_code, word_export_url
from ..core.fe_docs import BridgeBundle
from ..core.picture_cache import touch
from ..core.prior_sheet import detect_multi_span, photo_entries
from ..core.prior_sheet_plan import build_prior_plan
from ..core.storage import atomic_write_json, resolve_county
from ..site.pages import previous_inspection, record_photos
from ..site.pages_basic import parse_basic_data
from ..site.scan import RebuiltBridge, Stopped, basic_urls, scan_record, validate_prior_scan
from .fetcher import FetchError, SessionExpiredError

WAIT, GOING, DONE, PART, FAILED, NONE = 'wait', 'going', 'done', 'part', 'failed', 'none'
JOB_ERRORS = (FetchError, PermissionError, ValueError, LookupError, OSError)


class NoData(Exception):
    """網站沒有這項資料（不是錯誤）。"""


@dataclass
class FeJob:
    """清單中的一座橋。最新與前期各自記錄狀態，切換來源不會互相覆蓋。"""
    inventory_id: str = ''
    name: str = ''
    sheet: str = ''                                 # 從總表帶入的鄉鎮，同名橋分流用
    code: str = ''
    county: str = ''
    history: list | None = None
    bridge: object = None
    dates: dict = field(default_factory=dict)       # 來源 → 檢測日期
    states: dict = field(default_factory=dict)      # (來源, 項目) → 狀態
    notes: dict = field(default_factory=dict)       # (來源, 項目) → 說明
    scans: dict = field(default_factory=dict)       # 來源 → (掃描, 基本資料)
    sheets: list = field(default_factory=list)
    photos: list = field(default_factory=list)
    files: dict = field(default_factory=dict)       # 照片網址 → 本機檔
    local: dict | None = None                       # 本機已建檔的前期（scan_index 的清單項目）：讀檔即可，不必查網站
    mode: str = ''                                  # 前期：這座橋用分跨 span／不分跨 flat；空白＝頁面預設
    info: dict = field(default_factory=dict)        # 前期清單顯示用：總表的鄉鎮、跨數、下橋路徑（見 fe_prior_table）

    def key(self):
        return self.inventory_id or self.name

    def state(self, source, item):
        return self.states.get((source, item), WAIT)

    def reset(self, source=None, items=None):
        for key in list(self.states):
            if (source is None or key[0] == source) and (items is None or key[1] in items):
                del self.states[key]
                self.notes.pop(key, None)

    def label(self, source):
        return fe_store.bridge_label(self.code, self.name, self.dates.get(source, ''), self.inventory_id)


class FeRunner:
    """逐座逐項下載。win：主視窗（查橋、網站讀取、掃描與存檔）；changed：狀態更新時呼叫。"""

    def __init__(self, win, source: str, items, photo_u, mode: str = 'flat', include_mark: bool = True, options=None,
                 changed=lambda job, item: None, say=lambda text: None):
        self.win, self.source, self.items = win, source, list(items)
        self.photo_u, self.mode, self.include_mark = {int(u) if str(u).isdigit() else str(u) for u in photo_u}, mode, include_mark
        self.changed, self.say = changed, say
        self.options = options                          # PriorOptions：前期專用（下橋路徑、僅列缺失、現場核對欄）
        self.expired = ''
        self._fresh = set()                             # 這一輪已讀過檢測資料的橋

    # ---------------------------------------------------------------- 流程
    def pending(self, job) -> list[str]:
        """這座橋還要下載的項目：沒完成的，或完成後照片已被清理掉的。"""
        out = []
        for item in self.items:
            state = job.state(self.source, item)
            if state in (DONE, PART) and not self._kept(job, item):
                state = WAIT
            if state not in (DONE, NONE):
                out.append(item)
        return out

    def _kept(self, job, item):
        if item == 'basic_photo':
            return bool(job.photos) and all(Path(p['file']).is_file() for p in job.photos)
        if item == 'defect_photo':
            plan = self.plan(job, photos=True)
            urls = [u for _t, _b, e in photo_entries(plan, self.photo_u) for u in e.photos] if plan else []
            return all(Path(job.files[u]).is_file() for u in urls if u in job.files)
        return True

    def run(self, jobs, after=None) -> bool:
        """回傳是否全部跑完（停止或登入逾時回傳 False）。after(job)：每座橋下載完（含原本就已下載完的）就呼叫，
        供「每座下載完就先輸出」；停止或登入逾時的那座不呼叫。"""
        unattended = len(jobs) > 1
        for number, job in enumerate(jobs, 1):
            if not self._run_job(number, job, jobs, unattended):
                return False
            if after is not None:
                after(job)
        return True

    def _run_job(self, number, job, jobs, unattended) -> bool:
        """下載一座橋還沒完成的項目；停止或登入逾時回傳 False。"""
        todo = self.pending(job)
        if not todo:
            return True
        self.say(f'第 {number}／{len(jobs)} 座：{job.name or job.inventory_id}，查詢橋梁')
        try:
            self._check_stop()
            self._resolve(job, unattended)
        except Stopped:
            return False
        except SessionExpiredError as error:
            self.expired = str(error)
            return False
        except JOB_ERRORS as error:
            for item in todo:
                self._mark(job, item, FAILED, str(error))
            return True
        for item in todo:
            try:
                self._check_stop()
                self._mark(job, item, GOING)
                self.say(f'第 {number}／{len(jobs)} 座：{job.name}')
                note = getattr(self, f'_get_{item}')(job)
                self._mark(job, item, PART if note else DONE, note or '')
            except Stopped:
                self._mark(job, item, WAIT)
                return False
            except SessionExpiredError as error:
                self._mark(job, item, FAILED, str(error))
                self.expired = str(error)
                return False
            except NoData as error:
                self._mark(job, item, NONE, str(error))
            except JOB_ERRORS as error:
                self._mark(job, item, FAILED, str(error))
                self.win.log(f'資料下載：{job.name} 的項目失敗：{error}')
        return True

    def _mark(self, job, item, state, note=''):
        job.states[(self.source, item)] = state
        job.notes[(self.source, item)] = note
        self.changed(job, item)

    def _check_stop(self):
        if self.win.stop_requested:
            raise Stopped()

    # ---------------------------------------------------------------- 查橋
    def _resolve(self, job, unattended):
        win = self.win
        if job.local is not None and self.source == 'prior':
            try:
                self._resolve_local(job)
                return
            except ValueError as error:                    # 本機檔壞了：改查網站
                self.win.log(f'資料下載：{job.name}：{error}')
                job.local = None
        if job.bridge is None:
            bridge = win.find_bridge(job.name or job.inventory_id, unattended=unattended,
                                     inventory_id=job.inventory_id, township=job.sheet)
            if bridge is None:
                raise ValueError('沒有選定橋梁')
            history = win.history_records(bridge.inventory_id)
            first = history[0] if history else None
            job.bridge, job.history = bridge, history
            job.inventory_id, job.name = str(bridge.inventory_id), bridge.name
            job.code = getattr(first, 'code', '') or ''
            if not job.code:                               # 歷史紀錄沒有編號欄時由基本資料頁取得，資料夾名稱才會一致
                job.code = site_bridge_code(win.fetcher.get(basic_urls(job.inventory_id)['basic']))
            job.county = resolve_county(getattr(first, 'agency', '') or getattr(bridge, 'agency', ''),
                                        {'所在地': getattr(first, 'place', '') or getattr(bridge, 'place', '')},
                                        fallback=getattr(win, 'login_agency', ''))
        record = self._record(job)
        job.dates[self.source] = record.date if record else ''

    def _resolve_local(self, job):
        """本機已建檔的前期：由前期檔取得日期、編號與縣市，沒有登入網站也能輸出。"""
        entry = job.local
        self.win._load_entry_full_data(entry)
        if entry.get('scan') is None:
            raise ValueError('本機前期檔讀不到，改查網站')
        header = entry['scan'].get('header') or {}
        job.dates['prior'] = entry.get('date') or ''
        job.code = job.code or entry.get('code') or str(header.get('橋梁編號') or '')
        job.county = job.county or resolve_county(header.get('管理機關', ''), header, fallback=getattr(self.win, 'login_agency', ''))

    def _record(self, job):
        """最新：歷史紀錄第一筆；前期：本年度已有檢測時取前一筆，否則就是最新那筆。"""
        history = job.history or []
        latest = history[0] if history else None
        if self.source == 'new' or latest is None:
            return latest
        return previous_inspection(history, latest.inspect_id, latest.date) \
            if latest.date[:4] >= self.win.this_year() else latest

    def folder(self, job) -> Path:
        return fe_store.bridge_folder(fe_store.fe_root(self.win.store_dir), job.county, job.code, job.name,
                                      job.dates.get(self.source, ''), job.inventory_id)

    # ---------------------------------------------------------------- 基本資料
    def _get_basic(self, job):
        self._load_word(job)

    def _get_member(self, job):
        self._load_word(job)
        if not any(s.kind != 'main' for s in job.sheets):
            raise NoData('網站沒有擴建或構件資料')

    def _load_word(self, job):
        """主表與構件明細來自同一個壓縮檔：同一次下載只抓一次。"""
        other = [i for i in ('basic', 'member') if job.state(self.source, i) in (DONE, NONE)]
        if job.sheets and other:
            return
        with tempfile.TemporaryDirectory(prefix='fe-zip-') as temp:
            pack = self.win.fetcher.download_word_zip(word_export_url(job.inventory_id), Path(temp) / 'word.zip')
            fresh = Path(temp) / 'doc'
            extract_word_zip(pack, fresh)
            sheets = load_sheets(fresh)
            if not any(s.kind == 'main' for s in sheets):
                raise ValueError('網站輸出的檔案內沒有基本資料主表')
            code = main_values(sheets).get('橋梁編號', '').strip()
            if code and not job.code:
                job.code = code
            dest = self.folder(job) / fe_store.BASIC_DIR
            dest.mkdir(parents=True, exist_ok=True)
            for old in dest.glob('*.doc'):                 # 同一期重新下載：換成最新內容，不留下已刪除的構件檔
                old.unlink()
            for path in fresh.iterdir():
                shutil.move(str(path), str(dest / path.name))
        job.sheets = sheets
        self._pause()

    # ---------------------------------------------------------------- 基本照片
    def _get_basic_photo(self, job):
        photos = latest_six(parse_photo_list(self.win.fetcher.get(photo_list_url(job.inventory_id))))
        if not photos:
            raise NoData('照片簿沒有基本照片')
        dest, kept, missing = self.folder(job) / fe_store.BASIC_PIC_DIR, [], []
        for n, photo in enumerate(photos, 1):
            self._check_stop()
            stem = Path(urlparse(photo['image_url']).path)
            name = self.win.safe_name(f"{n}_{photo['title']}_{stem.stem}{stem.suffix.lower() or '.jpg'}")
            try:
                self._photo(photo['image_url'], dest / name)
                kept.append({'title': photo['title'], 'date': photo['date'], 'note': photo.get('note', ''),
                             'file': str(dest / name)})
            except SessionExpiredError:
                raise
            except (FetchError, PermissionError, OSError) as error:
                missing.append(f"{photo['title']}：{error}")
        if not kept:
            raise FetchError('；'.join(missing))
        job.photos = kept
        if missing:
            return f'少 {len(missing)} 張：' + '；'.join(missing)
        return '' if len(kept) >= 6 else f"最新日期 {kept[0]['date']} 只有 {len(kept)} 張"

    def _photo(self, url, dest):
        """已下載過的直接沿用並更新時間（不會馬上被自動清理）；否則唯讀下載，每張之間稍停。"""
        if dest.is_file() and dest.stat().st_size > 0:
            touch(dest)
            return
        self.win.fetcher.download_file(url, dest)
        self._pause()

    def _pause(self):
        self.win.fetcher.pause(getattr(self.win.fetcher, 'delay_ms', 300))

    # ---------------------------------------------------------------- 檢測資料
    def _get_inspect(self, job):
        self._load_scan(job, fresh=id(job) not in self._fresh)

    def _load_scan(self, job, fresh=False):
        if self.source in job.scans and not fresh:
            return
        if job.local is not None and self.source == 'prior':
            job.scans['prior'] = (job.local['scan'], job.local.get('basic') or {})
            self._fresh.add(id(job))
            self._save_scan(job)
            return
        win, record = self.win, self._record(job)
        if record is None:
            raise NoData('沒有前期檢測紀錄' if self.source == 'prior' else '沒有定期檢測紀錄')
        if self.source == 'prior':                         # 已建檔的沿用，不重掃
            basic = win.fetch_basic_values(job.inventory_id, job.name, record.agency, date=record.date)
            try:
                scan, _message = win.cached_scan(record, job.name, inventory=job.inventory_id)
            except RebuiltBridge as error:
                raise NoData(str(error)) from error
        else:
            scan = None
            if record.date[:4] < win.this_year():
                scan = win.prebuilt_prior(record, job.name)   # 往年的檢測不會再變動：已掃描過就沿用
            if scan is None:
                scan = scan_record(record, win.fetcher, progress=win.progress,
                                   stopped=lambda: win.stop_requested).to_dict()
                for key, value in (('管理機關', record.agency), ('所在地', record.place)):
                    if value and not scan['header'].get(key):
                        scan['header'][key] = value
                ok, reason = validate_prior_scan(scan, expected_inventory_id=job.inventory_id)
                if not ok:
                    raise FetchError(f'{record.date} 讀取不完整（{reason}）')
            basic = parse_basic_data(win.fetcher.get(basic_urls(job.inventory_id)['basic'])).values
        job.scans[self.source] = (scan, basic)
        self._fresh.add(id(job))
        self._save_scan(job)

    def _save_scan(self, job):
        scan, basic = job.scans[self.source]
        stem = self.win.safe_name(f"{job.dates.get(self.source, '')}-{job.name}")
        folder = self.folder(job)
        atomic_write_json(folder / fe_store.INSPECT_DIR / f'{stem}-檢測.json', scan, indent=2, ensure_ascii=False)
        atomic_write_json(folder / fe_store.BASIC_DIR / f'{stem}-基本資料.json', basic, indent=2, ensure_ascii=False)

    def plan(self, job, photos=False):
        """排版計畫；單跨橋沒有分跨版面，一律用不分跨。photos=True：照片用，不受「僅列有缺失的項目」影響。"""
        if self.source not in job.scans:
            return None
        scan, basic = job.scans[self.source]
        multi, _count = detect_multi_span(scan, basic)
        options = self.options if self.source == 'prior' else None
        path, aux = options.access(scan, basic, job) if options else ('', '')
        if not path and not aux:
            path, aux = self.win._local_saved_access(job.name, job.dates.get(self.source, ''), job.inventory_id)
        meta = options.meta(scan, basic, job) if options else {}
        if job.code or not meta.get('code'):
            meta['code'] = job.code
        plan = build_prior_plan(scan, basic, mode=(job.mode if options and job.mode else self.mode) if multi else 'flat', access_path=path, access_aux=aux,
                                inventory_id=job.inventory_id, list_meta=meta,
                                fallback_township=(job.info.get('town') or (job.local or {}).get('township', '')) if options else '',
                                defects_only=bool(options and not photos and options.value('defects_only')))
        plan.period = '前期' if self.source == 'prior' else '最新'
        return plan

    # ---------------------------------------------------------------- 缺失照片
    def _get_defect_photo(self, job):
        self._load_scan(job)
        entries = [e for _t, _b, e in photo_entries(self.plan(job, photos=True), self.photo_u)]
        if not entries:
            raise NoData('沒有符合條件（U 值／D=1／E=0）的項目')
        by_der = {str(d.get('der_id')): d for row in job.scans[self.source][0].get('rows') or []
                  for d in row.get('defects') or [] if d.get('der_id')}
        dest, missing, added = self.folder(job) / fe_store.DEFECT_PIC_DIR, [], False
        for entry in entries:
            self._check_stop()
            try:
                if not entry.photos and entry.view_url:
                    entry.photos = record_photos(self.win.fetcher.get(entry.view_url), entry.view_url)
                    if entry.der_id in by_der:
                        by_der[entry.der_id]['photos'], added = list(entry.photos), True
                if not entry.photos:
                    missing.append(f'{entry.deterioration}：網站沒有照片')
                for url in entry.photos:
                    if not self.include_mark and '_mark.' in url.lower():
                        continue
                    name = self.win.safe_name(Path(urlparse(url).path).name) or 'photo.jpg'
                    path = dest / self.win.safe_name(entry.der_id or 'unknown') / name
                    self._photo(url, path)
                    job.files[url] = str(path)
            except SessionExpiredError:
                raise
            except (FetchError, PermissionError, OSError) as error:
                missing.append(f'{entry.deterioration}：{error}')
        if added:
            self._save_scan(job)                           # 補讀到的照片網址寫回，下次不必再開檢視頁
        if missing and not any(u in job.files for e in entries for u in e.photos):
            raise FetchError('；'.join(missing[:5]))
        return f'{len(missing)} 筆沒有照片：' + '；'.join(missing[:5]) if missing else ''

    # ---------------------------------------------------------------- 輸出
    def bundle(self, job) -> BridgeBundle:
        good = lambda item: job.state(self.source, item) in (DONE, PART)
        sheets = [s for s in job.sheets if good('basic' if s.kind == 'main' else 'member')]
        wanted = good('inspect') or good('defect_photo')
        return BridgeBundle(job.label(self.source), job.name, sheets, job.photos if good('basic_photo') else [],
                            self.plan(job) if wanted else None,
                            self.photo_u if good('defect_photo') else set(), job.files,
                            self.plan(job, photos=True) if wanted else None,
                            bool(self.source == 'prior' and self.options and self.options.value('check_col')))
