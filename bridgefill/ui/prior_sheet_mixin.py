"""v5.0 其他功能：「建立前期資料(不分跨)」與「建立前期資料(分跨)」對話框與批次輸出 Mixin。

特點：
- 純黑白標題加粗 Word (.docx) 或 PDF，不輸出檢測人員與開始／結束照片。
- 跨數防呆：不分跨支援單跨與多跨橋梁；分跨僅限多跨橋梁（單跨自動鎖定不可勾選並阻擋輸出）。
- 支援匯入前期總表 Excel（或一鍵從目前總表／Google 試算表帶入），自動依 二代系統ID → 橋梁編號 → 橋梁名稱
  匹配「下橋路徑」與「輔助設備」，一併輸出於基本資料下方供現場人員使用。
- 清單欄位順序：選取｜鄉鎮（純文字）｜橋梁名稱｜跨數｜下橋路徑｜前期日期｜缺失數｜來源位置。
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QMessageBox, QPushButton, QVBoxLayout

from ..core.bridge_files import own_path
from ..core import access as access_mod
from ..core.basic_files import pick_basic
from ..core.prior_sheet import photo_entries
from ..core.scan_index import get_scan_index
from . import theme
from .progress_ui import BusyProgressDialog
from .fetcher import FetchError


from .prior_sheet_text import _extract_clean_township, _short_access_preview   # noqa: F401


class PriorSheetMixin:
    def _local_saved_access(self, bridge_name: str, date: str = '', inventory: str = '') -> tuple[str, str]:
        """若本機曾於 ⑤ 暫存過下橋路徑 JSON 或曾輸出 now-output\\*-完成.json，讀回作為預設備援（支援跨年承接）。"""
        review_dir = getattr(self, 'review_dir', None)
        if review_dir and bridge_name:
            for d in (date, ''):
                try:
                    p = own_path(access_mod.access_path(review_dir, bridge_name, d), inventory)
                    if p.is_file():
                        data = json.loads(p.read_text(encoding='utf-8'))
                        ap = str(data.get('path') or '').strip()
                        ax = str(data.get('aux') or '').strip()
                        if ap or ax:
                            return ap, ax
                except (OSError, ValueError) as error:          # 下橋路徑存檔壞了：記錄後改找下一份
                    self.log(f'建立前期資料：{bridge_name} 下橋路徑存檔讀不到：{error}')
                    continue
        temp_dir = getattr(self, 'temp_dir', None)
        if temp_dir and bridge_name:
            idx = get_scan_index((getattr(self, 'store_dir', None), getattr(self, 'scan_dir', None), temp_dir))
            ap, ax = idx.find_completed_access(bridge_name, temp_dir, inventory)
            if ap or ax:
                return ap, ax
        return '', ''

    def _discover_prior_entries(self, latest_only: bool = True, force_sync: bool = False):
        """使用增量檔案索引（user_data\\cache\\scan_index.json）高速掃描本機 *-前期.json。
        - 單次 os.scandir 增量比對 (mtime_ns, size)，未異動檔案零重讀；
        - 徹底消除 500+ 座橋逐筆 rglob 的 O(N²) 卡頓；
        - 清單只載入輕量摘要（scan/basic 延遲至實際勾選輸出時才讀取全文）。"""
        store_dir = getattr(self, 'store_dir', None)
        scan_dir = getattr(self, 'scan_dir', None)
        temp_dir = getattr(self, 'temp_dir', None)
        review_dir = getattr(self, 'review_dir', None)
        cur_bridge = getattr(getattr(self, 'review', None), 'bridge', '') or ''
        idx = get_scan_index((store_dir, scan_dir, temp_dir))
        entries = idx.discover_priors(
            store_dir=store_dir,
            scan_dir=scan_dir,
            temp_dir=temp_dir,
            review_dir=review_dir,
            latest_only=latest_only,
            cur_bridge=cur_bridge,
            force_sync=force_sync,
        )
        st = idx.last_stats or {}
        if hasattr(self, 'log') and (st.get('parsed') or st.get('total', 0) >= 50):
            self.log(
                f"前期檔案索引：共 {st.get('total', 0)} 檔（命中快取 {st.get('hits', 0)}、新讀 {st.get('parsed', 0)}，"
                f"有效橋梁 {len(entries)} 座，耗時 {st.get('elapsed_ms', 0)} ms）"
            )
        return entries

    def _load_basic_dict(self, path: Path) -> dict:
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            if isinstance(data, dict):
                if isinstance(data.get('values'), dict):
                    merged = dict(data['values'])
                    if data.get('structures'):
                        merged['structures'] = data['structures']
                    if data.get('distribution'):
                        merged['distribution'] = data['distribution']
                    return merged
                return data
        except (OSError, ValueError) as error:
            self.log(f'建立前期資料：基本資料檔讀不到，略過 {path.name}：{error}')
        return {}

    def _find_cached_basic(self, bridge_name: str, inventory: str = '') -> dict:
        """透過增量索引 O(1) 查找對應橋名的最新 *-基本資料.json（補齊總長／淨寬／路線／跨數等）。"""
        if not bridge_name:
            return {}
        store_dir = getattr(self, 'store_dir', None)
        scan_dir = getattr(self, 'scan_dir', None)
        idx = get_scan_index((store_dir, scan_dir))
        path, _ = pick_basic(idx.find_basic_paths(bridge_name, store_dir=store_dir, scan_dir=scan_dir), inventory)
        return self._load_basic_dict(path) if path else {}

    def collect_prior_photos(self, selected, plans, u_set, parent=None):
        """前期缺失照片：找出勾選 U 值的缺失照片，下載到照片暫存「workspace\\picture\\{縣市}\\{總表}\\{鄉鎮}\\
        [檢測日期]橋名-劣化照片\\{der_id}\\」（已下載的直接沿用並更新時間，避免被自動清除；
        舊版放在 scan\\…\\pre-brigdedata 內或 user_data\\photo_cache 的照片自動搬過來）。
        舊的前期快取沒有照片網址時，唯讀開該筆第二級檢視頁補讀，並寫回前期檔（下次不必再開）。
        全程唯讀：只開檢視頁與下載圖片，不送出、不刪除。回傳 ({照片網址: 本機檔}, [未取得說明])。"""
        from ..core.local_files import USER_DATA_DIR
        from ..core.storage import atomic_write_json
        from ..site.pages import parse_damage_photos
        from .fetcher import SessionExpiredError
        from ..core.picture_cache import touch
        legacy_root = USER_DATA_DIR / 'photo_cache'          # 6.9.001 以前的位置
        folders = {id(plan): self.prior_photo_folder(e, plan) for e, plan in zip(selected, plans)}
        scan_folders = {id(plan): self.prior_photo_folder(e, plan, in_scan=True) for e, plan in zip(selected, plans)}
        items = [(plan, e) for plan in plans for _t, _b, e in photo_entries(plan, u_set)]
        files, notes = {}, []
        if not items:
            return files, notes
        if getattr(self, 'busy', False):
            return files, ['目前有其他作業進行中，這次沒有附照片']
        by_der = {}                                          # der_id → 前期檔裡的缺失紀錄（補讀照片網址後寫回）
        for e in selected:
            for row in (e.get('scan') or {}).get('rows') or []:
                for d in row.get('defects') or []:
                    if d.get('der_id'):
                        by_der[str(d['der_id'])] = (e, d)
        dirty = set()
        self.set_busy(True)
        self.stop_requested = False
        prog = BusyProgressDialog(parent or self, '下載前期缺失照片', f'準備讀取 {len(items)} 筆缺失照片…',
                                  total=len(items), detail='唯讀下載，已下載過的照片直接沿用',
                                  on_cancel=lambda: setattr(self, 'stop_requested', True)).start()
        try:
            for n, (plan, entry) in enumerate(items, 1):
                if self.stop_requested:
                    notes.append('使用者停止下載，其餘照片未附')
                    break
                prog.set_step(f'{plan.bridge_name}：第 {n}／{len(items)} 筆（{entry.deterioration}）', n - 1, len(items))
                try:
                    if not entry.photos and entry.view_url:
                        entry.photos = parse_damage_photos(self.fetcher.get(entry.view_url), entry.view_url)
                        found = by_der.get(entry.der_id)
                        if found is not None:
                            found[1]['photos'] = list(entry.photos)
                            dirty.add(id(found[0]))
                    for url in entry.photos:
                        name = self.safe_name(url.rstrip('/').rsplit('/', 1)[-1]) or 'photo.jpg'
                        dest = folders[id(plan)] / self.safe_name(entry.der_id or 'unknown') / name
                        der = self.safe_name(entry.der_id or 'unknown')
                        for old in (scan_folders[id(plan)] / der / name, legacy_root / der / name):
                            if not dest.is_file() and old.is_file():   # 舊位置的照片搬過來，不重抓
                                dest.parent.mkdir(parents=True, exist_ok=True)
                                shutil.move(str(old), str(dest))
                        if dest.is_file() and dest.stat().st_size > 0:
                            touch(dest)                                # 沿用：更新時間，不被自動清除
                        else:
                            self.fetcher.download_file(url, dest)
                            self.fetcher.pause(getattr(self.fetcher, 'delay_ms', 300))     # 慢慢抓，不連續大量下載
                        if dest.is_file():
                            files[url] = dest
                except SessionExpiredError as error:
                    notes.append(f'網站登入已逾時，照片下載中止：{error}')
                    break
                except (FetchError, PermissionError, OSError, ValueError) as error:
                    notes.append(f'{plan.bridge_name} {entry.deterioration}（{entry.remark[:20]}）：{error}')
                prog.set_step(f'已完成 {n}／{len(items)} 筆', n, len(items))
        finally:
            prog.finish()
            self.set_busy(False)
        for e in selected:                                   # 補讀到的照片網址寫回前期檔
            path = e.get('path')
            if id(e) in dirty and e.get('has_file') and isinstance(path, Path) and path.is_file():
                try:
                    atomic_write_json(path, e['scan'], indent=2, ensure_ascii=False)
                except OSError as error:
                    self.log(f'前期檔寫回照片網址失敗（{path.name}）：{error}')
        self.log(f'前期缺失照片：{len(items)} 筆缺失，取得 {len(files)} 張照片' + (f'；{len(notes)} 項未取得' if notes else ''))
        return files, notes

    # ---- 照片暫存（workspace\\picture）----
    def picture_dir(self):
        from ..core.picture_cache import picture_root
        return picture_root(getattr(self, 'store_dir', None) or Path(self.scan_dir))

    def picture_keep_days(self):
        from ..core.picture_cache import DEFAULT_KEEP_DAYS, SETTING_KEY
        try:
            return max(0, int(self.layout_ratios().get(SETTING_KEY, DEFAULT_KEEP_DAYS)))
        except (TypeError, ValueError):
            return DEFAULT_KEEP_DAYS

    def auto_clean_pictures(self):
        """啟動時：舊版放在 scan 內的照片搬到 picture，並清除超過保留天數沒有使用的照片（0 天＝不自動清除）。"""
        from ..core.picture_cache import clean, human_size, migrate_scan_photos
        store_dir = getattr(self, 'store_dir', None)
        try:
            moved = migrate_scan_photos(store_dir) if store_dir else 0
            if moved:
                self.log(f'照片暫存：{moved} 個舊版前期缺失照片資料夾已從 scan 搬到 workspace\\picture')
            days = self.picture_keep_days()
            if days > 0:
                removed, freed = clean(self.picture_dir(), older_than_days=days)
                if removed:
                    self.log(f'照片暫存：自動清除 {removed} 張超過 {days} 天未使用的照片（釋放 {human_size(freed)}）')
            from ..core import fe_store
            page = getattr(self, 'fe_page', None)
            fe_days = page.keep_days() if page is not None and store_dir else 0
            if fe_days > 0:
                removed, freed = fe_store.clean_photos(fe_store.fe_root(store_dir), fe_days)
                if removed:
                    self.log(f'資料下載：自動清理 {removed} 張超過 {fe_days} 天未使用的照片（釋放 {human_size(freed)}）；資料檔保留')
        except OSError as error:
            self.log(f'照片暫存自動清理失敗：{error}')

    def picture_cache_dialog(self):
        """照片暫存管理：顯示 workspace\\picture 用量、設定自動清除天數、立即清除。"""
        from PySide6.QtWidgets import QSpinBox
        from ..core.picture_cache import SETTING_KEY, clean, human_size, stats
        root = self.picture_dir()
        dlg = QDialog(self)
        dlg.setWindowTitle('照片暫存管理')
        dlg.setMinimumWidth(460)
        lay = QVBoxLayout(dlg)
        intro = QLabel('「建立前期資料」另存前期缺失照片時，下載的照片暫存在這裡（依縣市／總表／鄉鎮分類）。'
                       '刪除後不影響已輸出的檔案，下次需要時會重新從網站下載。')
        intro.setWordWrap(True)
        lay.addWidget(intro)
        where = QLabel(str(root))
        where.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        where.setWordWrap(True)
        lay.addWidget(where)
        usage = QLabel('')
        usage.setStyleSheet('font-weight:bold;')
        lay.addWidget(usage)
        keep_row = QHBoxLayout()
        keep_row.addWidget(QLabel('自動清除超過'))
        keep = QSpinBox()
        keep.setRange(0, 365)
        keep.setValue(self.picture_keep_days())
        keep.setSuffix(' 天')
        keep.setToolTip('每次啟動程式時清除超過這個天數沒有用到的照片；設為 0 天＝不自動清除')
        keep_row.addWidget(keep)
        keep_row.addWidget(QLabel('沒有使用的照片（0＝不自動清除）'), 1)
        lay.addLayout(keep_row)

        def refresh():
            count, size = stats(root)
            usage.setText(f'目前暫存 {count} 張照片，共 {human_size(size)}')
            clear_old.setEnabled(count > 0 and keep.value() > 0)
            clear_all.setEnabled(count > 0)

        def run_clean(days):
            removed, freed = clean(root, older_than_days=days)
            what = '全部' if days is None else f'超過 {days} 天未使用的'
            self.log(f'照片暫存：清除{what}照片 {removed} 張（釋放 {human_size(freed)}）')
            theme.show_toast(self, f'已清除 {removed} 張照片，釋放 {human_size(freed)}')
            refresh()

        def confirm_all():
            if QMessageBox.question(dlg, '全部清除', '確定刪除全部照片暫存？\n（已輸出的檔案不受影響，之後需要時會重新下載）') \
                    == QMessageBox.StandardButton.Yes:
                run_clean(None)

        buttons = QHBoxLayout()
        open_btn = QPushButton('開啟資料夾')
        open_btn.clicked.connect(lambda: (root.mkdir(parents=True, exist_ok=True),
                                          QDesktopServices.openUrl(QUrl.fromLocalFile(str(root)))))
        clear_old = QPushButton('立即清除過期照片')
        clear_old.clicked.connect(lambda: run_clean(keep.value()))
        clear_all = QPushButton('全部清除…')
        theme.danger(clear_all)
        clear_all.clicked.connect(confirm_all)
        close = QPushButton('關閉')
        close.clicked.connect(dlg.accept)
        buttons.addWidget(open_btn)
        buttons.addStretch(1)
        buttons.addWidget(clear_old)
        buttons.addWidget(clear_all)
        buttons.addWidget(close)
        lay.addLayout(buttons)
        keep.valueChanged.connect(lambda v: (self.remember_setting(SETTING_KEY, int(v)), refresh()))
        refresh()
        self.picture_dialog = dlg
        dlg.exec()

    def prior_photo_folder(self, entry, plan, in_scan=False):
        """這座橋的前期缺失照片資料夾：workspace\\picture 內與前期檔相同分類（縣市／總表／鄉鎮）的
        「[檢測日期]橋名-劣化照片」。in_scan=True 回傳舊版位置（前期檔所在的 pre-brigdedata 內），供搬移舊照片。"""
        from ..core.picture_cache import mirror_folder, picture_root
        from ..core.storage import PRIOR_FOLDER, REPAIR_FOLDER
        path = entry.get('path')
        if entry.get('has_file') and isinstance(path, Path) and path.parent.is_dir():
            base = path.parent.parent if path.parent.name == REPAIR_FOLDER else path.parent
        else:
            header = (entry.get('scan') or {}).get('header') or {}
            base = self.store_folder(PRIOR_FOLDER, header.get('管理機關', ''), header=header,
                                     sheet=entry.get('sheet') or '')
        name = self.safe_name(f'[{plan.prior_date or "未記錄"}]{plan.bridge_name}-劣化照片')
        if in_scan:
            return base / name
        store_dir = getattr(self, 'store_dir', None)
        if not store_dir:
            return base / name
        target = mirror_folder(store_dir, base)
        if target is None:                                   # 前期檔不在 scan 內（舊位置）：依前期檔的縣市／總表／鄉鎮分類
            header = (entry.get('scan') or {}).get('header') or {}
            target = mirror_folder(store_dir, self.store_folder(PRIOR_FOLDER, header.get('管理機關', ''), header=header,
                                                                sheet=entry.get('sheet') or ''))
        return (target if target is not None else picture_root(store_dir) / '未分類') / name

    def _load_entry_full_data(self, entry: dict) -> None:
        """延遲載入單座橋的完整 *-前期.json 與 *-基本資料.json（僅於實際輸出該橋時呼叫）。"""
        if entry.get('scan') is None and entry.get('has_file'):
            p = entry.get('path')
            if isinstance(p, Path) and p.is_file():
                try:
                    entry['scan'] = json.loads(p.read_text(encoding='utf-8'))
                except (OSError, ValueError) as error:
                    self.log(f'建立前期資料：讀取前期檔失敗 {p.name}：{error}')
        if entry.get('basic') is None:
            bp = entry.get('basic_path')
            basic = self._load_basic_dict(Path(bp)) if (bp and Path(bp).is_file()) else {}
            if not basic and entry.get('bridge'):
                basic = self._find_cached_basic(entry['bridge'], entry.get('inventory_id') or '')
            entry['basic'] = basic

    def prior_sheet_dialog(self, mode: str = 'flat'):
        """開啟「建立前期資料(不分跨)」或「建立前期資料(分跨)」輸出視窗（含單跨防呆與前期總表下橋路徑匹配）。"""
        from .prior_sheet_dialog import PriorSheetDialog
        self._prior_sheet_window = PriorSheetDialog(self, mode)
        self._prior_sheet_window.exec()
