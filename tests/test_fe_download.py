"""8.0：資料下載頁——FE_data 存放與照片清理、網站「輸出Word檔案」解析、下載流程、合併輸出與頁面。"""
import os
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from docx import Document
from openpyxl import Workbook, load_workbook
from PIL import Image

from bridgefill.core import fe_basic, fe_docs, fe_store
from bridgefill.core.prior_sheet import photo_entries
from bridgefill.site.scan import Stopped
from bridgefill.ui import fe_runner
from bridgefill.ui.fe_runner import DONE, FAILED, NONE, PART, WAIT, FeJob, FeRunner
from bridgefill.ui.fetcher import FetchError, SessionExpiredError, is_word_export_url

HEAD = 'style="width:50pt;background:#E7E6E6"'


def doc(kind, extra=''):
    return (f'<html><body><table style="width:200pt"><tr><td colspan="4">車行橋梁基本資料表({kind})</td></tr>'
            f'<tr><td {HEAD}>橋梁名稱</td><td style="width:50pt">測試橋</td><td {HEAD}>橋梁編號</td><td style="width:50pt">91-001CT</td></tr>'
            '<tr><td width="900">&nbsp;</td><td width="90"></td><td width="90"></td><td width="90"></td></tr></table>' + extra + '</body></html>')


PHOTO = '<table><tr><td rowspan="2"><img src="https://bms2.iot.gov.tw/x.jpg"></td><td>照片標題</td></tr><tr><td>橋頭</td></tr></table>'


def word_zip(path, member=True):
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('[測試橋]_基本資料.doc', doc('主表', PHOTO))
        z.writestr('../../evil.doc', doc('擴建資料表'))
        z.writestr('readme.exe', b'x')
        if member:
            z.writestr('[測試橋]_橋孔資料_0.doc', doc('橋孔資料表'))
            z.writestr('[測試橋]_構件資料_0.doc', doc('構件資料表'))


def photo_list(rows):
    body = ''.join(f'<tr><td>{d}</td><td>{t}</td><td></td><td><img src="https://bms2.iot.gov.tw/bms3/upload/{n}.jpg"></td></tr>'
                   for n, (d, t) in enumerate(rows))
    return f'<table><tr><td>拍照日期</td><td>照片標題</td><td>照片說明</td><td>照片</td></tr>{body}</table>'


SIX = ('橋頭', '橋尾', '上游河道', '下游河道', '橋左側', '橋右側')
SCAN = {'header': {'橋梁名稱': '測試橋', '檢測日期': '2026-02-04', '管理機關': '雲林縣政府'}, 'prebuilt': True, 'rows': [
    {'component': '主梁', 'label': '', 'keys': {'inventory_id': '100'}, 'columns': {'跨': 'S1'}, 'ok': True, 'defects': [
        {'status': '缺失', 'der_id': str(u), 'deterioration': '裂縫', 'deru': f'2 2 2 {u}',
         'fields': {'deterioration': '裂縫'},
         'photos': [f'https://bms2.iot.gov.tw/bms3/upload/d{u}.jpg']} for u in (1, 3)]}]}


class FakeFetcher:
    delay_ms = 0

    def __init__(self):
        self.gets, self.files, self.fail = [], [], set()
        self.photos = photo_list([('2026-11-02', t) for t in SIX] + [('2026-11-02', '漏電檢測')] +
                                 [('2024-07-01', t) for t in SIX])

    def get(self, url):
        self.gets.append(url)
        return self.photos if 'inventory_photo' in url else '<input name="bridge_id" value="91-001CT">'

    def download_file(self, url, dest):
        if any(f in url for f in self.fail):
            raise FetchError('照片讀不到')
        self.files.append(url)
        dest.parent.mkdir(parents=True, exist_ok=True)
        Image.new('RGB', (80, 60), (90, 120, 150)).save(dest)
        return dest

    def download_word_zip(self, url, dest):
        assert is_word_export_url(url)
        self.files.append(url)
        word_zip(dest)
        return dest

    def pause(self, _ms):
        pass


class FakeWin:
    def __init__(self, folder):
        self.store_dir = Path(folder) / 'workspace' / 'scan'
        self.fetcher, self.stop_requested, self.login_agency, self.logs = FakeFetcher(), False, '', []
        self.record = SimpleNamespace(date='2025-02-04', inspect_id='9', agency='雲林縣政府', place='雲林縣斗六市', code='',
                                      inventory_id='100', edit_url='u')

    def find_bridge(self, name, unattended=False, inventory_id='', township=''):
        if name == '查無橋':
            raise ValueError('查無「查無橋」的定期檢測資料')
        return SimpleNamespace(inventory_id='100', name='測試橋', agency='雲林縣政府', place='')

    def history_records(self, _inventory):
        return [self.record]

    def prebuilt_prior(self, _record, _name):
        return SCAN

    def cached_scan(self, _record, _name, **_kw):
        return SCAN, ''

    def fetch_basic_values(self, *_a, **_k):
        return {}

    def this_year(self):
        return '2026'

    def _local_saved_access(self, *_a):
        return '', ''

    @staticmethod
    def safe_name(name):
        return ''.join('_' if ch in '\\/:*?"<>|' else ch for ch in name)

    def progress(self, *_a):
        pass

    def log(self, text):
        self.logs.append(text)


ALL = [k for k, _n in fe_docs.ITEMS_NEW]


class StoreTests(unittest.TestCase):
    def test_folder_names(self):
        path = fe_store.bridge_folder('FE_data', '雲林縣政府', '94-002CT', '測庚N4/橋', '2026-02-04')
        self.assertEqual(path, Path('FE_data/雲林縣政府/94-002CT 測庚N4_橋 2026-02-04'))
        self.assertEqual(fe_store.bridge_label('', '甲橋', '2026-02-04', '92960'), '92960 甲橋 2026-02-04')

    def test_clean_only_touches_old_photos(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / 'FE_data'
            bridge = root / '雲林縣政府' / '甲橋'
            old = time.time() - 3 * 86400
            for sub in ('basicPic', 'brigdePic', 'brigdeFEdata', 'brigdedata'):
                (bridge / sub / '1').mkdir(parents=True)
                for name in ('old.jpg', 'new.jpg'):
                    (bridge / sub / '1' / name).write_bytes(b'12345')
                os.utime(bridge / sub / '1' / 'old.jpg', (old, old))
            self.assertEqual(fe_store.photo_stats(root), (4, 20))
            self.assertEqual(fe_store.clean_photos(root, 2), (2, 10))
            self.assertTrue((bridge / 'brigdeFEdata/1/old.jpg').is_file())
            self.assertTrue((bridge / 'basicPic/1/new.jpg').is_file())
            self.assertEqual(fe_store.clean_photos(root)[0], 2)
            self.assertTrue((bridge / 'brigdedata/1/new.jpg').is_file())
            self.assertEqual(fe_store.clean_photos(bridge), (0, 0))        # 不是 FE_data 根目錄：不動作

    def test_tokens_and_excel(self):
        self.assertEqual(fe_store.parse_tokens('92960\n甲橋、乙橋\t92960， 丙橋 '), ['92960', '甲橋', '乙橋', '丙橋'])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'a.xlsx'
            book = Workbook()
            book.active.append(['橋梁清冊'])
            book.active.append(['序號', '橋梁名稱', '二代系統ID'])
            book.active.append([1, '甲橋', 92960.0])
            book.active.append([2, '乙橋', None])
            book.active.append([3, '甲橋', '92960'])
            book.save(path)
            self.assertEqual(fe_store.read_bridge_excel(path), [{'id': '92960', 'name': '甲橋'}, {'id': '', 'name': '乙橋'}])
            book = Workbook()
            book.active.append([40011])
            book.active.append(['丁橋'])
            book.save(path)
            self.assertEqual(fe_store.read_bridge_excel(path), [{'id': '40011', 'name': ''}, {'id': '', 'name': '丁橋'}])

    def test_excel_loose_headers_report_and_template(self):
        """8.4.005：自建表單的標題寫法（換行、括號說明、橋樑）也讀得到；回報讀了哪一欄；另存範本可直接匯入。"""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'b.xlsx'
            book = Workbook()
            book.active.title = '東勢'
            book.active.append(['鄉鎮', '橋樑名稱', '二代 系統\nID（必填）'])
            book.active.append(['東勢', '甲橋', 92960])
            book.active.append(['東勢', '乙橋', '待查'])
            book.save(path)
            found, notes = fe_store.read_bridge_excel_report(path)
            self.assertEqual(found, [{'id': '92960', 'name': '甲橋'}, {'id': '', 'name': '乙橋'}])
            self.assertEqual(notes, ['工作表「東勢」：讀 二代系統ID（C 欄）、橋梁名稱（B 欄），2 座；1 列的 ID 不是數字，改用橋名'])
            template = fe_store.write_import_template(Path(folder) / '範本.xlsx')
            self.assertEqual(fe_store.read_bridge_excel(template)[0], {'id': '92960', 'name': '王測試橋'})


class SiteWordTests(unittest.TestCase):
    def test_zip_is_extracted_flat_and_sorted(self):
        with tempfile.TemporaryDirectory() as folder:
            pack, dest = Path(folder) / 'a.zip', Path(folder) / 'in' / 'doc'
            word_zip(pack)
            fe_basic.extract_word_zip(pack, dest)
            self.assertEqual({p.parent for p in Path(folder).rglob('*.doc')}, {dest})      # 不會寫到資料夾外
            sheets = fe_basic.load_sheets(dest)
            self.assertEqual([s.kind for s in sheets], ['main', 'extended', 'member', 'span'])
            self.assertEqual(len(sheets[0].tables), 1)                                     # 照片表不取
            table = sheets[0].tables[0]
            self.assertEqual(table.rows, 2)                                                # 定欄寬的空白列不輸出
            self.assertEqual(len(set(table.widths)), 1)                                    # 不採用寬度錯誤的空白列
            self.assertEqual(fe_basic.main_values(sheets)['橋梁編號'], '91-001CT')

    def test_latest_six_skips_leak_and_old_photos(self):
        photos = [{'title': t, 'date': d, 'image_url': f'{d}{t}'} for d in ('2026-11-02', '2024-07-01') for t in SIX + ('漏電檢測',)]
        photos.append({'title': '漏電檢測', 'date': '2026-12-01', 'image_url': 'x'})
        got = fe_basic.latest_six(photos)
        self.assertEqual([p['title'] for p in got], list(SIX))
        self.assertEqual({p['date'] for p in got}, {'2026-11-02'})
        self.assertEqual(fe_basic.latest_six([photos[-1]]), [])

    def test_word_url_is_narrow(self):
        self.assertTrue(is_word_export_url(fe_basic.word_export_url('94549')))
        for bad in ('https://bms2.iot.gov.tw/bms3/basic/inventory/delete/94549/', 'https://evil.tw/bms3/basic/inventory/word/1/',
                    'https://bms2.iot.gov.tw/bms3/basic/inventory/word/1/export_type,odt/',
                    'https://bms2.iot.gov.tw/bms3/basic/inventory/word/1/../../update/1/'):
            self.assertFalse(is_word_export_url(bad), bad)


class RunnerCase(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.win = FakeWin(self.folder.name)

    def tearDown(self):
        self.folder.cleanup()

    def runner(self, items=ALL, source='new', u=(2, 3, 4), **kw):
        return FeRunner(self.win, source, items, u, **kw)

    def states(self, job, items=ALL, source='new'):
        return [job.state(source, i) for i in items]

class RunnerTests(RunnerCase):
    def test_full_download_layout_and_reuse(self):
        job, runner = FeJob(inventory_id='100'), self.runner()
        self.assertTrue(runner.run([job]))
        self.assertEqual(self.states(job), [DONE] * 5, job.notes)
        folder = Path(self.folder.name) / 'workspace/FE_data/雲林縣政府/91-001CT 測試橋 2025-02-04'
        self.assertEqual({p.name for p in folder.iterdir()}, {'brigdeFEdata', 'brigdedata', 'basicPic', 'brigdePic'})
        self.assertEqual(len(list((folder / 'basicPic').iterdir())), 6)
        self.assertEqual([p.parent.name for p in (folder / 'brigdePic').rglob('*.jpg')], ['3'])    # 只有 U=3
        self.assertEqual(sum('/word/' in u for u in self.win.fetcher.files), 1)                     # 主表與構件只抓一次
        before = len(self.win.fetcher.files)
        self.assertTrue(self.runner().run([job]))
        self.assertEqual(len(self.win.fetcher.files), before)                                       # 已完成的沿用
        fe_store.clean_photos(fe_store.fe_root(self.win.store_dir))
        self.assertEqual(self.runner().pending(job), ['basic_photo', 'defect_photo'])               # 照片清掉後要補

    def test_after_each_bridge(self):
        """8.4.005：每座下載完就呼叫 after（含已下載完的、查無的）；停止的那座不呼叫。"""
        done = []
        jobs = [FeJob(inventory_id='100'), FeJob(name='查無橋')]
        self.assertTrue(self.runner().run(jobs, after=lambda job: done.append((job.inventory_id or job.name,
                                                                              job.state('new', 'basic')))))
        self.assertEqual(done, [('100', DONE), ('查無橋', FAILED)])
        self.win.stop_requested = True
        done.clear()
        self.assertFalse(self.runner().run([FeJob(inventory_id='100')], after=done.append))
        self.assertEqual(done, [])

    def test_good_and_unable_photos(self):
        """8.4.005：缺失照片可另選 D=1（良好）、E=0（無法檢測）：讀那筆的照片檢視頁（inspect_photo/view，唯讀）下載照片。"""
        import copy
        from bridgefill.site.scan import is_read_only_url
        scan = copy.deepcopy(SCAN)
        view = 'https://bms2.iot.gov.tw/bms3/inspect/inspect_photo/view/der_id,{}/inspect_id,9/component_form,beam/component_id,5/_popup,1/'
        scan['rows'] += [
            {'component': '主梁', 'label': '', 'keys': {'inventory_id': '100'}, 'columns': {'跨': 'S2'}, 'ok': True,
             'status': '良好', 'deru': '1 _ _ _', 'defects': [{'status': '良好', 'der_id': '77', 'deru': '1___',
                                                              'view_url': view.format(77)}]},
            {'component': '主梁', 'label': '', 'keys': {'inventory_id': '100'}, 'columns': {'跨': 'S3'}, 'ok': True,
             'status': '無法檢測', 'deru': '_ 0 _ _', 'defects': [{'status': '無法檢測', 'der_id': '88', 'deru': '_0__',
                                                                'view_url': view.format(88)}]}]
        self.win.prebuilt_prior = lambda *_a: scan
        self.win.cached_scan = lambda *_a, **_k: (scan, '')
        page = ('<h1>編輯定檢照片</h1><a href="https://bms2.iot.gov.tw/bms3/upload/g{n}_take.jpg" data-fancybox="images">'
                '<img src="https://bms2.iot.gov.tw/bms3/upload/g{n}_take.jpg"></a>'
                '<a href="https://bms2.iot.gov.tw/bms3/inspect/inspect_photo/delete/1/der_id,{n}/">刪除</a>')
        get = self.win.fetcher.get
        self.win.fetcher.get = lambda url: page.format(n=url.split('der_id,')[1].split('/')[0]) if 'inspect_photo' in url else get(url)
        items = ['inspect', 'defect_photo']
        job = FeJob(inventory_id='100')
        self.assertTrue(self.runner(items, u=(3, 'D1', 'E0')).run([job]))
        self.assertEqual(self.states(job, items), [DONE, DONE], job.notes)
        photos = sorted(Path(u).name for u in self.win.fetcher.files if '/upload/' in u)
        self.assertEqual(photos, ['d3.jpg', 'g77_take.jpg', 'g88_take.jpg'])
        self.assertFalse([u for u in self.win.fetcher.gets if 'delete' in u])               # 刪除連結絕不開啟
        self.assertTrue(is_read_only_url(view.format(77)))
        self.assertFalse(is_read_only_url(view.format(77).replace('/view/', '/delete/')))
        bundle = self.runner(items, u=(3, 'D1')).bundle(job)
        self.assertEqual([(e.status, e.u) for _t, _b, e in photo_entries(bundle.plan, bundle.photo_u)], [('缺失', '3'), ('良好', '')])

    def test_failures_do_not_stop_other_items_or_bridges(self):
        self.win.fetcher.fail = {'/0.jpg', '/d3.jpg'}
        bad, good = FeJob(name='查無橋'), FeJob(inventory_id='100')
        self.assertTrue(self.runner().run([bad, good]))
        self.assertEqual(self.states(bad), [FAILED] * 5)
        self.assertIn('查無', bad.notes[('new', 'basic')])
        self.assertEqual(self.states(good), [DONE, PART, DONE, DONE, FAILED])
        self.win.fetcher.fail = set()
        self.assertTrue(self.runner().run([good]))                                                  # 再按一次只補失敗的
        self.assertEqual(self.states(good), [DONE] * 5)

    def test_expired_login_and_stop(self):
        job = FeJob(inventory_id='100')

        def expired(*_a):
            raise SessionExpiredError('登入已逾時')
        self.win.fetcher.download_file = expired
        runner = self.runner()
        self.assertFalse(runner.run([job]))
        self.assertIn('逾時', runner.expired)
        self.assertEqual(self.states(job), [DONE, FAILED, WAIT, WAIT, WAIT])
        self.win.stop_requested = True
        runner = self.runner()
        self.assertFalse(runner.run([FeJob(inventory_id='100')]))
        self.assertEqual(runner.expired, '')

    def test_prior_source_and_no_matching_u(self):
        items = ['inspect', 'defect_photo']
        job, runner = FeJob(inventory_id='100'), self.runner(items, 'prior', (4,))
        self.assertTrue(runner.run([job]))
        self.assertEqual(self.states(job, items, 'prior'), [DONE, NONE])
        self.assertEqual(runner.bundle(job).plan.period, '前期')
        self.assertEqual(job.state('new', 'inspect'), WAIT)                                         # 兩種來源分開記錄

    def test_current_year_is_scanned_again(self):
        self.win.record.date = '2026-02-04'
        calls, original = [], fe_runner.scan_record

        def fake(record, _fetch, **_k):
            calls.append(record.date)
            return SimpleNamespace(to_dict=lambda: SCAN)
        fe_runner.scan_record = fake
        try:
            job = FeJob(inventory_id='100')
            self.assertTrue(self.runner(['defect_photo', 'inspect']).run([job]))
        finally:
            fe_runner.scan_record = original
        self.assertEqual(calls, ['2026-02-04'])                                                     # 同一輪只掃描一次
        self.assertTrue(issubclass(Stopped, Exception))


class ExportTests(RunnerCase):
    def bundles(self, names=('甲', '乙')):
        out = []
        for name in names:
            job = FeJob(inventory_id='100')
            runner = self.runner()
            runner.run([job])
            bundle = runner.bundle(job)
            bundle.label, bundle.name = f'{name} 2026-02-04', name
            out.append(bundle)
        return out

    def test_order_and_merge_modes(self):
        bundles, names = self.bundles(), dict(fe_docs.ITEMS_NEW)
        stems = lambda merge, items=ALL: [n for n, _b, _i in fe_docs.plan_files(bundles, items, merge, '2026-12-17', names)]
        self.assertEqual(stems('bridge'), ['甲 2026-02-04', '乙 2026-02-04'])
        self.assertEqual(stems('all'), ['2026-12-17-資料彙整-2座'])
        self.assertEqual(len(stems('item')), 10)
        out = Path(self.folder.name) / 'out'

        def order(items):
            path = fe_docs.write_docx(bundles[:1], items, out / 'a.docx')
            text = '\n'.join(t.text or '' for t in Document(path).element.body.iter() if t.tag.endswith('}t'))
            marks = {'basic': '(主表)', 'basic_photo': '橋左側', 'member': '(構件資料表)', 'inspect': '最新資料表', 'defect_photo': '最新缺失照片'}
            return sorted(items, key=lambda i: text.index(marks[i]))
        self.assertEqual(order(ALL), ALL)
        self.assertEqual(order(ALL[::-1]), ALL[::-1])

    def test_excel_and_pdf_problem(self):
        from bridgefill.core import prior_sheet_pdf
        from bridgefill.core.prior_sheet_docx import PdfConvertError

        def broken(_pairs):
            raise PdfConvertError('沒有 Word')
        original, prior_sheet_pdf.convert_many_docx_to_pdf = prior_sheet_pdf.convert_many_docx_to_pdf, broken
        try:
            created, problem = fe_docs.export_files(self.bundles(), ALL, 'all', {'docx', 'pdf', 'xlsx'},
                                                    Path(self.folder.name) / 'out', '2026-12-17', dict(fe_docs.ITEMS_NEW))
        finally:
            prior_sheet_pdf.convert_many_docx_to_pdf = original
        self.assertEqual([p.suffix for p in created], ['.docx', '.xlsx'])                          # PDF 失敗不影響其他格式
        self.assertEqual(problem, '沒有 Word')
        book = load_workbook(created[1])
        self.assertIn('甲-檢測資料', book.sheetnames)
        self.assertEqual(len(book['乙-基本照片']._images), 6)
        self.assertEqual(book['甲-基本資料']['A1'].value, '車行橋梁基本資料表(主表)')


class PageTests(unittest.TestCase):
    def test_page_flow(self):
        import shiboken6
        from PySide6.QtWidgets import QApplication, QWidget
        from bridgefill.ui.fe_page import FeDownloadPage
        app = PageTests.app = QApplication.instance() or QApplication([])     # 留住參照，避免被回收後影響後面的網頁測試
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            class Win(QWidget):
                def __init__(self):
                    super().__init__()
                    self.settings, self.busy, self.fake = {}, False, FakeWin(folder)
                    for name in dir(self.fake):
                        if not name.startswith('__') and not hasattr(QWidget, name):
                            setattr(self, name, getattr(self.fake, name))

                layout_ratios = lambda self: dict(self.settings)
                remember_setting = lambda self, k, v: self.settings.__setitem__(k, v)
                set_busy = lambda self, on: setattr(self, 'busy', on)
                stop = lambda self: None
            win = Win()
            page = FeDownloadPage(win)
            page.activate()
            page.out_dir = str(Path(folder) / 'out')
            opened = []
            page._open = opened.append                                      # 不真的開檔案總管
            page.open_after_box.setChecked(True)                            # 8.2.001：輸出完成後自動開啟輸出資料夾
            self.assertEqual(page.formats, {'docx', 'pdf'})                  # 8.4.005：預設 Word＋PDF、逐座輸出
            self.assertTrue(page.each_box.isChecked())
            page.format_boxes['pdf'].click()                                # 測試環境沒有 Word，不轉 PDF
            self.assertEqual(page.formats, {'docx'})
            self.assertFalse(page.go_btn.isEnabled())
            page.input.setPlainText('100\n100\n查無橋')
            page.add_typed()
            self.assertEqual([(j.inventory_id, j.name) for j in page.jobs], [('100', ''), ('', '查無橋')])
            self.assertEqual(page.add_entries([{'id': '100', 'name': '別名'}]), (0, 1))
            page.move_item(0, 1)
            self.assertEqual(page.chosen()[:2], ['basic_photo', 'basic'])
            page.go_btn.click()
            self.assertFalse(win.busy)
            self.assertEqual(len(list((Path(folder) / 'out').glob('*.docx'))), 1)
            self.assertIn('已逐座輸出 1 個檔案', page.message.text())
            self.assertEqual(opened, [Path(folder) / 'out'])
            self.assertEqual(win.settings['fe_options']['out_dir'], str((Path(folder) / 'out').resolve()))   # 程式資料夾外：存原路徑
            self.assertFalse(page.retry_btn.isHidden())
            page.table.selectRow(1)
            page.remove_selected()
            self.assertEqual(len(page.jobs), 1)
            self.assertTrue(page.retry_btn.isHidden())
            page.keep_box.setValue(5)
            other = FeDownloadPage(win)                                     # 選項會記住
            other.activate()
            self.assertEqual((other.keep_days(), other.keep_box.value()), (5, 5))
            self.assertEqual(other.formats, {'docx'})                       # 使用者取消 PDF：照記住的
            win.settings['fe_options'].pop('pdf_default')                   # PDF 列入預設前存的舊設定：補勾一次
            old = FeDownloadPage(win)
            old.activate()
            self.assertEqual(old.formats, {'docx', 'pdf'})
            self.assertEqual(other.chosen()[:2], ['basic_photo', 'basic'])
            self.assertTrue(other.open_after_box.isChecked())
            other.set_merge('all')
            self.assertFalse(other.each_box.isEnabled() or other.each_export())   # 全部合併成一份：等全部下載完才輸出
            app.processEvents()
            shiboken6.delete(win)       # 在主執行緒立刻銷毀；交給循環回收可能落在其他測試的伺服器執行緒而閃退

    def test_prior_page_replaces_old_dialog(self):
        """9.8：舊「建立前期資料」視窗併入：兩個來源按鈕、本機前期不連網站、下橋路徑、僅列缺失、現場核對欄。"""
        import shiboken6
        from PySide6.QtWidgets import QApplication, QWidget
        from unittest import mock
        from bridgefill.ui import fe_page
        PageTests.app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            book = Path(folder) / '總表.xlsx'
            wb = Workbook()
            wb.active.append(['二代系統ID', '橋梁名稱', '下橋路徑', '輔助設備'])
            wb.active.append([100, '測試橋', '由橋頭右側下橋', '鋁梯'])
            wb.save(book)
            good = {'component': '橋台', 'label': 'A1', 'keys': {'inventory_id': '100'}, 'columns': {'編號': 'A1'}, 'ok': True,
                    'status': '良好', 'deru': '1', 'defects': [{'status': '良好', 'der_id': '90', 'deterioration': '', 'deru': '1',
                                                              'fields': {}, 'photos': ['https://bms2.iot.gov.tw/bms3/upload/good.jpg']}]}
            scan = dict(SCAN, header=dict(SCAN['header'], 檢測日期='2025-02-04'), rows=SCAN['rows'] + [good])
            entry = {'bridge': '測試橋', 'inventory_id': '100', 'township': '斗六市', 'date': '2025-02-04', 'defects': 2, 'span_count': 1,
                     'code': '91-001CT', 'is_multi': False}
            other = dict(entry, bridge='乙橋', inventory_id='200', span_count=3, is_multi=True)

            class Win(QWidget):
                def __init__(self):
                    super().__init__()
                    self.settings, self.busy, fake = {}, False, FakeWin(folder)
                    for name in dir(fake):
                        if not name.startswith('__') and not hasattr(QWidget, name):
                            setattr(self, name, getattr(fake, name))
                    self.find_bridge = mock.Mock(side_effect=FetchError('沒有登入'))

                layout_ratios = lambda self: dict(self.settings)
                remember_setting = lambda self, k, v: self.settings.__setitem__(k, v)
                set_busy = lambda self, on: setattr(self, 'busy', on)
                stop = lambda self: None
                list_is_google = lambda self: False
                list_path = lambda self: book
                _discover_prior_entries = lambda self: [entry, other]
                _load_entry_full_data = lambda self, e: e.update(scan=scan, basic={})
                get_scheduled_bridges = lambda self: [{'inventory_id': '300', 'name': '丙橋', 'sheet': '01.斗六'}]
                _read_bridge_catalog = lambda self, google, client, path, parent=None: {'bridges': [
                    {'inventory_id': '100', 'name': '測試橋', 'sheet': '01.斗六', 'spans': '1', 'access_path': '由橋頭右側下橋', 'access_aux': '鋁梯'}]}
            win = Win()
            page = fe_page.FeDownloadPage(win)
            page.activate()
            self.assertEqual([b.text() for b in page.source_buttons.values()], ['橋梁所有資料(最新)', '現場檢測資料(前期)'])
            self.assertFalse(page.excel_btn.isHidden())
            self.assertTrue(page.prior.isHidden() and page.scheduled_btn.isHidden() and page.prior.source_row.isHidden())
            self.assertFalse(page.mode_row.isHidden())
            page.source_buttons['prior'].click()
            self.assertTrue(page.excel_btn.isHidden() and page.guide_btn.isHidden() and page.mode_row.isHidden())
            self.assertFalse(page.prior.isHidden() or page.scheduled_btn.isHidden() or page.prior.source_row.isHidden())

            page.input.setPlainText('100')                                   # 只輸入 ID：總表與本機前期自動補齊
            page.add_typed()
            row = [page.table.item(0, x).text() for x in range(page.table.columnCount())]
            self.assertEqual(row, ['斗六', '測試橋', '1 跨（單跨）', '', '由橋頭右側下橋', '2025-02-04', '2 筆', '○ 等待'])
            self.assertIn('輔助設備：鋁梯', page.table.item(0, 4).toolTip())
            page.out_dir, page.formats = str(Path(folder) / 'out'), {'docx', 'xlsx'}
            page.orders['prior'] = [['inspect', True], ['defect_photo', True]]
            page.photo_u = {3, fe_page.PHOTO_GOOD}
            page.prior.boxes['defects_only'].click()
            page.prior.boxes['check_col'].click()
            page.go_btn.click()
            win.find_bridge.assert_not_called()                              # 本機已建檔：不查網站
            made = next((Path(folder) / 'out').glob('*.docx'))
            self.assertEqual(made.stem, '91-001CT 測試橋 2025-02-04')
            doc = Document(made)
            text = '\n'.join([p.text for p in doc.paragraphs] + [c.text for t in doc.tables for r in t.rows for c in r.cells])
            self.assertIn('由橋頭右側下橋', text)
            self.assertIn('現場核對', text)
            self.assertIn('前期資料表', text)
            sheet = load_workbook(next((Path(folder) / 'out').glob('*.xlsx')))['檢測資料']
            cells = [str(c.value) for row in sheet.iter_rows() for c in row if c.value]
            self.assertFalse(any('A1' in c for c in cells), cells)            # 僅列有缺失
            self.assertTrue(any(u.endswith('good.jpg') for u in page.jobs[0].files))   # 良好照片仍可附
            page.add_scheduled()
            self.assertEqual([j.name for j in page.jobs], ['測試橋', '丙橋'])
            picked = {'inventory_id': '200', 'name': '乙橋', 'sheet': '02.斗南', 'spans': '3', 'access_path': '', 'access_aux': ''}
            win.pick_from_bridge_list = mock.Mock(return_value=[picked])
            page.add_from_list()
            self.assertTrue(win.pick_from_bridge_list.call_args.kwargs['keep_list'])
            self.assertEqual([page.table.item(2, x).text() for x in (0, 2, 4)], ['斗南', '3 跨（多跨）', '—'])
            modes = lambda y: [(b.text(), b.isChecked(), b.isEnabled())
                               for b in page.table.cellWidget(y, 3).findChildren(fe_page.QPushButton)]
            self.assertEqual(modes(0), [('分跨', False, False), ('不分跨', True, False)])     # 單跨：固定不分跨
            self.assertEqual(modes(2), [('分跨', True, True), ('不分跨', False, True)])
            page.table.cellWidget(2, 3).findChildren(fe_page.QPushButton)[1].click()
            self.assertEqual((page.jobs[2].mode, page.jobs[1].mode), ('flat', ''))
            page.all_mode_btn.click()
            self.assertEqual((page.jobs[2].mode, page.jobs[1].mode, page.jobs[0].mode), ('flat', 'flat', ''))
            page.all_mode_btn.click()
            self.assertEqual((page.jobs[2].mode, page.jobs[1].mode, page.jobs[0].mode), ('span', 'span', ''))
            page.source_buttons['new'].click()
            self.assertIsNone(page.table.cellWidget(2, 3))
            again = fe_page.FeDownloadPage(win)
            again.activate()
            self.assertTrue(again.prior.value('defects_only') and again.prior.value('check_col'))
            shiboken6.delete(win)


if __name__ == '__main__':
    unittest.main()
