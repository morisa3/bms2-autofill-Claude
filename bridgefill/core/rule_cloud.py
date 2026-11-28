"""規則表新規則雲端管理（Google 試算表 Apps Script）與制式範本 Excel 產生器。

用途：
- 團隊將「橋梁劣化新規則管理表範本.xlsx」上傳至 Google 雲端硬碟並以 Google 試算表開啟；
- 貼上 tools/google_sheets/RulesCode.gs 部署為 Web App；
- 每當使用者在程式「規則表 → ＋ 新增新規則」手動新增，或掃描時程式自動新增新規則，
  除寫入本機規則表外，亦自動透過 Apps Script 匯入團隊 Google 規則管理表，方便集中審核與維護。
本模組只使用 Python 標準函式庫與 openpyxl，不依賴 Qt。
"""
import json
import re
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from .rules_v2 import V3_EXTRA_UNIT_COL, V3_UNIT_COLUMNS

TEMPLATE_SHEET = '新增規則清單'
GUIDE_SHEET = '使用與雲端連線說明'

TEMPLATE_COLUMNS = (
    ('狀態', 13),
    ('新增日期', 14),
    ('來源', 18),
    ('目標工作表', 22),
    ('劣化ID', 11),
    ('適用構件', 16),
    ('劣化類型', 24),
    ('劣化樣態', 24),
    ('維修工法', 30),
    ('處單價', 11),
    ('平方公尺單價', 14),
    ('公尺單價', 11),
    ('立方公尺單價', 14),
    ('式單價', 11),
    ('其他單位單價', 16),
    ('處理方式', 11),
    ('任一關鍵字', 22),
    ('必要關鍵字', 16),
    ('排除關鍵字', 16),
    ('備註範本', 28),
    ('說明', 34),
)

TEMPLATE_HEADERS = tuple(name for name, _ in TEMPLATE_COLUMNS)


class RulesCloudError(RuntimeError):
    """Google 規則管理試算表連線或寫入錯誤。"""


def build_cloud_rule_row(rule_id, sheet_title, rule, source_label='程式手動新增'):
    """將新規則轉為符合 Google 制式規則管理表欄位的 dict。"""
    unit_col_map = {u: col for col, u in V3_UNIT_COLUMNS}
    row = {h: '' for h in TEMPLATE_HEADERS}
    row['狀態'] = '待審核'
    row['新增日期'] = datetime.now().strftime('%Y-%m-%d %H:%M')
    row['來源'] = source_label
    row['目標工作表'] = str(sheet_title or '').strip()
    row['劣化ID'] = str(rule_id or '').strip()
    row['適用構件'] = str(rule.get('component') or rule.get('適用構件') or '').strip()
    row['劣化類型'] = str(rule.get('劣化類型') or '').strip()
    row['劣化樣態'] = str(rule.get('劣化樣態') or '').strip()
    row['維修工法'] = str(rule.get('維修工法') or '').strip()
    row['處理方式'] = str(rule.get('處理方式') or '自動').strip()
    row['任一關鍵字'] = str(rule.get('任一關鍵字') or row['劣化樣態']).strip()
    row['必要關鍵字'] = str(rule.get('必要關鍵字') or '').strip()
    row['排除關鍵字'] = str(rule.get('排除關鍵字') or '').strip()
    row['備註範本'] = str(rule.get('備註範本') or '').strip()
    row['說明'] = str(rule.get('說明') or rule.get('origin') or '').strip()

    # 寫入對應單位單價欄（支援單一單位或已指定多單位欄）
    for col_name, _ in V3_UNIT_COLUMNS:
        if rule.get(col_name) not in (None, ''):
            row[col_name] = str(rule[col_name]).strip()
    if rule.get(V3_EXTRA_UNIT_COL) not in (None, ''):
        row[V3_EXTRA_UNIT_COL] = str(rule[V3_EXTRA_UNIT_COL]).strip()

    unit = str(rule.get('維修單位') or '').strip()
    price = rule.get('單價')
    if unit and price not in (None, ''):
        price_str = str(price).strip()
        if unit in unit_col_map and not row[unit_col_map[unit]]:
            row[unit_col_map[unit]] = price_str
        elif unit not in unit_col_map and not row[V3_EXTRA_UNIT_COL]:
            row[V3_EXTRA_UNIT_COL] = f'{unit}:{price_str}'
    return row


class RulesCloudClient:
    """與 Google 規則管理試算表 Apps Script（RulesCode.gs）溝通的用戶端。"""

    def __init__(self, url, token='', timeout=25):
        self.url = (url or '').strip()
        self.token = (token or '').strip()
        self.timeout = timeout

    def _call(self, payload):
        if not self.url:
            raise RulesCloudError('尚未設定 Google 規則管理表 Apps Script 網址')
        if not re.match(r'^https?://', self.url, re.I):
            raise RulesCloudError(f'Apps Script 網址格式不正確：{self.url}')
        body = json.dumps({**payload, 'token': self.token}, ensure_ascii=False).encode('utf-8')
        request = urllib.request.Request(
            self.url, data=body, method='POST',
            headers={'Content-Type': 'application/json; charset=utf-8', 'Accept': 'application/json'},
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read().decode('utf-8', errors='replace')
        except urllib.error.HTTPError as error:
            detail = error.read().decode('utf-8', errors='replace')[:260]
            raise RulesCloudError(f'Google 試算表回應錯誤（HTTP {error.code}）：{detail or error.reason}') from error
        except urllib.error.URLError as error:
            raise RulesCloudError(f'無法連線到 Google 規則管理表：{error.reason}') from error
        except TimeoutError as error:
            raise RulesCloudError('連線 Google 規則管理表逾時，請稍後再試') from error
        try:
            data = json.loads(raw)
        except ValueError as error:
            snippet = raw.strip()[:160].replace('\n', ' ')
            raise RulesCloudError(f'Google 試算表回傳格式異常（請確認 Web App 存取權限設為「所有人」）：{snippet}') from error
        if not isinstance(data, dict) or not data.get('ok'):
            raise RulesCloudError(data.get('error') if isinstance(data, dict) else 'Google 試算表回傳未知錯誤')
        return data

    def ping(self):
        """測試連線，回傳 {'ok': True, 'title': ..., 'sheet_url': ..., 'count': ...}。"""
        return self._call({'action': 'ping'})

    def append_rules(self, rows):
        """將一條或多條新規則 dict 寫入雲端「新增規則清單」工作表。"""
        return self._call({
            'action': 'append_rules',
            'headers': list(TEMPLATE_HEADERS),
            'rows': list(rows),
        })

    def list_rules(self):
        """讀取雲端目前已記錄的新規則清單。"""
        return self._call({'action': 'list_rules'})


def generate_rules_cloud_template(output_path):
    """產生可上傳 Google 雲端硬碟轉為 Google 試算表的制式規則管理表（.xlsx）。回傳寫出路徑。"""
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()

    thin = Side(style='thin', color='CBD5E1')
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    head_fill = PatternFill('solid', fgColor='1E3A5F')
    head_font = Font(name='微軟正黑體', size=10, bold=True, color='FFFFFF')
    data_font = Font(name='微軟正黑體', size=10)
    example_fill = PatternFill('solid', fgColor='F8FAFC')
    pending_fill = PatternFill('solid', fgColor='FFF2CC')
    center = Alignment(horizontal='center', vertical='center', wrap_text=True)
    left = Alignment(horizontal='left', vertical='center', wrap_text=True)

    # ── 工作表 1：新增規則清單 ──
    ws = wb.active
    ws.title = TEMPLATE_SHEET
    for col_idx, (col_name, width) in enumerate(TEMPLATE_COLUMNS, 1):
        cell = ws.cell(1, col_idx, col_name)
        cell.font = head_font
        cell.fill = head_fill
        cell.border = border
        cell.alignment = center
        ws.column_dimensions[get_column_letter(col_idx)].width = width
    ws.row_dimensions[1].height = 28

    examples = [
        {
            '狀態': '範例（可刪除）',
            '新增日期': '2026-11-28 09:00',
            '來源': '程式手動新增',
            '目標工作表': '主梁或橫隔梁或橋面版',
            '劣化ID': '13-99',
            '適用構件': '主梁',
            '劣化類型': '混凝土剝落、破碎、鋼筋、鋼腱或錨碇外露、銹蝕',
            '劣化樣態': '混凝土局部剝落',
            '維修工法': '混凝土修復，蜂窩及剝落修補，水刀鑿除',
            '平方公尺單價': 4500,
            '處理方式': '自動',
            '任一關鍵字': '混凝土局部剝落、局部剝落',
            '備註範本': '{位置} {樣態}。(m*m)*1',
            '說明': '此列為格式範例，確認無誤可刪除；程式自動匯入時會自動補在最後一列並標黃底「待審核」',
        },
        {
            '狀態': '範例（可刪除）',
            '新增日期': '2026-11-28 09:05',
            '來源': '自動偵測新增',
            '目標工作表': '引道路堤',
            '劣化ID': '1-99',
            '適用構件': '引道路堤',
            '劣化類型': '路堤損傷',
            '劣化樣態': 'AC表面網狀龜裂',
            '維修工法': '鋪設瀝青混凝土鋪面，粗粒料9.5mm，針入度60-70',
            '平方公尺單價': 350,
            '處理方式': '自動',
            '任一關鍵字': 'AC表面網狀龜裂、網狀龜裂',
            '備註範本': '{位置} {樣態}。(m*m)*1',
            '說明': '欄位順序與劣化說明與維修單價v3.xlsx對齊，審核後可直接複製欄位併入正式v3規則表',
        },
    ]
    centered_cols = {'狀態', '新增日期', '來源', '劣化ID', '處單價', '平方公尺單價', '公尺單價',
                     '立方公尺單價', '式單價', '處理方式'}
    for r_idx, sample in enumerate(examples, 2):
        for c_idx, col_name in enumerate(TEMPLATE_HEADERS, 1):
            val = sample.get(col_name, '')
            cell = ws.cell(r_idx, c_idx, val if val != '' else None)
            cell.font = data_font
            cell.border = border
            cell.fill = pending_fill if col_name == '狀態' else example_fill
            cell.alignment = center if col_name in centered_cols else left
        ws.row_dimensions[r_idx].height = 30

    ws.freeze_panes = 'D2'
    ws.auto_filter.ref = f'A1:{get_column_letter(len(TEMPLATE_COLUMNS))}200'

    dv_status = DataValidation(type='list', formula1='"待審核,已核准併入v3,已合併重複,略過"', allow_blank=True)
    dv_mode = DataValidation(type='list', formula1='"自動,需確認"', allow_blank=True)
    ws.add_data_validation(dv_status)
    ws.add_data_validation(dv_mode)
    dv_status.add('A2:A1000')
    dv_mode.add(f'{get_column_letter(TEMPLATE_HEADERS.index("處理方式") + 1)}2:{get_column_letter(TEMPLATE_HEADERS.index("處理方式") + 1)}1000')

    # ── 工作表 2：使用與雲端連線說明 ──
    gs = wb.create_sheet(GUIDE_SHEET)
    guide_rows = [
        ('公路橋梁填報助手 — 規則表雲端管理（Google 試算表）設定步驟', ''),
        ('步驟 1', '將本檔案「橋梁劣化新規則管理表範本.xlsx」上傳至 Google 雲端硬碟。'),
        ('步驟 2', '在雲端硬碟中雙擊開啟 → 點上方「檔案」→「另存為 Google 試算表」（請使用轉換後的 Google 試算表進行後續步驟）。'),
        ('步驟 3', '在該 Google 試算表點上方選單「擴充功能」→「Apps Script」，清空預設內容，貼入專案內 tools\\google_sheets\\RulesCode.gs 全部程式碼。'),
        ('步驟 4', '將程式碼最上方 SECRET_TOKEN 改為你們團隊自訂的金鑰密碼（例如 BridgeRules2026），按「儲存」。'),
        ('步驟 5', '點右上角「部署」→「新增部署作業」→ 類型選「網頁應用程式」→ 執行身分選「我」、誰可以存取選「所有人」→ 完成授權後複製「網頁應用程式網址」。'),
        ('步驟 6', '開啟公路橋梁填報助手 →「其他功能」→「⚙ 設定」→「規則表（劣化說明與維修單價）…」→ 貼入網址與金鑰 → 按「測試連線」。'),
        ('運作方式', '日後只要在程式「新增新規則」或掃描時確認補充新劣化，就會自動寫入本機 v3 規則表並同步新增一列到本試算表「新增規則清單」（自動去重、黃底標記「待審核」）。'),
        ('定期維護', '管理者可在雲端檢視「待審核」規則，將欄位直接複製貼回正式版「劣化說明與維修單價v3.xlsx」，並把該列狀態改為「已核准併入v3」。'),
    ]
    gs.column_dimensions['A'].width = 16
    gs.column_dimensions['B'].width = 96
    for idx, (step, desc) in enumerate(guide_rows, 1):
        c1, c2 = gs.cell(idx, 1, step), gs.cell(idx, 2, desc)
        if idx == 1:
            gs.merge_cells('A1:B1')
            c1.font = Font(name='微軟正黑體', size=12, bold=True, color='FFFFFF')
            c1.fill = head_fill
            c1.alignment = left
            gs.row_dimensions[1].height = 30
        else:
            c1.font = Font(name='微軟正黑體', size=10, bold=True, color='1E3A5F')
            c2.font = data_font
            c1.alignment = center
            c2.alignment = left
            c1.border = border
            c2.border = border
            gs.row_dimensions[idx].height = 28

    wb.save(output_path)
    return output_path
