"""v5.5.000.0 測試：雲端優先劣化規則管理、既有規則擴建靜默分流、雲端新規則合併讀取與三工作表範本。"""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from openpyxl import load_workbook

from bridgefill.core.editing import load_rules_checked, rules_file
from bridgefill.core.fill import NO_RULE
from bridgefill.core.google_sync import RULES_SCRIPT_VERSION, SCRIPT_VERSION, script_version_warning
from bridgefill.core.matching import Defect, Pair
from bridgefill.core.review import Review
from bridgefill.core.rule_cloud import (
    EXPAND_HEADERS, EXPAND_SHEET, GUIDE_SHEET, TEMPLATE_HEADERS, TEMPLATE_SHEET,
    RulesCloudClient, build_cloud_expansion_row, build_cloud_rule_row,
    cloud_rows_to_rules, generate_rules_cloud_template, merge_local_and_cloud_rules,
)
from bridgefill.ui.fill_mixin import FillMixin
from bridgefill.ui.rules_mixin import RulesMixin


class _FakeStatusBar:
    def __init__(self):
        self.messages = []

    def showMessage(self, msg, _timeout=0):
        self.messages.append(msg)


class _FakeCard:
    def __init__(self):
        self.rules = []

    def set_rules(self, rules):
        self.rules = list(rules)


class _FakeCloudHost(FillMixin, RulesMixin):
    """不啟動真實 QtWebEngine，完整測試 FillMixin + RulesMixin 的靜默雲端分流與合併邏輯。"""
    def __init__(self, local_rules, client):
        self._local_rules = list(local_rules)
        self.rules = list(local_rules)
        self._cloud_rules_cache = []
        self._cloud_rules_ts = 0.0
        self._cloud_reported_rules = set()
        self.declined_rules = set()
        self.cloud_rules_count = 0
        self.rules_path = rules_file()
        self.card = _FakeCard()
        self.review = Review(bridge='測試橋', current_date='2026-12-01', prior_date='2024-12-01')
        self.fill_items = []
        self.pairs = []
        self.logs = []
        self._client = client
        self._cfg = {'url': 'https://script.google.com/macros/s/test/exec', 'token': 'tok', 'auto': True, 'sheet_url': ''}
        self._sb = _FakeStatusBar()
        self.dialog_called = False

    def rules_cloud_config(self):
        return dict(self._cfg)

    def rules_cloud_client(self):
        return self._client

    def remember_setting(self, key, val):
        if key == 'rules_cloud':
            self._cfg = dict(val)

    def log(self, msg):
        self.logs.append(msg)

    def statusBar(self):
        return self._sb

    def isVisible(self):
        return False

    def resolve_missing_rules_dialog(self, additions):
        self.dialog_called = True
        raise AssertionError('v5.5 靜默分流絕不可跳出互動詢問視窗')


class V55CloudRulesTest(unittest.TestCase):
    def test_three_sheet_template_and_shipped_file(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / 'tpl.xlsx'
            generate_rules_cloud_template(out)
            wb = load_workbook(out)
            self.assertEqual(wb.sheetnames, [TEMPLATE_SHEET, EXPAND_SHEET, GUIDE_SHEET])
            self.assertEqual(tuple(c.value for c in wb[TEMPLATE_SHEET][1]), TEMPLATE_HEADERS)
            self.assertEqual(tuple(c.value for c in wb[EXPAND_SHEET][1]), EXPAND_HEADERS)
            self.assertGreaterEqual(wb[EXPAND_SHEET].max_row, 2)

        shipped = Path(__file__).resolve().parents[1] / 'templates' / 'scripts' / '橋梁劣化新規則管理表範本.xlsx'
        wb2 = load_workbook(shipped)
        self.assertEqual(wb2.sheetnames, [TEMPLATE_SHEET, EXPAND_SHEET, GUIDE_SHEET])

    def test_rules_code_gs_v55_and_version_check_split(self):
        root = Path(__file__).resolve().parents[1]
        rules_gs = (root / 'templates' / 'scripts' / 'RulesCode.gs').read_text(encoding='utf-8')
        self.assertIn(f"SCRIPT_VERSION = '{RULES_SCRIPT_VERSION}'", rules_gs)
        for marker in ("EXPAND_SHEET = '既有規則擴建'", 'append_expansions', 'list_expansions', 'expand_count'):
            self.assertIn(marker, rules_gs)

        # Code.gs 維持 5.2.1 不誤報；RulesCode.gs 5.2.1 會正確提醒升級至 5.5.0
        self.assertEqual(script_version_warning({'version': SCRIPT_VERSION}, 'Code.gs'), '')
        self.assertIn(RULES_SCRIPT_VERSION, script_version_warning({'version': '5.2.1'}, 'RulesCode.gs'))
        self.assertEqual(script_version_warning({'version': RULES_SCRIPT_VERSION}, 'RulesCode.gs'), '')

    def test_cloud_rows_to_rules_and_merge_priority(self):
        local_rules, err = load_rules_checked(rules_file())
        self.assertEqual(err, '')
        cloud_rows = [
            {
                '狀態': '範例（可刪除）',
                '適用構件': '主梁',
                '劣化類型': '混凝土剝落',
                '劣化樣態': '範例項目應略過',
                '維修工法': '範例工法',
                '平方公尺單價': '100',
            },
            {
                '狀態': '已核准併入v3',
                '適用構件': '主梁',
                '劣化類型': '混凝土剝落',
                '劣化樣態': '已併入應略過',
                '維修工法': '範例工法',
                '平方公尺單價': '200',
            },
            {
                '狀態': '待審核',
                '劣化ID': 'C-01',
                '適用構件': '主梁',
                '劣化類型': '其他損傷',
                '劣化樣態': '特殊碳纖維補強脫層',
                '維修工法': '碳纖維貼片重新補強',
                '平方公尺單價': '9500',
                '處單價': '12000',
                '處理方式': '自動',
                '任一關鍵字': '碳纖維脫層、碳纖剝離',
                '備註範本': '{位置} {樣態}。(m*m)*1',
            },
        ]
        converted = cloud_rows_to_rules(cloud_rows)
        self.assertEqual(len(converted), 2)   # 平方公尺 + 處，範例與已核准併入v3皆略過
        units = {r['unit']: r['price'] for r in converted}
        self.assertEqual(units, {'平方公尺': '9500', '處': '12000'})
        self.assertEqual(list(converted[0]['components']), ['主梁'])
        self.assertIn('碳纖維脫層', converted[0]['structured']['任一關鍵字'])
        self.assertTrue(converted[0]['cloud'])

        merged = merge_local_and_cloud_rules(local_rules, converted)
        self.assertEqual(len(merged), len(local_rules) + 2)
        self.assertEqual(merged[:len(local_rules)], local_rules)

    def test_build_cloud_expansion_row_fields(self):
        sim = {
            'rule_id': '1-01',
            'sheet': '引道路堤',
            'deterioration': '路堤損傷',
            'pattern': 'AC粒料剝離',
            'method': '舖設瀝青混凝土舖面',
            'units_text': '平方公尺 350',
            'score': 92,
            'reasons': ['維修工法一致', '劣化類型相同'],
        }
        rule = {
            'component': '引道路堤',
            '劣化類型': '路堤損傷',
            '劣化樣態': 'AC局部起砂剝離',
            '維修工法': '舖設瀝青混凝土舖面',
            '維修單位': '平方公尺',
            '單價': '350',
        }
        row = build_cloud_expansion_row(sim, rule, origin='測試橋 2026-12-01 ID 10「橋頭起砂」；', existing_keywords='粒料剝離、鬆散')
        self.assertEqual(row['狀態'], '待審核')
        self.assertEqual(row['既有劣化ID'], '1-01')
        self.assertEqual(row['既有工作表'], '引道路堤')
        self.assertEqual(row['既有任一關鍵字'], '粒料剝離、鬆散')
        self.assertEqual(row['本次新劣化樣態'], 'AC局部起砂剝離')
        self.assertIn('92分', row['相似度／推薦理由'])
        self.assertIn('補充至 1-01', row['建議補充動作'])
        self.assertIn('任一關鍵字', row['建議補充動作'])

    def test_silent_add_missing_rules_routes_new_and_similar_without_popup_or_local_write(self):
        local_rules, err = load_rules_checked(rules_file())
        self.assertEqual(err, '')
        before_mtime = rules_file().stat().st_mtime_ns

        uploaded_new = []
        uploaded_exp = []

        class _MockClient:
            def append_rules(self, rows):
                uploaded_new.extend(rows)
                return {'ok': True, 'added': len(rows), 'skipped': 0, 'sheet_url': 'https://docs.google.com/spreadsheets/d/test'}

            def append_expansions(self, rows):
                uploaded_exp.extend(rows)
                return {'ok': True, 'added': len(rows), 'skipped': 0, 'sheet_url': 'https://docs.google.com/spreadsheets/d/test'}

            def list_rules(self):
                return {'ok': True, 'rows': list(uploaded_new)}

        host = _FakeCloudHost(local_rules, _MockClient())

        # 1) 相似既有規則（引道路堤 + 路堤損傷 + 同工法）→ 寫入「既有規則擴建」
        d_sim = Defect(
            period='本期', row=('approach', '1'), component='引道路堤', label='1', deru='2111',
            deterioration='路堤損傷', method_id='101',
            fields={
                'remark': '橋頭側 AC局部極細起砂剝離測試(2m*1m)',
                'method': '舖設瀝青混凝土舖面，粗粒料9.5mm，針入度60-70',
                'unit': '平方公尺', 'price': '350', 'amount': '2',
            },
        )
        # 2) 全新規則（無任何相似工法與類型）→ 寫入「新增規則清單」並即時合併進 host.rules
        d_new = Defect(
            period='本期', row=('other', '9'), component='其他', label='9', deru='2111',
            deterioration='外星雷射灼傷', method_id='102',
            fields={
                'remark': 'S1 外星雷射微光蝕刻痕跡(1m*1m)',
                'method': '量子奈米鍍膜修復工法',
                'unit': '平方公尺', 'price': '8888', 'amount': '1',
            },
        )
        host.fill_items = [
            SimpleNamespace(reason=f'{NO_RULE}：未命中', pair=Pair(kind='新增', prior=None, current=d_sim), method_id='101'),
            SimpleNamespace(reason=f'{NO_RULE}：未命中', pair=Pair(kind='新增', prior=None, current=d_new), method_id='102'),
        ]

        changed = host.add_missing_rules()
        self.assertTrue(changed)
        self.assertFalse(host.dialog_called)
        self.assertEqual(rules_file().stat().st_mtime_ns, before_mtime)   # 本機 Excel 絕未被改動

        self.assertEqual(len(uploaded_exp), 1)
        self.assertEqual(uploaded_exp[0]['既有劣化ID'], '1-01')
        self.assertIn('起砂剝離', uploaded_exp[0]['本次新劣化樣態'])

        self.assertEqual(len(uploaded_new), 1)
        self.assertEqual(uploaded_new[0]['劣化類型'], '外星雷射灼傷')
        self.assertEqual(uploaded_new[0]['平方公尺單價'], '8888')
        # 新寫入雲端的規則已即時合併入 host.rules 供本次檢核使用
        self.assertEqual(host.cloud_rules_count, 1)
        self.assertTrue(any(r.get('method') == '量子奈米鍍膜修復工法' for r in host.rules))

        # 同一工作階段重複呼叫不重複上傳
        changed_again = host.add_missing_rules()
        self.assertFalse(changed_again)
        self.assertEqual(len(uploaded_new), 1)
        self.assertEqual(len(uploaded_exp), 1)

    def test_apply_merged_rules_does_not_fallback_to_stale_rules_when_local_empty(self):
        """v5.5.001.0 回歸測試：改選讀不到的規則表使 _local_rules 為空時，不可退回舊的 self.rules。"""
        local_rules, err = load_rules_checked(rules_file())
        self.assertEqual(err, '')
        host = _FakeCloudHost(local_rules, None)
        self.assertGreater(len(host.rules), 400)
        # 模擬 reload_rules_file 讀到壞檔：_local_rules 變 []
        host._local_rules = []
        host.apply_merged_rules(rebuild_plan=False)
        self.assertEqual(host.rules, [])
        self.assertEqual(host.card.rules, [])
        self.assertEqual(host.cloud_rules_count, 0)


if __name__ == '__main__':
    unittest.main()
