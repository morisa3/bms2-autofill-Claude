"""劣化規則與維修單價：規則表讀取、雲端新規則合併、管理視窗與 Google 規則管理表同步 Mixin。"""
import json
import time
from datetime import datetime
from pathlib import Path

from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QButtonGroup, QComboBox, QDialog, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QListWidget, QPushButton, QRadioButton, QTableWidget, QVBoxLayout, QWidget,
)

from .missing_rules_actions import MissingRulesActionsMixin
from .rules_dialog_mixin import RulesDialogMixin
from ..core.editing import load_rules_checked
from ..core.errors import FILE_ERRORS, BackgroundInterrupted
from ..core.local_files import BACKUP_DIR, DEFAULT_REPAIR_NAME, LAYOUT_FILE, RULES_DIR, relocated_path
from . import theme
from .ui_constants import run_bg


CLOUD_RULES_TTL_SEC = 300.0


class RulesMixin(MissingRulesActionsMixin, RulesDialogMixin):
    def chosen_rules_path(self):
        """「其他功能 → 規則表」選擇的規則表（存在才用）；layout_file 尚未設定時讀不到，回傳 None。"""
        from .ui_constants import SCAN_DIR
        layout_path = getattr(self, 'layout_file', None) or (LAYOUT_FILE if Path(self.scan_dir) == SCAN_DIR else self.scan_dir.parent / 'layout.json')
        try:
            path = json.loads(Path(layout_path).read_text(encoding='utf-8')).get('rules_path', '')
        except (OSError, ValueError):
            return None
        path = relocated_path(path)                    # 舊版程式資料夾的路徑不存在時改用這一版的
        return path if path and path.is_file() else None

    def rules_summary(self):
        """目前規則表的狀態文字（檔名、修改時間、規則數、各工作表條數、樣態同義詞與位置代碼對照筆數）。"""
        from ..core.synonyms import read_tables
        path = self.rules_path
        lines = [f'使用中的規則表：{path or "（沒有）"}']
        if path and Path(path).is_file():
            lines.append(f'檔案修改時間：{datetime.fromtimestamp(Path(path).stat().st_mtime):%Y-%m-%d %H:%M}')
        if self.rules_error or not self.rules:
            lines.append(f'⚠ 沒有讀到規則：{self.rules_error or "原因不明"}')
            lines.append('沒有規則時，填寫無法自動帶入工法、單位、單價（Excel 規則選單也是空的）。')
            return '\n'.join(lines)
        sheets = {}
        for rule in self.rules:
            name = str(rule.get('source', '')).split()[0] if rule.get('source') else '（未知）'
            sheets[name] = sheets.get(name, 0) + 1
        cloud_cnt = int(getattr(self, 'cloud_rules_count', 0) or 0)
        local_cnt = max(0, len(self.rules) - cloud_cnt)
        if cloud_cnt > 0:
            lines.append(f'✔ 已讀取 {len(self.rules)} 條規則（本機 {local_cnt} 條 ＋ 雲端新規則 {cloud_cnt} 條，{len(sheets)} 個分類）')
        else:
            lines.append(f'✔ 已讀取 {len(self.rules)} 條規則（{len(sheets)} 個工作表）')
        lines.append('、'.join(f'{k} {v}' for k, v in sheets.items()))
        tables = read_tables(path) if path else {'patterns': [], 'locations': []}
        lines.append(f"樣態同義詞 {len(tables['patterns'])} 筆、位置代碼對照 {len(tables['locations'])} 筆")
        if self.migrated_rules:
            lines.append(f'啟動時從舊規則表搬入 {self.migrated_rules} 條程式自動新增的規則')
        return '\n'.join(lines)

    def load_cloud_rules(self, force=False, quiet=False):
        """從 Google 試算表「新增規則清單」讀取雲端新規則並快取（5 分鐘 TTL）。回傳 (ok, rules, msg)。"""
        from ..core.rule_cloud import RulesCloudError, cloud_rows_to_rules
        cfg = self.rules_cloud_config()
        client = self.rules_cloud_client()
        if client is None:
            return False, list(getattr(self, '_cloud_rules_cache', ())), '尚未設定 Google 規則管理表連線'
        if not force and not cfg.get('auto', True):
            return False, list(getattr(self, '_cloud_rules_cache', ())), '未啟用自動同步雲端'
        now = time.monotonic()
        last_ts = float(getattr(self, '_cloud_rules_ts', 0.0) or 0.0)
        if not force and last_ts > 0 and (now - last_ts) < CLOUD_RULES_TTL_SEC:
            cached = list(getattr(self, '_cloud_rules_cache', ()))
            return True, cached, f'沿用雲端快取（{len(cached)} 條）'
        try:
            res = run_bg(client.list_rules)
        except RulesCloudError as error:
            if not quiet:
                self.log(f'讀取 Google 規則管理表失敗：{error}')
            return False, list(getattr(self, '_cloud_rules_cache', ())), str(error)
        rows = res.get('rows') or []
        cloud_rules = cloud_rows_to_rules(rows)
        self._cloud_rules_cache = cloud_rules
        self._cloud_rules_ts = time.monotonic()
        if res.get('sheet_url'):
            cfg['sheet_url'] = res['sheet_url']
            self.remember_setting('rules_cloud', cfg)
        return True, cloud_rules, f'已讀取雲端新規則 {len(cloud_rules)} 條'

    def apply_merged_rules(self, rebuild_plan=False):
        """將本機 v3 規則與雲端新規則快取合併後套用到主視窗與審查卡。"""
        from ..core.rule_cloud import merge_local_and_cloud_rules
        # 已重新讀過本機規則表時以那次結果為準（讀不到就是空的），不可退回舊規則，否則換錯檔仍顯示「已讀取」
        local_rules = list(self._local_rules if hasattr(self, '_local_rules') else (self.rules or ()))
        cloud_rules = list(getattr(self, '_cloud_rules_cache', ()) or ())
        merged = merge_local_and_cloud_rules(local_rules, cloud_rules)
        self.rules = merged
        self.cloud_rules_count = max(0, len(merged) - len(local_rules))
        if hasattr(self, 'card') and self.card is not None:
            self.card.set_rules(self.rules)
        if rebuild_plan and getattr(self, 'pairs', None):
            self.build_fill_plan()
        return self.cloud_rules_count

    def sync_cloud_full_rules(self, force=False, quiet=False, replace=False):
        """從 Google 試算表同步劣化規則：
        - 若雲端為完整規則表：只有雲端確定比本機新才更新本機（先驗證、備份舊檔、再覆寫並重載），判斷方式見 core/rule_sync.py；
          本機較新或分不出新舊時保留本機，回傳 mode='kept'。replace=True 是使用者確認過要以雲端取代；
        - 若雲端僅為舊版「新增規則清單」表（或舊版 RulesCode.gs）：
          自動退回僅讀取「新增規則清單」並與本機規則合併，不改動本機檔。
        回傳 (ok: bool, mode: str, message: str)。"""
        from ..core import rule_sync
        from ..core.rule_cloud import RulesCloudError, cloud_rows_to_rules, sync_full_rules_to_local_xlsx

        cfg = self.rules_cloud_config()
        client = self.rules_cloud_client()
        if client is None:
            return False, 'error', '尚未設定 Google 規則管理表連線'
        if not force and not cfg.get('auto', True):
            return False, 'cached', '未啟用自動同步雲端'
        now = time.monotonic()
        last_ts = float(getattr(self, '_cloud_rules_ts', 0.0) or 0.0)
        if not force and last_ts > 0 and (now - last_ts) < CLOUD_RULES_TTL_SEC:
            return True, 'cached', f'沿用雲端快取（共 {len(self.rules or ())} 條規則）'

        if not hasattr(client, 'export_full_rules'):
            ok, _rules, msg = self.load_cloud_rules(force=True, quiet=quiet)
            if not ok:
                return False, 'error', msg
            new_cnt = self.apply_merged_rules(rebuild_plan=bool(getattr(self, 'pairs', None)))
            return True, 'new_only', f'已合併 {new_cnt} 條雲端新規則'

        try:
            res = run_bg(client.export_full_rules)
        except RulesCloudError as error:
            err_txt = str(error)
            # 舊版 RulesCode.gs 尚未支援 export_full_rules → 自動相容退回只讀新增規則清單
            if '不支援的操作' in err_txt and 'export_full_rules' in err_txt:
                ok, _rules, msg = self.load_cloud_rules(force=True, quiet=quiet)
                if not ok:
                    return False, 'error', msg
                new_cnt = self.apply_merged_rules(rebuild_plan=bool(getattr(self, 'pairs', None)))
                return True, 'new_only', f'雲端為舊版腳本，已合併 {new_cnt} 條雲端新規則（請更新 RulesCode.gs v6.7.0 以啟用完整規則表同步覆寫本機檔）'
            if not quiet:
                self.log(f'雲端規則同步失敗：{err_txt}')
            return False, 'error', err_txt

        if res.get('sheet_url'):
            cfg['sheet_url'] = res['sheet_url']

        # 同時更新「新增規則清單」快取
        new_rows = res.get('new_rules_rows') or []
        cloud_new = cloud_rows_to_rules(new_rows)
        self._cloud_rules_cache = cloud_new
        self._cloud_rules_ts = time.monotonic()

        if not res.get('has_full_rules'):
            self.remember_setting('rules_cloud', cfg)
            new_cnt = self.apply_merged_rules(rebuild_plan=bool(getattr(self, 'pairs', None)))
            if res.get('publishing'):
                return True, 'new_only', f'管理員正在發佈正式規則（或上次發佈沒有完成），先沿用本機規則表，已合併 {new_cnt} 條雲端新規則'
            return True, 'new_only', f'雲端僅含「新增規則清單」（未含完整規則工作表），已合併 {new_cnt} 條雲端新規則'

        target_path = Path(self.rules_path) if self.rules_path else (RULES_DIR / DEFAULT_REPAIR_NAME)
        cloud_rev, cloud_print = int(res.get('rules_rev') or 0), rule_sync.fingerprint(res.get('sheets'))
        if target_path.is_file() and not replace:
            try:
                local_print, local_rev = run_bg(rule_sync.local_fingerprint, target_path), rule_sync.read_rev(target_path)
            except FILE_ERRORS as error:
                return False, 'error', f'讀不到本機規則表，沒有更新：{error}'
            action, reason = rule_sync.decide(local_print, cloud_print, local_rev, cloud_rev, self.rules_sync_base(), self.rules_admin())
            if action != rule_sync.DOWNLOAD:
                if action == rule_sync.SAME:
                    self.remember_rules_base(local_print, cloud_print)
                self.remember_setting('rules_cloud', cfg)
                new_cnt = self.apply_merged_rules(rebuild_plan=bool(getattr(self, 'pairs', None)))
                extra = f'，另合併 {new_cnt} 條雲端新規則' if new_cnt else ''
                if action == rule_sync.SAME:
                    return True, 'same', f'本機規則表已是最新{extra}'
                hint = '；確定本機正確時，請到「劣化規則與維修單價管理」發佈到雲端' if self.rules_admin() else ''
                return True, 'kept', f'{reason}，保留本機規則表沒有覆蓋{hint}{extra}'
        try:
            info = sync_full_rules_to_local_xlsx(res, target_path, backup_dir=BACKUP_DIR, rev=cloud_rev)
        except PermissionError as error:
            msg = str(error)
            if not quiet:
                self.log(f'雲端規則寫回本機檔失敗：{msg}')
            return False, 'error', msg
        except RulesCloudError as error:
            msg = str(error)
            if not quiet:
                self.log(f'雲端規則同步中止：{msg}')
            return False, 'error', msg

        cfg['last_sync_at'] = datetime.now().strftime('%Y-%m-%d %H:%M')
        self.remember_setting('rules_cloud', cfg)
        self.remember_rules_base(rule_sync.local_fingerprint(target_path), cloud_print)
        self.reload_rules_file(target_path, sync_cloud=False)
        extra_new = f' ＋ 雲端待審核新規則 {self.cloud_rules_count} 條' if self.cloud_rules_count else ''
        bk_note = f'（舊檔已備份至 {info["backup_path"].name}）' if info.get('backup_path') else ''
        msg = (
            f'已同步雲端完整規則表並更新本機檔 {target_path.name}：'
            f'{info["sheet_count"]} 個工作表、{len(self._local_rules)} 條規則{extra_new}{bk_note}'
        )
        return True, 'full_synced', msg

    def refresh_cloud_rules_bg(self, force=False):
        """背景同步 Google 試算表規則（完整規則表會自動更新本機備份檔；舊版則合併新增規則清單，不阻塞畫面）。"""
        if self.rules_cloud_client() is None:
            return False
        prev_cnt = int(getattr(self, 'cloud_rules_count', 0) or 0)
        try:
            ok, mode, msg = self.sync_cloud_full_rules(force=force, quiet=True)
        except BackgroundInterrupted:                  # 同步途中關閉程式：本機規則表未改動，下次啟動再同步
            return False
        if not ok:
            if force and mode == 'error':
                self.log(f'雲端規則同步失敗（持續使用本機備份檔）：{msg}')
            return False
        if mode in ('full_synced', 'kept'):
            self.log(f'規則表雲端同步：{msg}')
        elif mode == 'new_only' and (self.cloud_rules_count or force or self.cloud_rules_count != prev_cnt):
            self.log(f'規則表雲端同步：{msg}')
        return True

    def reload_rules_file(self, path=None, sync_cloud=True):
        """重新讀取本機規則表（或改用 path）並同步合併 Google 雲端新規則；回傳是否讀到規則。"""
        if path:
            self.rules_path = Path(path)
        local_rules, self.rules_error = load_rules_checked(self.rules_path)
        self._local_rules = list(local_rules)
        if sync_cloud and self.rules_cloud_client() is not None and self.rules_cloud_config().get('auto', True):
            self.load_cloud_rules(force=False, quiet=True)
        self.apply_merged_rules(rebuild_plan=False)
        if self.rules:
            cloud_note = f' ＋ 雲端新規則 {self.cloud_rules_count} 條' if self.cloud_rules_count else ''
            self.log(f'規則表：已讀取 {self.rules_path.name}（本機 {len(self._local_rules)} 條{cloud_note}，共 {len(self.rules)} 條）')
            if self.pairs:
                self.build_fill_plan()                     # 依新規則重新整理填寫清單
        else:
            self.log(f'規則表：沒有讀到規則：{self.rules_error}')
        return bool(self.rules)

    def rules_cloud_config(self):
        cfg = self.layout_ratios().get('rules_cloud')
        return dict(cfg) if isinstance(cfg, dict) else {'url': '', 'token': '', 'auto': True, 'sheet_url': ''}

    def rules_cloud_client(self):
        from ..core.rule_cloud import RulesCloudClient
        cfg = self.rules_cloud_config()
        url = str(cfg.get('url') or '').strip()
        return RulesCloudClient(url, str(cfg.get('token') or '').strip(), admin_token=self.rules_admin()) if url else None

    def rules_admin(self) -> str:
        """管理員金鑰（沒有設定時是空字串）；只存在這台電腦，不隨「匯出連線」帶出。"""
        saved = self.layout_ratios().get('rules_admin')
        return str(saved.get('token') or '').strip() if isinstance(saved, dict) else ''

    def rules_locked(self) -> bool:
        """已連雲端但沒有管理員金鑰：正式規則不能修改，新的劣化只寫入雲端「新增規則清單」。"""
        return self.rules_cloud_client() is not None and not self.rules_admin()

    def rules_sync_base(self) -> dict:
        """上次同步或發佈時兩邊內容的指紋；換了雲端連線就不採用。"""
        saved = self.layout_ratios().get('rules_sync')
        return saved if isinstance(saved, dict) and saved.get('url') == self.rules_cloud_config().get('url') else {}

    def remember_rules_base(self, local, cloud):
        base = {'url': self.rules_cloud_config().get('url'), 'local': local, 'cloud': cloud}
        if base != self.rules_sync_base():
            self.remember_setting('rules_sync', base)

    def sync_rules_to_cloud(self, added, source_label='程式手動新增', force=False):
        """將新規則自動同步匯入 Google 規則管理試算表「新增規則清單」。回傳 (ok, message)。"""
        from ..core.rule_cloud import RulesCloudError, build_cloud_rule_row
        cfg = self.rules_cloud_config()
        if not force and not cfg.get('auto', True):
            return False, '未啟用自動同步雲端'
        client = self.rules_cloud_client()
        if client is None:
            return False, '尚未設定 Google 規則管理表連線'
        rows = [build_cloud_rule_row(rid, sheet, rule, source_label=source_label) for rid, sheet, rule in added]
        if not rows:
            return True, ''
        try:
            res = run_bg(client.append_rules, rows)
        except RulesCloudError as error:
            self.log(f'規則同步至 Google 試算表失敗：{error}')
            return False, str(error)
        if res.get('sheet_url'):
            cfg['sheet_url'] = res['sheet_url']
            self.remember_setting('rules_cloud', cfg)
        msg = f"已同步至 Google「新增規則清單」（新增 {res.get('added', 0)} 條" + (
            f"，略過重複 {res.get('skipped', 0)} 條" if res.get('skipped') else ''
        ) + '）'
        self.log(f'規則表雲端同步：{msg}')
        return True, msg

    def sync_expansions_to_cloud(self, exp_rows, force=False):
        """將相似既有規則的新劣化寫法自動寫入 Google 試算表「既有規則擴建」。回傳 (ok, message)。"""
        from ..core.rule_cloud import RulesCloudError
        cfg = self.rules_cloud_config()
        if not force and not cfg.get('auto', True):
            return False, '未啟用自動同步雲端'
        client = self.rules_cloud_client()
        if client is None:
            return False, '尚未設定 Google 規則管理表連線'
        if not exp_rows:
            return True, ''
        try:
            res = run_bg(client.append_expansions, exp_rows)
        except RulesCloudError as error:
            self.log(f'既有規則擴建同步至 Google 試算表失敗：{error}')
            return False, str(error)
        if res.get('sheet_url'):
            cfg['sheet_url'] = res['sheet_url']
            self.remember_setting('rules_cloud', cfg)
        msg = f"已同步至 Google「既有規則擴建」（新增 {res.get('added', 0)} 條" + (
            f"，略過重複 {res.get('skipped', 0)} 條" if res.get('skipped') else ''
        ) + '）'
        self.log(f'規則表雲端同步：{msg}')
        return True, msg

    def resolve_missing_rules_dialog(self, additions):
        """未在規則表內的劣化處理視窗（v4.11）：
        對每筆缺少規則的新劣化，自動搜尋同構件相近規則（工法一致／類型相同／敘述相近），
        讓使用者選擇：① 補充關鍵字至既有規則（避免重複建規則）、② 檢視修改表單後新增為新規則（連動雲端）、或 ③ 暫不處理。
        回傳 {'enrich': [...], 'add': [...], 'decline': [...]} 或 None（使用者全部取消）。"""
        from ..core.rule_add import remark_template, similar_existing_rules

        dialog = QDialog(self)
        dialog.setWindowTitle('新劣化規則補充與管理（支援補充既有規則關鍵字或編輯新增）')
        outer = QVBoxLayout(dialog)
        outer.setContentsMargins(12, 10, 12, 10)
        outer.setSpacing(8)

        intro = QLabel(
            f'本次掃描發現 <b>{len(additions)}</b> 種尚未命中規則表的劣化敘述。'
            '若只是敘述寫法不同但<b>維修工法一致</b>，建議直接「補充關鍵字到既有相近規則」以免規則表膨脹；'
            '若屬全新工法／單價，則可檢視修改欄位後「新增為新規則」（皆自動備份寫入並同步 Google 規則管理表）。'
        )
        intro.setWordWrap(True)
        intro.setStyleSheet('color:#334155;')
        outer.addWidget(intro)

        all_methods = sorted({str(r.get('method') or '').strip() for r in (self.rules or ()) if str(r.get('method') or '').strip()})

        # 為每筆新劣化初始化狀態與相似規則候選
        states = []
        for rule in additions:
            sims = similar_existing_rules(rule, self.rules, limit=6)
            best_sim = sims[0] if sims else None
            # 若最高分相近規則達 50 分（例：工法一致或類型+敘述高度相近），預設推薦「補充關鍵字」
            default_action = 'enrich' if (best_sim and best_sim['score'] >= 50) else 'add'
            states.append({
                'orig': rule,
                'sims': sims,
                'action': default_action,                      # 'enrich' | 'add' | 'skip'
                'selected_sim_idx': 0 if sims else -1,
                'enrich_kw': str(rule.get('劣化樣態') or '').strip(),
                'form': {
                    'component': str(rule.get('component') or '').strip(),
                    '劣化類型': str(rule.get('劣化類型') or '').strip(),
                    '劣化樣態': str(rule.get('劣化樣態') or '').strip(),
                    '維修工法': str(rule.get('維修工法') or '').strip(),
                    '維修單位': str(rule.get('維修單位') or '').strip(),
                    '單價': str(rule.get('單價') or '').strip(),
                    '處理方式': str(rule.get('處理方式') or '自動').strip(),
                    '任一關鍵字': str(rule.get('任一關鍵字') or rule.get('劣化樣態') or '').strip(),
                    '備註範本': str(rule.get('備註範本') or '').strip(),
                    '說明': str(rule.get('origin') or '').rstrip('；'),
                },
            })

        body = QHBoxLayout()
        body.setSpacing(10)

        # 左側：待處理新劣化清單（多筆時一眼切換）
        left_list = QListWidget()
        left_list.setMinimumWidth(210)
        left_list.setMaximumWidth(250)
        if len(states) > 1:
            body.addWidget(left_list)

        # 右側：詳細處置面板
        right_panel = QWidget()
        rp = QVBoxLayout(right_panel)
        rp.setContentsMargins(0, 0, 0, 0)
        rp.setSpacing(8)

        ctx_card = QFrame()
        ctx_card.setObjectName('AnchorCard')
        cc_lay = QVBoxLayout(ctx_card)
        cc_lay.setContentsMargins(10, 7, 10, 7)
        ctx_lbl = QLabel('')
        ctx_lbl.setWordWrap(True)
        ctx_lbl.setStyleSheet('color:#1e3a5f; border:none;')
        cc_lay.addWidget(ctx_lbl)
        rp.addWidget(ctx_card)

        # 動作單選列
        act_grp = QButtonGroup(dialog)
        rb_enrich = QRadioButton('🔗 補充關鍵字到既有相近規則（推薦，不重複建規則）')
        rb_add = QRadioButton('＋ 新增為規則表新規則（可先修改欄位）')
        rb_skip = QRadioButton('⏭ 暫不處理（留待人工核對）')
        act_grp.addButton(rb_enrich, 0)
        act_grp.addButton(rb_add, 1)
        act_grp.addButton(rb_skip, 2)
        act_row = QVBoxLayout()
        act_row.setSpacing(4)
        act_row.addWidget(rb_enrich)
        act_row.addWidget(rb_add)
        act_row.addWidget(rb_skip)
        rp.addLayout(act_row)

        # ── 模式 A 面板：相近既有規則清單 ＋ 補充關鍵字輸入 ──
        enrich_box = QGroupBox('相近既有規則建議（點選要補充關鍵字的規則）')
        eb_lay = QVBoxLayout(enrich_box)
        eb_lay.setContentsMargins(8, 10, 8, 8)
        eb_lay.setSpacing(6)
        sim_tbl = QTableWidget(0, 4)
        sim_tbl.setHorizontalHeaderLabels(('劣化ID', '既有劣化樣態', '維修工法／單位單價', '推薦理由'))
        sim_tbl.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        sim_tbl.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        sim_tbl.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        sim_tbl.setAlternatingRowColors(True)
        sim_tbl.verticalHeader().setVisible(False)
        sim_tbl.verticalHeader().setDefaultSectionSize(28)
        sh = sim_tbl.horizontalHeader()
        sh.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        sh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        sh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        sh.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        sim_tbl.setColumnWidth(0, 62)
        sim_tbl.setMinimumHeight(140)
        eb_lay.addWidget(sim_tbl)

        kw_row = QHBoxLayout()
        kw_row.addWidget(QLabel('欲補充的關鍵字'))
        e_kw = QLineEdit()
        e_kw.setPlaceholderText('輸入要加入該規則「任一關鍵字」的詞彙（例：AC表面網裂）')
        kw_row.addWidget(e_kw, 1)
        eb_lay.addLayout(kw_row)
        rp.addWidget(enrich_box)

        # ── 模式 B 面板：可編輯新規則表單（與劣化管理表新增表單一致） ──
        add_box = QGroupBox('新規則欄位（可直接修正後寫入本機 v3 規則表並同步雲端）')
        ab = QGridLayout(add_box)
        ab.setContentsMargins(10, 10, 10, 8)
        ab.setHorizontalSpacing(8)
        ab.setVerticalSpacing(6)
        f_comp = QLineEdit()
        f_det = QLineEdit()
        f_pat = QLineEdit()
        f_method = QComboBox()
        f_method.setEditable(True)
        f_method.addItems([''] + all_methods)
        f_unit = QComboBox()
        f_unit.setEditable(True)
        f_unit.addItems(['平方公尺', '公尺', '立方公尺', '處', '式', '個', '支', '組', '座', '塊'])
        f_price = QLineEdit()
        f_mode = QComboBox()
        f_mode.addItems(['自動', '需確認'])
        f_any = QLineEdit()
        f_tpl = QLineEdit()
        f_note = QLineEdit()

        ab.addWidget(QLabel('適用構件'), 0, 0)
        ab.addWidget(f_comp, 0, 1)
        ab.addWidget(QLabel('劣化類型'), 0, 2)
        ab.addWidget(f_det, 0, 3)
        ab.addWidget(QLabel('劣化樣態'), 1, 0)
        ab.addWidget(f_pat, 1, 1, 1, 3)
        ab.addWidget(QLabel('維修工法'), 2, 0)
        ab.addWidget(f_method, 2, 1, 1, 3)
        u_sub = QHBoxLayout()
        u_sub.addWidget(f_unit, 1)
        u_sub.addWidget(QLabel('單價'))
        u_sub.addWidget(f_price, 1)
        u_sub.addWidget(QLabel('處理方式'))
        u_sub.addWidget(f_mode)
        ab.addWidget(QLabel('維修單位'), 3, 0)
        ab.addLayout(u_sub, 3, 1, 1, 3)
        ab.addWidget(QLabel('任一關鍵字'), 4, 0)
        ab.addWidget(f_any, 4, 1)
        ab.addWidget(QLabel('備註範本'), 4, 2)
        ab.addWidget(f_tpl, 4, 3)
        ab.addWidget(QLabel('補充說明'), 5, 0)
        ab.addWidget(f_note, 5, 1, 1, 3)
        ab.setColumnStretch(1, 1)
        ab.setColumnStretch(3, 1)
        rp.addWidget(add_box)
        rp.addStretch()

        body.addWidget(right_panel, 1)
        outer.addLayout(body, 1)

        cur_idx = {'i': 0, 'loading': False}
        bold_font = QFont()
        bold_font.setBold(True)

        def refresh_left_list():
            return self._resolve_missing_rules_dialog_refresh_left_list(
                cur_idx=cur_idx,
                left_list=left_list,
                states=states,
            )

        def save_current():
            return self._resolve_missing_rules_dialog_save_current(
                cur_idx=cur_idx,
                e_kw=e_kw,
                f_any=f_any,
                f_comp=f_comp,
                f_det=f_det,
                f_method=f_method,
                f_mode=f_mode,
                f_note=f_note,
                f_pat=f_pat,
                f_price=f_price,
                f_tpl=f_tpl,
                f_unit=f_unit,
                rb_add=rb_add,
                rb_enrich=rb_enrich,
                refresh_left_list=refresh_left_list,
                sim_tbl=sim_tbl,
                states=states,
            )

        def update_panels():
            return self._resolve_missing_rules_dialog_update_panels(
                add_box=add_box,
                enrich_box=enrich_box,
                rb_add=rb_add,
                rb_enrich=rb_enrich,
            )

        def load_index(idx):
            return self._resolve_missing_rules_dialog_load_index(
                idx,
                bold_font=bold_font,
                ctx_lbl=ctx_lbl,
                cur_idx=cur_idx,
                e_kw=e_kw,
                f_any=f_any,
                f_comp=f_comp,
                f_det=f_det,
                f_method=f_method,
                f_mode=f_mode,
                f_note=f_note,
                f_pat=f_pat,
                f_price=f_price,
                f_tpl=f_tpl,
                f_unit=f_unit,
                rb_add=rb_add,
                rb_enrich=rb_enrich,
                rb_skip=rb_skip,
                refresh_left_list=refresh_left_list,
                sim_tbl=sim_tbl,
                states=states,
                update_panels=update_panels,
            )

        def on_left_row(row):
            return self._resolve_missing_rules_dialog_on_left_row(
                row,
                cur_idx=cur_idx,
                load_index=load_index,
                save_current=save_current,
            )

        left_list.currentRowChanged.connect(on_left_row)
        act_grp.idClicked.connect(lambda *_: (update_panels(), save_current()))
        sim_tbl.currentCellChanged.connect(lambda *_: save_current())
        for w in (e_kw, f_comp, f_det, f_pat, f_price, f_any, f_tpl, f_note):
            w.textEdited.connect(lambda *_: save_current())
        f_method.currentTextChanged.connect(lambda *_: save_current())
        f_unit.currentTextChanged.connect(lambda *_: (
            f_tpl.setText(remark_template(f_unit.currentText().strip(), f_pat.text().strip()))
            if (not cur_idx['loading'] and f_pat.text().strip()) else None,
            save_current(),
        ))
        f_mode.currentTextChanged.connect(lambda *_: save_current())

        # 底部操作列
        btn_manage = QPushButton('⚙ 開啟完整劣化管理視窗…')
        btn_manage.setToolTip('開啟完整「劣化規則與維修單價管理」視窗檢視規則表與雲端連線設定')
        btn_manage.clicked.connect(self.rules_dialog)
        btn_skip_all = QPushButton('全部暫不處理')
        btn_apply = QPushButton('✓ 套用設定並更新規則表')
        theme.send(btn_apply)
        btn_skip_all.clicked.connect(dialog.reject)
        btn_apply.clicked.connect(lambda: (save_current(), dialog.accept()))

        footer = QHBoxLayout()
        footer.setSpacing(8)
        footer.addWidget(btn_manage)
        footer.addStretch()
        footer.addWidget(btn_skip_all)
        footer.addWidget(btn_apply)
        outer.addLayout(footer)

        load_index(0)
        dialog.resize(860 if len(states) > 1 else 740, 560)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return None

        plan = {'enrich': [], 'add': [], 'decline': []}
        for st in states:
            orig = st['orig']
            if st['action'] == 'enrich' and st['sims'] and 0 <= st['selected_sim_idx'] < len(st['sims']) and st['enrich_kw']:
                sim = st['sims'][st['selected_sim_idx']]
                plan['enrich'].append({
                    'rule_id': sim['rule_id'],
                    'sheet': sim['sheet'],
                    'keyword': st['enrich_kw'],
                    'orig': orig,
                })
            elif st['action'] == 'add':
                fm = st['form']
                if not (fm['component'] and fm['劣化類型'] and fm['劣化樣態'] and fm['維修工法'] and fm['維修單位']):
                    plan['decline'].append(orig)
                    continue
                try:
                    pv = float(fm['單價'])
                    price_num = int(pv) if pv.is_integer() else pv
                except ValueError:
                    price_num = fm['單價']
                new_rule = dict(orig)
                new_rule.update({
                    'component': fm['component'],
                    '劣化類型': fm['劣化類型'],
                    '劣化樣態': fm['劣化樣態'],
                    '維修工法': fm['維修工法'],
                    '維修單位': fm['維修單位'],
                    '單價': price_num,
                    '處理方式': fm['處理方式'],
                    '任一關鍵字': fm['任一關鍵字'] or fm['劣化樣態'],
                    '備註範本': fm['備註範本'] or remark_template(fm['維修單位'], fm['劣化樣態']),
                    '說明': fm['說明'],
                    'kind': '手動新增',
                    'source': '掃描互動新增',
                })
                plan['add'].append(new_rule)
            else:
                plan['decline'].append(orig)
        return plan
