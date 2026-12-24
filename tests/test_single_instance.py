"""8.10：同一個資料夾只開一個程式；第二次開啟叫出原本的視窗；當掉留下的鎖定不影響下次啟動。"""
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from PySide6.QtWidgets import QApplication

from bridgefill.ui.single_instance import SingleInstance

ROOT = Path(__file__).resolve().parents[1]
CHILD = '''
import sys
from PySide6.QtCore import QCoreApplication, QTimer
from bridgefill.ui.single_instance import SingleInstance
app = QCoreApplication([])
one = SingleInstance(sys.argv[1])
one.activated.connect(lambda: print("activated", flush=True))
print(one.acquire(int(sys.argv[2])), flush=True)
if sys.argv[3] == "stay":
    QTimer.singleShot(20000, app.quit)
    app.exec()
elif sys.argv[3] == "hang":
    import time
    time.sleep(20)
'''


class SingleInstanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name) / 'user_data'

    def child(self, mode, wait=0):
        process = subprocess.Popen([sys.executable, '-c', CHILD, str(self.folder), str(wait), mode],
                                   cwd=ROOT, stdout=subprocess.PIPE, text=True)
        self.addCleanup(process.stdout.close)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        return process, process.stdout.readline().strip()

    def test_second_start_shows_first(self):
        process, state = self.child('stay')
        self.assertEqual(state, 'ok')
        self.assertEqual(SingleInstance(self.folder).acquire(0), 'shown')
        self.assertEqual(process.stdout.readline().strip(), 'activated')
        other = SingleInstance(self.folder.parent / 'other')           # 另一個資料夾（另一份程式）互不影響
        self.assertEqual(other.acquire(0), 'ok')
        other.stop_listening()

    def test_crashed_program_does_not_block(self):
        process, state = self.child('stay')
        self.assertEqual(state, 'ok')
        process.kill()
        process.wait()
        self.assertTrue((self.folder / 'bridgefill.lock').exists())
        one = SingleInstance(self.folder)
        self.assertEqual(one.acquire(0), 'ok')
        one.stop_listening()

    def test_hanging_program_is_reported(self):
        self.assertEqual(self.child('hang')[1], 'ok')
        self.assertEqual(SingleInstance(self.folder).acquire(200), 'stuck')

    def test_waits_for_closing_program(self):
        first = SingleInstance(self.folder)
        self.assertEqual(first.acquire(), 'ok')
        first.stop_listening()                                          # 視窗已關，行程還在收尾
        process = subprocess.Popen([sys.executable, '-c', CHILD, str(self.folder), '15000', 'exit'],
                                   cwd=ROOT, stdout=subprocess.PIPE, text=True)
        self.addCleanup(process.stdout.close)
        time.sleep(2)
        self.assertIsNone(process.poll())
        first.lock.unlock()
        self.assertEqual(process.communicate(timeout=20)[0].strip(), 'ok')


if __name__ == '__main__':
    unittest.main()
