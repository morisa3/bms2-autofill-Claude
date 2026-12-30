"""核對紀錄共用：核對結果上傳、帶回、網站改過的重新核對、不互相覆蓋。ReviewCode.gs 用 node 實際執行；不連任何網站。"""
import copy
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import test_main_window as base
from PySide6.QtCore import Qt
from bridgefill.core import fill_done, review_share as share
from bridgefill.core.fill import DONE, PENDING, fill_log_path
from bridgefill.core.key_loader import load_keys_from_folder
from bridgefill.core.review import Review
from bridgefill.core.review_names import NICKNAMES, pick_nickname
from bridgefill.ui import review_share as ui
from bridgefill.ui.history_panel import state_of
from bridgefill.ui.review_share_dialog import ReviewShareDialog

ROOT = Path(__file__).resolve().parents[1]
NODE, TOKEN, BOOK = shutil.which('node'), 'test-token-1', '115年度測試'
URL = 'https://example.test/review'


class Cloud:
    def __init__(self, token=TOKEN):
        self.process = subprocess.Popen([NODE, str(ROOT / 'tests/helpers/review_code_sim.js'), str(ROOT / 'templates/scripts/ReviewCode.gs'), token],
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding='utf-8')
        self.offline = False
        self.calls = []

    def ask(self, payload):
        self.process.stdin.write(json.dumps(payload) + '\n')
        self.process.stdin.flush()
        return json.loads(self.process.stdout.readline())

    def call(self, _url, payload, **_more):
        self.calls.append(payload['action'])
        if self.offline:
            raise share.ReviewShareError('沒有網路')
        reply = self.ask(payload)
        if not reply.get('ok'):
            raise share.ReviewShareError(reply.get('error'))
        return reply

    def rows(self):
        return dict(self.ask({'look': 1}))

    def close(self):
        self.process.stdin.close()
        self.process.wait(timeout=10)
        self.process.stdout.close()


def record(ident, sheet='01.甲鄉', serial='', person='王測試', data='abc', rev=0, **more):
    return {'id': ident, 'date': '2026-05-01', 'name': f'範例{ident}橋', 'sheet': sheet, 'serial': serial, 'person': person,
            'status': '已核對', 'count': 3, 'left': 0, 'base_rev': rev, 'data': data, 'book': BOOK, **more}


@unittest.skipUnless(NODE, '沒有 node，不能執行 Apps Script')
class ScriptTests(unittest.TestCase):
    def setUp(self):
        self.cloud = Cloud()
        self.addCleanup(self.cloud.close)
        patch = mock.patch.object(share, 'call', self.cloud.call)
        patch.start()
        self.addCleanup(patch.stop)
        self.client = share.ReviewCloudClient(URL, TOKEN)

    def test_towns_and_serial_order(self):
        self.client.put([record('1', serial='10'), record('2', serial='2'), record('3', '02.乙鎮', '1'), record('4', '')])
        rows = self.cloud.rows()
        self.assertEqual([n for n in rows if n != '工作表1'], ['01.甲鄉', '02.乙鎮', '未列入總表'])
        self.assertEqual([r[1] for r in rows['01.甲鄉']], ['2', '1'])                        # 依序號數字大小，不是文字順序
        self.client.put([record('5', '01.甲鄉', '3'), record('6', '10.丙鄉', '1')])
        self.assertEqual([r[1] for r in self.cloud.rows()['01.甲鄉']], ['2', '5', '1'])
        self.assertEqual([n for n in self.cloud.rows() if n != '工作表1'], ['01.甲鄉', '02.乙鎮', '10.丙鄉', '未列入總表'])

    def test_arrange_follows_the_list(self):
        self.client.put([record('1', serial='1'), record('2', serial='2'), record('4', '')])
        self.client.put([record('9', serial='5', book='116年度測試')])
        found = self.client.arrange(BOOK, [{'id': '1', 'name': '改名橋', 'sheet': '01.甲鄉', 'serial': '9'}, {'id': '2', 'name': '範例2橋', 'sheet': '02.乙鎮', 'serial': '1'},
                                     {'id': '4', 'name': '範例4橋', 'sheet': '01.甲鄉', 'serial': '3'}])
        self.assertEqual((found['moved'], found['updated']), (2, 1))
        rows = self.cloud.rows()
        self.assertEqual([(r[0], r[1], r[2]) for r in rows['01.甲鄉']], [(3, '4', '範例4橋'), (9, '1', '改名橋'), (5, '9', '範例9橋')])       # 另一份總表的橋不動，依總表分段
        self.assertEqual(([r[1] for r in rows['02.乙鎮']], rows['未列入總表']), (['2'], []))
        self.assertEqual(self.client.get('2', '2026-05-01')['data'], 'abc')                   # 搬移不影響核對內容與版次
        self.assertEqual(self.client.get('2', '2026-05-01')['rev'], 1)
        self.assertEqual(self.client.arrange(BOOK, [])['moved'], 0)                                 # 總表讀不到：不動

    def test_old_sheet_gets_book_column(self):
        self.client.put([record('1', data='x' * 50000), record('2', book='')])
        self.cloud.ask({'old': 1})                                                            # 變回 v1.0.0 的欄位
        self.assertEqual(self.client.get('1', '2026-05-01')['data'], 'x' * 50000)
        self.assertEqual({r[11] for r in self.cloud.rows()['01.甲鄉']}, {''})
        self.client.arrange(BOOK, [{'id': '1', 'name': '範例1橋', 'sheet': '01.甲鄉', 'serial': ''}])
        self.assertEqual({r[1]: r[11] for r in self.cloud.rows()['01.甲鄉']}, {'1': BOOK, '2': ''})   # 名單內的才認領
        self.assertEqual(self.client.get('1', '2026-05-01')['data'], 'x' * 50000)

    def test_no_silent_overwrite(self):
        self.assertEqual(self.client.put([record('1')])[0]['rev'], 1)
        self.assertEqual(self.client.put([record('1')])[0]['rev'], 1)                         # 同內容重送：不重複增加
        conflict = self.client.put([record('1', person='李測試', data='xyz')])[0]
        self.assertEqual(conflict['conflict']['last'], '王測試')
        self.assertEqual(self.client.get('1', '2026-05-01')['data'], 'abc')
        self.assertEqual(self.client.put([record('1', person='李測試', data='xyz', rev=1)])[0]['rev'], 2)
        found = self.client.get('1', '2026-05-01')
        self.assertEqual((found['person'], found['last'], found['data']), ('王測試、李測試', '李測試', 'xyz'))
        self.assertEqual(len(self.client.listing()), 1)
        self.assertNotIn('data', self.client.listing()[0])

    def test_long_content_and_bad_input(self):
        long = 'x' * 130000
        self.client.put([record('1', data=long), record('2', name='=1+1')])
        self.assertEqual(self.client.get('1', '2026-05-01')['data'], long)
        self.assertEqual(self.client.get('2', '2026-05-01')['name'], '=1+1')                  # 當文字存，不是公式
        self.assertIn('過大', self.client.put([record('3', data='x' * 300000)])[0]['error'])
        self.assertIn('缺少', self.client.put([record('')])[0]['error'])

    def test_token(self):
        with self.assertRaisesRegex(share.ReviewShareError, '金鑰驗證失敗'):
            share.ReviewCloudClient(URL, 'wrong').ping()
        for weak in ('', 'short'):
            cloud = Cloud(weak)
            self.addCleanup(cloud.close)
            self.assertIn('尚未設定金鑰', cloud.ask({'action': 'ping', 'token': weak})['error'])


class LinkTests(unittest.TestCase):
    def test_pack_and_limits(self):
        content = {'v': 1, 'review': {'decisions': {'本期:1': {'kind': '新增', 'at': '2026'}}}}
        self.assertEqual(share.unpack(share.pack(content)), content)
        for bad in ('', '不是壓縮', share.pack({'v': 1})):
            with self.assertRaises(share.ReviewShareError):
                share.unpack(bad)
        with mock.patch.object(share, 'MAX_SIZE', 20), self.assertRaisesRegex(share.ReviewShareError, '過大'):
            share.unpack(share.pack(content))
        with self.assertRaisesRegex(share.ReviewShareError, '更新程式'):
            share.unpack(share.pack({**content, 'v': 2}))

    def test_county_groups(self):
        links = share.clean_links({c: {'url': f'https://example.test/{n}'} for n, c in enumerate(('雲林縣', '苗栗縣'))})
        self.assertEqual([share.group_of(links, b) for b in ('115年度雲林總表', '116年度雲林縣橋梁總表.xlsx', '115苗栗', '嘉義總表', '總表')],
                         ['雲林縣', '雲林縣', '苗栗縣', '', ''])                                # 新年度自動歸到同縣市
        share.assign(links, '總表', '雲林縣')
        share.assign(links, '115苗栗', '雲林縣')
        self.assertEqual((share.group_of(links, '總表'), share.group_of(links, '115苗栗')), ('雲林縣', '雲林縣'))
        share.assign(links, '總表', '苗栗縣')
        self.assertEqual(share.group_of(links, '總表'), '苗栗縣')
        share.assign(links, '115苗栗', '雲林縣', on=False)
        self.assertEqual(share.group_of(links, '115苗栗'), '苗栗縣')
        share.assign(links, '115苗栗', '苗栗縣', on=False)
        self.assertIsNone(share.link_for(links, '115苗栗'))                                   # 不共用
        self.assertEqual(share.clean_links(json.loads(json.dumps(links))), links)
        old = share.clean_links({'115年度雲林總表': {'url': URL}, '116年度雲林總表': {'url': URL}, '114年度雲林總表': {'url': URL + '2'}, '總表': {'url': URL}})
        self.assertEqual(sorted(share.by_county(old)), sorted(['雲林縣', '114年度雲林總表', '總表']))    # 不同網址的不合併

    def test_year_groups(self):
        self.assertEqual([share.year_in(t) for t in ('116年台中市檢測橋梁總表', '115年度雲林', '116臺中', '2027年台中', '台中總表', '115年與116年合併', '1160301')],
                         ['116', '115', '116', '116', '', '', ''])
        links = share.clean_links({n: {'url': f'https://example.test/{i}'} for i, n in enumerate(('臺中市', '116年臺中市'))})
        books = ('116年台中市檢測橋梁總表', '115年台中市檢測橋梁總表', '台中市橋梁總表')
        self.assertEqual([share.group_of(links, b) for b in books], ['116年臺中市', '臺中市', '臺中市'])
        self.assertEqual(share.by_county(links), links)                                       # 年度組不會被併回縣市
        share.assign(links, books[0], '臺中市')
        self.assertEqual(share.group_of(links, books[0]), '臺中市')
        share.assign(links, books[0], '116年臺中市')
        self.assertEqual((share.group_of(links, books[0]), links['116年臺中市']['books']), ('116年臺中市', []))
        del links['臺中市']
        self.assertIsNone(share.link_for(links, books[1]))                                    # 只設 116 年：115 年不會誤傳

    def test_nicknames(self):
        self.assertEqual(len(set(NICKNAMES)), 50)
        self.assertEqual(pick_nickname(NICKNAMES[1:]), NICKNAMES[0])
        self.assertEqual(pick_nickname([*NICKNAMES, *(n + '2' for n in NICKNAMES[1:])]), NICKNAMES[0] + '2')

    def test_worth_sharing(self):
        def make(*ats, **more):
            return {'review': {'decisions': {str(n): {'kind': '新增', 'at': at} for n, at in enumerate(ats)}, **more}, 'sent': {}}
        self.assertFalse(share.worth_sharing(make('', '')))                                   # 只開啟、沒核對
        self.assertFalse(share.worth_sharing(make('2026', '')))                               # 核對到一半
        self.assertTrue(share.worth_sharing(make('2026', '2026')))
        self.assertTrue(share.worth_sharing(make('', skipped={'fix': '2026'})))
        self.assertEqual(share.status_of(make('2026', list_sync={'time': 'x', 'pending': []})), share.FINISHED)

    def test_key_files(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / '核對紀錄連線設定.json'
            share.write_links(path, {BOOK: {'url': URL, 'token': TOKEN, 'list_url': 'https://example.test/list'}})
            settings, result = load_keys_from_folder(folder, {})
            self.assertEqual(settings['review_links'][BOOK]['token'], TOKEN)
            self.assertIn(BOOK, result.summary())
            self.assertNotIn('google_profiles', settings)
            self.assertFalse(load_keys_from_folder(folder, settings)[1].changed)
            settings.update(review_links={}, review_removed=[BOOK])                           # 介面上移除的：不再自動載回
            self.assertEqual(load_keys_from_folder(folder, settings)[0]['review_links'], {})
            self.assertTrue(load_keys_from_folder(folder, settings, force=True)[0]['review_links'])
        links = {BOOK: {'url': URL, 'list_url': 'https://example.test/list'}}
        self.assertEqual(share.link_for(links, '同事改的名稱', 'https://example.test/list'), links[BOOK])
        self.assertIsNone(share.link_for(links, '其他總表', 'https://example.test/other'))


class VaultTests(unittest.TestCase):
    def test_token_is_not_in_settings_file(self):
        from bridgefill.ui import credentials
        class Memory(dict):
            def write(self, target, user, secret, comment=''): self[target] = (user, secret)
            def read(self, target): return self.get(target)
            def delete(self, target): self.pop(target, None)
            def targets(self, prefix): return [k for k in self if k.startswith(prefix)]
        store, settings = Memory(), {'review_links': {BOOK: {'url': URL, 'token': TOKEN}}}
        with mock.patch.object(credentials, 'vault', lambda: store), mock.patch.object(credentials, 'available', lambda: True):
            saved = credentials.stash_tokens(settings)
            self.assertNotIn(TOKEN, json.dumps(saved))
            self.assertEqual(credentials.find_missing_vault_tokens(saved), [])
            self.assertEqual(credentials.restore_tokens(copy.deepcopy(saved))['review_links'][BOOK]['token'], TOKEN)
            credentials.stash_tokens({'review_links': {}}, previous=settings)                 # 移除連線：金鑰一併清除
            self.assertFalse(store)
            self.assertEqual(credentials.find_missing_vault_tokens(saved), [f'核對紀錄「{BOOK}」'])


@unittest.skipUnless(NODE, '沒有 node，不能執行 Apps Script')
class WindowTests(unittest.TestCase):
    setUpClass = classmethod(base.MainWindowTests.setUpClass.__func__)
    tearDownClass = classmethod(base.MainWindowTests.tearDownClass.__func__)
    wait = base.MainWindowTests.wait
    open_window = base.MainWindowTests.open_window
    rules_copy = base.MainWindowTests.rules_copy
    close = base.MainWindowTests.close

    def setUp(self):
        self.cloud = Cloud()
        self.addCleanup(self.cloud.close)
        patch = mock.patch.object(share, 'call', self.cloud.call)
        patch.start()
        self.addCleanup(patch.stop)

    def machine(self, folder, person, link=True):
        """一台電腦：自己的資料夾與設定。"""
        window = self.open_window(folder)
        window.schedule_dir = str(Path(folder) / 'schedule')
        window.review_share._state = None
        window.list_book_name = lambda: BOOK
        if link:
            window.remember_setting('review_links', {BOOK: {'url': URL, 'token': TOKEN, 'sheet_url': '', 'list_url': ''}})
            window.remember_setting('review_person', person)
        return window

    def settle(self, window, turns=60):
        shared = window.review_share
        for _ in range(turns):
            self.wait(50)
            if shared.job is None and not shared.jobs and shared.found is None:
                return
        self.fail('核對紀錄的背景工作沒有結束')

    def check_all(self, window):
        for pair in window.pairs:
            window.review.decide(pair, window.review.decision(pair).kind)
        window.review.save(window.review_file)

    def test_result_travels_to_the_other_computer(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as one, tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as two:
            a = self.machine(one, '王測試')
            a.scan_and_match()
            self.settle(a)
            self.assertEqual(a.review_share.button.text(), '核對紀錄：尚無紀錄')
            self.assertFalse(a.review_share.consider(a.review_share.current()))               # 還沒核對：不上傳
            self.check_all(a)
            pair = next(p for p in a.pairs if p.current)
            a.review.set_edit(pair, {'remark': '甲員改的備註'}, manual=True)
            other = next(p for p in a.pairs if p.current and p is not pair)
            a.review.save(a.review_file)
            a.build_fill_plan()
            item = next(i for i in a.fill_items if i.key == other.key)
            a.fill_log.mark(other.key, DONE, item.target, '已送出')
            a.fill_log.mark(pair.key, PENDING, {**item.target, 'remark': '甲員改的備註'}, '結果不明')
            self.assertTrue(a.review_share.consider(a.review_share.current()))
            self.settle(a)
            self.assertEqual(a.review_share.outbox, [])
            self.assertIn('王測試', a.review_share.button.text())
            self.assertFalse(a.review_share.consider(a.review_share.current()))               # 沒有變動：不重傳
            decided = {k: v.kind for k, v in a.review.decisions.items()}

            b = self.machine(two, '李測試')
            b.scan_and_match()
            self.settle(b)
            self.assertEqual({k: v.kind for k, v in b.review.decisions.items()}, decided)
            self.assertTrue(all(b.confirmed(p) for p in b.pairs))
            self.assertEqual(b.review.manual[pair.key]['remark'], '甲員改的備註')
            states = {i.key: i.status for i in b.fill_items}
            self.assertEqual(states[other.key], DONE)                                         # 已送出的不會再送
            self.assertEqual(states[pair.key], PENDING)                                       # 結果不明的一樣要先核對
            self.assertFalse(b.review_share.consider(b.review_share.current()))               # 帶回的不會又傳一次
            puts = self.cloud.calls.count('put_reviews')
            b.review_share.tick()
            self.settle(b)
            self.assertEqual(self.cloud.calls.count('put_reviews'), puts)
            # 乙接著修改：甲重開時沒有自己的新修改，直接更新
            first = b.pairs[0]
            b.review.decide(first, b.review.decision(first).kind, '乙的附註')
            b.review.save(b.review_file)
            b.review.kept[other.key] = '2026-01-01'
            b.review.save(b.review_file)
            self.assertTrue(b.review_share.consider(b.review_share.current()))
            self.settle(b)
            a.review_share.lookup()
            self.settle(a)
            self.assertIn(other.key, a.review.kept)
            self.assertEqual(next(r for n, r in self.cloud.rows().items() if n != '工作表1' and r)[0][7], '王測試、李測試')
            self.close(a)
            self.close(b)

    def test_both_sides_worked(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as one, tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as two:
            a, b = self.machine(one, '王測試'), self.machine(two, '李測試', link=False)
            a.scan_and_match()
            b.scan_and_match()
            self.settle(b)
            self.assertFalse(b.review_share.button.isVisibleTo(b))                            # 沒設定：不顯示、不連線、照常核對
            self.check_all(b)
            b.review.kept['x'] = '乙'
            b.review.save(b.review_file)
            self.assertFalse(b.review_share.consider(b.review_share.current()))
            self.settle(a)
            self.check_all(a)
            a.review_share.consider(a.review_share.current())
            self.settle(a)
            b.remember_setting('review_links', a.review_share.links())
            b.remember_setting('review_person', '李測試')
            with mock.patch.object(b.review_share, '_choose', return_value='') as choose:
                b.review_share.opened()
                self.settle(b)
                choose.assert_called_once()
                b.review_share.opened()                                                       # 選過先不處理：同一版不重複問
                self.settle(b)
                choose.assert_called_once()
            self.assertIn('x', b.review.kept)
            b.review_share.consider(b.review_share.current())                                 # 沒選之前上傳：雲端不被覆蓋
            self.settle(b)
            self.assertEqual(self.cloud.ask({'action': 'list_reviews', 'token': TOKEN})['records'][0]['last'], '王測試')
            with mock.patch.object(b.review_share, '_choose', return_value='cloud'):
                b.review_share.lookup(ask=True)
                self.settle(b)
            self.assertNotIn('x', b.review.kept)
            saved = list((Path(two) / 'backup' / '核對紀錄').glob('*-核對.json'))
            self.assertIn('x', json.loads(saved[0].read_text(encoding='utf-8'))['kept'])      # 換掉前有備份
            b.review.kept['y'] = '乙'
            b.review.save(b.review_file)
            with mock.patch.object(b.review_share, '_choose', return_value='mine'):
                b.review_share.lookup(ask=True)
                self.settle(b)
            self.settle(b)
            self.assertEqual(self.cloud.ask({'action': 'list_reviews', 'token': TOKEN})['records'][0]['last'], '李測試')
            self.close(a)
            self.close(b)

    def test_changed_on_site_and_offline(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as one:
            a = self.machine(one, '王測試')
            a.scan_and_match()
            self.settle(a)
            self.check_all(a)
            here = a.review_share.current()
            content = share.local_content(here['check'], a.current_scan)
            scan = copy.deepcopy(a.current_scan)
            key = next(p.key for p in a.pairs if p.current)
            for row in scan['rows']:
                for item in row.get('defects') or []:
                    found = share.defects_from_scan({'rows': [{**row, 'defects': [item]}]}, '本期')
                    if found and f'本期:{share.defect_id(found[0])}' == key:
                        item['fields']['remark'] = '網站上又改過'
            review, _sent, changed = share.adopt(content, scan)
            self.assertEqual(changed, 1)
            self.assertNotIn(key, review['decisions'])                                        # 只有改過的那筆要重新核對
            self.assertEqual(len(review['decisions']), len(content['review']['decisions']) - 1)
            self.assertEqual(share.adopt(content, a.current_scan)[2], 0)
            self.cloud.offline = True                                                         # 沒有網路：留著，不跳視窗
            a.review_share.consider(here)
            self.settle(a)
            self.assertEqual(len(a.review_share.outbox), 1)
            self.assertIn('待傳 1 座', a.review_share.button.text())
            state = json.loads((Path(one) / 'schedule' / 'review_share' / 'state.json').read_text(encoding='utf-8'))
            self.assertEqual(len(state['outbox']), 1)                                         # 關閉程式後下次補傳
            self.cloud.offline = False
            a.review_share.retry_at = 0
            a.review_share.tick()
            self.settle(a)
            self.assertEqual(a.review_share.outbox, [])
            self.close(a)

    def test_history_dialog_and_old_ones(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as one:
            a = self.machine(one, '王測試')
            index = {'bridges': [{'id': '8', 'name': '測試橋', 'sheet': '01.甲鄉'}], 'serial_by_id': {'8': '7'}}
            path = fill_done.index_path(a._active_schedule_dir(), BOOK)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(index), encoding='utf-8')
            a.scan_and_match()
            self.settle(a)
            self.check_all(a)
            with mock.patch.object(a, 'history_sessions', return_value=([{'pending': 0, 'path': a.review_share.current()['scan'], 'book': BOOK}], BOOK)):
                self.assertEqual(a.review_share.upload_old(BOOK), 1)
                self.settle(a)
                self.assertEqual(a.review_share.upload_old(BOOK), 0)                          # 已上傳過：略過
            rows = self.cloud.rows()['01.甲鄉']
            self.assertEqual((rows[0][0], rows[0][1], rows[0][7]), (7, '8', '王測試'))         # 鄉鎮與序號來自總表
            a.review_share.refresh_list()
            self.settle(a)
            item = {'bridge': '測試橋', 'date': a.review.current_date, 'inventory_id': '8', 'book': BOOK, 'pending': None}
            a.review_share.mark([item])
            self.assertEqual(state_of(item), ('ready', '☁ 王測試 已核對'))
            dialog = ReviewShareDialog(a, a.review_share)
            self.assertEqual((dialog.group.currentText(), dialog.token.text()), (BOOK, TOKEN))
            self.assertTrue(dialog.test())
            self.assertIn('已有 1 座', dialog.status.text())
            dialog.person.clear()
            dialog.group.setCurrentText('雲林縣')                                              # 把總表改歸到雲林縣
            dialog.url.setText('https://example.test/yunlin')
            dialog.members.item(0).setCheckState(Qt.CheckState.Checked)
            self.wait(50)
            self.assertTrue(dialog.store())                                                   # 姓名可以不填
            self.assertEqual(a.review_share.link(BOOK)['url'], 'https://example.test/yunlin')
            out = Path(one) / 'out.json'
            a.review_share.set_person('王測試')
            with mock.patch('bridgefill.ui.review_share_dialog.QFileDialog.getSaveFileName', return_value=(str(out), '')):
                dialog.export()
            text = out.read_text(encoding='utf-8')
            self.assertIn(TOKEN, text)
            self.assertNotIn('王測試', text)                                                  # 只有連線，沒有姓名與核對內容
            dialog.members.item(0).setCheckState(Qt.CheckState.Unchecked)
            self.wait(50)
            dialog.remove()
            dialog.go(BOOK)
            dialog.remove()
            self.assertTrue(dialog.store())
            self.assertIsNone(a.review_share.link(BOOK))
            self.assertEqual(a.layout_ratios()['review_removed'], [BOOK, '雲林縣'])
            self.close(a)

    def test_dialog_years(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as one:
            a = self.machine(one, '王測試', link=False)
            now, last = '116年台中市檢測橋梁總表', '115年台中市檢測橋梁總表'
            a.list_book_name, a.google_profiles = (lambda: now), (lambda: {now: {}, last: {}})
            dialog = ReviewShareDialog(a, a.review_share)
            ticked = lambda: [i.data(Qt.ItemDataRole.UserRole) for i in map(dialog.members.item, range(dialog.members.count()))
                              if i.checkState() == Qt.CheckState.Checked]
            self.assertEqual((dialog._shown, ticked()), ('臺中市', [now, last]))
            dialog.url.setText('https://example.test/all')
            dialog.year.setCurrentIndex(dialog.year.findData('116'))
            self.assertEqual((dialog._shown, dialog.url.text(), ticked()), ('116年臺中市', '', [now]))
            dialog.url.setText('https://example.test/116')
            self.assertFalse(dialog.test())                                                   # 沒有金鑰
            dialog.token.setText(TOKEN)
            self.assertTrue(dialog.test())
            self.assertNotIn('請確認縣市', dialog.status.text())                               # 試算表名稱沒有年度：不提醒
            with mock.patch.object(share.ReviewCloudClient, 'ping', return_value={'kind': 'review', 'title': '115年台中市政府橋梁核對紀錄', 'version': '1.1.0'}):
                dialog.test()
            self.assertIn('請確認縣市與年度', dialog.status.text())
            dialog.year.setCurrentIndex(0)
            self.assertEqual((dialog._shown, dialog.url.text(), ticked()), ('臺中市', 'https://example.test/all', [last]))
            self.assertIn('✓', dialog.year.itemText(dialog.year.findData('116')))
            self.assertTrue(dialog.store())
            self.assertEqual([a.review_share.link(b)['url'][-3:] for b in (now, last)], ['116', 'all'])
            self.assertEqual(ReviewShareDialog(a, a.review_share)._shown, '116年臺中市')
            self.close(a)

    def test_nickname_stays_in_windows(self):
        from bridgefill.ui import credentials
        store = credentials.MemoryVault()
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as one, tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as two, \
                mock.patch.object(credentials, 'vault', lambda: store):
            taken = record('99')
            taken['person'] = '、'.join(NICKNAMES[1:])                                        # 只剩一個沒人用
            self.cloud.ask({'action': 'put_reviews', 'token': TOKEN, 'records': [taken]})
            a = self.machine(one, '')
            a.scan_and_match()
            self.settle(a)
            self.check_all(a)
            self.assertEqual(a.review_share.nickname(), '')                                   # 上傳前才分派
            a.review_share.consider(a.review_share.current())
            self.settle(a)
            last = {r['id']: r['last'] for r in self.cloud.ask({'action': 'list_reviews', 'token': TOKEN})['records']}
            self.assertEqual([v for k, v in last.items() if k != '99'], [NICKNAMES[0]])
            b = self.machine(two, '')                                                         # 換新版本的資料夾：同一個人
            self.assertEqual(b.review_share.nickname(), NICKNAMES[0])
            b.remember_setting('review_person', '王測試')                                     # 10.3.000.0 存在設定檔的姓名：搬進 Windows
            self.assertEqual(b.review_share.person(), '王測試')
            self.assertFalse(b.layout_ratios().get('review_person'))
            self.assertEqual(a.review_share.person(), '王測試')
            a.review_share.set_person('')
            self.assertEqual((b.review_share.person(), b.review_share.nickname()), ('', NICKNAMES[0]))
            self.close(a)
            self.close(b)


if __name__ == '__main__':
    unittest.main()
