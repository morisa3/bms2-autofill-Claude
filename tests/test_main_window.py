"""主視窗端對端測試：在模擬網站上掃描並配對，審查、存檔、接續。"""
import json
import os
import re
import shutil
import sys
import tempfile
import unittest

from bridgefill.core import bridge_list as bl, supervisors
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
if sys.platform.startswith('linux') and hasattr(os, 'geteuid') and os.geteuid() == 0:
    os.environ.setdefault('QTWEBENGINE_CHROMIUM_FLAGS', '--no-sandbox')

try:
    from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, QTimer
    from PySide6.QtWidgets import QApplication, QPushButton
    import bridgefill.ui.main_window as screen
except ImportError as error:
    raise unittest.SkipTest(f'QtWebEngine 無法載入：{error}')

from openpyxl import load_workbook
from bridgefill.core.fill import FillLog
from bridgefill.core.review import ACCEPTED, CHANGED, KIND_GONE, PENDING
from test_scan_window import MockSite, history_page, start_mock_site

MAIN = '/bms3/inspect/inspect/der_content/inspect_id,9/inventory_id,8/from,result/'
SEARCH_PAGE = """<div id="maincontent"><div><form method="get" action="/bms3/inspect/inspect/result/">
<table><tr><td><input name="inventory_id"></td></tr></table>
<input id="bridge_name" name="bridge_name"><input type="hidden" name="a"><input type="hidden" name="b">
<input type="reset" value="重新輸入"><input type="submit" value="開始查詢"></form></div></div>"""


def search_results(*rows):
    """查詢結果頁，欄位比照歷史定期檢測紀錄；rows：(橋梁系統ID, 檢測系統ID, 日期, 橋名)。"""
    body = ''.join(f"""<tr><td>{i}</td><td>{inv}</td><td>{iid}</td><td>{date}</td><td>某公司</td><td>甲</td>
<td>{name}</td><td>南投縣政府</td><td>南投縣</td><td>鹿谷</td>
<td><a href="inspect/inspect/view/inspect_id,{iid}/inventory_id,{inv}/from,inventory/view,1/">檢視</a>
<a href="inspect/inspect/der_content/inspect_id,{iid}/inventory_id,{inv}/from,result/">修改</a></td></tr>"""
                   for i, (inv, iid, date, name) in enumerate(rows, 1))
    return ('<base href="https://bms2.iot.gov.tw/bms3/"><table><tr><th>項次</th><th>橋梁系統ID</th><th>檢測系統ID</th>'
            '<th>檢測日期</th><th>檢測單位</th><th>檢測人員</th><th>橋梁名稱</th><th>管理機關</th><th>所在縣市</th>'
            f'<th>所在區鄉</th><th></th></tr>{body}</table>')


def current_scan(folder, name='測試橋', date='2026-11-05'):
    """5.0：本期掃描檔存在 temp\\{縣市}\\{鄉鎮}\\now-brigdedata\\{日期}-{橋名}-本期.json（測試的 temp 根目錄為 folder）。"""
    return next(Path(folder).rglob(f'now-brigdedata/{date}-{name}-本期.json'), None)


class MainWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

        def no_dialog(_parent, title, text, *args):
            raise AssertionError(f'不應出現對話框：{title}：{text}')
        cls._no_dialog = staticmethod(no_dialog)
        cls._dialogs = (screen.QMessageBox.information, screen.QMessageBox.warning)
        screen.QMessageBox.information = screen.QMessageBox.warning = staticmethod(no_dialog)
        cls._ask_resume = screen.MainWindow.ask_resume
        cls._confirm_rules = staticmethod(screen.MainWindow.confirm_new_rules)
        screen.MainWindow.confirm_new_rules = lambda self, additions: True   # 新劣化補充規則表：測試中直接同意
        screen.MainWindow.ask_resume = lambda self, item: 'rescan'     # 預設重新掃描；接續另外測
        cls.server, cls.base = start_mock_site()
        both = search_results(('8', '9', '2026-11-05', '測試橋'), ('18', '19', '2026-10-01', '測試橋(2)'),
                              ('8', '7', '2024-12-05', '測試橋'))
        only = search_results(('8', '9', '2026-11-05', '測試橋'), ('8', '7', '2024-12-05', '測試橋'))
        # 查詢「測試橋」只查到一座（直接處理）；查詢「測試」查到兩座（請使用者選擇）
        MockSite.pages = {r'^/bms3/inspect/inspect/search/$': SEARCH_PAGE,
                          r'result/\?inventory_id=&bridge_name=%E6%B8%AC%E8%A9%A6%E6%A9%8B&': only,
                          r'result/\?inventory_id=&bridge_name=%E6%B8%AC%E8%A9%A6&': both,
                          **MockSite.pages}

    @classmethod
    def tearDownClass(cls):
        screen.QMessageBox.information, screen.QMessageBox.warning = cls._dialogs
        screen.MainWindow.ask_resume = cls._ask_resume
        screen.MainWindow.confirm_new_rules = cls.__dict__['_confirm_rules'].__func__
        cls.server.shutdown()

    def wait(self, ms):
        loop = QEventLoop()
        QTimer.singleShot(ms, loop.quit)
        loop.exec()

    def open_window(self, folder):
        rewrite = lambda url: url.replace('https://bms2.iot.gov.tw', self.base)
        window = screen.MainWindow(self.base + MAIN, Path(folder) / 'profile', Path(folder) / 'scan',
                                   Path(folder) / 'review', delay_ms=0, rewrite=rewrite,
                                   output_dir=Path(folder) / 'output', rules_path=self.rules_copy(folder),
                                   supervisor_path=Path(folder) / 'supervisors.json')
        window.show()
        self.wait(1500)
        for _ in range(65):                     # 等左側本期主頁面真的載入完成（偶爾 1.5 秒不夠）
            if 'der_content' not in window.view.url().toString() or not window.view.page().isLoading() and \
                    window.view.page().title() != '':
                break
            self.wait(100)
        html = []
        for _ in range(40):
            window.view.page().toHtml(html.append)
            self.wait(100)
            if html and '詳細資料' in html[-1]:
                break
        return window

    def rules_copy(self, folder):
        """規則表複本（填寫分頁會自動新增規則，不能寫到正式檔）。"""
        target = Path(folder) / 'rules' / '規則v2.xlsx'
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(screen.rules_file(), target)
        return target

    def close(self, window):
        window._force_close = True                  # 測試結束直接關（不等作業停止）
        window.close()
        window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.wait(300)

    def test_special_status_combo_writes_note(self):
        """8.4：⑤ 其他自訂項目的「橋梁特殊情況」：寫在補充備註（其他檢測特殊情形）最前面；手改備註時下拉跟著變。"""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            window.access_note.setText('水深無法檢測')
            window.choose_special_status('重複建檔')
            self.assertEqual(window.access_note.text(), '重複建檔；水深無法檢測')
            self.assertEqual(window.special_status.currentData(), '重複建檔')
            window.access_note.setText('待移交')
            self.assertEqual(window.special_status.currentData(), '待移交')
            window.access_note.setText('資料標示已拆除')
            self.assertEqual(window.special_status.currentData(), '')
            self.assertIn('已拆除', window.special_status_hint.text())
            window.choose_special_status('')
            self.assertEqual(window.access_note.text(), '資料標示已拆除')
            self.close(window)

    def test_yes_no_text_opens_multiline_dialog(self):
        """8.4.003：基本資料變動等「是／否＋說明」選「是」跳出多行文字視窗；取消回到原本的選擇，換行保留。"""
        from PySide6.QtWidgets import QLabel, QPushButton, QRadioButton
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            answers = [None, '橋長改為 12.5 m  \n跨數改為 2 跨']
            asked = []
            window._ask_custom_text = lambda label, text, placeholder='', phrases=(): asked.append((label, text)) or answers.pop(0)
            window.custom_field_values = {'basic_change': '無'}
            window.toggle_custom_editor('basic_change')
            card = window.custom_editor_card
            yes = next(b for b in card.findChildren(QRadioButton) if b.text().startswith('是'))
            no = next(b for b in card.findChildren(QRadioButton) if b.text().startswith('否'))
            yes.click()                                                         # 取消：維持「否」
            self.assertEqual(window.custom_field_values['basic_change'], '無')
            self.assertTrue(no.isChecked())
            self.assertFalse(yes.isChecked())
            yes.click()
            self.assertEqual(window.custom_field_values['basic_change'], '橋長改為 12.5 m\n跨數改為 2 跨')
            self.assertEqual(asked, [('基本資料變動', ''), ('基本資料變動', '')])
            self.assertTrue(any('跨數改為 2 跨' in w.text() for w in card.findChildren(QLabel)))
            answers.append('只改橋長')
            next(b for b in card.findChildren(QPushButton) if b.text() == '編輯內容…').click()
            self.assertEqual(asked[-1], ('基本資料變動', '橋長改為 12.5 m\n跨數改為 2 跨'))   # 帶入原本內容
            self.assertEqual(window.custom_field_values['basic_change'], '只改橋長')
            self.close(window)

    def test_custom_text_phrases(self):
        """8.4.004：基本資料變動填寫視窗的常用句：另起一行插入，選取第一個 ＿ 直接輸入；應維修欄位沒有內建常用句。"""
        from PySide6.QtWidgets import QPlainTextEdit
        from bridgefill.ui.custom_schema_mixin import custom_phrases, insert_phrase
        self.assertIn('橋長', dict(custom_phrases({'key': 'basic_change'})))
        self.assertEqual(custom_phrases({'key': 'repair_members'}), [])
        self.assertEqual(custom_phrases({'key': 'x', 'phrases': ['淨高：原 ＿ m']}), [('淨高', '淨高：原 ＿ m')])
        edit = QPlainTextEdit('既有說明')
        cursor = edit.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        edit.setTextCursor(cursor)
        insert_phrase(edit, '橋長：原 ＿ m，實測 ＿ m')
        edit.textCursor().insertText('10')
        self.assertEqual(edit.toPlainText(), '既有說明\n橋長：原 10 m，實測 ＿ m')
        edit.deleteLater()

    def test_scan_match_review_save_and_resume(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            window.scan_and_match()
            window.set_overall_filter('全部')
            pairs = list(window.pairs)
            self.assertTrue(pairs)
            self.assertEqual(window.table.rowCount(), len(pairs))
            self.assertIsNotNone(current_scan(folder))
            self.assertIn('2024-12-05-測試橋-前期.json', [f.name for f in window.prior_files('測試橋')])   # scan\\縣市政府\\pre-brigdedata
            review_file = window.review_file
            self.assertTrue(review_file.exists())
            self.assertIn('共', window.summary.text())

            # 篩選：待審查
            window.filter.setCurrentText(PENDING)
            pending = list(window.visible)
            self.assertTrue(all(window.review.decision(p).status == PENDING for p in pending))

            # 逐筆審查：開第一筆待審查，改判並寫說明
            window.filter.setCurrentText('全部')
            target = next(p for p in window.pairs if p.prior and not p.current)    # 只有前期的一筆
            window.open_card(window.visible.index(target))
            self.assertIs(window.tabs.currentWidget(), window.check_page)
            self.assertIs(window.card.pair, target)
            self.assertIn(KIND_GONE, [window.card.kind.itemText(i) for i in range(window.card.kind.count())])
            window.card.kind.setCurrentText(KIND_GONE)
            window.card.note = '河水沖刷'
            window.card.decided.emit(window.card.kind.currentText(), window.card.note)
            saved = json.loads(review_file.read_text(encoding='utf-8'))
            self.assertEqual(saved['decisions'][target.key]['kind'], KIND_GONE)
            self.assertEqual(saved['decisions'][target.key]['status'], CHANGED)

            # ③ 比對資料輸出：Excel 含審查結果
            path = window.export_report()
            self.assertEqual(path, Path(folder) / 'output' / '2026-11-05-測試橋-前後期比對.xlsx')
            sheet = load_workbook(path).active
            headers = [c.value for c in sheet[2]]                           # 範本：第 2 列表頭（2026-11-26）
            self.assertEqual(headers[:15], ['構件', '編號', '前期 DERU', '前期劣化類型', '前期備註', '前期數量', '前期單位',
                                            '前期有無\n維修紀錄', '本期 DERU', '本期劣化類型', '本期備註', '本期數量',
                                            '本期單位', '判定', '變化'])
            self.assertLess(sheet.column_dimensions['P'].width, 1)                 # 程式用的 ID 等欄縮到看不到
            rows = [dict(zip(headers, [c.value for c in r])) for r in sheet.iter_rows(min_row=3)]
            self.assertEqual(len(rows), len(pairs))
            gone = [r for r in rows if r['最終判定'] == KIND_GONE]
            self.assertEqual([(r['審查'], r['審查說明'], r['變化']) for r in gone], [(CHANGED, '河水沖刷', '本期無發現該劣化')])
            self.assertTrue(all(r['判定'] == '本期新增' for r in rows if r['前期備註'] is None))
            codes = {p.code for p in pairs}
            self.assertTrue(all(r['編號'] in codes for r in rows))                 # 編號同核對頁（簡化）
            self.close(window)

            # 重新開啟、讀取上次掃描檔：審查結果接續
            window = self.open_window(folder)
            window.load_saved(current_scan(folder))
            window.set_overall_filter('全部')
            again = next(p for p in window.pairs if p.key == target.key)
            self.assertEqual((window.review.decision(again).kind, window.review.decision(again).note),
                             (KIND_GONE, '河水沖刷'))
            window.filter.setCurrentText(CHANGED)
            self.assertEqual([p.key for p in window.visible], [target.key])
            self.close(window)

    def test_search_scan_uses_bridge_sheet(self):
        """搜尋欄掃描：鄉鎮資料夾依總表查這座橋的工作表，不沿用上一座橋留下的工作表；總表沒有這座橋時用網站所在鄉區。"""
        from openpyxl import Workbook
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            book = Path(folder) / 'list.xlsx'
            wb = Workbook()
            wb.active.title = '13.莿桐'
            wb.active.append(['序號', '二代系統ID', '橋梁名稱', '跨數', '系統填寫完成'])
            other = wb.create_sheet('02.二崙')
            other.append(['序號', '二代系統ID', '橋梁名稱', '跨數', '系統填寫完成'])
            other.append([1, '8', '測試橋', 1, ''])
            wb.save(book)
            window.list_is_google = lambda: False
            window.list_path = lambda: book
            window.list_sheet = '13.莿桐'                                     # 上一座橋（莿桐）留下的工作表
            window.bridge_name.setText('測試橋')
            window.run_by_name()
            window.confirm_bridge(True)
            found = list(Path(folder).rglob('now-brigdedata/*-測試橋-本期.json'))
            self.assertEqual([p.parent.parent.name for p in found], ['02.二崙'])
            self.assertEqual(json.loads(found[0].read_text(encoding='utf-8'))['header'].get('總表鄉鎮'), '02.二崙')
            window._sheet_catalog = None
            window.list_path = lambda: None                                    # 沒有總表：不沿用殘值
            window.list_sheet = '13.莿桐'
            window.process_bridge(window.bridges_for('測試橋')[0], show=False)
            self.assertFalse(list(Path(folder).rglob('13.莿桐/now-brigdedata/*.json')))
            self.close(window)

    def test_bridge_name_alone_runs_everything(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            asked = []
            window.choose_bridge = lambda name, bridges: asked.append(name)
            MockSite.requests.clear()
            window.bridge_name.setText('測試橋')
            window.run_by_name()
            self.assertEqual(asked, [])                                  # 只有一座且同名：不必選
            # 先開基本資料、出現確認列，確認前不掃描
            self.assertFalse(window.pairs)
            self.assertFalse(window.confirm_bar.isHidden())
            self.assertIn('8', window.confirm_text.text())
            self.wait(500)
            self.assertIn('/basic/inventory/edit/8/', window.view.url().toString())
            window.confirm_bridge(True)
            self.assertTrue(window.confirm_bar.isHidden())
            self.assertTrue(window.pairs)
            self.assertIsNotNone(current_scan(folder))
            self.assertIn('2024-12-05-測試橋-前期.json', [f.name for f in window.prior_files('測試橋')])   # scan\\縣市政府\\pre-brigdedata
            self.assertTrue(any('/inspect/inspect/search/' in p for p in MockSite.requests))
            self.assertFalse([p for p in MockSite.requests if re.search(r'delete|update|add|save', p)])
            self.wait(500)
            self.assertIn('der_content/inspect_id,9/', window.view.url().toString())   # 左側同步顯示本期
            self.close(window)

    def test_google_tokens_in_vault(self):
        """Google 金鑰存在認證管理員，layout.json 只留網址；舊版明文金鑰啟動時搬過去。"""
        from bridgefill.ui import credentials
        store = credentials.MemoryVault()
        credentials.use(store)
        try:
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
                layout = Path(folder) / 'layout.json'
                layout.write_text(json.dumps({'google_profiles': {'雲林': {'url': 'https://a', 'token': 'old-secret'}},
                                              'google_active': '雲林', 'google_token': 'old-secret'}), encoding='utf-8')
                window = self.open_window(folder)
                self.assertNotIn('old-secret', layout.read_text(encoding='utf-8'))   # 啟動時搬到認證管理員
                self.assertEqual(window.google_profiles()['雲林']['token'], 'old-secret')
                window.remember_setting('google_profiles', {'雲林': {'url': 'https://a', 'token': 'new-secret'},
                                                            '嘉義': {'url': 'https://b', 'token': 'b-secret'}})
                window.remember_setting('rules_cloud', {'url': 'https://r', 'token': 'r-secret', 'auto': True})
                text = layout.read_text(encoding='utf-8')
                for secret in ('new-secret', 'b-secret', 'r-secret'):
                    self.assertNotIn(secret, text)
                self.assertEqual(window.google_profiles()['嘉義']['token'], 'b-secret')
                self.assertEqual(window.rules_cloud_config()['token'], 'r-secret')
                self.assertEqual(window.google_client().token, 'new-secret')
                window.remember_setting('google_profiles', {'雲林': {'url': 'https://a', 'token': 'new-secret'}})
                self.assertFalse([t for t in store.items if t.endswith(':嘉義')])     # 刪除的連線一併刪金鑰
                self.close(window)
        finally:
            credentials.use(None)

    def test_multiple_google_sheets(self):
        """Google 試算表可存多組連線（依試算表名稱），切換後同步、匯出都用目前選的（2026-11-29）。"""
        from PySide6.QtWidgets import QDialog, QLineEdit
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            window.remember_setting('google_url', 'https://script.google.com/macros/s/OLD/exec')   # 舊版只有一組
            window.remember_setting('google_token', 'k1')
            self.assertEqual(window.google_profiles(), {'Google 試算表': {'url': 'https://script.google.com/macros/s/OLD/exec',
                                                                        'token': 'k1'}})

            def add(name, url):
                def accept(dialog):
                    combo = next(c for c in dialog.findChildren(screen.QComboBox) if c.isEditable())
                    combo.setCurrentText(name)
                    boxes = [e for e in dialog.findChildren(QLineEdit) if e is not combo.lineEdit()]
                    boxes[0].setText(url)
                    boxes[1].setText('k2')
                    return QDialog.DialogCode.Accepted
                original = screen.QDialog.exec
                screen.QDialog.exec = accept
                try:
                    window.google_settings_dialog()
                finally:
                    screen.QDialog.exec = original
            add('115年北雲林自檢橋梁總表', 'https://script.google.com/macros/s/NORTH/exec')
            add('115年南雲林自檢橋梁總表', 'https://script.google.com/macros/s/SOUTH/exec')
            self.assertEqual(list(window.google_profiles()),
                             ['Google 試算表', '115年北雲林自檢橋梁總表', '115年南雲林自檢橋梁總表'])
            self.assertEqual(window.google_active(), '115年南雲林自檢橋梁總表')
            self.assertIn('SOUTH', window.google_client().url)
            window.use_google_profile('115年北雲林自檢橋梁總表')
            self.assertIn('NORTH', window.google_client().url)
            self.assertIn('115年北雲林', window.list_label.text())
            self.assertEqual(window.google_pick.count(), 3)
            self.close(window)

    def test_google_profiles_export_import(self):
        """連線設定匯出／匯入（團隊共用）：匯入同名的會更新網址與金鑰（換金鑰時用），其餘新增（2026-11-29）。"""
        from bridgefill.core.google_sync import read_profiles, write_profiles
        from PySide6.QtWidgets import QDialog, QPushButton
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            team = Path(folder) / '連線.json'
            write_profiles(team, {'北雲林總表': {'url': 'https://script.google.com/macros/s/NEW/exec', 'token': 'k9'},
                                  '南雲林總表': {'url': 'https://script.google.com/macros/s/S/exec', 'token': 's1'}})
            self.assertEqual(set(read_profiles(team)), {'北雲林總表', '南雲林總表'})
            window = self.open_window(folder)
            window.remember_setting('google_profiles', {'北雲林總表': {'url': 'https://script.google.com/macros/s/OLD/exec',
                                                                    'token': 'k1'}})

            def accept(dialog):
                next(b for b in dialog.findChildren(QPushButton) if b.text() == '匯入…').click()
                return QDialog.DialogCode.Accepted
            originals = (screen.QDialog.exec, screen.QFileDialog.getOpenFileName)
            screen.QDialog.exec = accept
            screen.QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (str(team), ''))
            try:
                window.google_settings_dialog()
            finally:
                screen.QDialog.exec, screen.QFileDialog.getOpenFileName = originals
            profiles = window.google_profiles()
            self.assertEqual(profiles['北雲林總表'], {'url': 'https://script.google.com/macros/s/NEW/exec', 'token': 'k9'})
            self.assertIn('南雲林總表', profiles)
            self.close(window)

    def test_organize_store_menu(self):
        """其他功能 →「依總表歸類前期、基本資料與本期…」：舊的 temp\\scan 前期掃描檔搬到 scan\\縣市政府\\pre-brigdedata\\工作表。"""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            window.scan_and_match()
            current = current_scan(folder)   # 實際以「開始」查詢時，本期掃描檔有管理機關
            data = json.loads(current.read_text(encoding='utf-8'))
            data['header']['管理機關'] = '南投縣鹿谷鄉公所'
            current.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
            for path in window.prior_files('測試橋'):           # 模擬舊版：前期放在 temp\\scan（檔案沒有管理機關）
                window.scan_dir.mkdir(parents=True, exist_ok=True)
                path.rename(window.scan_dir / path.name)
            moved, notes = window.organize_store(ask=False, catalog={'bridges': [
                {'sheet': '鹿谷', 'name': '測試橋', 'inventory_id': '8'}]})
            # 5.0：前期、基本資料搬到 scan\\縣市\\鄉鎮\\…；本期與核對檔一併搬到 temp\\縣市\\鄉鎮\\now-…
            self.assertEqual((moved, notes), (4, []))
            self.assertTrue(list((window.store_dir / '南投縣政府' / '鹿谷' / 'pre-brigdedata').glob('*-測試橋-前期.json')))
            self.assertTrue(list((window.store_dir / '南投縣政府' / '鹿谷' / 'pre-brigdeFEdata').glob('*-測試橋-基本資料.json')))
            self.assertTrue(list((window.temp_dir / '南投縣政府' / '鹿谷' / 'now-brigdedata').glob('*-測試橋-本期.json')))
            self.assertEqual(window.organize_store(ask=False, catalog={'bridges': [
                {'sheet': '鹿谷', 'name': '測試橋', 'inventory_id': '8'}]})[0], 0)
            self.close(window)

    def test_second_screen_follows_theme(self):
        """8.10：移到副螢幕的視窗也跟著日間／夜間切換。"""
        from PySide6.QtWidgets import QLabel
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            window.apply_theme_mode('light', save=False)
            for name in ('second_window', 'site_window'):
                outside = QLabel('副螢幕')
                outside.setStyleSheet('background:#eef4fb;')
                setattr(window, name, outside)
                window.apply_theme_mode('dark', save=False)
                self.assertNotIn('#eef4fb', outside.styleSheet())
                window.apply_theme_mode('light', save=False)
                self.assertIn('#eef4fb', outside.styleSheet())
                setattr(window, name, None)
                outside.deleteLater()
            self.close(window)

    def test_unsent_opinion_is_not_done(self):
        """8.10：網站已有舊意見、③ 草稿不同還沒寫入：不算完成，分頁標示未送；與網站一致才算完成。"""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            window.scan_and_match()
            window.skip_step('fix', ask=False)
            window.current_header['檢測員意見'] = '1.舊的意見。'
            window.review.opinion = {}
            self.assertEqual(window.session_pending(), [])
            window.build_opinion(force=True)
            self.assertTrue(window.session_pending())
            self.assertIn('未送', window.tabs.tabText(2))
            window.current_header['檢測員意見'] = window.opinion_edit.toPlainText()
            window.update_step_badges()
            self.assertEqual(window.session_pending(), [])
            self.assertIn('✓', window.tabs.tabText(2))
            self.close(window)

    def test_skip_steps(self):
        """跳過流程：認可已完成（①②、③）後完成判斷為已完成，分頁顯示 ✓（認可），重新開啟仍有效；可取消（2026-11-28）。"""
        from bridgefill.core.review import Review
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            window.scan_and_match()
            self.assertTrue(window.session_pending())
            self.assertTrue(window.skip_step('fix', ask=False))
            self.assertFalse([p for p in window.session_pending() if p.startswith(('①', '②'))])
            self.assertTrue(window.skip_step('opinion', ask=False))
            self.assertEqual(window.session_pending(), [])
            self.assertTrue(window.session_done())
            self.assertIn('認可', window.tabs.tabText(0))
            self.assertEqual(window.buttons['skip_fix'].text(), '取消認可（①②）')
            self.assertEqual(set(Review.load(window.review_file).skipped), {'fix', 'opinion'})
            self.assertFalse(window.skip_step('fix', ask=False))                      # 取消認可
            self.assertTrue(window.session_pending())
            self.close(window)

    def test_photo_titles_dialog(self):
        """其他功能 →「照片標題（各縣市政府）…」：設定後存檔，照片頁版本清單多出自訂版本（2026-11-27）。"""
        from PySide6.QtWidgets import QDialog, QLineEdit
        from bridgefill.core.bridge_photos import VERSIONS, apply_custom
        self.addCleanup(lambda: apply_custom({}))
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            self.assertIn('雲林縣陸橋', [window.photo_panel.kind.itemText(i) for i in range(window.photo_panel.kind.count())])

            def accept(dialog):
                dialog.findChildren(QLineEdit)[0].setText('南投縣政府')            # 縣市政府（可編輯下拉）
                edits = [e for e in dialog.findChildren(QLineEdit) if e.placeholderText()]
                self.assertEqual(edits[6].placeholderText(), '橋頭近端')               # 陸橋預設（灰字）
                for edit, text in zip(edits[6:12], ('頭', '尾', '左', '右', '外左', '外右')):
                    edit.setText(text)
                return QDialog.DialogCode.Accepted
            original = screen.QDialog.exec
            screen.QDialog.exec = accept
            try:
                saved = window.photo_titles_dialog()
            finally:
                screen.QDialog.exec = original
            self.assertEqual(saved, {'南投縣政府': {'陸橋': ('頭', '尾', '左', '右', '外左', '外右')}})
            self.assertTrue(window.photo_titles_path.exists())
            self.assertEqual(VERSIONS['南投縣政府－陸橋'][0], '頭')
            kinds = [window.photo_panel.kind.itemText(i) for i in range(window.photo_panel.kind.count())]
            self.assertIn('南投縣政府－陸橋', kinds)
            self.close(window)

    def test_photo_rename_button(self):
        """照片簿本年度標題混用其他版本：照片頁出現「修正照片標題（N 張）…」，換成相同版本時隱藏（2026-11-26）。"""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            panel = window.photo_panel
            photos = [{'id': str(n), 'edit_url': f'https://bms2.iot.gov.tw/bms3/basic/inventory_photo/edit/{n}/',
                       'date': '2026-11-03', 'title': t, 'note': ''}
                      for n, t in enumerate(('橋頭近端', '橋尾遠端', '往外上游', '往外下游', '上游側照', '下游側照'), 1)]
            panel.kind.setCurrentText('雲林縣')
            panel.set_book(photos, 2026)
            self.assertFalse(panel.rename_button.isHidden())
            self.assertEqual(panel.rename_button.text(), '修正照片標題（建議 2 張）…')
            self.assertTrue(all(s.status.startswith('網站已有') for s in panel.plan.slots))     # 混用六張也算已有
            panel.kind.setCurrentText('跨水橋')
            self.assertEqual(panel.rename_button.text(), '修正照片標題（建議 2 張）…')               # 橋頭近端→近照、橋尾
            self.close(window)

    def test_split_screens(self):
        """雙螢幕：網站移到另一個螢幕的視窗，主視窗只留工作區；關掉網站視窗或再按一次放回（2026-11-26）。"""
        from PySide6.QtGui import QGuiApplication
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            window.other_screen = lambda: QGuiApplication.primaryScreen()     # 測試環境只有一個螢幕
            window.buttons['screens'].setEnabled(True)
            window.buttons['screens'].setChecked(True)
            self.assertIsNotNone(window.site_window)
            self.assertIs(window.sites.parent(), window.site_window)
            self.assertEqual(window.splitter.count(), 1)                      # 主視窗只剩工作區
            self.assertTrue(window.layout_ratios().get('split_screens'))
            window.site_window.close()                                        # 關掉網站視窗：放回
            self.assertIsNone(window.site_window)
            self.assertEqual(window.splitter.count(), 2)
            self.assertFalse(window.buttons['screens'].isChecked())
            window.buttons['screens'].setChecked(True)
            window.buttons['screens'].setChecked(False)                  # 再按一次：放回
            self.assertIsNone(window.site_window)
            self.assertIs(window.splitter.widget(0), window.sites)
            self.close(window)

    def test_keep_prior_values(self):
        """「沿用前期資料」：前期內容完全沿用，只修正 ()、* 與空格；DERU 維持本期（2026-11-26）。"""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            window.scan_and_match()
            index = next(i for i, p in enumerate(window.pairs) if p.current is not None)
            pair = window.pairs[index]
            pair.prior = next(p.prior for p in window.pairs if p.prior is not None)     # 測試資料：配一筆前期
            pair.prior.fields['remark'] = 'A1-中間 混凝土裂縫 （1m * 0.3mm)*2'
            window.index = index
            window.show_card()
            card = window.card
            card.edit_toggle.setChecked(True)
            deru = {k: card.values().get(k) for k in 'deru'}
            self.assertEqual(card.keep_prior_button.text(), '原樣沿用前期')                # 4.0 更名
            card.keep_prior()
            values = card.values()
            self.assertEqual(values['remark'], 'A1-中間 混凝土裂縫(1m*0.3mm)*2')
            for key in ('deterioration', 'method', 'unit', 'price'):
                self.assertEqual(values[key], str(pair.prior.fields.get(key, '') or '').strip(), key)
            self.assertEqual({k: values.get(k) for k in 'deru'}, deru)
            self.close(window)

    def test_back_to_main_after_site_operations(self):
        """看照片後在網頁上操作（或網站以 window.close() 關閉第二級頁），「回主頁面」仍可用（2026-11-26）。"""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            window.scan_and_match()
            opened = []
            window.view.leave_to = lambda url: opened.append(url)
            window.show_photos('main')
            self.assertEqual(opened, [window.current_main])
            window.view.page().windowCloseRequested.emit()                  # 網站關閉第二級頁
            self.assertEqual(opened, [window.current_main] * 2)
            self.close(window)

    def test_lite_allows_photos_after_main_loaded(self):
        """精簡網頁：主頁面載入完成後才要的照片（網站在主頁面內開第二級頁）不擋（2026-11-26）。"""
        from bridgefill.ui import browser
        interceptor = browser.LiteInterceptor()
        page = 'https://bms2.iot.gov.tw/bms3/inspect/inspect/der_content/inspect_id,9/'

        class Info:
            blocked = None

            def resourceType(self):
                return browser.QWebEngineUrlRequestInfo.ResourceType.ResourceTypeImage

            def firstPartyUrl(self):
                return browser.QUrl(page)

            def requestUrl(self):
                return browser.QUrl('https://bms2.iot.gov.tw/upload/photo/1.jpg')

            def block(self, on):
                self.blocked = on
        info = Info()
        interceptor.interceptRequest(info)
        self.assertTrue(info.blocked)                                        # 主頁面載入中：擋
        interceptor.mark_loaded(page)
        interceptor.loaded[browser.QUrl(page).path()] -= browser.LITE_GRACE_S + 1
        info = Info()
        interceptor.interceptRequest(info)
        self.assertIsNone(info.blocked)                                      # 載入完成後使用者開的照片：不擋

    def test_search_by_bridge_id(self):
        """輸入二代系統ID（純數字）：直接讀該 ID 的歷史紀錄，不用橋名查詢（同名橋用 ID 區分，2026-11-26）。"""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            key = r'^/bms3/inspect/inspect/result/inventory_id,888/'
            MockSite.pages[key] = search_results(('888', '9', '2026-11-05', '同名橋'), ('888', '7', '2024-12-05', '同名橋'))
            self.addCleanup(lambda: MockSite.pages.pop(key, None))
            self.assertTrue(screen.is_bridge_id('92870'))
            self.assertFalse(screen.is_bridge_id('測試橋'))
            MockSite.requests.clear()
            bridges = window.bridges_for('888')
            self.assertTrue(any('result/inventory_id,888/' in p for p in MockSite.requests))
            self.assertFalse(any('#查詢:' in p for p in MockSite.requests))          # 沒有用查詢表單
            self.assertEqual([(b.inventory_id, b.name, len(b.records)) for b in bridges], [('888', '同名橋', 2)])
            self.assertEqual(window.find_bridge('888', unattended=True).inventory_id, '888')
            self.close(window)

    def test_first_inspection_without_prior(self):
        """第一次檢測（歷史紀錄沒有更早的檢測）：不跳錯，本期全部為本期新增，仍依 Excel 規則修正（2026-11-26）。"""
        key = r'^/bms3/inspect/inspect/result/inventory_id,8/'
        original = MockSite.pages[key]
        try:
            MockSite.pages[key] = history_page(('9', '2026-11-05'))
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
                window = self.open_window(folder)
                window.scan_and_match()
                self.assertTrue(window.pairs)
                self.assertTrue(all(p.prior is None and p.current is not None for p in window.pairs))
                self.assertIn('第一次檢測', window.output.toPlainText())
                window.tabs.setCurrentWidget(window.fill_tab)
                window.build_fill_plan()
                self.assertTrue(window.fill_items)                                 # 依規則產生填寫清單
                self.assertFalse(list(window.store_dir.rglob('*前期.json')))       # 空白前期不放進 scan 資料夾
                self.assertFalse(list(window.scan_dir.glob('0000-00-00-*')))       # 也不在 temp\scan 產生假的前期檔
                count = len(window.pairs)
                sessions = screen.saved_sessions(window.scan_dir, window.review_dir)
                current = json.loads(Path(sessions[0]['path']).read_text(encoding='utf-8'))
                self.assertEqual(current['header'].get('首次檢測'), '是')            # 記在本期檔
                window.resume(sessions[0]['path'])                                 # 從歷史紀錄接續
                self.assertEqual(len(window.pairs), count)
                self.assertTrue(window.prior_scan.get('first_inspection'))
                # 舊版留下的空白前期檔：啟動時本期補標記後刪除
                current['header'].pop('首次檢測')
                Path(sessions[0]['path']).write_text(json.dumps(current, ensure_ascii=False), encoding='utf-8')
                bridge = current['header']['橋梁名稱']
                window.scan_dir.mkdir(parents=True, exist_ok=True)
                legacy = window.scan_dir / f'0000-00-00-{bridge}-前期.json'
                legacy.write_text(json.dumps({'header': {}, 'rows': [], 'first_inspection': True}), encoding='utf-8')
                self.assertEqual(window.retire_blank_priors(), 1)
                self.assertFalse(legacy.exists())
                window.resume(sessions[0]['path'])
                self.assertEqual(len(window.pairs), count)
                self.close(window)
        finally:
            MockSite.pages[key] = original

    def test_no_current_year_prebuilds_prior(self):
        """網站沒有本年度紀錄：先把最新一期當前期掃描建檔、重新讀歷史紀錄；沒有本期就不掃描。
        之後有本年度紀錄時沿用建檔的前期（不重新掃描），只掃描本期。"""
        key = r'^/bms3/inspect/inspect/result/inventory_id,8/'
        original = MockSite.pages[key]
        shown = []
        try:
            MockSite.pages[key] = history_page(('7', '2024-12-05'))
            screen.QMessageBox.information = staticmethod(lambda _p, title, text, *a: shown.append((title, text)))
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
                window = self.open_window(folder)
                window.this_year = lambda: '2026'
                window.choose_bridge = lambda name, bridges: bridges[0]
                window.bridge_name.setText('測試橋')
                window.run_by_name()
                MockSite.requests.clear()
                window.confirm_bridge(True)
                prior = next(f for f in window.prior_files('測試橋') if f.name == '2024-12-05-測試橋-前期.json')
                self.assertIn('pre-brigdedata', str(prior))                          # 前期存到 scan\\縣市政府\\pre-brigdedata
                self.assertTrue(json.loads(prior.read_text(encoding='utf-8'))['prebuilt'])
                self.assertFalse(window.pairs)                                       # 沒有本期：不掃描
                self.assertFalse(list(Path(folder).rglob('now-brigdedata/*-本期.json')))
                self.assertEqual(sum('result/inventory_id,8/' in p for p in MockSite.requests), 2)   # 建檔後重新讀歷史紀錄
                self.assertEqual(shown[-1][0], '前期已建檔')
                self.assertIn('沿用已建檔的前期', shown[-1][1])
                self.assertIn('還沒有 2026 年', window.summary.text())
                # 網站新增本年度紀錄後再按開始：前期沿用建檔，只掃描本期
                MockSite.pages[key] = original
                window.bridge_name.setText('測試橋')
                window.run_by_name()
                MockSite.requests.clear()
                window.confirm_bridge(True)
                self.assertTrue(window.pairs)
                self.assertFalse([p for p in MockSite.requests if 'der_content/inspect_id,7/' in p])   # 前期不重掃
                self.assertTrue(any('der_content/inspect_id,9/' in p for p in MockSite.requests))
                self.close(window)
        finally:
            MockSite.pages[key] = original
            screen.QMessageBox.information = staticmethod(self._no_dialog)

    def test_multi_bridge_and_schedule(self):
        """多橋同步掃描（不需逐座確認、單座失敗不影響其他）與排程掃描（保持登入、時間到自動掃描）。"""
        shown = []
        screen.QMessageBox.information = staticmethod(lambda _p, title, text, *a: shown.append((title, text)))
        try:
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
                window = self.open_window(folder)
                window.this_year = lambda: '2026'
                window.run_by_name('查無此橋、測試橋')
                self.assertIsNotNone(current_scan(folder))
                self.assertTrue(window.pairs)                                     # 第一座成功的橋已開啟
                self.assertEqual(shown[-1][0], '多橋掃描')
                self.assertIn('查無此橋：失敗', shown[-1][1])
                self.assertIn('已掃描 1 座', shown[-1][1])
                # 排程：每 30 分鐘讀一次網站保持登入；時間到自動掃描（無人值守，不跳對話框）
                window.set_schedule(['測試橋'], screen.QTime(23, 59))
                self.assertIn('測試橋', window.schedule_label.text())
                # 使用者回報：分次加入多座只會掃最後一座 → 排程要累加，同一時間合併
                window.set_schedule(['查無此橋'], screen.QTime(23, 59))
                window.set_schedule(screen.split_names('乙橋 丙橋\n測試橋'), screen.QTime(23, 58))
                self.assertEqual(len(window.schedules), 2)
                self.assertEqual(window.schedules[1]['names'], ['測試橋', '查無此橋'])
                self.assertEqual(window.schedule_names, ['乙橋', '丙橋', '測試橋', '測試橋', '查無此橋'])
                MockSite.requests.clear()
                window.last_alive = window.last_alive.addSecs(-31 * 60)
                window.schedule_tick()
                self.assertTrue(any('/inspect/inspect/search/' in p for p in MockSite.requests))
                count = len(shown)
                ran, batch = [], window.run_batch
                window.run_batch = lambda names, unattended=False: (ran.append(list(names)), batch(names, unattended))[1]
                for job in window.schedules:                                     # 兩筆排程都到時間
                    job['at'] = screen.QDateTime.currentDateTime().addSecs(-1)
                window.schedule_tick()
                self.assertEqual(ran, [['乙橋', '丙橋', '測試橋', '查無此橋']])   # 全部掃描，不只最後一座
                self.assertFalse(window.schedules)                                # 排程已執行
                self.assertEqual(len(shown), count)                               # 排程掃描不跳對話框
                self.assertIn('多橋掃描完成', window.summary.text())
                self.close(window)
        finally:
            screen.QMessageBox.information = staticmethod(self._no_dialog)

    def test_remembered_login_is_filled(self):
        """記住帳號密碼：登入頁開啟時自動填入（不按登入）；測試以記憶體代替 Windows 認證管理員。"""
        from bridgefill.ui import credentials
        login = ('<html><body><form method="post" action="/bms3/public/public/login/"><input id="user" name="user">'
                 '<input id="password" name="password" type="password"><input type="submit" value="確定登入"></form></body></html>')
        MockSite.pages[r'/public/public/login/'] = login
        vault = credentials.MemoryVault()
        credentials.use(vault)
        try:
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
                window = self.open_window(folder)
                credentials.save('inspector', 'p@ss')
                window.view.open(self.base + '/bms3/public/public/login/')
                self.wait(1500)
                values = []
                window.view.page().runJavaScript(
                    "[document.getElementById('user').value, document.getElementById('password').value].join('|')",
                    0, values.append)
                self.wait(300)
                self.assertEqual(values, ['inspector|p@ss'])
                self.assertIn('/public/public/login/', window.view.url().toString())     # 沒有代按登入
                self.assertNotIn('p@ss', window.output.toPlainText())                      # 紀錄不含密碼
                self.close(window)
        finally:
            credentials.use(None)
            MockSite.pages.pop(r'/public/public/login/', None)

    def test_network_failures_pause_batch_and_verify_pending(self):
        """網路不穩（2026-11-21 方案 B、C）：連續 3 筆連線失敗整批暫停；「核對待確認」只讀取，依網站值改狀態。"""
        from bridgefill.ui.filler import FillError
        shown = []
        screen.QMessageBox.information = screen.QMessageBox.warning = staticmethod(lambda _p, title, text, *a: shown.append(text))
        self.addCleanup(lambda: setattr(screen.QMessageBox, 'information', self._no_dialog))
        self.addCleanup(lambda: setattr(screen.QMessageBox, 'warning', self._no_dialog))
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            window.scan_and_match()
            for pair in window.pairs:
                if pair.current:
                    window.review.set_edit(pair, {'remark': '人工修改。(1處)'})
            window.build_fill_plan()
            items = [i for i in window.fill_items if i.changes]
            self.assertGreaterEqual(len(items), 2)
            calls = []

            class Offline:
                retries = 0

                def fill(self, item, log):
                    calls.append(item.key)
                    log.mark(item.key, '失敗', item.target, '開啟編輯頁失敗')
                    item.status = '失敗'
                    raise FillError('開啟編輯頁失敗', network=True)

                def release(self):
                    pass
            window.filler = Offline()
            window.confirm_fill = lambda items: True
            window.run_fill((items * 3)[:5])
            self.assertEqual(len(calls), 3)                              # 第 4 筆起不再空等逾時
            self.assertIn('網路可能中斷', window.output.toPlainText())
            self.assertTrue(any('網路可能中斷' in text for text in shown))

            # 送出後結果不明（待確認）：整批立即停止（之前因狀態名稱衝突沒有停止）
            calls.clear()

            class Unclear(Offline):
                def fill(self, item, log):
                    calls.append(item.key)
                    item.status = '待確認'
                    raise FillError('送出後沒有收到完整回應')
            window.filler = Unclear()
            shown.clear()
            window.run_fill((items * 3)[:5])
            self.assertEqual(len(calls), 1)
            self.assertTrue(any('已停止後續填寫' in text for text in shown))

            # 核對待確認：網站已寫入 → 已完成；仍是掃描值 → 可再送出
            for item in items[:2]:
                window.fill_log.mark(item.key, '待確認', item.target, '送出後沒有收到完整回應')
            window.build_fill_plan()
            self.assertIn('核對待確認（2）', window.buttons['verify_pending'].text())

            class Checker:
                retries = 0

                def verify(self, item, log):
                    written = item.key == items[0].key
                    log.mark(item.key, '已完成' if written else '失敗', item.target, '')
                    return '核對待確認：網站已是預定值' if written else '核對待確認：網站沒有寫入，可再送出'

                def release(self):
                    pass
            window.filler = Checker()
            window.verify_pending()
            status = {i.key: i.status for i in window.fill_items}
            self.assertEqual(status[items[0].key], '已完成')
            self.assertEqual(status[items[1].key], '可填寫')                 # 沒寫入：改回可再送出
            self.assertIn('核對 2／2 筆：已完成 1、可再送出 1', window.statusBar().currentMessage())
            # 仍待確認（網站內容與預定值不同）：人工確認後可標為已完成（3.0.001.0）
            window.fill_log.mark(items[1].key, '待確認', items[1].target, '')
            window.build_fill_plan()

            class Differs(Checker):
                def verify(self, item, log):
                    return '核對待確認：網站值與掃描時、預定值都不同，維持待確認，請到網站人工確認（備註：網站「a」≠ 預定「b」）'
            window.filler = Differs()
            asked = []
            from unittest import mock
            with mock.patch('bridgefill.ui.long_box.ask', lambda _p, _t, _intro, body, *a: asked.append(body) or bool(asked[1:])):
                window.verify_pending()                                      # 第一次按取消：維持待確認
                self.assertEqual({i.key: i.status for i in window.fill_items}[items[1].key], '待確認')
                window.verify_pending()
            self.assertIn('備註：網站「a」≠ 預定「b」', asked[0])
            self.assertEqual({i.key: i.status for i in window.fill_items}[items[1].key], '已完成')
            self.assertIn('人工確認', window.fill_log.get(items[1].key)['message'])
            self.close(window)

    def test_sync_bridge_list(self):
        """橋梁清單同步（2026-11-23）：依二代系統ID 找列，寫入前期觀測劣化、本期新增、過去維修紀錄（唯讀維修紀錄頁）。"""
        from openpyxl import Workbook, load_workbook
        repairs = ('<html><body><table><tr><th>項次</th><th>檢測日期</th><th>U</th><th>構件名稱</th><th>構件位置</th>'
                   '<th>構件編號</th><th>劣化類型</th><th>維修工法</th><th>開工日期</th><th>完工日期</th></tr>'
                   '<tr><td>1</td><td>2020-07-26</td><td>3</td><td>橋台</td><td>a001</td><td>001</td><td>其他損傷</td>'
                   '<td>植物清理</td><td>2021-11-26</td><td>2021-12-02</td></tr></table></body></html>')
        MockSite.pages[r'/repair/repair_damage/result/inventory_id,8/'] = repairs
        self.addCleanup(lambda: MockSite.pages.pop(r'/repair/repair_damage/result/inventory_id,8/', None))
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            window.scan_and_match()
            book = Workbook()
            sheet = book.active
            heads = ['序號', '二代系統ID', '橋梁編號', '橋梁名稱', '前期觀測劣化\n(U=2)', '115年新增劣化\n (U=1)',
                     '115年新增劣化\n (U=2)', '115年新增劣化\n (U≧3)', '過去維修紀錄\n(列出過去維修紀錄)', '已維修構件狀況',
                     '下橋路徑(ABCD)']
            sheet.append(heads)
            sheet.append([1, 8, None, '測試橋', None, None, None, None, None, None, 'D'])
            path = Path(folder) / '清單' / '雲林縣.xlsx'
            path.parent.mkdir()
            book.save(path)
            window.remember_setting('list_path', str(path))
            self.assertTrue(window.sync_bridge_list(ask=False))
            row = dict(zip(heads, (c.value for c in load_workbook(path).active[2])))
            self.assertEqual(row['橋梁名稱'], '測試橋')
            repaired = row['過去維修紀錄\n(列出過去維修紀錄)']
            self.assertTrue(repaired.startswith('110\n1.橋台 A1 植物清理\n115\n1.'), repaired)
            self.assertIn('（115年檢測標示已維修）', repaired)
            self.assertTrue(any(row[h] not in (None, '') for h in heads[4:8]))
            self.assertRegex(str(row['115年新增劣化\n (U=1)']) + str(row['115年新增劣化\n (U=2)']) +
                             str(row['115年新增劣化\n (U≧3)']), r'\(115年\)|無')
            self.assertEqual(row['下橋路徑(ABCD)'], 'D')
            self.assertIn('橋梁總表：工作表', window.output.toPlainText().replace('Sheet', '工作表'))
            self.assertTrue(any('/repair/repair_damage/result/inventory_id,8/' in p for p in MockSite.requests))
            self.assertIn('橋名尚未改綠色（①②③ 都完成才會）：① 還有', window.output.toPlainText())   # 說明為何沒上色
            for pair in window.pairs:                                     # ①② 完成、網站已有意見（手動寫入）→ 完成
                window.review.decide(pair, window.review.decision(pair).kind)
            window.fill_items = []
            window.current_header['檢測員意見'] = '1.測試意見。'
            window.needs_attention = lambda pair: False
            self.assertEqual(window.session_pending(), [])
            self.close(window)

    def test_sync_uses_railing_height_of_current_scan(self):
        """8.7.001：同步總表用目前開啟的本期掃描的護欄高度，不改用前期或總表舊值判斷「護欄高度不足」。"""
        from openpyxl import Workbook, load_workbook
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            window.scan_and_match()
            window.current_header['檢測日期'] = '2026-11-20'
            for scan, height in ((window.current_scan, '115'), (window.prior_scan, '82')):
                for row in scan['rows']:
                    row['columns'] = {k: v for k, v in (row.get('columns') or {}).items() if '護欄' not in k}
                scan['rows'][0]['columns']['護欄高度(cm)'] = height
            window.custom_field_values = {}                      # ⑤ 沒有填護欄高度
            heads = ['序號', '二代系統ID', '橋梁名稱', '欄杆高度(m)', '護欄高度不足']
            for listed in (None, 0.82):
                book = Workbook()
                book.active.append(heads)
                book.active.append([1, 8, '測試橋', listed, None])
                path = Path(folder) / f'清單{listed}.xlsx'
                book.save(path)
                window.remember_setting('list_path', str(path))
                self.assertTrue(window.sync_bridge_list(ask=False))
                sheet = load_workbook(path).active
                self.assertEqual(sheet['E2'].value, '否')
                self.assertEqual(float(sheet['D2'].value), listed or 1.15)      # 空白才補；已有數字不覆寫
            self.assertEqual(sheet['D2'].fill.fill_type, 'solid')               # 不同：標色提醒
            self.assertNotIn('本期掃描沒有護欄高度', window.output.toPlainText())
            self.close(window)

    def test_batch_bridge_list(self):
        """批次整理前期（整個工作表）、批次同步已掃描的橋（排程掃描後自動同步已於 2026-11-29 取消）。"""
        from openpyxl import Workbook, load_workbook
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            window.scan_and_match()
            book = Workbook()
            sheet = book.active
            sheet.title = '莿桐'
            heads = ['序號', '二代系統ID', '橋梁名稱', '前期觀測劣化\n(U=2)', '115年新增劣化\n (U=2)', '系統填寫完成']
            sheet.append(heads)
            sheet.append([1, 8, '測試橋', None, None, None])
            sheet.append([2, None, '不存在的橋', None, None, None])
            sheet.append([3, 93378, '改建舊橋', None, None, None])
            sheet.cell(1, 7, '其他檢測特殊情形\nex:水深無法檢測..')
            sheet.cell(4, 7, '原址改建，新ID\n96059')
            path = Path(folder) / '清單.xlsx'
            book.save(path)
            window.remember_setting('list_path', str(path))
            results = window.batch_prior_only('莿桐', ask=False)
            self.assertEqual(results['測試橋'], '完成')
            self.assertTrue(results['不存在的橋'].startswith('失敗'))                   # 單座失敗不影響其他座
            self.assertNotIn('改建舊橋', results)                                       # 改建換新ID 的舊列：略過
            self.assertIn('改建舊橋（已改建（換新ID））', window.output.toPlainText())
            self.assertEqual(window.rebuild_prior('93378', ask=False), {})
            self.assertIn('請改用新 ID', window.output.toPlainText())
            sheet_now = load_workbook(path).active
            row = [c.value for c in sheet_now[2]]
            self.assertTrue(row[3])                                                   # 前期觀測劣化已寫入
            self.assertIsNone(row[4])                                                 # 只整理前期：新增欄不動
            self.assertEqual(sheet_now['A2'].fill.fgColor.rgb, 'FF92D050')            # 序號：完成綠色
            self.assertEqual(sheet_now['A3'].fill.fgColor.rgb, 'FFFFFF00')            # 未完成黃色
            again = window.batch_prior_only('莿桐', ask=False)                         # 接續：跳過綠色
            self.assertEqual(list(again), ['不存在的橋'])
            sessions = screen.saved_sessions(window.scan_dir, window.review_dir)
            self.assertEqual(window.batch_sync_sessions(sessions, ask=False), {'測試橋': '完成'})
            self.assertTrue(load_workbook(path).active[2][4].value)                   # 本期新增已寫入
            self.assertFalse(hasattr(window, 'sync_after_batch'))                      # 2026-11-29：排程後不再自動同步
            self.close(window)

    def test_bridge_list_uses_report_in_output(self):
        """判讀結果資料夾有本期比對 Excel（其他人輸出的也可以）：只整理前期時一併寫入本期新增（2026-11-24）。"""
        from openpyxl import Workbook, load_workbook
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            window.scan_and_match()
            window.export_report()
            reports = list(window.output_dir.glob('*前後期比對.xlsx'))
            self.assertEqual(len(reports), 1)
            reports[0].rename(reports[0].with_name('同事__' + reports[0].name))             # 其他人輸出的檔名
            book = Workbook()
            sheet = book.active
            heads = ['序號', '二代系統ID', '橋梁名稱', '前期觀測劣化\n(U=2)', '115年新增劣化\n (U=1)', '115年新增劣化\n (U=2)',
                     '115年新增劣化\n (U≧3)']
            sheet.append(heads)
            sheet.append([1, 8, '測試橋', None, None, None, None])
            path = Path(folder) / '總表.xlsx'
            book.save(path)
            window.remember_setting('list_path', str(path))
            self.assertEqual(window.batch_prior_only(sheet.title, ask=False), {'測試橋': '完成'})
            row = [c.value for c in load_workbook(path).active[2]]
            self.assertTrue(any(v and v != '無' for v in row[4:7]), row)                   # 本期新增已寫入
            self.assertRegex(' '.join(str(v) for v in row[4:7]), r'\(115年\)')
            self.assertIn('使用判讀結果的比對資料', window.output.toPlainText())
            self.close(window)

    def test_reopen_uses_written_opinion(self):
        """意見已寫入網站（填寫紀錄已完成）：重新開啟時以寫入的意見為準，總表淨高才讀得到（3.0.001.0 荷例橋）。"""
        from bridgefill.core.fill import FillLog, fill_log_path
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            window.scan_and_match()
            head = window.current_header
            self.assertEqual(bl.heights_value(head.get('檢測員意見')), '')
            text = '1. 測試。\n梁下淨高：P1=5.90m、P2=6.15m'
            log = FillLog(fill_log_path(window.review_dir, head['橋梁名稱'], head['檢測日期']))
            log.mark('檢測員意見', '已完成', {'檢測員意見': text, '是否疑似鹽害橋梁': '否'}, '已送出並回讀核對一致')
            scans = {p.stem.rsplit('-', 1)[-1]: json.loads(p.read_text(encoding='utf-8')) for p in window.prior_files('測試橋')}
            scans['檢測'] = json.loads(current_scan(folder).read_text(encoding='utf-8'))
            window.load_pairs(scans['前期'], scans['檢測'])                     # 重新開啟（讀掃描檔）
            self.assertEqual(window.current_header['檢測員意見'], text)
            self.assertEqual(window.current_header['是否疑似鹽害橋梁'], '否')
            self.assertEqual(bl.heights_value(window.current_header['檢測員意見']), 'P01=5.90\nP02=6.15')
            self.close(window)

    def test_opinion_flow_position(self):
        """護岸／護床工標準文字：流心偏向可選或輸入 橋台A1、橋墩P1~P2；建議多「列入颱洪期間應注意橋梁」（2026-11-29）。"""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            window.scan_and_match()
            window.tabs.setCurrentWidget(window.opinion_tab)
            river = next(i for i, item in enumerate(window.opinion_items) if item.kind == 'standard' and '護岸／護床工' in item.text)
            window.opinion_list.item(river).setCheckState(screen.Qt.CheckState.Checked)
            place = window.opinion_inputs['【橋台AO／橋墩PO】']
            self.assertTrue(place.isEditable())
            items = [place.itemText(i) for i in range(place.count())]
            self.assertIn('橋台A1', items)
            self.assertIn('橋台A2', items)
            place.setCurrentText('橋墩P1~P2')                                          # 直接輸入組合
            advice = next(w for k, w in window.opinion_inputs.items() if '辦理詳細檢測' in k)
            self.assertIn('列入颱洪期間應注意橋梁', [advice.itemText(i) for i in range(advice.count())])
            advice.setCurrentText('列入颱洪期間應注意橋梁')
            text = window.opinion_edit.toPlainText()
            self.assertIn('流心偏向橋墩P1~P2', text)
            self.assertIn('建議列入颱洪期間應注意橋梁。', text)
            self.close(window)

    def test_photo_controls(self):
        """開啟缺失照片 ☑本期 ☐前期 ☐自動開啟（2026-11-29 改版）：依勾選開本期／前期／並排比對，自動開啟依勾選期別，設定記住。"""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            window.scan_and_match()
            card = window.card
            opened = []
            window.show_photos = lambda which: opened.append((which, window.index))
            self.assertEqual(card.photo_sides(), ('current',))                         # 預設勾本期
            self.assertEqual(card.photo_buttons['open'].text(), '開啟缺失照片')
            only_current = next(i for i, p in enumerate(window.pairs) if p.current and not p.prior)
            only_prior = next(i for i, p in enumerate(window.pairs) if p.prior and not p.current)
            window.index = only_current
            window.show_card()
            card.photo_buttons['open'].click()
            self.assertEqual(opened[-1], ('current', only_current))
            card.photo_checks['prior'].setChecked(True)                               # 兩期都勾：這筆只有本期 → 開本期
            self.assertEqual(window.layout_ratios().get('photo_sides'), ['prior', 'current'])
            card.photo_buttons['open'].click()
            self.assertEqual(opened[-1], ('current', only_current))
            card.photo_checks['current'].setChecked(False)                            # 只勾前期：這筆只有本期 → 5.7 起自動開本期
            card.photo_buttons['open'].click()
            self.assertEqual(opened[-1], ('current', only_current))
            card.photo_checks['auto'].setChecked(True)                                # 自動開啟（只勾前期）
            self.assertTrue(window.layout_ratios().get('auto_current_photos'))
            opened.clear()                                                            # 5.7：目前這筆只有本期，勾自動時會先開本期
            window.index = only_prior
            window.show_card()
            window.show_card()                                                        # 同一筆重新整理不重複開
            self.assertEqual(opened, [('prior', only_prior)])
            card.photo_checks['current'].setChecked(True)
            card.photo_checks['prior'].setChecked(False)
            opened.clear()
            window.index = only_current
            window.show_card()
            self.assertEqual(opened, [('current', only_current)])
            card.photo_checks['auto'].setChecked(False)
            opened.clear()
            window.index = only_prior
            window.show_card()
            self.assertEqual(opened, [])
            self.close(window)

    def test_new_rules_need_confirmation(self):
        """v5.5 雲端優先規則管理：掃描遇未收錄劣化時改由 add_missing_rules() 靜默寫入 Google 試算表，不再彈出詢問視窗。"""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            rule = {'component': '橋台', '劣化類型': '其他損傷', '劣化樣態': '新樣態', '維修工法': '持續追蹤', '維修單位': '式',
                    '單價': '2000', 'kind': '新劣化樣態', 'origin': '測試橋 ID 1；'}
            asked = []
            window.resolve_missing_rules_dialog = lambda additions: asked.append(additions) or None
            self.assertFalse(self._confirm_rules(window, [rule]))
            self.assertEqual(asked, [])
            self.close(window)

    def test_new_rules_are_recorded_only_after_confirm(self):
        """掃描、載入時不寫入雲端規則表；按「確認並下一筆」才記錄那一筆。"""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            asked = []
            window.record_confirmed_rules = lambda pairs: asked.extend(p.key for p in pairs) or False
            window.scan_and_match()
            window.build_fill_plan()
            self.assertEqual(asked, [])
            window.index = next(i for i, p in enumerate(window.pairs) if p.current is not None)
            window.show_card()
            pair = window.pairs[window.index]
            window.decide(window.review.decision(pair).kind, '')
            self.assertEqual(asked, [pair.key])
            self.close(window)

    def test_access_panel_export_and_list(self):
        """⑤ 下橋路徑與輔助設備：選項組合文字、自動存檔、隨比對資料輸出、可讀回（3.0）。"""
        from openpyxl import Workbook
        from bridgefill.core import access as ac
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            window.scan_and_match()
            self.assertEqual(window.access_texts(), ('', ''))
            window.access_level.button(3).click()                                # C
            self.assertTrue(window.access_method.isEnabled())
            self.assertEqual([window.access_method.itemText(i) for i in range(window.access_method.count())],
                             list(ac.METHODS['C']))
            window.access_positions['A1下游側'].setChecked(True)
            window.access_method.setCurrentText('架設二截梯')
            window.access_water['長筒雨鞋'].setChecked(True)
            self.assertEqual(window.access_texts(), ('C\nA1下游側架設二截梯下橋\n水深需要長筒雨鞋', ''))
            window.access_level.button(2).click()                                # B
            window.access_equipment['橋檢車'].setChecked(True)
            self.assertEqual(window.access_texts(), ('B\n需用橋檢車檢測', 'B\n橋檢車'))
            window.access_path_edit.setPlainText('B\n需用橋檢車檢測\n手動補充')          # 手動修改文字：以手動為準
            window.load_access()                                                 # 重新開啟：讀存檔
            self.assertEqual(window.access_texts(), ('B\n需用橋檢車檢測\n手動補充', 'B\n橋檢車'))
            self.assertTrue(window.access_equipment['橋檢車'].isChecked())
            window.export_report()
            report = bl.read_report(next(window.output_dir.glob('*前後期比對.xlsx')))
            self.assertEqual((report.access_path, report.access_aux), ('B\n需用橋檢車檢測\n手動補充', 'B\n橋檢車'))
            # 沒有存檔 → 從橋梁總表讀
            book = Workbook()
            book.active.append(['序號', '二代系統ID', '橋梁名稱', '下橋路徑(ABCD)', '輔助設備(A/B)'])
            book.active.append([1, 8, '測試橋', 'D\nA2上游側徒步下橋', None])
            path = Path(folder) / '總表.xlsx'
            book.save(path)
            window.remember_setting('list_path', str(path))
            next(window.review_dir.glob('*下橋路徑.json')).unlink()
            window.load_access()
            self.assertEqual(window.access_texts(), ('D\nA2上游側徒步下橋', ''))
            self.assertTrue(window.access_positions['A2上游側'].isChecked())
            self.assertFalse(window.access_equipment['橋檢車'].isChecked())
            self.close(window)

    def test_bridge_list_manual_match(self):
        """批次整理前期：沒有 ID 且橋名查到多座 → 批次結束後手動配對，二代系統ID 寫回總表（2026-11-24）。"""
        from openpyxl import Workbook, load_workbook
        shown = []
        screen.QMessageBox.information = staticmethod(lambda _p, title, text, *a: shown.append(text))
        self.addCleanup(lambda: setattr(screen.QMessageBox, 'information', self._no_dialog))
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            book = Workbook()
            sheet = book.active
            sheet.append(['序號', '二代系統ID', '橋梁名稱', '前期觀測劣化\n(U=2)'])
            sheet.append([1, None, '測試', None])                    # 查詢「測試」有 測試橋、測試橋(2) 兩座
            path = Path(folder) / '總表.xlsx'
            book.save(path)
            window.remember_setting('list_path', str(path))
            asked = []

            def choose(unmatched):
                asked.extend(unmatched)
                return {name: next(b for b in bridges if b.inventory_id == '8') for name, bridges in unmatched}
            window.choose_matches = choose
            results = window.run_list_batch([('', '測試')], '批次整理前期', True, path)
            self.assertEqual([(n, len(b)) for n, b in asked], [('測試', 2)])
            self.assertEqual(results['測試'], '完成')
            row = [c.value for c in load_workbook(path).active[2]]
            self.assertEqual(row[1], 8)                                               # 二代系統ID 寫回總表
            self.assertTrue(row[3])
            self.assertEqual(load_workbook(path).active['A2'].fill.fgColor.rgb, 'FF92D050')
            self.close(window)

    def test_bridge_list_ids_and_guards(self):
        """⑥ 步驟 2「比對橋梁ID與基本資料」：依橋名寫回 ID（多座手動配對），只核對基本資料；按鈕顯示進度與防呆。"""
        from openpyxl import load_workbook
        from bridgefill.core.list_template import new_template
        shown = []
        screen.QMessageBox.information = staticmethod(lambda _p, title, text, *a: shown.append(text))
        self.addCleanup(lambda: setattr(screen.QMessageBox, 'information', self._no_dialog))
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            self.assertIsNone(window.list_status_counts())                          # 沒有總表：讀不到統計（建檔按鈕停用）
            path = new_template(Path(folder) / '總表.xlsx', 115, ['西螺'])
            book = load_workbook(path)
            book['西螺']['A2'], book['西螺']['D2'] = 1, '測試橋'                      # 唯一一座
            book['西螺']['A3'], book['西螺']['D3'] = 2, '測試'                        # 查到兩座 → 手動配對
            book.save(path)
            window.use_list_file(path)
            self.assertEqual(window.list_status_counts(), (2, 0, 0))                 # 6.0：建檔按鈕移到「建立新橋梁總表作業」頁，依此統計顯示
            self.assertEqual(window.missing_ids(), [('西螺', '1', '測試橋'), ('西螺', '2', '測試')])
            self.assertFalse(window.list_buttons['sync'].isEnabled())                # 尚未開啟橋梁
            asked = []
            window.choose_matches = lambda unmatched: (asked.extend(unmatched) or
                                                       {n: next(b for b in bs if b.inventory_id == '8') for n, bs in unmatched})
            results = window.run_list_batch([('', '測試橋'), ('', '測試')], '比對橋梁ID與基本資料', True, path, None, '西螺',
                                            basic=True)
            self.assertEqual(results, {'測試橋': '完成', '測試': '完成'})
            sheet = load_workbook(path)['西螺']
            self.assertEqual([(n, len(b)) for n, b in asked], [('測試', 2)])              # 只有多座的進手動配對
            self.assertEqual((sheet['B2'].value, sheet['B3'].value), (8, 8))
            self.assertIsNone(sheet['N2'].value)                                       # 只核對基本資料，不寫劣化
            window.refresh_list_status()
            self.assertEqual(window.list_status_counts(), (2, 2, 0))                 # 都有 ID、前期尚未建檔
            self.assertEqual(window.missing_ids(), [])
            self.close(window)

    def test_rules_status(self):
        """其他功能 → 規則表：顯示目前讀取的規則表；讀不到時說明原因，可重新讀取或改選（2026-11-24）。"""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            self.assertTrue(window.rules)
            summary = window.rules_summary()
            self.assertIn('✔ 已讀取', summary)
            self.assertIn('樣態同義詞', summary)
            good = window.rules_path
            self.assertFalse(window.reload_rules_file(Path(folder) / '不存在.xlsx'))
            self.assertIn('⚠ 沒有讀到規則：找不到規則表', window.rules_summary())
            self.assertIn('沒有讀到規則', window.output.toPlainText())
            self.assertTrue(window.reload_rules_file(good))
            self.assertTrue(window.card.rules)                                         # 工作區規則選單也更新
            self.close(window)

    def test_send_in_background_and_open_other_bridge(self):
        """送出期間可以開啟另一座已掃描的橋；送出用原橋的進度檔繼續；送出後不自動重新掃描。"""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            window.scan_and_match()
            scan = Path(folder) / 'scan'
            for kind in ('檢測', '前期'):                         # 複製出另一座已掃描的橋「測試橋B」
                source = current_scan(folder) if kind == '檢測' else window.prior_files('測試橋')[0]
                data = json.loads(source.read_text(encoding='utf-8'))
                data['header']['橋梁名稱'] = '測試橋B'
                (source.parent / source.name.replace('測試橋', '測試橋B')).write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
            pair = next(p for p in window.pairs if p.current)
            window.review.set_edit(pair, {'remark': '人工修改。(1處)'})
            window.build_fill_plan()
            item = next(i for i in window.fill_items if i.pair is pair)
            first_log = window.fill_log.path
            other = current_scan(folder, '測試橋B')
            calls, rescans = [], []
            window.rescan_current = lambda *a: rescans.append(1)

            class Filler:
                def fill(self, item, log):
                    calls.append(log.path)
                    window.resume(other)                         # 送出中開啟另一座橋
                    log.mark(item.key, '已完成', item.target, '模擬送出')
                    item.status = '已完成'
                    return '模擬送出'

                def release(self):
                    pass
            window.filler = Filler()
            window.confirm_fill = lambda items: True
            window.run_fill([item])
            self.assertEqual(calls, [first_log])                 # 用原橋的進度檔
            self.assertEqual(window.review.bridge, '測試橋B')      # 送出期間已切到另一座
            self.assertIsNone(window.sending)
            self.assertFalse(window.busy)
            self.assertEqual(rescans, [])                        # 送出後不自動重新掃描
            self.assertIn('背景送出完成', window.output.toPlainText())
            self.assertEqual(FillLog(first_log).get(item.key)['status'], '已完成')
            window.filler = None
            self.close(window)

    def test_pattern_button_unit_when_blank(self):
        """空白沿用：單位欄空白時，樣態按鈕依範圍挑對單位的規則（不會選到「處」）。"""
        from bridgefill.core.matching import Defect, Pair
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            card = window.card
            rules = [dict(pattern='混凝土沖蝕', method='混凝土修復', unit='處', price='500', deterioration='其他損傷',
                          note='有關鍵字[沖蝕]即可使用', rule_id='6-22', components=['橋台'], component='橋台'),
                     dict(pattern='混凝土沖蝕', method='混凝土修復，蜂窩及剝落修補，水刀鑿除', unit='平方公尺', price='3200',
                          deterioration='其他損傷', note='有關鍵字[沖蝕]即可使用', rule_id='6-23', components=['橋台'],
                          component='橋台')]
            card.set_rules(rules)
            fields = dict(deterioration='其他損傷', d_location='', method='', amount='', unit='', price='', remark='',
                          d='2', e='2', r='1', u='1')
            options = {'deterioration': ['其他損傷'], 'unit': ['', '式', '平方公尺', '處']}
            current = Defect('本期', ('abutment', '2'), '橋台', '橋尾', '2211', '其他損傷', fields, method_id='9010',
                             options=options)
            prior = Defect('前期', ('abutment', '2'), '橋台', '橋尾', '2211', '其他損傷',
                           dict(fields, d_location='A2', method='混凝土修復', amount='20', unit='平方公尺', price='3200',
                                remark='A2 沖蝕 (10m*2m)'), der_id='401')
            pair = Pair('沿用', prior, current, confidence='高')
            card.show_pair(pair, window.review.decision(pair), '第 1／1 組', {}, None)
            card.edit_toggle.setChecked(True)
            card.load({**card.site_values, 'unit': '', 'amount': '', 'remark': ''})
            card.pick_pattern('混凝土沖蝕')
            values = card.values()
            self.assertEqual((values['unit'], values['amount'], values['price']), ('平方公尺', '20', '3200'))
            self.assertTrue(values['remark'].startswith('A2 混凝土沖蝕。('))
            self.close(window)

    def test_photo_bridge_without_scan(self):
        """④ 不需掃描：選擇橋梁只查詢並讀基本資料，就能安排與上傳照片；之後掃描同一座橋時接續安排。"""
        original = screen.QInputDialog.getText
        screen.QInputDialog.getText = staticmethod(lambda *a, **k: ('測試橋', True))
        try:
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
                window = self.open_window(folder)
                MockSite.requests.clear()
                window.photo_choose_bridge()
                bridge = window.photo_bridge
                self.assertEqual((bridge['name'], bridge['inventory'], bridge['river_cross'], bridge['date']),
                                 ('測試橋', '8', '否', ''))
                self.assertFalse([p for p in MockSite.requests if 'der_list' in p or 'component_id' in p])   # 沒有掃描缺失
                self.assertEqual(window.photo_panel.kind.currentText(), '陸橋')
                self.assertIn('未掃描', window.photo_panel.bridge_label.text())
                photo = Path(folder) / 'a.jpg'
                photo.write_bytes(b'\xff\xd8\xff\xd9')
                window.photo_panel.place([str(photo)], 0)
                self.assertTrue((Path(folder) / 'review' / '測試橋-照片.json').exists())
                self.assertTrue(window.photo_panel.upload_button.isEnabled())
                window.scan_and_match()                              # 之後掃描同一座橋：接續照片安排
                self.assertEqual(window.photo_bridge['date'], '2026-11-05')
                self.assertEqual(window.photo_panel.plan.slots[0].path, str(photo))
                self.close(window)
        finally:
            screen.QInputDialog.getText = original

    def test_photo_tab_reads_book_once_and_reloads_on_demand(self):
        """6.10.005：切到 ④ 不同步讀照片簿；5 分鐘內重新掃描同一座橋再切回本頁沿用快取，按「重新讀取」才再讀。"""
        original = screen.QInputDialog.getText
        screen.QInputDialog.getText = staticmethod(lambda *a, **k: ('測試橋', True))
        try:
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
                window = self.open_window(folder)
                calls, real_get = [], window.fetcher.get

                def get(url, *args, **kwargs):                              # 模擬網站沒有照片簿頁：回空照片簿並計次
                    if 'inventory_photo/list' in url:
                        calls.append(url)
                        return '<html><body><table></table></body></html>'
                    return real_get(url, *args, **kwargs)
                window.fetcher.get = get
                window.photo_choose_bridge()
                self.assertEqual(len(calls), 1)
                book = lambda: calls[1:]
                window.set_photo_bridge({k: v for k, v in window.photo_bridge.items() if k != 'book_checked'})   # 重新掃描同一座橋：新 dict、book_checked 遺失
                window.tabs.setCurrentWidget(window.send_tab)
                window.tabs.setCurrentWidget(window.photo_panel)
                self.wait(300)
                self.assertEqual(book(), [])                                 # 沿用快取，不重讀網站
                self.assertIn('讀取）', window.photo_panel.book_label.text())
                window.photo_panel.book_reload_button.click()
                self.wait(300)
                self.assertEqual(len(book()), 1)
                self.close(window)
        finally:
            screen.QInputDialog.getText = original

    def test_similar_names_ask_which_bridge(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            seen = {}

            def choose(name, bridges):
                seen['names'] = [b.name for b in bridges]
                return next(b for b in bridges if b.name == '測試橋')
            window.choose_bridge = choose
            window.run_by_name('測試')
            self.assertEqual(seen['names'], ['測試橋', '測試橋(2)'])
            window.confirm_bridge(True)
            self.assertTrue(window.pairs)
            # 基本資料確認「不是」：不掃描
            window.pairs = []
            window.run_by_name('測試')
            window.confirm_bridge(False)
            self.assertEqual(window.pairs, [])
            self.assertIn('不是這座橋', window.output.toPlainText())
            # 取消時不做任何事
            window.pairs = []
            window.choose_bridge = lambda name, bridges: None
            window.run_by_name('測試')
            self.assertEqual(window.pairs, [])
            self.assertIn('已取消', window.output.toPlainText())
            self.close(window)

    def test_history_resumes_without_rescanning(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            window.scan_and_match()
            window.set_overall_filter('全部')
            pair = next(p for p in window.pairs if p.current)
            window.review.set_edit(pair, {'remark': '改過'})
            window.review.save(window.review_file)
            self.close(window)

            window = self.open_window(folder)
            panel = window.open_history()
            self.assertEqual(panel.table.rowCount(), 1)
            self.assertEqual(tuple(panel.table.item(0, c).text() for c in (1, 2, 4)), ('8', '測試橋', '2026-11-05'))
            self.assertIn('已核對', panel.table.item(0, 5).text())
            self.assertEqual(panel.sessions[0]['edits'], 1)
            panel.search.setText('沒有這座')
            self.assertEqual(panel.table.rowCount(), 0)
            self.assertIn('沒有符合', panel.hint.text())
            panel.search.setText('測試')
            panel.table.selectRow(0)
            opened = []
            resume, window.resume = window.resume, opened.append
            panel.open_selected()
            window.resume = resume
            self.assertEqual(len(opened), 1)
            self.assertFalse(panel.isVisible())
            MockSite.requests.clear()
            window.ask_resume = lambda item: 'continue'
            window.run_by_name('測試橋')                               # 同名且有紀錄：接續，不查詢、不掃描
            self.assertTrue(window.pairs)
            self.assertEqual(window.review.value(next(p for p in window.pairs if p.key == pair.key), 'remark'), '改過')
            self.wait(500)
            self.assertFalse([r for r in MockSite.requests if 'search' in r or 'der_list' in r])
            self.assertIn('der_content/inspect_id,9/', window.view.url().toString())
            self.close(window)

    def test_clear_history(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            window.scan_and_match()
            window.set_overall_filter('全部')
            window.tabs.setCurrentWidget(window.fill_tab)            # 產生填寫進度檔
            window.fill_log.mark(window.fill_items[0].key, '已完成', window.fill_items[0].target)
            files = sorted(p.name for p in Path(folder).rglob('*.json') if 'layout' not in p.name)
            self.assertEqual(len(files), 6)                           # 本期、前期、基本資料、審查、填寫、自訂項目（6.6 自動帶入 U≧3）
            panel = window.open_history()
            self.assertEqual(len(panel.sessions), 1)
            window.choose_history = lambda sessions: []               # 取消：不刪
            window.clear_history()
            self.assertEqual(len([p for p in Path(folder).rglob('*.json') if 'layout' not in p.name]), 6)
            window.choose_history = lambda sessions: sessions
            window.confirm_clear = lambda items: True
            window._clear_dates_from_panel()
            left = [p for p in Path(folder).rglob('*.json') if 'layout' not in p.name]
            self.assertEqual(sorted(p.name for p in left), ['2024-12-05-測試橋-前期.json', '2026-11-05-測試橋-基本資料.json'])
            self.assertTrue(all(window.store_dir in p.parents for p in left))   # 前期、基本資料存在 scan 資料夾，不隨歷史清除
            self.assertEqual(window.pairs, [])
            self.assertIn('已清除', window.summary.text())
            self.assertEqual(panel.table.rowCount(), 0)
            self.assertIn('還沒有掃描紀錄', panel.hint.text())
            self.close(window)

    def test_relink_and_split(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            window.scan_and_match()
            window.set_overall_filter('全部')
            alone = next(p for p in window.pairs if p.prior and not p.current)
            window.index = window.pairs.index(alone)
            seen = {}

            def choose(pair, options):
                seen['tiers'] = [o.tier for o in options]
                return [next(o.defect for o in options if o.tier in (1, 2, 3))]
            window.choose_link = choose
            window.relink()
            self.assertEqual(seen['tiers'], sorted(seen['tiers']))
            linked = [p for p in window.pairs if p.manual]
            self.assertEqual(len(linked), 1)
            self.assertEqual(window.review.decision(linked[0]).status, CHANGED)
            self.assertIs(window.pairs[window.index], linked[0])
            window.filter.setCurrentText('人工配對')
            self.assertEqual(window.visible, linked)
            saved = json.loads(window.review_file.read_text(encoding='utf-8'))
            self.assertEqual(len(saved['links']), 1)

            window.choose_link = lambda pair, options: 'split'
            window.relink()
            self.assertFalse([p for p in window.pairs if p.manual])
            self.assertEqual(len(json.loads(window.review_file.read_text(encoding='utf-8'))['splits']), 1)
            self.close(window)

    def test_u_change_chip_filter_and_tag(self):
        from dataclasses import replace
        from bridgefill.ui.u_alert import TAG_ROLE
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            window.scan_and_match()
            chip = window.status_buttons['U值異動']
            window.set_overall_filter('全部')
            self.assertTrue(chip.isHidden())                             # 沒有異動時不佔位
            pair = next(p for p in window.pairs if p.current and screen.site_value(p.current, 'u') in ('1', '2', '3'))
            prior_u = str(int(screen.site_value(pair.current, 'u')) + 1)
            pair.prior = replace(pair.current, fields={**pair.current.fields, 'u': prior_u})
            window.set_overall_filter('U值異動')
            self.assertEqual(window.visible, [pair])
            self.assertEqual((chip.isHidden(), chip.text()), (False, '⚠ U值異動 1'))
            self.assertEqual(window.table.item(0, 1).data(TAG_ROLE).kind, 'down')
            window.table.grab()
            window.set_overall_filter('全部')
            window.filter.setCurrentText('只看 U 升等')
            self.assertEqual(window.visible, [])
            window.filter.setCurrentText('只看 U 降等')
            self.assertEqual(window.visible, [pair])
            window.open_card(0)
            window.card.u_alert.banner_button.click()                   # 改回前期後確認：以前期的 U 存檔
            window.card.accept_button.click()
            self.assertEqual(window.review.edit_of(pair)['u'], prior_u)
            self.assertFalse(window.u_change_of(pair).changed)
            self.close(window)

    def test_edit_photos_and_finish(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            window.scan_and_match()
            window.set_overall_filter('全部')
            pair = next(p for p in window.pairs if p.current)
            window.open_card(window.visible.index(pair))
            card = window.card
            card.edit_toggle.setChecked(True)
            self.assertTrue(card.editors['remark'].isVisible())
            card.deru[3].setCurrentText('3')
            card.editors['remark'].setText(card.editors['remark'].text() + '補')
            card.edited.emit(card.values())
            saved = json.loads(window.review_file.read_text(encoding='utf-8'))['edits'][pair.key]
            self.assertEqual(saved['u'], '3')
            self.assertTrue(saved['remark'].endswith('補'))
            self.assertTrue({'u', 'remark'} <= set(saved))                # 只存與網站不同的欄位
            self.assertTrue(all(v != screen.site_value(pair.current, k) for k, v in saved.items()))
            self.assertIn('✎', window.table.item(window.visible.index(pair), 0).text())  # 構件欄標示已修改
            card.restore()                                               # 還原網站值後確認：清除修改、維持現值
            window.index = window.pairs.index(pair)
            card.decided.emit(card.kind.currentText(), '')
            self.assertNotIn(pair.key, window.review.edits)
            self.assertIn(pair.key, window.review.kept)
            window.open_card(window.visible.index(pair)) if pair in window.visible else window.show_card()

            # 照片：網站隱藏時開照片會叫回網站；本期開第二級編輯頁（可刪照片）（7.3.001 取消詳細下方照片區）
            window.show_site(False)
            window.show_photos('current')
            self.assertTrue(window.view.isVisible())
            self.wait(1500)
            self.assertIn('/inspect/damage/edit_damage/der_id,', window.view.url().toString())
            if pair.prior:                                           # 前後期照片比對：兩個網站並排
                window.show_photos('compare')
                self.assertTrue(window.prior_view.isVisible() and window.view.isVisible())
                self.wait(500)
                self.assertIn('/inspect/damage/view_damage/der_id,', window.prior_view.url().toString())
                self.assertIn('/inspect/damage/view_damage/der_id,', window.view.url().toString())   # 比對時本期也用檢視頁
                sites, work = window.splitter.sizes()
                self.assertLess(sites, (sites + work) * 0.5)          # 只看照片：網站區縮窄、工作區變寬

            window.show_photos('main')                               # 回到缺失主頁面
            self.wait(500)
            self.assertIn('der_content/inspect_id,9/', window.view.url().toString())
            new = next((p for p in window.pairs if p.current and not p.prior), None)
            if new:                                                  # 防呆：新增劣化沒有前期照片
                window.open_card(window.visible.index(new))
                self.assertTrue(card.photo_buttons['open'].isEnabled())               # 只有本期：可開本期
                self.assertIn('本期', card.photo_buttons['open'].toolTip())
                self.assertNotIn('前期', card.photo_buttons['open'].toolTip().split('；')[0])

            # 待處理之間移動：到最後提示
            for p in window.pairs:
                window.review.decide(p, window.review.decision(p).kind)
            window.move(1)
            left = [p for p in window.pairs if window.needs_attention(p)]   # 5.5：規則表沒有的新劣化不自動新增，填寫仍需確認
            if left:
                self.assertIs(window.pairs[window.index], left[0])          # 停在還要處理的那筆
            else:
                self.assertRegex(window.output.toPlainText(), '全部確認完成|全部完成|已到最後一筆')
            if '全部' in window.statusBar().currentMessage():           # 全部核對完成：工作區清空，不停在最後一筆
                self.assertIsNone(card.pair)
                self.assertTrue(card.title.text().startswith('✔'))
                self.assertEqual({c.text() for c in card.cells.values()}, {''})
                self.assertFalse(card.accept_button.isEnabled())

            # 比對輸出的選項工作表
            window.review.set_edit(pair, {'u': '4' if pair.current.deru[3:4] != '4' else '1'})
            path = window.export_report()
            names = load_workbook(path).sheetnames
            # 6.6：U 改成 4（U≧3）會自動帶入 ⑤「其他自訂項目」（應維修構件與處理建議），多一張工作表
            self.assertEqual(names, ['前後期比對', 'U值增減', '新增劣化', '未建（漏建）劣化', '淨高', '其他自訂項目'])
            book = load_workbook(path)
            self.assertIsNone(book['前後期比對']['H1'].value)                           # 淨高只在「淨高」工作表（2026-11-26）
            rows = [[c.value for c in row] for row in book['淨高'].iter_rows(min_row=2)]
            self.assertEqual([r[0] for r in rows][:2], ['檢測員意見中的淨高', '程式產生的淨高（意見草稿）'])
            window.export_options['新增劣化'].setChecked(False)
            self.assertNotIn('新增劣化', load_workbook(window.export_report()).sheetnames)
            self.close(window)

    def test_fill_tab_lists_items_and_stops_safely(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            window.scan_and_match()
            window.set_overall_filter('全部')
            window.tabs.setCurrentWidget(window.fill_tab)
            self.assertEqual(len(window.fill_items), sum(1 for p in window.pairs if p.current))
            # ② 送出只列要送出／已送出的項目
            self.assertEqual(window.fill_table.rowCount(), len(window.fill_visible))
            self.assertTrue(all(i.status in ('可填寫', '已完成', '待確認', '失敗') for i in window.fill_visible))
            pair = next(p for p in window.pairs if p.current)
            window.review.set_edit(pair, {'remark': '人工修改。(1處)'})
            window.build_fill_plan()
            item = next(i for i in window.fill_items if i.pair is pair)
            self.assertEqual(item.status, '可填寫')
            self.assertIn('人工修改', item.describe())
            for each in window.pairs:                      # 送出只含已確認的項目：先全部確認
                window.review.decide(each, window.review.decision(each).kind)
            # 多選送出、依構件送出（攔下實際送出，只看選了哪些）
            sent, run_fill = [], window.run_fill
            window.run_fill = lambda items: sent.append(list(items))
            window.refresh_fill_table()
            row = window.fill_visible.index(item)
            window.fill_table.selectAll()
            ready = [i for i in window.fill_visible if i.status == '可填寫' and i.changes]
            self.assertIn(f'（{len(ready)}）', window.buttons['send_one'].text())
            window.fill_selected()
            self.assertEqual(sent[-1], ready)                                   # 已完成等略過
            window.fill_table.clearSelection()
            window.fill_table.selectRow(row)
            window.fill_selected()
            self.assertEqual(sent[-1], [item])
            name = item.pair.current.component
            window.fill_component.setCurrentIndex(window.fill_component.findData(name))
            self.assertTrue(all(i.pair.current.component == name for i in window.fill_visible))
            self.assertTrue(window.buttons['send_component'].isEnabled())
            window.fill_component_items()
            self.assertEqual(sent[-1], [i for i in window.fill_items if i.status == '可填寫' and i.pair.current.component == name])
            window.fill_component.setCurrentIndex(0)
            self.assertFalse(window.buttons['send_component'].isEnabled())    # 全部構件：用整批送出
            window.run_fill = run_fill
            window.confirm_fill = lambda items: True
            MockSite.requests.clear()
            window.run_fill([item])                      # 模擬網站的表單沒有「送出更新」：不送出、記為失敗
            self.assertEqual(item.status, '失敗')
            self.assertRegex(item.message, '未送出|沒有送出')            # 簡化表單：安全停止
            self.assertFalse([r for r in MockSite.requests if 'update_damage' in r])
            self.assertIn('填寫失敗', window.output.toPlainText())
            self.close(window)

    def test_import_prior_type_filter_and_autosave(self):
        from bridgefill.core.matching import Defect, Pair
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            card = window.card
            rules = [dict(pattern='混凝土沖蝕', method='混凝土修復，蜂窩及剝落修補，水刀鑿除', unit='平方公尺', price='3200',
                          deterioration='其他損傷', note='有關鍵字[沖蝕]即可使用', rule_id='6-23', components=['橋台'],
                          component='橋台'),
                     dict(pattern='混凝土剝落鋼筋外露', method='混凝土修復，鋼筋銹蝕處理', unit='處', price='800',
                          deterioration='鋼筋外露、銹蝕', note='有關鍵字[鋼筋外露]即可使用', rule_id='6-11',
                          components=['橋台'], component='橋台')]
            card.set_rules(rules)
            fields = dict(deterioration='其他損傷', d_location='', method='混凝土修復', amount='20', unit='平方公尺',
                          price='2300', remark='', d='2', e='2', r='1', u='1')
            options = {'deterioration': ['其他損傷', '鋼筋外露、銹蝕'], 'unit': ['式', '平方公尺', '處']}
            current = Defect('本期', ('abutment', '2'), '橋台', '橋尾', '2211', '其他損傷', fields, method_id='9009',
                             options=options)
            prior = Defect('前期', ('abutment', '2'), '橋台', '橋尾', '2211', '其他損傷',
                           dict(fields, d_location='A2', method='持續追蹤', amount='1', unit='式', price='2000',
                                remark='A2 沖蝕 (10m*2m)'), der_id='400')
            pair = Pair('單位數量變更', prior, current, confidence='需確認')
            window.pairs, window.index = [pair], 0
            window.review.sync(window.pairs)
            window.review_file = Path(folder) / 'review.json'
            window.show_card()
            card.edit_toggle.setChecked(True)
            # 樣態按鈕只列目前劣化類型（其他損傷）的規則
            tags = [action.text() for action in card.tag_menu.actions()]
            patterns = [t for t in tags if t and not t.startswith(('──', '⚙'))]   # 4.7：樣態與 Excel 規則合併成一個選單
            self.assertTrue(patterns and all(t.startswith('混凝土沖蝕') for t in patterns))
            # 導入前期：依規則修正（樣態、單位、數量、單價），再點樣態只換中間敘述
            card.import_prior()
            self.assertEqual(card.editors['remark'].text(), 'A2 混凝土沖蝕。(2m*10m)')
            card.pick_pattern('混凝土沖蝕')
            values = card.values()
            self.assertEqual((values['unit'], values['amount'], values['d_location'], values['price']),
                             ('平方公尺', '20', 'A2', '3200'))
            self.assertTrue(values['remark'].startswith('A2 混凝土沖蝕。('))
            # 確認並下一筆：本期欄的值就是確認的結果（不再有儲存修改按鈕）
            card.decided.emit(card.kind.currentText(), '')
            self.assertEqual(window.planned_values(pair)['price'], '3200')       # 與程式預定值相同：不另存修改
            self.assertTrue(window.review.decision(pair).at)
            # 只填範圍：點樣態補上前期位置，不洗掉本期範圍；備註與位置、數量雙向同步
            window.show_card()
            card.edit_toggle.setChecked(True)
            card.editors['remark'].setText('3m*4m')
            card.pick_pattern('混凝土沖蝕')
            self.assertEqual(card.editors['remark'].text(), 'A2 混凝土沖蝕。(3m*4m)')
            self.assertEqual(card.editors['amount'].text(), '12')
            card.editors['d_location'].setText('A2-L')
            card.editors['d_location'].textEdited.emit('A2-L')
            self.assertTrue(card.editors['remark'].text().startswith('A2-L 混凝土沖蝕'))
            card.editors['remark'].setText('A1 混凝土沖蝕。(2m*2m)')
            card.editors['remark'].textEdited.emit('A1 混凝土沖蝕。(2m*2m)')
            self.assertEqual((card.editors['d_location'].text(), card.editors['amount'].text()), ('A1', '4'))
            self.close(window)

    def test_one_list_with_overall_status(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            window.scan_and_match()
            auto = next((p for p in window.pairs if window.review.decision(p).status == '已確認'), None)
            if auto is not None:                          # 高信心自動判定：未確認（可送出或待處理），須確認後才算數
                self.assertFalse(window.review.decision(auto).at)
                self.assertIn(window.overall(auto)[0], ('待處理', '可送出'))
                self.assertRegex(window.overall(auto)[1], '待確認|未確認')
            # 程式高信心判定且可直接填寫：放在「可送出」（未確認）；「確認全部」一次確認，送出只含已確認的
            waiting = window.unconfirmed_sendable()
            for each in waiting:
                self.assertEqual(window.overall(each)[0], '可送出')
                self.assertIn('未確認', window.overall(each)[1])
            if len(waiting) >= 2:                         # 「可送出」中確認後跳到下一筆未確認的可送出
                window.set_overall_filter('可送出')
                window.index = window.pairs.index(waiting[0])
                window.show_card()
                window.card.decided.emit(window.card.kind.currentText(), '')
                current = window.pairs[window.index]
                self.assertIsNot(current, waiting[0])
                self.assertIn(current, window.unconfirmed_sendable())
                waiting = window.unconfirmed_sendable()
            if waiting:
                self.assertTrue(window.confirm_all_button.isEnabled())
                self.assertEqual(window.confirm_all(ask=False), len(waiting))
                self.assertTrue(all(window.confirmed(p) for p in waiting))
                self.assertFalse(window.confirm_all_button.isEnabled())
            window.rules = []                             # 沒有規則表：本期每一筆的填寫都需確認
            window.build_fill_plan()
            review = next(i for i in window.fill_items if i.status == '需確認')
            pair = review.pair
            window.review.decide(pair, window.review.decision(pair).kind)    # 審查已確認，但填寫需確認
            window.refresh_table()
            self.assertEqual(window.overall(pair)[0], '待處理')
            self.assertIn('填寫需確認', window.overall(pair)[1])
            # 數字卡片：待處理篩選、顯示筆數
            window.set_overall_filter('待處理')
            self.assertIn(pair, window.visible)
            self.assertTrue(window.status_buttons['待處理'].isChecked())
            self.assertIn(str(len(window.visible)), window.status_buttons['待處理'].text())
            # 點選清單一筆：下方工作區顯示，不換分頁；填寫狀態橫幅
            window.table.setCurrentCell(window.visible.index(pair), 0)
            self.assertIs(window.card.pair, pair)
            self.assertIs(window.tabs.currentWidget(), window.check_page)
            self.assertIn('需確認', window.card.fill_text.text())
            # 還原網站值＋確認並下一筆＝維持網站現值：狀態改為無需修改
            window.card.restore()
            window.card.decided.emit(window.card.kind.currentText(), '')
            self.assertEqual(window.overall(pair)[0], '無需修改')
            self.assertNotIn(pair, window.visible)
            self.assertIn('無需修改', window.summary.text())
            self.close(window)

    def test_check_page_needs_no_scrolling_at_1080p(self):
        """1080P（顯示比例 100%、125%）：上下與左右兩種排列，清單不用左右捲、編輯區不用上下捲。"""
        from dataclasses import replace
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            window.scan_and_match()
            last = window.pairs[-1]                                  # U 升等：橫幅、改回按鈕、較長的確認按鈕都出現
            last.prior = replace(window.pairs[0].prior, deru='2221')
            last.current.deru = '2223'
            window.build_fill_plan()
            for pair in window.pairs:
                for defect in filter(None, (pair.prior, pair.current)):
                    defect.fields['remark'] = 'S1/G1-L,R 混凝土剝落鋼筋外露銹蝕。(12.5m*0.45m)'
            window.set_overall_filter('全部')
            card, scroll = window.card, window.card_fitter.scroll
            for size in ((1920, 1009), (1536, 793)):
                for site in (True, False):
                    window.resize(*size)
                    self.wait(40)
                    window.show_site(site)
                    for index in range(len(window.pairs)):
                        window.index = index
                        window.show_card()
                        for editing in (False, True):
                            card.set_editing(editing)
                            self.wait(40)
                            with self.subTest(size=size, site=site, index=index, editing=editing):
                                self.assertEqual(window.table.horizontalScrollBar().maximum(), 0)
                                self.assertEqual((scroll.verticalScrollBar().maximum(), scroll.horizontalScrollBar().maximum()), (0, 0))
                                self.assertEqual(bool(card.u_alert.change.changed), index == len(window.pairs) - 1)
                                self.assertGreaterEqual(window.table.height(), 110)
                                cards = window.status_cards_layout.parentWidget()        # 數字卡沒有被切掉
                                self.assertGreaterEqual(cards.height(), window.status_cards_layout.heightForWidth(cards.width()))
            window.show_site(True)                                   # 自己拖過分隔線：不再自動調整
            self.wait(40)
            window.check_parts.setSizes([300, 200])
            window.check_parts.splitterMoved.emit(300, 1)
            sizes = window.check_parts.sizes()
            card.set_editing(False)
            self.wait(40)
            self.assertEqual(window.check_parts.sizes(), sizes)
            self.close(window)

    def test_codes_columns_and_photo_tab(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            window.scan_and_match()
            window.set_overall_filter('全部')
            # 清單：沒有狀態欄（顏色表示），位置改為簡短代碼，備註位置與樣態分行，每列兩行高
            headers = [window.table.horizontalHeaderItem(c).text() for c in range(window.table.columnCount())]
            self.assertEqual(headers[:2], ['構件', '編號'])
            self.assertNotIn('狀態', headers)
            self.assertNotIn('將填寫的變更', headers)                 # 看 ② 送出
            self.assertEqual(headers, ['構件', '編號', '前期備註', '本期備註', '判定'])     # 信心、理由不佔欄位
            codes = {window.table.item(r, 1).text() for r in range(window.table.rowCount())}
            self.assertTrue(codes <= {p.code or '—' for p in window.pairs})
            self.assertFalse(any('：' in c for c in codes))
            row = next(r for r in range(window.table.rowCount()) if window.visible[r].current)
            line = window.table.fontMetrics().lineSpacing()
            one = '\n' not in window.table.item(row, 3).text()                  # 放得下時位置與樣態合成一行
            self.assertEqual(window.table.rowHeight(row), line + 12 if one else line * 2 + 6)
            # 外觀方案 A：主要按鈕藍色實心
            for button in (window.start_button, window.card.accept_button):
                self.assertTrue(button.property('primary'))
            for button in (window.confirm_all_button, window.buttons['send_all'], window.photo_panel.upload_button):
                self.assertEqual(button.property('role'), 'send')                 # 4.6：寫入網站類為綠色
            self.assertIn('QPushButton[primary="true"]', screen.QApplication.instance().styleSheet())
            # 7.2：取消「工作區放右側」；網站隱藏時清單與詳細自動左右並排，顯示網站時恢復上下（方案 A＋B）
            self.assertFalse(hasattr(window, 'side_toggle'))
            self.assertEqual(window.check_parts.orientation(), screen.Qt.Orientation.Vertical)
            window.toggle_site()
            self.assertEqual(window.check_parts.orientation(), screen.Qt.Orientation.Horizontal)
            self.assertTrue(window.site_rail.isVisibleTo(window))
            # 隱藏網站：數字卡與確認全部留在上方，工具列移到清單標題列
            self.assertIs(window.status_buttons['全部'].parentWidget().parentWidget(), window.filter_card)
            self.assertIs(window.confirm_all_button.parent(), window.filter_card)
            self.assertFalse(window.filter_card.isHidden())
            self.assertIs(window.check_toolbar.parent(), window.defect_list_head)
            self.assertTrue(window.defect_list_head.isVisibleTo(window))
            self.assertFalse(hasattr(window, 'photo_dock'))                  # 7.3.001 取消詳細下方照片區
            self.assertIn('缺失清單', window.list_title.text())
            window.toggle_site()
            self.assertEqual(window.check_parts.orientation(), screen.Qt.Orientation.Vertical)
            self.assertFalse(window.site_rail.isVisibleTo(window))
            self.assertIs(window.check_toolbar.parent(), window.filter_card)   # 方案 A：放回篩選卡片
            self.assertIs(window.status_buttons['全部'].parentWidget().parentWidget(), window.filter_card)
            self.assertFalse(window.defect_list_head.isVisibleTo(window))
            # 紀錄預設收成一行，標題列顯示最新一筆；展開後只顯示「紀錄」
            self.assertFalse(window.log_toggle.isChecked())
            window.log('測試訊息')
            self.assertTrue(window.log_toggle.text().startswith('紀錄：'))
            self.assertIn('測試訊息', window.log_toggle.toolTip())
            window.log_toggle.setChecked(True)
            self.assertEqual(window.log_toggle.text(), '紀錄')
            window.log_toggle.setChecked(False)
            self.assertFalse(window.output.isVisible())
            saved = json.loads(window.layout_file.read_text(encoding='utf-8'))
            self.assertTrue(saved['log_hidden'])

            # 橋梁照片：基本資料「否」→ 陸橋六格；拖入照片、交換、存檔後重開仍在
            panel = window.photo_panel
            self.assertEqual(panel.kind.currentText(), '陸橋')
            self.assertEqual([s.title for s in panel.plan.slots][:2], ['橋頭近端', '橋尾遠端'])
            self.assertFalse(panel.upload_button.isEnabled())
            photos = []
            for name in ('a.jpg', 'b.jpg'):
                path = Path(folder) / name
                path.write_bytes(b'\xff\xd8\xff\xd9')
                photos.append(str(path))
            panel.place(photos, 0)
            self.assertEqual([s.date for s in panel.plan.slots[:2]], ['2026-11-05', '2026-11-05'])   # 檢測日期
            self.assertIn('2026-11-05', [panel.slots[0].date.itemText(i) for i in range(panel.slots[0].date.count())])
            panel.swap(0, 1)
            self.assertEqual(panel.plan.slots[0].path, photos[1])
            self.assertTrue(panel.upload_button.isEnabled())
            self.assertTrue(window.photo_plan_path().exists())
            # 多選上傳：新放入的預設勾選；可取消個別、全選、全不選
            self.assertEqual(panel.selected_slots(), panel.plan.slots[:2])
            panel.slots[0].pick.setChecked(False)
            self.assertEqual(panel.selected_slots(), [panel.plan.slots[1]])
            self.assertIn('（1）', panel.upload_button.text())
            self.assertFalse(panel.slots[3].pick.isEnabled())                 # 沒有照片不能勾選
            panel.pick_all(False)
            self.assertFalse(panel.upload_button.isEnabled())
            panel.pick_all(True)
            self.assertEqual(len(panel.selected_slots()), 2)
            panel.plan.slots[1].status = '已上傳'                             # 已上傳的不再選取
            panel.refresh()
            self.assertEqual(panel.selected_slots(), [panel.plan.slots[0]])
            panel.plan.slots[1].status = ''
            self.close(window)
            window = self.open_window(folder)
            window.load_saved(current_scan(folder))
            self.assertEqual(window.photo_panel.plan.slots[0].path, photos[1])
            self.close(window)

    def test_keep_and_rescan_after_fill(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            window.scan_and_match()
            window.set_overall_filter('全部')
            window.tabs.setCurrentWidget(window.fill_tab)
            review = next((i for i in window.fill_items if i.status == '需確認'), None)
            if review is not None:
                window.keep_current(review.pair)
                again = next(i for i in window.fill_items if i.pair.key == review.pair.key)
                self.assertEqual(again.status, '已確認')
                self.assertIn('已人工確認', again.reason)
                saved = json.loads(window.review_file.read_text(encoding='utf-8'))
                self.assertIn(review.pair.key, saved['kept'])
            MockSite.requests.clear()
            self.assertTrue(window.rescan_current())
            self.assertTrue(any('der_content/inspect_id,9/' in r for r in MockSite.requests))
            self.assertFalse([r for r in MockSite.requests if 'search' in r or 'inspect_id,7' in r])   # 前期不重掃
            self.assertTrue(window.fill_items)
            self.assertIs(window.tabs.currentWidget(), window.fill_tab)
            window.fill_log.mark(window.fill_items[0].key, '已完成', window.fill_items[0].target)
            self.assertEqual(window.open_history().sessions[0]['filled'], 1)
            self.close(window)

    def test_typing_height_keeps_panel_open_until_leaving(self):
        """6.10.004：打字途中不收合（否則後續按鍵會打進橋名框），離開待填區才收合。"""
        from PySide6.QtTest import QTest
        from bridgefill.core.opinion import OpinionItem
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            window.scan_and_match()
            window.tabs.setCurrentWidget(window.opinion_tab)
            name = window.bridge_name.text()
            for text, placeholder, keys in (('第一條。', '【H＿m】', '3.5'), ('流心偏向【橋台AO／橋墩PO】。', '【橋台AO／橋墩PO】', 'P1')):
                window.opinion_items = [OpinionItem(text, 'standard', True)]
                window.opinion_values = {}
                window.height_line = '梁下淨高：H=【H＿m】' if placeholder == '【H＿m】' else ''
                window.fill_opinion_list()
                window.recompose()
                window.opinion_inputs[placeholder].setFocus()
                self.wait(100)
                for key in keys:
                    QTest.keyClicks(window.focusWidget(), key)
                    self.wait(50)
                self.assertEqual(window.opinion_values[placeholder], keys)
                self.assertEqual(window.bridge_name.text(), name)
                self.assertTrue(window.choice_toggle_btn.isChecked())
                window.opinion_edit.setFocus()
                self.wait(200)
                self.assertFalse(window.choice_toggle_btn.isChecked())
            self.close(window)

    def test_opinion_tab(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            window.scan_and_match()
            window.set_overall_filter('全部')
            window.tabs.setCurrentWidget(window.opinion_tab)
            standard = [i for i in window.opinion_items if i.kind == 'standard']
            self.assertGreaterEqual(len(standard), 5)                       # 標準文字一律列出
            self.assertEqual(window.opinion_list.count(), len(window.opinion_items))
            self.assertTrue(window.buttons['opinion_write'].isEnabled())
            text = window.opinion_edit.toPlainText()
            self.assertIn('淨高', text)
            # 勾選第 6 個標準文字（特定人員使用）：即時加入
            special = window.opinion_items.index(standard[-1])
            window.opinion_list.item(special).setCheckState(screen.Qt.CheckState.Checked)
            self.assertIn('特定人員使用', window.opinion_edit.toPlainText())
            # 勾選有待選與待填的標準文字（護欄）：下拉選定、填寫後括號消失
            guard = window.opinion_items.index(standard[0])
            window.opinion_list.item(guard).setCheckState(screen.Qt.CheckState.Checked)
            self.assertIn('【有／有(地面劃線)／無】', window.opinion_inputs)
            window.opinion_inputs['【有／有(地面劃線)／無】'].setCurrentText('無')
            window.opinion_inputs['【加高／重作】'].setCurrentText('加高')
            if '【道路等級】' in window.opinion_inputs:
                window.opinion_inputs['【道路等級】'].setText('鄉道')
            line = next(l for l in window.opinion_edit.toPlainText().splitlines() if '護欄高度不足110cm' in l)
            self.assertIn('現況無人行道', line)
            self.assertIn('建議採加高方式改善', line)
            self.assertNotIn('【', line)
            # 直接修改第一條後，取消勾選其他條目：修改保留、條目同步減少
            lines = window.opinion_edit.toPlainText().splitlines()
            lines[0] = '1. 手動修改的第一條'
            window.opinion_edit.setPlainText('\n'.join(lines))
            window.opinion_list.item(special).setCheckState(screen.Qt.CheckState.Unchecked)
            now = window.opinion_edit.toPlainText()
            self.assertTrue(now.startswith('1. 手動修改的第一條'))
            self.assertNotIn('特定人員使用', now)
            # 建議插入：游標所在條目改成「建議一年內派工修復」
            cursor = window.opinion_edit.textCursor()
            cursor.setPosition(0)
            window.opinion_edit.setTextCursor(cursor)
            window.insert_advice('建議一年內派工修復')
            self.assertTrue(window.opinion_edit.toPlainText().startswith('1. 手動修改的第一條，建議一年內派工修復。'))
            window.insert_advice('建議持續追蹤')
            self.assertTrue(window.opinion_edit.toPlainText().startswith('1. 手動修改的第一條，建議持續追蹤。'))
            # 意見框刪掉一條：對應條目取消勾選、自動重新編號（雙向同步）
            lines = window.opinion_edit.toPlainText().splitlines()
            numbered = [line for line in lines if re.match(r'^\d+\.', line)]
            if len(numbered) >= 2:
                before = sum(i.checked for i in window.opinion_items)
                window.opinion_edit.setPlainText('\n'.join(line for line in lines if line != numbered[1]))  # 刪第 2 條
                self.wait(200)
                self.assertEqual(sum(i.checked for i in window.opinion_items), before - 1)
                self.assertTrue(screen.numbering_ok(window.opinion_edit.toPlainText()))
                self.assertTrue(window.opinion_edit.toPlainText().startswith('1. 手動修改的第一條'))
            # 8.9.002：網站沒有回應時，寫入視窗的「停止」可立即中止，且說明還沒送出
            from unittest import mock
            from bridgefill.ui.filler import SiteFiller
            from bridgefill.ui.progress_ui import BusyProgressDialog
            draft, shown = window.opinion_edit.toPlainText(), []
            window.opinion_edit.setPlainText('1. 測試意見。')
            screen.QMessageBox.information = staticmethod(lambda _p, _t, text, *a: shown.append(text))
            QTimer.singleShot(800, lambda: window.findChildren(BusyProgressDialog)[-1].cancel_btn.click())
            try:
                with mock.patch.object(SiteFiller, 'load', lambda self, url: self.wait(window.windowTitleChanged)), \
                        mock.patch.object(window, 'confirm_opinion', lambda text: True):
                    self.assertFalse(window.write_opinion())
            finally:
                screen.QMessageBox.information = staticmethod(self._no_dialog)
            self.assertIn('還沒送出', shown[0])
            self.assertIn('步驟 1／4：開啟編輯頁', window.output.toPlainText())    # 卡在哪一步留有紀錄
            self.assertFalse(window.busy)
            # 10.1.001：網站內容已變動時的「異常處置」——取消就不再寫，按覆寫才以 force 再寫一次；長意見也放得下
            from bridgefill.ui import long_box
            from bridgefill.ui.filler import FillError
            calls, press = [], []

            def refuse(_self, *args, force=False, **kwargs):
                calls.append(force)
                error = FillError('網站內容已變動')
                error.kind, error.fields, error.live = 'changed', ['檢測員意見'], {'檢測員意見': '別人寫的\n' * 80}
                raise error

            def choose(box):
                box.fit()
                self.assertLessEqual(box.height(), box.screen().availableGeometry().height())
                self.assertIn('別人寫的', box.body.toPlainText())
                box.clicked = next((b for b in box.buttons.buttons() if b.text() == press[0]), None)
                return box.clicked
            window.opinion_edit.setPlainText('1. 測試意見。')
            with mock.patch.object(SiteFiller, 'write_opinion', refuse), mock.patch.object(long_box.LongBox, 'run', choose), \
                    mock.patch.object(long_box, 'tell', lambda *a, **k: shown.append(a[2])), \
                    mock.patch.object(window, 'confirm_opinion', lambda text: True):
                for text, expected in (('取消', [False]), ('（按 Esc）', [False]), ('以目前設定覆寫送出', [False, True])):
                    calls.clear()
                    press[:] = [text]
                    self.assertFalse(window.write_opinion())
                    self.assertEqual(calls, expected, text)
                    self.assertFalse(window.busy)
            self.assertEqual(shown[-1], '網站內容已變動')               # 覆寫仍失敗：說明後停止，不會一直重送
            window.opinion_edit.setPlainText(draft)
            self.wait(200)
            # 有【…】未選定時不能寫入
            window.opinion_edit.setPlainText(window.opinion_edit.toPlainText() + '\n9. 待填【＿m】')
            asked = []
            window.confirm_opinion = lambda text: asked.append(text) or True
            screen.QMessageBox.information = staticmethod(lambda *args: None)
            try:
                self.assertFalse(window.write_opinion())
            finally:
                screen.QMessageBox.information = staticmethod(self._no_dialog)
            self.assertEqual(asked, [])
            saved_text = window.opinion_edit.toPlainText()
            # 重新開啟：草稿接續
            self.close(window)
            window = self.open_window(folder)
            window.load_saved(current_scan(folder))
            window.set_overall_filter('全部')
            window.tabs.setCurrentWidget(window.opinion_tab)
            reopened = window.opinion_edit.toPlainText()
            self.assertTrue(reopened.startswith('1. 手動修改的第一條，建議持續追蹤。'))
            self.assertIn('. 待填【＿m】', reopened)
            self.assertEqual(len(reopened.splitlines()), len(saved_text.splitlines()))
            self.close(window)

    def test_prior_wrong_choice(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            window.scan_and_match()
            window.set_overall_filter('全部')
            pair = next(p for p in window.pairs if p.prior)
            window.open_card(window.visible.index(pair))
            options = [window.card.kind.itemText(i) for i in range(window.card.kind.count())]
            self.assertIn('前期選擇或填寫錯誤', options)
            window.card.kind.setCurrentText('前期選擇或填寫錯誤')
            window.card.decided.emit('前期選擇或填寫錯誤', '前期單價填錯')
            self.assertEqual(window.review.decision(pair).kind, '前期選擇或填寫錯誤')
            window.filter.setCurrentText('前期選擇或填寫錯誤')
            self.assertEqual([p.key for p in window.visible], [pair.key])
            self.close(window)

    def test_basic_info_and_supervisors(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            supervisors.save(Path(folder) / 'supervisors.json', {'李測試': ['南投縣政府']})
            window = self.open_window(folder)
            window.agency = '南投縣政府'
            window.scan_and_match()
            window.set_overall_filter('全部')
            window.current_header.update({'單位主管': '', '有無沖刷現象': ''})
            window.prior_header.update({'近端定義': '里程樁號較小端', '有無沖刷現象': '無', '沖刷位置/備註': 'P1'})
            window.tabs.setCurrentWidget(window.opinion_tab)
            values = window.basic_values()
            self.assertEqual(values['單位主管'], '李測試')                      # 依管理機關（user_data\keys 的主管設定）
            self.assertEqual(values['近端定義'], '里程樁號較小端')              # 沿用前期
            self.assertEqual(values['沖刷位置/備註'], '')                       # 無沖刷不填
            self.assertFalse(window.basic_inputs['沖刷位置/備註'].isEnabled())
            self.assertIn('單位主管', window.basic_note.text())
            # 單位主管設定：改成王小明負責南投縣政府
            table = screen.QTableWidget(1, 2)
            table.setItem(0, 0, screen.QTableWidgetItem('王小明'))
            table.setItem(0, 1, screen.QTableWidgetItem('南投縣政府、苗栗縣政府'))
            self.assertEqual(window.save_supervisors(table), {'王小明': ['南投縣政府', '苗栗縣政府']})
            saved = json.loads((Path(folder) / 'supervisors.json').read_text(encoding='utf-8'))
            self.assertEqual(saved, {'type': 'bridgefill-supervisors', 'supervisors': {'王小明': ['南投縣政府', '苗栗縣政府']}})
            self.assertEqual(window.basic_values()['單位主管'], '王小明')
            self.assertIn('chiefs', window.menu_actions)
            self.close(window)

    def test_loading_progress_bar(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            window.show_loading('本期網站', 40)
            self.assertTrue(window.load_bar.isVisible())
            self.assertEqual((window.load_bar.value(), window.load_label.text()), (40, '本期網站載入中'))
            window.show_loading('本期網站', None)
            self.assertFalse(window.load_bar.isVisible())
            self.close(window)

    def test_mode_c_and_history_by_book(self):
        """6.1：排程模式 C 只列「已外業待填」（有系統檢測完成日期、總表未填），已下載過的預設不勾；歷史紀錄依總表分組。"""
        import json
        from PySide6.QtGui import QFont
        from PySide6.QtWidgets import QDialog
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            temp = window.temp_dir / '雲林縣政府' / '115年度總表' / '01.斗六' / 'now-brigdedata'
            temp.mkdir(parents=True)
            (temp / '2026-11-02-甲橋-本期.json').write_text(json.dumps(
                {'header': {'橋梁名稱': '甲橋', '檢測日期': '2026-11-02', '總表名稱': '115年度總表'}, 'rows': []}),
                encoding='utf-8')
            catalog = {'sheets': ['01.斗六'], 'bridges': [
                {'sheet': '01.斗六', 'name': '甲橋', 'inventory_id': '1', 'inspect_date': '2026-11-02'},
                {'sheet': '01.斗六', 'name': '乙橋', 'inventory_id': '2', 'inspect_date': '2026-11-05'},
                {'sheet': '01.斗六', 'name': '丙橋', 'inventory_id': '3', 'done': True, 'done_kind': 'program',
                 'inspect_date': '2026-11-01'},
                {'sheet': '01.斗六', 'name': '丁橋', 'inventory_id': '4'},
                {'sheet': '05.西螺', 'name': '戊橋', 'inventory_id': '5', 'inspect_date': '2026-11-01'}]}
            catalog['sheets'] = ['01.斗六', '05.西螺']
            catalog['bridges'].append({'sheet': '05.西螺', 'name': '己橋', 'inventory_id': '6', 'inspect_date': '2026-11-03',
                                       'exempt': True, 'exempt_reason': '重複建檔'})
            books = [Path(folder) / f'{name}.xlsx' for name in ('115年度總表', '116年度總表')]
            for book in books:
                book.write_bytes(b'')
            window.remember_setting('list_path', str(books[0]))
            window.remember_setting('list_mode', 'local')
            window.list_mode_google.setChecked(False)
            other = {'sheets': ['02.虎尾'], 'bridges': [{'sheet': '02.虎尾', 'name': '庚橋', 'inventory_id': '7', 'inspect_date': '2026-11-04'}]}
            window._read_bridge_catalog = lambda _g, _c, path, **_k: catalog if path == books[0] else other
            dialog = QDialog(window)
            tab, state = window._build_mode_c_tab(dialog, lambda _t: None, QFont())
            state['load']()
            self.assertEqual(state['table'].rowCount(), 3)                         # 甲、乙、戊（丙已完成、丁未檢測）
            self.assertEqual([e['name'] for e in state['chosen']()], ['乙橋', '戊橋'])  # 甲已下載：預設不勾；依工作表順序
            self.assertIn('已外業待填 3 座，分 2 個工作表', state['info'].text())
            box = state['sheet_box']
            box.setCurrentIndex(box.findData('05.西螺'))                            # 依總表工作表分類
            self.assertEqual(state['table'].rowCount(), 1)
            self.assertIn('115年度總表\\05.西螺\\now-brigdedata', state['folder'].text())
            state['table'].item(0, 0).setCheckState(screen.Qt.CheckState.Unchecked)
            self.assertEqual([e['name'] for e in state['chosen']()], ['乙橋'])        # 其他工作表的勾選保留
            panel = window.open_history()
            self.assertIn('115年度總表', panel.books)
            self.assertEqual(panel.towns.item(1).data(256)[0], '01.斗六')
            _tab, again = window._build_mode_c_tab(dialog, lambda _t: None, QFont(), filled=True)   # 模式 D：只列已填寫的
            again['load']()
            self.assertEqual((again['table'].rowCount(), again['chosen']()), (1, []))                 # 預設不勾選
            again['table'].item(0, 0).setCheckState(screen.Qt.CheckState.Checked)
            self.assertEqual([e['name'] for e in again['chosen']()], ['丙橋'])
            state['skip_exempt'].setChecked(False)                                                    # 取消排除：列出異動橋，但不自動勾選
            self.assertIn('另有異動橋 1 座', state['info'].text())
            self.assertEqual([e['name'] for e in state['chosen']()], ['乙橋'])
            state['skip_exempt'].setChecked(True)
            state['bar'].change(('local', str(books[1])))                                             # 換總表：直接列出，按下載才改用
            self.assertEqual([e['name'] for e in state['chosen']()], ['庚橋'])
            self.assertIn('116年度總表\\{工作表}', state['folder'].text())
            self.assertEqual(window.list_path(), books[0])
            action = {}
            window._schedule_dialog_trigger_scan_c(c_state=state, dialog=dialog, run_action=action)
            self.assertEqual((window.list_path(), action['mode'], window.list_book_name()), (books[1], 'batch_c', '116年度總表'))
            again['sync']()                                                                           # 模式 D 跟著換，清單要重讀
            self.assertEqual((again['bar'].source.book(), again['table'].rowCount()), ('116年度總表', 0))
            state['bar'].change(('local', str(books[0])))
            catalog['bridges'] = [dict(b, done=True, done_kind='program') for b in catalog['bridges']]
            state['load']()                                                                          # 全部填完：說明原因
            self.assertEqual(state['table'].rowCount(), 0)
            self.assertIn('模式 D', state['info'].text())
            dialog.deleteLater()
            self.close(window)

    def test_logout_site(self):
        """其他功能 → ⚙ 設定 → 登出 BMS2 網站：確認後開網站登出頁；作業中不登出；監看排程一併暫停。"""
        opened = []
        original = screen.QMessageBox.question
        self.addCleanup(lambda: setattr(screen.QMessageBox, 'question', original))
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            window.view.open = lambda url: opened.append(url)
            screen.QMessageBox.question = staticmethod(lambda *a, **k: screen.QMessageBox.StandardButton.No)
            self.assertFalse(window.logout_site())                       # 取消：不登出
            self.assertEqual(opened, [])
            screen.QMessageBox.question = staticmethod(lambda *a, **k: screen.QMessageBox.StandardButton.Yes)
            window.watch_queue.add_items([{'name': '測試橋', 'inventory_id': '1'}])
            window.watch_queue.enabled = True
            self.assertTrue(window.logout_site())
            self.assertTrue(opened[-1].endswith('/bms3/public/public/logout/'))
            self.assertFalse(window.watch_queue.enabled)                 # 監看排程暫停
            self.close(window)

    def test_switch_account(self):
        """切換帳號：登出 → 登入頁自動填入選的帳號；不勾驗證、不按登入。作業中不能切換。"""
        from unittest import mock
        from PySide6.QtCore import QUrl
        from bridgefill.ui import account_switch
        saved = {'雲林縣': ('user1', 'pw1'), '苗栗縣': ('user2', 'pw2')}
        chosen, opened, scripts, at = ['雲林縣'], [], [], ['https://example.invalid/bms3/home']
        store = mock.Mock(accounts=lambda: [(k, v[0]) for k, v in saved.items()], default_label=lambda: chosen[0],
                          set_default=lambda n: chosen.__setitem__(0, n), load=lambda: saved[chosen[0]], LOGIN_FILL_JS='%s|%s|%s')
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder, mock.patch.object(account_switch, 'credentials', store):
            window = self.open_window(folder)
            switch = window.account_switch
            window.view.open = opened.append
            window.view.url = lambda: QUrl(at[0])
            window.view.page = lambda: mock.Mock(runJavaScript=scripts.append)
            switch.fill_menu()
            texts = [a.text() for a in switch.menu.actions() if a.text()]
            self.assertEqual(texts, ['雲林縣（user1）　★上次使用', '苗栗縣（user2）', '記住帳號密碼…', '只登出網站'])
            window.busy = True
            with mock.patch.object(account_switch.QMessageBox, 'information') as told:
                self.assertFalse(switch.switch('苗栗縣'))
            told.assert_called_once()
            window.busy = False
            self.assertTrue(switch.switch('苗栗縣'))
            self.assertTrue(opened[-1].endswith('/public/public/logout/'))
            switch.page_loaded(False)                                    # 原頁面被中斷：不動作
            self.assertEqual((len(opened), scripts), (1, []))
            switch.page_loaded(True)                                     # 登出後停在首頁：帶到登入頁
            self.assertTrue(opened[-1].endswith('/public/public/login/'))
            at[0] = opened[-1]
            switch.page_loaded(True)
            self.assertEqual(scripts, ['"user2"|"pw2"|true'])
            switch.page_loaded(True)                                     # 之後重新整理：只補空白欄位
            self.assertEqual(scripts[-1], '"user2"|"pw2"|false')
            self.assertTrue(switch.switch('雲林縣'))                       # 已在登入頁：直接換填，不必再登出
            self.assertEqual((len(opened), scripts[-1]), (2, '"user1"|"pw1"|true'))
            del window.view.page, window.view.url, window.view.open
            self.close(window)

    def test_auto_clean_pictures(self):
        """啟動自動清理：scan 內舊照片搬到 picture，超過保留天數（預設 3 天）的照片刪除；設 0 天不清。"""
        import os, time
        from bridgefill.core.picture_cache import SETTING_KEY
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            root = window.picture_dir()
            self.assertEqual(root, Path(window.store_dir).parent / 'picture')
            self.assertEqual(window.picture_keep_days(), 3)
            old = root / '雲林縣政府' / 'x' / 'old.jpg'
            fresh = root / '雲林縣政府' / 'x' / 'fresh.jpg'
            for f, age in ((old, 5), (fresh, 1)):
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_bytes(b'jpg')
                t = time.time() - age * 86400
                os.utime(f, (t, t))
            legacy = Path(window.store_dir) / '雲林縣政府' / '總表' / '13.莿桐' / 'pre-brigdedata' / '[2025-01-01]橋-劣化照片' / '1' / 'a.jpg'
            legacy.parent.mkdir(parents=True, exist_ok=True)
            legacy.write_bytes(b'jpg')
            window.remember_setting(SETTING_KEY, 0)
            window.auto_clean_pictures()
            self.assertTrue(old.exists())                                  # 0 天：不自動清除
            self.assertFalse(legacy.exists())                              # 但舊照片仍搬到 picture
            self.assertTrue((root / '雲林縣政府' / '總表' / '13.莿桐' / '[2025-01-01]橋-劣化照片' / '1' / 'a.jpg').is_file())
            window.remember_setting(SETTING_KEY, 3)
            window.auto_clean_pictures()
            self.assertFalse(old.exists())
            self.assertTrue(fresh.exists())
            self.assertIn('pictures', window.menu_actions)
            self.close(window)

    def test_close_while_busy_stops_first(self):
        """作業中按關閉：先問；選「停止後自動關閉」才停止，作業結束後自己關（不在途中釋放頁面而閃退）。"""
        import time
        from unittest import mock
        choice, clicked = [], []

        def run(box):
            clicked[:] = [b for b in box.buttons() if choice[0] in b.text()]
            self.assertTrue(clicked, [b.text() for b in box.buttons()])
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder, \
                mock.patch.object(screen.QMessageBox, 'exec', run), \
                mock.patch.object(screen.QMessageBox, 'clickedButton', lambda _b: clicked[0]):
            window = self.open_window(folder)

            def settle(seconds=0.8):
                end = time.time() + seconds
                while time.time() < end:
                    self.app.processEvents()
                    time.sleep(0.01)

            def press(text):
                choice[:] = [text]
                window._force_close = False
                window.close()
                self.assertTrue(window.isVisible())
            window.set_busy(True)
            window.stop_requested = False
            press('繼續作業')
            self.assertFalse(window.stop_requested)
            press('停止後自動關閉')
            self.assertTrue(window.stop_requested)
            press('不要關閉程式')
            window.set_busy(False)
            settle()
            self.assertTrue(window.isVisible())                 # 取消了自動關閉
            window.set_busy(True)
            press('停止後自動關閉')
            window.set_busy(False)
            window.set_busy(True)                                 # 緊接著的下一步：還不能關
            settle()
            self.assertTrue(window.isVisible())
            window.set_busy(False)
            settle()
            self.assertFalse(window.isVisible())
            self.close(window)

    def test_screens_button_always_visible(self):
        """7.0：「網站移至副螢幕」按鈕一律顯示（單螢幕時反灰），不再整顆消失；接上／拔掉螢幕時即時更新。"""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            window.refresh_screens()
            btn = window.buttons['screens']
            self.assertFalse(btn.isHidden())
            if len(screen.QGuiApplication.screens()) < 2:
                self.assertFalse(btn.isEnabled())
                self.assertIn('只偵測到一個螢幕', btn.toolTip())
            self.close(window)

    def test_monthly_report_segment(self):
        """9.0：第 6 段「工作月報」；沒有合約設定時不建立年度報表，關閉時不受影響。"""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            window.remember_setting('work_role', 'lead')                    # 9.9：預設檢測員模式，工作月報要主管模式
            window.work_role.apply()
            window.set_workspace_mode(5)
            self.assertIs(window.mode_stack.currentWidget(), window.monthly_page)
            self.assertTrue(str(window.monthly_page.folders['book']).startswith(str(Path(folder))))
            self.assertFalse(window.monthly_page.book_file().is_file())
            self.assertIn('合約設定還沒填', window.monthly_page.check_label.text())
            window.set_workspace_mode(0)
            self.assertIs(window.mode_stack.currentWidget(), window.splitter)
            self.close(window)

    def test_own_photos_fourth_segment(self):
        """7.5：頂部滑軌第 3 段改名「工作進度」、第 4 段「照片核對」；結構尺寸卡移至 ③ 意見並移除原兩顆按鈕，改由欄杆至河床小窗副螢幕開啟拍攝照片。"""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            window.remember_setting('work_role', 'lead')
            window.work_role.apply()
            self.assertEqual(window.mode_switch.labels(), ('填報作業', '並排檢核', '工作進度', '照片核對', '資料下載', '工作月報'))
            # 四字格寬應小於六字格寬（不再四格硬性等寬）
            bounds = window.mode_switch._segment_bounds(0.0, float(window.mode_switch.width()))
            self.assertEqual(bounds[0][1], bounds[3][1])              # 8.0 改名「照片核對」後各段同為四字，寬度一致
            window.current_header = {'橋梁名稱': '王測試橋', '橋梁編號': '99-001', '總橋孔數': '3'}
            window.set_workspace_mode(3)
            self.assertIs(window.mode_stack.currentWidget(), window.own_photo_page)
            self.assertIn('王測試橋', window.own_photo_viewer.bridge_label.text())
            # 結構尺寸卡已移入 ③ 檢測員意見，不再放原本兩顆按鈕
            self.assertTrue(window.opinion_tab.isAncestorOf(window.height_verify_card))
            btn_texts = [b.text() for b in window.height_verify_card.findChildren(QPushButton)]
            self.assertNotIn('📂 本橋照片核對', btn_texts)
            self.assertNotIn('多跨輸入範本 (P1, P2…)', btn_texts)
            # 開啟欄杆至河床高度獨立小窗：多跨預設列出 P1、P2；內含拍攝照片按鈕，分離副螢幕後反灰
            window.set_workspace_mode(0)
            window.tabs.setCurrentWidget(window.opinion_tab)
            window.height_railing_edit.setText('1.10')
            window.height_slab_edit.setText('0.20')
            window.height_girder_edit.setText('0.90')
            dlg = window.open_rtb_height_dialog()
            self.assertEqual([t for t, _ in dlg.inputs], ['P1', 'P2'])
            self.assertTrue(dlg.photo_btn.isEnabled())
            window.detach_own_photos(True)
            self.assertFalse(dlg.photo_btn.isEnabled())
            self.assertNotIn('照片核對', window.mode_switch.visible_labels())      # 8.8 移到副螢幕：滑軌該段隱藏
            window.detach_own_photos(False)
            self.assertTrue(dlg.photo_btn.isEnabled())
            dlg.inputs[0][1].setText('5.80')
            dlg.inputs[1][1].setText('5.65')
            dlg._confirm()
            self.assertEqual(window.height_rtb_edit.text(), 'P1=5.80、P2=5.65')
            self.assertTrue(window.height_card_body.isHidden())        # 四項皆有值後自動收合
            window.set_height_card_collapsed(False)
            self.assertFalse(window.height_card_body.isHidden())       # 可手動展開
            window.set_height_card_collapsed(True)
            self.assertTrue(window.height_card_body.isHidden())        # 可手動收合
            self.assertIs(window.mode_stack.currentWidget(), window.splitter)
            self.close(window)

    def test_steps_and_other_functions_menu(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            self.assertEqual([window.tabs.tabText(i) for i in range(window.tabs.count())], list(screen.STEPS))   # 6.0：⑥ 移到頂部滑軌
            self.assertEqual(set(window.menu_actions), {'定期檢測資料進階查詢選項', '基本資料進階查詢',
                                                         'open', 'open_completed', 'temp', 'schedule_dir', 'chiefs', 'pictures', 'work_year', 'login',
                                                         'list_import', 'list_rebuild', 'list_template', 'list_prior', 'list_ids', 'list_organize',
                                                         'excel_to_google', 'new_bridges', 'manual_fix', 'custom_schema', 'rules', 'cloud_list',
                                                         'batch_sync', 'keys_reload', 'keys_folder', 'new_list_workflow', 'jump'})
            # 8.11：總表相關的低頻工具移到「工作進度 → 總表工具」
            def texts(menu):
                return [t for a in menu.actions() for t in ([a.text()] + (texts(a.menu()) if a.menu() else []))]
            tools, more = texts(window.progress_dashboard.list_tools_menu), texts(window.more)
            for key in ('new_bridges', 'batch_sync', 'manual_fix', 'list_organize', 'excel_to_google', 'list_rebuild', 'list_prior', 'new_list_workflow'):
                self.assertIn(window.menu_actions[key].text(), tools)
                self.assertNotIn(window.menu_actions[key].text(), more)
            # 開啟資料夾的選項都在「開發人員選項」；切換日夜間與登出網站在頂欄
            settings, role, dev = window.more.sections
            self.assertEqual([s.title for s in window.more.sections], ['設定與管理', '使用模式', '開發人員選項'])
            for key in ('keys_folder', 'schedule_dir', 'temp'):
                self.assertIn(window.menu_actions[key], dev.items)
            self.assertFalse([x.text() for x in settings.items if '開啟' in x.text()])
            self.assertEqual([icon for _b, icon in window.top_icons], ['gear', 'user', 'moon', 'help'])       # 登出在「切換帳號」選單內
            self.assertEqual([x.text().strip() for x in role.items], ['檢測員模式', '主管模式', '背景更新本期資料'])
            heights = {button.height() for button, _icon in window.top_icons}
            self.assertEqual(heights, {window.mode_switch.height() - 2})
            window.buttons['theme'].click()
            self.assertEqual(window.buttons['theme'].text(), '日間模式')
            window.buttons['theme'].click()
            self.assertEqual(window.buttons['theme'].text(), '夜間模式')
            self.assertFalse(window.buttons['export'].isEnabled())      # 尚未配對不能輸出
            self.assertFalse(window.buttons['send_all'].isEnabled())    # 尚未配對不能填寫
            self.close(window)

    def test_site_shown_from_another_page_keeps_layout(self):
        """9.11.002：停在工作進度頁時掃描完成自動開橋：網站仍算顯示，清單與詳細維持上下，不變成左右並排。"""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            for page in (window.progress_dashboard, window.monthly_page):
                window.mode_stack.setCurrentWidget(page)
                self.assertEqual(window.site_mode(), 'current')
                window.show_site(True)
                window.mode_stack.setCurrentWidget(window.splitter)
                self.assertTrue(window.view.isVisible())
                self.assertEqual(window.check_parts.orientation(), screen.Qt.Orientation.Vertical)
                self.assertFalse(window.site_rail.isVisibleTo(window))
                self.assertEqual(window.buttons['site'].text(), '隱藏網站')
            window.toggle_site()                                     # 自己按隱藏：離開再回來仍是左右並排
            window.mode_stack.setCurrentWidget(window.progress_dashboard)
            window.mode_stack.setCurrentWidget(window.splitter)
            self.assertEqual(window.check_parts.orientation(), screen.Qt.Orientation.Horizontal)
            window.mode_stack.setCurrentWidget(window.progress_dashboard)
            window.show_site(True)                                   # 掃描完成自動開橋
            self.assertEqual(window.check_parts.orientation(), screen.Qt.Orientation.Vertical)
            self.close(window)

    def test_site_panel_can_be_hidden(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            window = self.open_window(folder)
            self.assertFalse(window.prior_view.isVisible())          # 預設只顯示本期
            self.assertEqual(window.buttons['site_mode'].text(), '網站：本期')
            window.site_actions['both'].trigger()
            self.assertTrue(window.prior_view.isVisible() and window.view.isVisible())
            sites, work = window.splitter.sizes()
            self.assertGreater(sites, work)                          # 兩個網站時網站區較寬（4.0 工作區最小寬度變大）
            window.toggle_site()                                     # 隱藏全部
            self.assertFalse(window.prior_view.isVisible() or window.view.isVisible())
            self.assertEqual(window.buttons['site'].text(), '顯示網站')
            self.assertEqual(window.buttons['site_mode'].text(), '網站：前期＋本期')
            window.toggle_site()                                     # 顯示：恢復前期＋本期
            self.assertTrue(window.prior_view.isVisible() and window.view.isVisible())
            window.site_actions['prior'].trigger()
            self.assertFalse(window.view.isVisible())
            self.assertTrue(window.prior_view.isVisible())
            # 預設寬度：一般螢幕依比例；大螢幕每個網站最多到 100% 縮放所需寬度，其餘給工作區
            self.assertEqual(screen.site_width(1450, 'both'), int(1450 * 0.73))
            self.assertEqual(screen.site_width(3840, 'both'), 2 * (860 + 40))
            self.assertEqual(screen.site_width(3840, 'current'), 900)
            self.assertEqual(screen.site_width(1536, 'current'), 706)             # 125% 顯示比例：工作區留 830
            # 拖動分隔線後記住比例
            total = sum(window.splitter.sizes())
            window.splitter.setSizes([int(total * 0.4), total - int(total * 0.4)])
            window.remember_layout()
            window.site_actions['both'].trigger()
            window.site_actions['prior'].trigger()
            sites, work = window.splitter.sizes()
            self.assertAlmostEqual(sites / (sites + work), 0.4, delta=0.03)
            window.site_actions['current'].trigger()
            self.wait(300)
            self.assertAlmostEqual(window.view.zoomFactor(), screen.fit_zoom(window.view.width()), places=2)
            self.assertIn(f'本期 {round(window.view.zoomFactor() * 100)}%', window.zoom_label.text())
            self.assertEqual((screen.fit_zoom(400), screen.fit_zoom(731), screen.fit_zoom(2000)), (0.6, 0.85, 1.0))
            self.close(window)


if __name__ == '__main__':
    unittest.main()
