"""正式規則表的雲端保護：不被舊版覆蓋、只有管理員能發佈、一般使用者只新增劣化。RulesCode.gs 用 node 實際執行。"""
import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from openpyxl import load_workbook

import bridgefill.ui.rules_mixin as rules_mixin
from bridgefill.core import rule_sync
from bridgefill.core.editing import load_rules_checked, rules_file
from bridgefill.core.rule_cloud import TEMPLATE_SHEET, RulesCloudClient, RulesCloudError
from bridgefill.ui.rules_mixin import RulesMixin

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'templates' / 'scripts' / 'RulesCode.gs'
NODE = shutil.which('node')
needs_node = pytest.mark.skipif(not NODE, reason='沒有 node，不能執行 Apps Script')
USER, ADMIN = 'bridge-rule', 'admin-測試'


class Cloud:
    """記憶體裡的雲端試算表；client() 給出連到它的用戶端。"""

    def __init__(self, admin=ADMIN):
        self.process = subprocess.Popen([NODE, str(ROOT / 'tests/helpers/rules_code_sim.js'), str(SCRIPT), admin],
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding='utf-8')

    def ask(self, payload):
        self.process.stdin.write(json.dumps(payload) + '\n')
        self.process.stdin.flush()
        return json.loads(self.process.stdout.readline())

    def client(self, admin=''):
        cloud = self

        class Client(RulesCloudClient):
            def _call(self, payload):
                if self.admin_token and payload.get('action') in ('ping', 'begin_publish', 'import_full_rules', 'finish_publish'):
                    payload = {**payload, 'admin_token': self.admin_token}
                reply = cloud.ask({**payload, 'token': self.token})
                if not reply.get('ok'):
                    raise RulesCloudError(reply.get('error'))
                return reply
        return Client('https://example.test/exec', USER, admin_token=admin)


@pytest.fixture
def cloud():
    made = []

    def make(admin=ADMIN):
        made.append(Cloud(admin))
        return made[-1]
    yield make
    for item in made:
        item.process.stdin.close()
        item.process.wait(timeout=10)
        item.process.stdout.close()


class Host(RulesMixin):
    """一台電腦：自己的規則表檔案與設定。"""

    def __init__(self, folder, client, admin=''):
        folder.mkdir()
        self.rules_path = folder / '規則v3.xlsx'
        shutil.copy(rules_file(), self.rules_path)
        self.settings = {'rules_cloud': {'url': 'https://example.test/exec', 'token': USER, 'auto': True, 'sheet_url': ''}}
        if admin:
            self.settings['rules_admin'] = {'token': admin}
        self.client, self.logs = client, []
        self._local_rules, self._cloud_rules_cache, self._cloud_rules_ts = load_rules_checked(self.rules_path)[0], [], 0.0
        self.cloud_rules_count, self.rules, self.pairs = 0, [], []
        self.card = SimpleNamespace(set_rules=lambda rules: None)

    def layout_ratios(self):
        return json.loads(json.dumps(self.settings))

    def remember_setting(self, key, value):
        self.settings[key] = value

    def rules_cloud_client(self):
        return self.client

    def log(self, text):
        self.logs.append(text)

    def sync(self, **options):
        ok, mode, message = self.sync_cloud_full_rules(force=True, **options)
        assert ok, message
        return mode

    def price(self, value=None, sheet='伸縮縫'):
        """讀取或修改某條規則的第一個單價。"""
        book = load_workbook(self.rules_path)
        page = book[sheet]
        column = next(c.column for c in page[1] if c.value == '公尺單價')
        row = next(r for r in range(2, page.max_row + 1) if page.cell(r, column).value not in (None, ''))
        if value is not None:
            page.cell(row, column, value)
            book.save(self.rules_path)
        return page.cell(row, column).value, row, column


@pytest.fixture(autouse=True)
def backups(tmp_path, monkeypatch):
    monkeypatch.setattr(rules_mixin, 'BACKUP_DIR', tmp_path / 'backup')
    return tmp_path / 'backup'


def publish(host, **options):
    done = rule_sync.publish(host.client, host.rules_path, base=host.rules_sync_base(), **options)
    host.remember_rules_base(done['base']['local'], done['base']['cloud'])
    return done['rev']


# ---------------------------------------------------------------- 新舊判斷
@pytest.mark.parametrize('local, cloud, local_rev, cloud_rev, base, admin, expected', [
    ('a', 'a', 0, 5, None, False, 'same'),
    ('a', 'b', 1, 2, None, False, 'download'),             # 雲端較新
    ('a', 'b', 1, 2, ('a', 'a'), True, 'download'),        # 管理員本機沒改過：照常更新
    ('x', 'b', 1, 2, ('a', 'a'), True, 'keep'),            # 管理員有還沒發佈的修改
    ('a', 'b', 1, 2, None, True, 'keep'),                  # 管理員、不知道有沒有改過
    ('x', 'b', 1, 2, ('a', 'a'), False, 'download'),       # 一般使用者以正式規則為準
    ('a', 'b', 3, 2, None, False, 'keep'),                 # 雲端較舊：絕不覆蓋
    ('a', 'b', 0, 0, None, False, 'keep'),                 # 分不出新舊（舊腳本第一次連線）
    ('a', 'b', 0, 0, ('a', 'a'), False, 'download'),       # 上次同步後只有雲端改過
    ('x', 'a', 0, 0, ('a', 'a'), False, 'keep'),           # 只有本機改過
    ('x', 'b', 0, 0, ('a', 'a'), False, 'keep'),           # 兩邊都改過
    ('a', 'c', 2, 2, ('a', 'c'), False, 'same'),           # 內容格式不同但兩邊都沒動
])
def test_decide(local, cloud, local_rev, cloud_rev, base, admin, expected):
    base = base and dict(zip(('local', 'cloud'), base))
    assert rule_sync.decide(local, cloud, local_rev, cloud_rev, base, admin)[0] == expected


def test_shipped_rules_can_be_published():
    assert rule_sync.problems(rules_file()) == []


def test_rev_is_kept_in_the_file(tmp_path):
    path = tmp_path / 'r.xlsx'
    shutil.copy(rules_file(), path)
    before = rule_sync.local_fingerprint(path)
    assert rule_sync.read_rev(path) == 0
    rule_sync.write_rev(path, 7)
    rule_sync.write_rev(path, 12)
    assert rule_sync.read_rev(path) == 12
    assert rule_sync.local_fingerprint(path) == before


def test_problems_lists_missing_id_and_bad_price(tmp_path):
    path = tmp_path / 'r.xlsx'
    book = load_workbook(rules_file())
    page = book['伸縮縫']
    heads = [c.value for c in page[1]]
    page.cell(2, heads.index('劣化ID') + 1).value = None
    page.cell(3, heads.index('公尺單價') + 1).value = '待定'
    book.save(path)
    text = '\n'.join(rule_sync.problems(path))
    assert '伸縮縫 第 2 列：沒有劣化ID' in text and '「待定」不是有效數字' in text
    with pytest.raises(RulesCloudError, match='沒有發佈'):
        rule_sync.publish(None, path)                        # 有問題時不會連到雲端


# ---------------------------------------------------------------- 腳本端的保護
@needs_node
def test_only_admin_can_change_the_official_rules(cloud, tmp_path):
    server = cloud()
    sheets = [{'name': '通用規則', 'rows': [['劣化ID']]}]
    old_program = {'action': 'import_full_rules', 'sheets': sheets, 'overwrite': True, 'token': USER}      # 舊版程式的導入
    assert '只有管理員' in server.ask(old_program)['error']
    for client in (server.client(), server.client('猜的')):
        with pytest.raises(RulesCloudError, match='只有管理員'):
            client.begin_publish(0)
    assert server.client(ADMIN).ping()['is_admin'] and not server.client().ping()['is_admin']
    reply = server.client().append_rules([{'劣化樣態': '新樣態', '維修工法': '新工法', '處單價': '100'}])
    assert reply['added'] == 1                               # 新增劣化照常


@needs_node
def test_without_admin_token_nobody_can_publish(cloud):
    for admin, text in (('', '尚未設定管理員金鑰'), (USER, '不可與 SECRET_TOKEN 相同')):
        with pytest.raises(RulesCloudError, match=text):
            cloud(admin).client(admin or 'x').begin_publish(0)


# ---------------------------------------------------------------- 從頭到尾
@needs_node
def test_publish_reaches_colleagues_and_old_copies_never_overwrite(cloud, tmp_path, backups):
    server = cloud()
    boss = Host(tmp_path / 'boss', server.client(ADMIN), ADMIN)
    mate = Host(tmp_path / 'mate', server.client())
    server.client().append_rules([{'劣化樣態': '新樣態', '維修工法': '新工法', '處單價': '100', '適用構件': '主梁'}])
    boss.price(4321)
    assert publish(boss) == 1
    assert boss.sync() == 'same' and boss.price()[0] == 4321  # 發佈後自己不會再被改

    assert mate.sync() == 'full_synced' and mate.price()[0] == 4321
    assert rule_sync.read_rev(mate.rules_path) == 1 and len(list(backups.glob('*.xlsx'))) == 1
    assert mate.sync() == 'same' and mate.cloud_rules_count == 1

    boss.price(5000)                                         # 改了還沒發佈：開啟程式不會被雲端舊內容洗掉
    assert boss.sync() == 'kept' and boss.price()[0] == 5000
    assert publish(boss) == 2
    assert mate.sync() == 'full_synced' and mate.price()[0] == 5000

    locks = dict(server.ask({'locks': True}))
    assert locks['伸縮縫'] and not locks[TEMPLATE_SHEET]


@needs_node
def test_an_older_copy_must_confirm_before_publishing(cloud, tmp_path):
    server = cloud()
    boss, laptop = (Host(tmp_path / n, server.client(ADMIN), ADMIN) for n in ('boss', 'laptop'))
    publish(boss)
    laptop.price(1)
    with pytest.raises(rule_sync.NewerCloud):
        publish(laptop)
    assert laptop.sync() == 'kept' and laptop.price()[0] == 1
    assert publish(laptop, force=True) == 2
    assert laptop.sync() == 'same'


@needs_node
def test_direct_edit_in_the_sheet_is_picked_up(cloud, tmp_path):
    server = cloud()
    boss, mate = Host(tmp_path / 'boss', server.client(ADMIN), ADMIN), Host(tmp_path / 'mate', server.client())
    publish(boss)
    mate.sync()
    _old, row, column = boss.price()
    server.ask({'edit': ['伸縮縫', row, column, 8888]})
    assert mate.sync() == 'full_synced' and mate.price()[0] == 8888
    assert boss.sync() == 'full_synced' and boss.price()[0] == 8888
    assert rule_sync.read_rev(mate.rules_path) == rule_sync.read_rev(boss.rules_path) == 2


@needs_node
def test_publish_never_silently_overwrites_an_edit_in_the_sheet(cloud, tmp_path):
    """試算表改過、還沒同步就從程式發佈：先停下來，不蓋掉。"""
    server = cloud()
    boss, mate = Host(tmp_path / 'boss', server.client(ADMIN), ADMIN), Host(tmp_path / 'mate', server.client())
    publish(boss)
    old, row, column = boss.price()
    server.ask({'edit': ['伸縮縫', row, column, 8888]})
    with pytest.raises(rule_sync.NewerCloud, match='伸縮縫'):
        publish(boss)
    assert mate.sync() == 'full_synced' and mate.price()[0] == 8888      # 雲端的修改還在
    assert publish(boss, force=True) == 3                                # 使用者確認後才蓋掉
    assert mate.sync() == 'full_synced' and mate.price()[0] == old


@needs_node
def test_publish_after_taking_the_edit_does_not_ask(cloud, tmp_path):
    server = cloud()
    boss = Host(tmp_path / 'boss', server.client(ADMIN), ADMIN)
    publish(boss)
    server.ask({'edit': ['伸縮縫', *boss.price()[1:], 8888]})
    assert boss.sync() == 'full_synced'
    boss.price(7777)
    assert publish(boss) == 3


def test_edit_is_noticed_even_without_a_revision(tmp_path):
    """雲端沒有版號時，用上次同步的內容判斷有沒有改過。"""
    sheets = [{'name': '伸縮縫', 'rows': [['a', 1]]}]
    changed = [{'name': '伸縮縫', 'rows': [['a', 2]]}]
    client = SimpleNamespace(export_full_rules=lambda: {'has_full_rules': True, 'sheets': changed})
    base = {'local': 'x', 'cloud': rule_sync.fingerprint(sheets)}
    with pytest.raises(rule_sync.NewerCloud):
        rule_sync.check_cloud_edits(client, sheets, 0, base)
    rule_sync.check_cloud_edits(client, changed, 0, base)                # 內容與本機相同：不必問


@needs_node
def test_interrupted_publish_is_never_downloaded(cloud, tmp_path):
    server = cloud()
    boss, mate = Host(tmp_path / 'boss', server.client(ADMIN), ADMIN), Host(tmp_path / 'mate', server.client())
    publish(boss)
    mate.sync()
    started = boss.client.begin_publish(1)
    boss.client.import_full_rules([{'name': '伸縮縫', 'rows': [['劣化ID']]}], True, started['publish_id'])
    assert mate.sync() == 'new_only' and mate.price()[0]
    assert publish(boss) == 2                                # 重新發佈就恢復
    with pytest.raises(RulesCloudError, match='取代'):
        boss.client.import_full_rules([], True, started['publish_id'])
    assert mate.sync() in ('same', 'full_synced') and mate.price()[0] == boss.price()[0]


@needs_node
def test_user_can_choose_to_take_the_cloud_copy(cloud, tmp_path):
    server = cloud()
    boss = Host(tmp_path / 'boss', server.client(ADMIN), ADMIN)
    original = boss.price()[0]
    publish(boss)
    boss.price(3)
    assert boss.sync() == 'kept'
    assert boss.sync(replace=True) == 'full_synced' and boss.price()[0] == original


def test_old_script_without_revision_does_not_overwrite(tmp_path):
    """Apps Script 還沒更新、第一次用新版程式：雲端內容不同也只保留本機。"""
    host = Host(tmp_path / 'pc', None)
    from bridgefill.core.rule_cloud import read_local_rules_workbook_for_upload
    sheets = read_local_rules_workbook_for_upload(host.rules_path)
    sheets[0]['rows'][0][0] = '舊內容'
    host.client = SimpleNamespace(export_full_rules=lambda: {'has_full_rules': True, 'sheets': sheets})
    before = host.rules_path.read_bytes()
    assert host.sync() == 'kept' and host.rules_path.read_bytes() == before


def test_locked_only_for_connected_users_without_admin_key(tmp_path):
    assert Host(tmp_path / 'a', object()).rules_locked()
    assert not Host(tmp_path / 'b', object(), ADMIN).rules_locked()
    assert not Host(tmp_path / 'c', None).rules_locked()


def test_admin_key_only_in_the_vault_and_only_sent_when_needed(monkeypatch):
    from bridgefill.core import cloud_call
    from bridgefill.ui import credentials
    monkeypatch.setattr(credentials, '_vault', credentials.MemoryVault())
    stored = credentials.stash_tokens({'rules_cloud': {'url': 'u', 'token': USER}, 'rules_admin': {'token': ADMIN}})
    assert ADMIN not in json.dumps(stored, ensure_ascii=False)
    assert credentials.restore_tokens(stored)['rules_admin']['token'] == ADMIN
    credentials.forget_token('rules_admin')
    assert not credentials.restore_tokens({'rules_admin': {'token': ''}})['rules_admin']['token']

    sent = []
    monkeypatch.setattr(cloud_call, 'call', lambda url, payload, **k: sent.append(payload) or {'ok': True})
    client = RulesCloudClient('u', USER, admin_token=ADMIN)
    client.ping(), client.export_full_rules(), client.append_rules([{}])
    assert [bool(p.get('admin_token')) for p in sent] == [True, False, False]


@needs_node
def test_versions_that_write_before_confirm_are_refused(cloud):
    """舊版掃描時自動寫入的新劣化不收；手動新增、讀取規則照常；新版（確認後才寫入）照收。"""
    server = cloud()
    old_auto = {'token': USER, 'action': 'append_rules', 'rows': [{'來源': '自動偵測新增', '劣化樣態': '甲'}]}
    old_similar = {'token': USER, 'action': 'append_expansions', 'rows': [{'既有劣化ID': '1-01', '本次新劣化樣態': '乙'}]}
    for payload in (old_auto, old_similar, {**old_similar, 'client': '9.1.002.0'}):
        got = server.ask(payload)
        assert not got['ok'] and '更新' in got['error']
    assert server.ask({'token': USER, 'action': 'append_rules', 'rows': [{'來源': '程式手動新增', '劣化樣態': '丙'}]})['added'] == 1
    assert server.ask({'token': USER, 'action': 'append_rules', 'rows': [{'來源': '確認後新增', '劣化樣態': '丁'}]})['added'] == 1     # 9.1.003～9.1.005
    client = server.client()
    assert client.append_rules([{'來源': '確認後新增', '劣化樣態': '戊'}])['added'] == 1
    assert client.append_expansions([{'既有劣化ID': '1-01', '本次新劣化樣態': '己'}])['added'] == 1
    assert [r['劣化樣態'] for r in client.list_rules()['rows']] == ['丙', '丁', '戊']
