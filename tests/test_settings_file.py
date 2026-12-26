"""Google 連線與金鑰不會不見：設定檔暫時讀不到、多個版本共用認證管理員、使用中缺金鑰。"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_main_window as base
from bridgefill.core import settings_file
from bridgefill.core.google_sync import write_profiles
from bridgefill.core.key_loader import load_keys_from_folder
from bridgefill.core.settings_file import SettingsFile
from bridgefill.ui import credentials

URL = 'https://script.google.com/macros/s/%s/exec'


class SettingsFileTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        patch = mock.patch.object(settings_file, 'WAIT', 0)
        patch.start()
        self.addCleanup(patch.stop)

    def test_unreadable_file_is_not_empty(self):
        path = self.dir / 'layout.json'
        path.write_text('{"a": 1}', encoding='utf-8')
        fresh, used = SettingsFile(path), SettingsFile(path)
        self.assertEqual(used.read(), {'a': 1})
        with mock.patch.object(Path, 'read_text', side_effect=PermissionError):
            self.assertEqual((used.read(), used.blocked), ({'a': 1}, False))      # 用上一次的內容
            self.assertEqual((fresh.read(), fresh.blocked), ({}, True))           # 沒有上一次：不可存檔
        self.assertEqual((fresh.read(), fresh.blocked), ({'a': 1}, False))

    def test_removed_and_renamed_profiles(self):
        write_profiles(self.dir / 'a.json', {'甲表': {'url': URL % 'a', 'token': 'ta'}, '乙表': {'url': URL % 'b', 'token': 'tb'}})
        saved, _ = load_keys_from_folder(self.dir, {})
        lost = json.loads(json.dumps(saved))
        del lost['google_profiles']['乙表']
        self.assertEqual(load_keys_from_folder(self.dir, lost)[1].google_added, ['乙表'])        # 不見了：補回
        lost['google_removed'] = ['乙表']
        self.assertFalse(load_keys_from_folder(self.dir, lost)[1].changed)                       # 使用者刪除的：不補
        lost['google_profiles']['改名'] = {'url': URL % 'b', 'token': ''}
        fixed, _ = load_keys_from_folder(self.dir, dict(lost, google_removed=[]))
        self.assertEqual(set(fixed['google_profiles']), {'甲表', '改名'})
        self.assertEqual(fixed['google_profiles']['改名']['token'], 'tb')


class WindowKeyTests(unittest.TestCase):
    setUpClass = classmethod(base.MainWindowTests.setUpClass.__func__)
    tearDownClass = classmethod(base.MainWindowTests.tearDownClass.__func__)
    wait = base.MainWindowTests.wait
    open_window = base.MainWindowTests.open_window
    rules_copy = base.MainWindowTests.rules_copy
    close = base.MainWindowTests.close

    def test_keys_survive(self):
        store = credentials.MemoryVault()
        credentials.use(store)
        self.addCleanup(credentials.use, None)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder, \
                mock.patch.object(settings_file, 'WAIT', 0):
            keys = Path(folder) / 'keys'
            keys.mkdir()
            write_profiles(keys / 'a.json', {'甲表': {'url': URL % 'a', 'token': 'ta'}})
            window = self.open_window(folder)
            self.assertEqual(window.google_client().token, 'ta')
            # 另一個版本的程式存自己的設定：不可刪掉這一份的金鑰
            credentials.stash_tokens({'google_profiles': {'丙表': {'url': URL % 'c', 'token': 'tc'}}}, {})
            self.assertEqual(window.google_client().token, 'ta')
            # 設定檔暫時被占用時存一個小設定：連線還在
            real = Path.read_text
            with mock.patch.object(Path, 'read_text', lambda p, *a, **k: (_ for _ in ()).throw(PermissionError())
                                   if p.name == 'layout.json' else real(p, *a, **k)):
                window.remember_setting('x', 1)
            self.assertEqual((window.google_client().token, window.layout_ratios()['x']), ('ta', 1))
            # 金鑰從認證管理員消失：使用中就從 keys 補回，不必重開
            store.items.clear()
            window._keys_checked = -100
            self.assertEqual(window.google_client().token, 'ta')
            self.close(window)


if __name__ == '__main__':
    unittest.main()
