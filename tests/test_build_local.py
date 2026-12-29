"""本地封裝：內容與雲端封裝相同，自己的總表、金鑰與掃描資料不會被包進去。"""
import re
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'packaging'))
import build_local as B  # noqa: E402


class BuildLocalTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)

    def write(self, path, text='x'):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')

    def test_same_content_as_cloud_build(self):
        flow = (ROOT / '.github' / 'workflows' / 'build-windows.yml').read_text(encoding='utf-8')
        copied = {p.replace('\\', '/') for p in re.findall(r'Copy-Item (?:-Recurse )?"(templates\\[^"]+)"', flow)}
        local = {p.replace('images/*', 'images').replace(B.SHEET, 'templates/sheets/*.xlsx') for p in B.TEMPLATES}
        self.assertEqual(copied, local)
        self.assertEqual(set(re.findall(r'--add-data "([^"]+)"', flow)), {f'{a};{b}' for a, b in B.BUNDLED})
        self.assertEqual(set(re.findall(r'--ignore=tests/test_(\w+)\.py', flow)), set(B.SLOW_TESTS))
        args = [str(a) for a in B.pyinstaller_args('x')]
        for flag in re.findall(r'^\s+(?:pyinstaller )?(--(?!ignore)[a-z-]+)', flow, re.M) + ['--onedir', '--noupx', '--windowed']:
            self.assertIn(flag, args)
        for text in ('--collect-submodules bridgefill', '--collect-data docx'):
            self.assertIn(text, flow)
            self.assertIn(text, ' '.join(args))

    def test_listed_files_exist(self):
        for pattern in (*B.TEMPLATES, *(source for source, _ in B.BUNDLED)):
            self.assertTrue(any(ROOT.glob(pattern)), pattern)

    def test_private_files_stay_out(self):
        root, built = self.folder / 'repo', self.folder / 'dist' / 'app'
        for pattern in B.TEMPLATES:
            self.write(root / pattern.replace('*', '1'))
        for private in ('templates/sheets/我的真實總表.xlsx', 'templates/sheets/金鑰.json', 'templates/rules/supervisors.json',
                        'templates/rules/舊規則.xlsx', 'templates/docs/主程式說明.md', 'user_data/keys/key.json', 'workspace/a.json'):
            self.write(root / private)
        self.write(built / 'app.exe')
        self.write(built / '_internal' / 'templates' / 'rules' / 'a.xlsx')            # 內附的規則表要留著
        for used in ('user_data/log/錯誤紀錄.txt', 'user_data/keys/k.json', 'workspace/x.json', 'templates/rules/x.xlsx'):
            self.write(built / used)                                                  # 自我測試或試開留下的
        target = self.folder / 'release' / 'app'
        B.assemble(built, target, root)
        files = {p.relative_to(target).as_posix() for p in target.rglob('*') if p.is_file()}
        self.assertEqual(files, {'app.exe', '_internal/templates/rules/a.xlsx', *(p.replace('*', '1') for p in B.TEMPLATES)})
        packed = B.make_zip(target)
        with zipfile.ZipFile(packed) as pack:
            names = set(pack.namelist())
        self.assertLessEqual({'app/app.exe', 'app/user_data/keys/', 'app/user_data/schedule/'}, names)
        self.assertTrue(all(n.startswith('app/') for n in names))
        self.assertEqual(list(target.parent.glob('*.part')), [])

    def test_missing_file_stops(self):
        self.write(self.folder / 'dist' / 'app.exe')
        with self.assertRaisesRegex(B.BuildError, '找不到要放進封裝的檔案'):
            B.assemble(self.folder / 'dist', self.folder / 'out', self.folder)

    def test_only_clears_its_own_output(self):
        keep = self.folder / 'workspace'
        self.write(keep / 'a.json')
        with mock.patch.object(B, 'ROOT', self.folder):
            for place in (keep, self.folder / 'release'):
                place.mkdir(exist_ok=True)
                with self.assertRaises(B.BuildError):
                    B.clear(place)
            self.assertTrue((keep / 'a.json').is_file())
            self.write(self.folder / 'release' / 'v1' / 'a.txt')
            self.write(self.folder / 'release' / 'v2' / 'a.txt')
            B.clear(self.folder / 'release' / 'v2')
        self.assertEqual([p.name for p in (self.folder / 'release').iterdir()], ['v1'])

    def test_modified_sheet_blocks_build(self):
        with mock.patch.object(B, 'changed_files', return_value=True), mock.patch.object(B, 'install') as install, \
                self.assertRaisesRegex(B.BuildError, '可能含有真實資料'):
            B.build()
        install.assert_not_called()

    def test_bat_file(self):
        raw = (ROOT / '本地封裝.bat').read_bytes()
        self.assertEqual(raw.count(b'\n'), raw.count(b'\r\n'))                         # cmd 需要 CRLF
        text = raw.decode('utf-8')
        self.assertIn('.venv-build', text)
        self.assertNotRegex(text, r'\.venv\\')                                         # 不碰平常開程式的環境


if __name__ == '__main__':
    unittest.main()
