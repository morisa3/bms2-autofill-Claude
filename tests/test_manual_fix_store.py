"""人工填寫校正寫入總表：Code.gs（node 實際執行）與本機 Excel 結果相同；有人改過不覆寫；原內容可還原。"""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from openpyxl import Workbook, load_workbook

from bridgefill.core import bridge_list as bl
from bridgefill.core import manual_fix as mf
from bridgefill.core import manual_fix_store as store
from bridgefill.core.google_sync import GoogleSheetClient, GoogleSyncError

ROOT = Path(__file__).resolve().parents[1]
HEADS = ['序號', '二代系統ID', '橋梁名稱', '跨越物體', '115年新增劣化\n(U=1)', '115年新增劣化\n(U=2)', '115年新增劣化\n(U≧3)',
         '本期梁下/橋下淨高(m)', '下橋路徑(ABCD)', '系統填寫完成']
ROWS = [[1, 101, '甲橋', '', '無', 'S1-L,R 高度不足(12.2m)＊2', '無', 'H=3.2m', 'A', ''], [2, 102, '乙橋', '', '無', '無', '無', '', 'A', '']]
NEW = {'new1': '本期無新增劣化', 'new2': '1.S1護欄高度不足(115年)', 'new3': '本期無新增劣化'}
OLD = {'new1': '無', 'new2': 'S1-L,R 高度不足(12.2m)＊2', 'new3': '無'}


def item(**kw):
    return {'sheet': '01.甲鄉', 'inventory_id': '101', 'values': NEW, 'old': OLD, **kw}


@unittest.skipUnless(shutil.which('node'), '沒有 node，不能執行 Apps Script')
class GoogleStoreTests(unittest.TestCase):
    def setUp(self):
        self.p = subprocess.Popen(['node', str(ROOT / 'tests/helpers/code_sim.js'), str(ROOT / 'templates/scripts/Code.gs')],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding='utf-8')
        self.addCleanup(lambda: (self.p.stdin.close(), self.p.stdout.close(), self.p.wait()))
        self.ask({'load': {'01.甲鄉': [HEADS, *ROWS]}})
        self.client = GoogleSheetClient('https://example.test', 'k')
        self.client._call = self.call

    def ask(self, req):
        self.p.stdin.write(json.dumps(req, ensure_ascii=False) + '\n')
        self.p.stdin.flush()
        return json.loads(self.p.stdout.readline())

    def call(self, req):
        found = self.ask(req)
        if not found.get('ok'):
            raise GoogleSyncError(found.get('error'))
        return found

    def test_write_keeps_original_and_marks(self):
        self.assertEqual(store.read_google(self.client)[('01.甲鄉', '101')]['values'], OLD)
        self.assertEqual(store.write_google(self.client, [item(), item(inventory_id='999')]), ['', store.MISSING])
        look = self.ask({'look': 1})
        self.assertEqual(look['v'][1][4:7], list(NEW.values()))
        self.assertEqual([look['b'][f'2,{c}'] for c in (5, 6, 7)], [mf.FIX_FILL] * 3)
        self.assertIn('原內容：S1-L,R 高度不足', look['n']['2,6'])
        self.assertEqual(look['b']['2,3'], '#d9ead3')                         # 橋名：劣化、淨高、路徑都有 → 淺薄荷綠
        self.assertEqual(look['v'][2], ROWS[1])                              # 其他橋不動
        self.assertTrue(store.read_google(self.client)[('01.甲鄉', '101')]['pending'])
        # 有人改過：不寫；重複校正保留最早的原內容
        self.assertEqual(store.write_google(self.client, [item()]), [store.CHANGED])
        store.write_google(self.client, [item(old=NEW)])
        self.assertIn('原內容：S1-L,R 高度不足', self.ask({'look': 1})['n']['2,6'])
        # 使用者手動修改：黃底清掉，視為已檢查
        for col in (5, 6, 7):
            self.ask({'edit': [2, col, '無']})
        self.assertTrue(store.read_google(self.client)[('01.甲鄉', '101')]['reviewed'])

    def test_program_sync_clears_mark(self):
        store.write_google(self.client, [item()])
        keys = {f'new{n}': bl.key(bl.COLUMNS[f'new{n}']) for n in (1, 2, 3)}
        self.call({'action': 'sync_bridge', 'sheet': '01.甲鄉', 'inventory_id': '101', 'values': NEW, 'column_keys': keys})
        look = self.ask({'look': 1})
        self.assertEqual((look['b']['2,6'] or '', look['n']['2,6']), ('', ''))

    def test_old_script(self):
        def refuse(_req):
            raise GoogleSyncError('不支援的操作：read_new_defects')
        self.client._call = refuse
        with self.assertRaisesRegex(GoogleSyncError, '6.12.0'):
            self.client.read_new_defects()


class LocalStoreTests(unittest.TestCase):
    def test_excel(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / '範例總表.xlsx'
            book = Workbook()
            sheet = book.active
            sheet.title = '01.甲鄉'
            for row in (HEADS, *ROWS):
                sheet.append(row)
            book.save(path)
            self.assertEqual(store.read_local(path)[('01.甲鄉', '101')]['values'], OLD)
            self.assertEqual(store.write_local(path, [item(), item(inventory_id='102')], Path(folder) / 'backup'), ['', store.CHANGED])
            cell = load_workbook(path)['01.甲鄉']['F2']
            self.assertEqual((cell.value, cell.fill.fgColor.rgb), (NEW['new2'], 'FFFFF2CC'))
            self.assertIn('原內容：S1-L,R 高度不足', cell.comment.text)
            self.assertTrue(store.read_local(path)[('01.甲鄉', '101')]['pending'])
            self.assertTrue(list((Path(folder) / 'backup').glob('*')))
            bl.unlock(cell)
            self.assertEqual((cell.comment, cell.fill.fill_type), (None, None))


if __name__ == '__main__':
    unittest.main()
