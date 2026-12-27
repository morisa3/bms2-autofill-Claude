"""8.10.001：Word 轉 PDF 逐份計時——卡住的略過、其他照常；以假的 Word 物件實際執行 PowerShell 腳本。"""
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from bridgefill.core import prior_sheet_pdf as P
from bridgefill.core.prior_sheet_docx import PdfConvertError

SHELL = shutil.which('powershell') if sys.platform == 'win32' else shutil.which('pwsh')
FAKE_WORD = r'''(& {
  $docs=New-Object PSObject
  $docs|Add-Member ScriptMethod Open {
    $text=[IO.File]::ReadAllText($args[0])
    if($text -eq 'hang'){Start-Sleep 60}
    if($text -eq 'bad'){throw '檔案損壞'}
    if($text -eq 'die'){[Environment]::Exit(9)}
    $doc=New-Object PSObject
    $doc|Add-Member ScriptMethod SaveAs {[IO.File]::WriteAllText($args[0].Value,'%PDF')}
    $doc|Add-Member ScriptMethod Close {}
    $doc
  }
  $word=New-Object PSObject -Property @{Visible=$true;DisplayAlerts=1;Documents=$docs}
  $word|Add-Member ScriptMethod Quit {QUIT}
  $word
})'''


@unittest.skipUnless(SHELL, '沒有 PowerShell')
class WordTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        subprocess.run([SHELL, '-NoProfile', '-Command', '1'], capture_output=True, timeout=120)      # 第一次啟動很慢，不算在逐份時限內

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        P.start_batch()
        self.addCleanup(P.start_batch)
        self.patch('_POWERSHELL', [SHELL, *P._POWERSHELL[1:]])
        self.patch('_NEW_WORD', FAKE_WORD.replace('QUIT', ''))
        self.patch('FILE_LIMIT', 30)                  # 正常轉檔的測試：主機很慢時也不誤判為卡住
        self.patch('QUIT_LIMIT', 3)
        self.patch('CONVERTERS', [])
        self.patch('_DEFAULT_CONVERTERS', ())
        self.killed = []
        self.patch('_kill_hidden_word', self.killed.append)

    def patch(self, name, value):
        patcher = mock.patch.object(P, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def convert(self, *texts):
        pairs = []
        for n, text in enumerate(texts):
            docx = self.folder / f'甲橋 {n}.docx'
            docx.write_text(text, encoding='utf-8')
            pairs.append((docx, self.folder / 'out' / f'甲橋 {n}.pdf'))
        try:
            return [p.stem[-1] for p in P.convert_many_docx_to_pdf(pairs)], ''
        except PdfConvertError as error:
            return [p.stem[-1] for p in error.created], str(error)

    def test_all_converted(self):
        self.assertEqual(self.convert('a', 'b'), (['0', '1'], ''))
        self.assertEqual((self.folder / 'out' / '甲橋 1.pdf').read_text(), '%PDF')
        self.assertEqual(self.convert('a'), (['0'], ''))                  # 覆蓋同名檔
        self.assertEqual(self.killed, [])

    def test_stuck_file_is_skipped_and_rest_continue(self):
        self.patch('FILE_LIMIT', 10)
        done, problem = self.convert('a', 'hang', 'c')
        self.assertEqual(done, ['0', '2'])
        self.assertIn('甲橋 1.pdf（Word 太久沒有回應', problem)
        self.assertNotIn('這台電腦沒有', problem)
        self.assertEqual(len(self.killed), 1)
        self.assertFalse((self.folder / 'out' / '甲橋 1.pdf').exists())

    def test_gives_up_after_repeated_hangs(self):
        self.patch('FILE_LIMIT', 10)
        begin = time.monotonic()
        done, problem = self.convert('hang', 'hang', 'c', 'd')
        self.assertEqual(done, [])
        self.assertIn('4 份 PDF 沒有轉成', problem)
        self.assertLess(time.monotonic() - begin, 45)                        # 兩次卡住就放棄，不會四份都等
        begin = time.monotonic()
        self.assertEqual(self.convert('a')[0], [])                        # 同一次輸出的下一座：不再等
        self.assertLess(time.monotonic() - begin, 1)
        P.start_batch()
        self.assertEqual(self.convert('a'), (['0'], ''))                  # 使用者重新輸出：再試

    def test_bad_file_and_crash(self):
        done, problem = self.convert('a', 'bad', 'c')
        self.assertEqual(done, ['0', '2'])
        self.assertIn('檔案損壞', problem)
        done, problem = self.convert('a', 'die', 'c')
        self.assertIn('0', done)
        self.assertIn('意外結束', problem)

    def test_word_cannot_start(self):
        self.patch('FILE_LIMIT', 10)
        self.patch('_NEW_WORD', "$(Start-Sleep 60)")
        done, problem = self.convert('a', 'b')
        self.assertEqual(done, [])
        self.assertIn('請先手動開啟一次 Word', problem)
        self.assertEqual(len(self.killed), 1)

    def test_word_cannot_quit(self):
        self.patch('_NEW_WORD', FAKE_WORD.replace('QUIT', 'Start-Sleep 60'))
        self.assertEqual(self.convert('a'), (['0'], ''))
        self.assertEqual(len(self.killed), 1)

    def test_no_word(self):
        self.patch('_NEW_WORD', "$(throw 'x')")
        self.assertEqual(self.convert('a'), ([], P.NO_CONVERTER))


if __name__ == '__main__':
    unittest.main()
