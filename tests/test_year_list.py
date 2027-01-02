"""建立新年度總表：週期判讀、與舊總表比對、分工作表、帶入舊資料、指定前期（資料都是虛構的）。"""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from openpyxl import Workbook, load_workbook

from bridgefill.core import bridge_list, prior_choice, year_list as yl
from bridgefill.core.custom_schema import SheetSchema
from bridgefill.core.list_template import bridge_rows, template_heads


def record(ident, name, town, date, **more):
    return SimpleNamespace(**{'inventory_id': ident, 'bridge': name, 'township': town, 'date': date, 'code': 'C' + ident,
                              'agency': '測試縣政府', 'spans': 2, 'inspect_id': ident + date, **more})


def basics(cycle, **values):
    return yl.basic_entry({'route': '縣道1', 'total_length': '20', 'width_max': '8',
                           'site_fields': {'定期檢測週期': cycle, '所在區鄉': ''}, **values})


def old_list(path, sheets):
    """舊總表：{工作表: [{表頭關鍵字: 值}]}。"""
    heads = [h.replace('\n', '') for h in template_heads(114)]
    book = Workbook()
    book.remove(book.active)
    for title, rows in sheets.items():
        sheet = book.create_sheet(title)
        sheet.append(heads)
        for number, row in enumerate(rows, 1):
            cells = {'序號': number, **row}
            sheet.append([next((v for k, v in cells.items() if h.startswith(k)), None) for h in heads])
    book.save(path)
    return path


class YearListTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.state = yl.new_state(116)

    def site(self, *rows, cycle='24(月/次)', extra=False):
        yl.add_records(self.state, rows, extra=extra)
        for r in rows:
            self.state['basics'].setdefault(r.inventory_id, basics(cycle))

    def old(self, sheets):
        path = old_list(self.folder / '114年舊總表.xlsx', sheets)
        self.state['settings']['old_path'] = str(path)
        return yl.read_old(path)

    def test_default_range_is_two_years_before(self):
        s = self.state['settings']
        self.assertEqual((s['start'], s['end']), ('2025-01-01', '2025-12-31'))      # 116 年 → 查 114 年

    def test_cycle(self):
        for text, want in (('24(月/次)', 24), ('12 (月/次)', 12), ('１２', 12), ('2年', 24), ('', None), ('月/次', None)):
            self.assertEqual(yl.cycle_of({'site_fields': {'定期檢測週期': text}}), want, text)
        self.assertIsNone(yl.cycle_of({'site_fields': {'橋梁名稱': '12號橋'}}))

    def test_records_keep_one_per_bridge(self):
        self.site(record('1', '甲橋', '甲鄉', '2025-03-01'), record('1', '甲橋', '甲鄉', '2025-09-01'))
        self.assertEqual(self.state['records']['1']['dates'], ['2025-09-01', '2025-03-01'])

    def test_extra_year_only_adds_yearly_bridges(self):
        self.site(record('1', '甲橋', '甲鄉', '2025-03-01'))
        self.site(record('1', '甲橋', '甲鄉', '2026-03-01'), record('2', '乙橋', '甲鄉', '2026-04-01'), extra=True)
        self.site(record('3', '丙橋', '甲鄉', '2026-05-01'), cycle='12(月/次)', extra=True)
        self.assertEqual(list(yl.site_bridges(self.state)), ['1', '3'])
        rows = yl.compose(self.state, [])
        self.assertEqual([(r['id'], r['sheet']) for r in rows], [('1', '甲鄉'), ('3', yl.STRONG)])
        self.state['searched'] = ['main', 'extra']
        self.assertEqual(yl.auto_date(self.state, rows[0]), '2026-03-01')            # 去年又檢測過：前期用去年
        self.state['searched'] = ['main']
        self.assertEqual(yl.auto_date(self.state, rows[0]), '')                      # 沒查去年：不能先說是哪一期

    def test_unread_and_unknown_cycle(self):
        yl.add_records(self.state, [record('1', '甲橋', '甲鄉', '2025-03-01'), record('2', '乙橋', '甲鄉', '2025-03-01')])
        self.assertEqual(yl.unread(self.state), ['1', '2'])
        self.state['basics']['1'] = basics('')
        self.assertEqual((yl.unread(self.state), yl.unknown_cycles(self.state)), (['2'], ['1']))   # 沒有週期不當成 24
        self.state['cycles']['1'] = 12
        self.assertEqual(yl.unknown_cycles(self.state), [])

    def test_compare_kinds(self):
        self.site(*(record(i, n, t, '2025-03-01') for i, n, t in (
            ('1', '甲橋', '甲鄉'), ('2', '乙橋', '甲鄉'), ('13', '丙橋', '甲鄉'), ('4', '丁橋', '甲鄉'), ('5', '戊橋', '甲鄉'), ('6', '同名橋', '乙鄉'))))
        old = self.old({'01.甲鄉': [
            {'二代系統ID': 1, '橋梁名稱': '甲橋'}, {'二代系統ID': 2, '橋梁名稱': '乙舊橋'}, {'二代系統ID': 3, '橋梁名稱': '丙橋'},
            {'二代系統ID': 4, '橋梁名稱': '丁橋', '其他檢測特殊情形': '已移交'}, {'二代系統ID': 7, '橋梁名稱': '同名橋'},
            {'二代系統ID': 1, '橋梁名稱': '甲橋', '其他檢測特殊情形': '重複建檔'}]})
        kinds = {p['key']: p['kind'] for p in yl.compare(yl.site_bridges(self.state), old)}
        self.assertEqual(kinds, {'1': 'both', '2': 'name', '13': 'id', '4': 'exempt', '5': 'site', '6': 'site',   # 不同區鄉的同名橋不算同一座
                                 '01.甲鄉!6': 'old', '01.甲鄉!7': 'repeat'})
        rows = {r['id']: r for r in yl.compose(self.state, old)}
        self.assertEqual(sorted(rows), ['1', '13', '2', '5', '6'])                    # 標示異動、只有舊總表有：預設不加入
        self.assertEqual({r['sheet'] for i, r in rows.items() if i != '6'}, {'01.甲鄉'})   # 沿用舊總表的工作表名稱
        self.assertEqual((rows['2']['name'], rows['13']['old']['id'], rows['5']['added']), ('乙橋', '3', True))
        self.state['choices'].update({'name:2': 'old', 'id:13': 'both', 'exempt:4': 'add', 'old:01.甲鄉!6': 'add'})
        rows = {r['id']: r for r in yl.compose(self.state, old)}
        self.assertEqual(sorted(rows), ['1', '13', '2', '3', '4', '5', '6', '7'])
        self.assertEqual((rows['2']['name'], rows['13']['old']), ('乙舊橋', None))
        self.assertEqual(yl.more_ids(self.state, old), ['3', '7'])                    # 不在查詢結果：要另外讀基本資料

    def test_write_brings_old_values(self):
        self.site(record('1', '甲橋', '甲鄉', '2025-03-01'), record('5', '戊橋', '甲鄉', '2025-03-01'))
        self.site(record('2', '乙橋', '甲鄉', '2025-03-01'), cycle='12(月/次)')
        old = self.old({'01.甲鄉': [
            {'二代系統ID': 1, '橋梁名稱': '甲橋', '下橋路徑': 'C', '本期梁下淨高': 4.0, '前期梁下淨高': 9, '大梁高度': 1.2, '跨越物體': '測試溪'},
            {'二代系統ID': 2, '橋梁名稱': '乙橋', '本期梁下淨高': 'H=_m', '前期梁下淨高': '3.20'}]})
        before = Path(self.state['settings']['old_path']).read_bytes()
        path = yl.write(self.state, yl.compose(self.state, old), SheetSchema(), self.folder / '116年新總表.xlsx')
        self.assertEqual(Path(self.state['settings']['old_path']).read_bytes(), before)
        book = load_workbook(path)
        self.assertEqual(book.sheetnames[1:3], ['01.甲鄉', yl.STRONG])
        sheet, strong = book['01.甲鄉'], book[yl.STRONG]
        heads = {bridge_list.key(c.value): c.column for c in sheet[1] if c.value}
        cell = lambda row, name: sheet.cell(row, heads[bridge_list.key(bridge_list.COLUMNS.get(name, name))])   # noqa: E731
        self.assertEqual([cell(2, n).value for n in ('id', 'name', 'route', 'path', 'height_prior', 'crossover', yl.GIRDER)],
                         [1, '甲橋', '縣道1', 'C', 4, '測試溪', 1.2])
        self.assertEqual(bridge_list.generated_state(cell(2, 'height_prior')), 'same')     # 網站讀到前期淨高時可以更新
        self.assertTrue(str(sheet['C1'].value))
        self.assertIn('新增', cell(3, 'name').comment.text)
        self.assertIn('116年', ''.join(str(c.value) for c in sheet[1]))
        found = {bridge_list.key(c.value): c.column for c in strong[1] if c.value}
        self.assertEqual(strong.cell(2, found[yl.TOWN_HEAD]).value, '甲鄉')                # 加強檢測另外記原本的區鄉
        self.assertEqual(strong.cell(2, found[bridge_list.key(bridge_list.COLUMNS['height_prior'])]).value, 3.2)
        self.assertFalse(bridge_list.serial_done(sheet, 2, heads))
        self.state['fields'] = []
        again = load_workbook(yl.write(self.state, yl.compose(self.state, old), SheetSchema(), self.folder / '116年b.xlsx'))['01.甲鄉']
        self.assertIsNone(again.cell(2, heads[bridge_list.key(bridge_list.COLUMNS['path'])]).value)
        self.assertEqual(again.cell(2, heads[bridge_list.key(bridge_list.COLUMNS['crossover'])]).value, '測試溪')

    def test_old_list_as_prior(self):
        """指定舊總表：前期＝舊的前期觀測＋當年新增；標成已建檔。單座改成自動的不帶。"""
        old = self.old({'甲鄉': [{'二代系統ID': 1, '橋梁名稱': '甲橋', '前期觀測劣化(U=2)': '1.A1裂縫', '114年新增劣化(U=2)': '1.P1剝落'},
                                {'二代系統ID': 2, '橋梁名稱': '乙橋', '前期觀測劣化(U=2)': '1.A2裂縫', '114年新增劣化(U=2)': '本期無新增劣化'},
                                {'二代系統ID': 3, '橋梁名稱': '丙橋', '其他檢測特殊情形': '已拆除'}]})
        self.state['settings']['mode'], self.state['prior']['mode'] = 'old', 'old'
        self.state['prior']['picks'] = {'2': 'auto'}
        rows = yl.compose(self.state, old)
        self.assertEqual([r['id'] for r in rows], ['1', '2'])
        sheet = load_workbook(yl.write(self.state, rows, SheetSchema(), self.folder / '116年新.xlsx'))['甲鄉']
        heads = {bridge_list.key(c.value): c.column for c in sheet[1] if c.value}
        col = heads[bridge_list.key(bridge_list.COLUMNS['prior2'])]
        self.assertEqual([sheet.cell(r, col).value for r in (2, 3)], ['1.A1裂縫\n2.P1剝落', None])
        self.assertEqual([bridge_list.serial_done(sheet, r, heads) for r in (2, 3)], [True, False])

    def test_refuses_to_overwrite_old_list(self):
        self.site(record('1', '甲橋', '甲鄉', '2025-03-01'))
        old = self.old({'甲鄉': [{'二代系統ID': 1, '橋梁名稱': '甲橋'}]})
        with self.assertRaises(ValueError):
            yl.write(self.state, yl.compose(self.state, old), SheetSchema(), self.state['settings']['old_path'])

    def test_blank_list(self):
        self.state['settings'].update(mode='blank', sheets='甲鄉、乙鎮')
        book = load_workbook(yl.write(self.state, [], SheetSchema(), self.folder / '116年空白.xlsx'))
        self.assertEqual(book.sheetnames[1:3], ['甲鄉', '乙鎮'])
        self.assertEqual(bridge_rows(book['甲鄉']), [])

    def test_outsourced_height_without_cached_value(self):
        """委外的本期淨高是公式而且沒有存結果：由欄杆至河床高度反推。"""
        old = self.old({'甲鄉': [{'二代系統ID': 1, '橋梁名稱': '甲橋', '本期梁下淨高': '=1+1', '欄杆至河床高度': 6, '欄杆高度': 1,
                                 '橋面板厚': 0.2, '大梁高度': 0.8}]})
        self.assertEqual(old[0]['values']['height_now'], '4.00')

    def test_save_and_load(self):
        self.assertIsNone(yl.load(self.folder))
        self.assertFalse(yl.unfinished(self.state))
        self.site(record('1', '甲橋', '甲鄉', '2025-03-01'))
        yl.save(self.folder, self.state)
        again = yl.load(self.folder)
        self.assertEqual(again, self.state)
        self.assertTrue(yl.unfinished(again))
        (self.folder / yl.FILE).write_text('{壞掉', encoding='utf-8')
        self.assertIsNone(yl.load(self.folder))

    def test_prior_choice(self):
        history = [SimpleNamespace(date=d) for d in ('2027-02-01', '2026-08-01', '2025-05-06', '2025-01-02')]
        self.state['prior'].update(mode='year', year=2025, picks={'2': 'auto', '3': '2026'})
        rules = yl.prior_rules(self.state, [{'id': i} for i in ('1', '2', '3')])
        self.assertEqual(rules, {'1': '2025', '3': '2026'})
        prior_choice.save(self.folder, 2027, {'9': '2024'}, [])
        prior_choice.save(self.folder, 2027, rules, ['1', '2', '3'])
        self.assertEqual(prior_choice.load(self.folder, '2027'), {'9': '2024', **rules})    # 其他橋的指定不動
        pick = lambda ident, year='2027': prior_choice.chosen(self.folder, year, ident, history, year)     # noqa: E731
        self.assertEqual((pick('1').date, pick('3').date, pick('2'), pick('1', '2026')), ('2025-05-06', '2026-08-01', None, None))
        with self.assertRaises(ValueError):                                                 # 指定的那年沒檢測：不默默改用別期
            pick('9')


if __name__ == '__main__':
    unittest.main()
