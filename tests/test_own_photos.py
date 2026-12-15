"""7.1：拍攝照片檢核（委外掃描檔）——捷徑解析、多根資料夾定位本橋、檢視器與分離到副螢幕。"""
import os
import struct
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from bridgefill.core import lnk, own_photos


def lnk_bytes(local_base, suffix='', net_name=''):
    """產生最小的 Windows 捷徑檔（只有 LinkInfo；本機路徑同時寫 ANSI 與 Unicode）。"""
    flags = 0x2 | 0x80
    header = struct.pack('<I16sII', 0x4C, bytes.fromhex('0114020000000000c000000000000046'), flags, 0x10)
    header += b'\x00' * (0x4C - len(header))
    head_size = 0x24
    vol = struct.pack('<IIII', 0x10, 3, 0, 0x10)
    local = local_base.encode('cp950', errors='replace') + b'\x00'
    net = b''
    if net_name:
        name = net_name.encode('cp950') + b'\x00'
        net = struct.pack('<IIIII', 0x14 + len(name), 0x2, 0x14, 0, 0x20000) + name
    suf = suffix.encode('cp950', errors='replace') + b'\x00'
    vol_off = head_size
    local_off = vol_off + len(vol)
    net_off = local_off + len(local) if net_name else 0
    suffix_off = local_off + len(local) + len(net)
    local_u_off = suffix_off + len(suf)
    local_u = local_base.encode('utf-16-le') + b'\x00\x00'
    suffix_u_off = local_u_off + len(local_u)
    suffix_u = suffix.encode('utf-16-le') + b'\x00\x00'
    body = vol + local + net + suf + local_u + suffix_u
    flags_info = 0x1 | (0x2 if net_name else 0)
    info = struct.pack('<9I', head_size + len(body), head_size, flags_info, vol_off, local_off, net_off, suffix_off,
                       local_u_off, suffix_u_off) + body
    return header + info


def png(path, w=40, h=30):
    from PySide6.QtGui import QColor, QImage
    img = QImage(w, h, QImage.Format.Format_RGB32)
    img.fill(QColor('#3366aa'))
    path.parent.mkdir(parents=True, exist_ok=True)
    assert img.save(str(path), 'PNG')


class CoreTests(unittest.TestCase):
    def test_lnk_parse(self):
        with TemporaryDirectory() as d:
            link = Path(d) / 'a.lnk'
            link.write_bytes(lnk_bytes('V:\\雲林縣政府\\照片', '', net_name='\\\\192.168.1.235\\V'))
            found = lnk.parse_lnk(link)
            self.assertEqual(found.local_path, 'V:\\雲林縣政府\\照片')
            self.assertTrue(found.is_directory)
            bad = Path(d) / 'b.lnk'
            bad.write_bytes(b'not a link')
            with self.assertRaises(lnk.LnkError):
                lnk.parse_lnk(bad)
            self.assertIsNone(own_photos.resolve(bad))         # 壞捷徑不會讓列目錄失敗

    def test_roots_settings(self):
        s = own_photos.store_roots({'x': 1}, [' C:\\a ', 'C:\\a', '', '"D:\\b"'])
        self.assertEqual(s['own_photo_roots'], ['C:\\a', 'D:\\b'])
        self.assertEqual(own_photos.load_roots(s), ['C:\\a', 'D:\\b'])
        self.assertEqual(s['x'], 1)

    def test_find_in_multiple_roots_and_links(self):
        with TemporaryDirectory() as d:
            d = Path(d)
            a, b = d / '北港委外', d / '虎尾委外'
            (a / '北港鎮' / '14. 18-065 椬梧橋 1150130').mkdir(parents=True)
            (a / '北港鎮' / '15. 18-070 其他橋').mkdir(parents=True)
            target = d / 'NAS' / '掃描' / '椬梧橋'
            target.mkdir(parents=True)
            b.mkdir()
            (b / '椬梧橋 捷徑.lnk').write_bytes(lnk_bytes(str(target)))
            (b / '壞掉.lnk').write_bytes(b'xx')
            found = own_photos.find_bridge_folders([str(a), str(b), str(d / '不存在')], name='椬 梧橋')
            paths = {str(m.entry.path) for m in found}
            self.assertEqual(paths, {str(a / '北港鎮' / '14. 18-065 椬梧橋 1150130'), str(target)})
            via = [m for m in found if m.entry.via_link]
            self.assertEqual(via[0].trail, '椬梧橋 捷徑')
            # 二代系統ID 精準比對，不會被較長的數字誤中
            (a / '北港鎮' / '20. 27185 臺西N2').mkdir()
            (a / '北港鎮' / '21. 271850 別座').mkdir()
            hit = own_photos.find_bridge_folders([str(a)], inventory='27185')
            self.assertEqual([m.entry.name for m in hit], ['20. 27185 臺西N2'])
            self.assertEqual(own_photos.find_bridge_folders([str(a)]), [])

    def test_list_images_natural_order_and_images_only(self):
        with TemporaryDirectory() as d:
            d = Path(d)
            for n in ('IMG_10.jpg', 'IMG_2.JPG', 'scan.png', 'note.txt', 'doc.pdf'):
                (d / n).write_bytes(b'x')
            (d / 'sub').mkdir()
            self.assertEqual([p.name for p in own_photos.list_images(d)], ['IMG_2.JPG', 'IMG_10.jpg', 'scan.png'])
            self.assertEqual([e.name for e in own_photos.subfolders(d)], ['sub'])


class ViewerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def pump(self, cond, timeout=5.0):
        from PySide6.QtCore import QCoreApplication
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            QCoreApplication.processEvents()
            if cond():
                return True
            time.sleep(0.01)
        return cond()

    def make_tree(self, d):
        d = Path(d)
        root1, root2 = d / '甲委外', d / '乙委外'
        for i in (1, 2, 10):
            png(root1 / '斗南鎮' / '3. 12-001 測試橋' / f'P{i}.png')
        (root1 / '斗南鎮' / '3. 12-001 測試橋' / '說明.txt').write_text('x', encoding='utf-8')
        png(root2 / '另一座橋' / 'a.png')
        return root1, root2

    def test_viewer_locates_and_browses(self):
        from bridgefill.ui.own_photo_viewer import OwnPhotoViewer
        with TemporaryDirectory() as d:
            root1, root2 = self.make_tree(d)
            v = OwnPhotoViewer()
            saved = []
            v.roots_changed.connect(lambda roots, periods: saved.append(roots))
            v.set_roots([str(root1), str(root2)], emit=True)
            self.assertEqual(saved[-1], [str(root1), str(root2)])
            self.assertEqual(v.tree.topLevelItemCount(), 2)
            v.set_bridge('測試橋', '12-001', '')
            match = v.locate_bridge(interactive=False)
            self.assertIsNotNone(match)
            self.assertTrue(v.tree.topLevelItem(0).text(0).startswith('📌 本橋'))
            self.assertTrue(self.pump(lambda: v.thumbs.count() == 3))
            self.assertEqual([v.thumbs.item(i).text() for i in range(3)], ['P1.png', 'P2.png', 'P10.png'])
            self.assertTrue(self.pump(lambda: not v.preview.image.isNull()))
            v.step(1)
            self.assertEqual(v.thumbs.currentRow(), 1)
            v.step(5)
            self.assertEqual(v.thumbs.currentRow(), 2)
            self.assertTrue(self.pump(lambda: all(not v.thumbs.item(i).icon().isNull() for i in range(3))))
            v.set_focus_mode(True)
            self.assertTrue(v.tree.isHidden() and v.thumbs.isHidden())
            v.set_focus_mode(False)
            # 自動定位：同一座橋只做一次
            v._located_for = None
            v.auto_locate()
            self.assertEqual(v._located_for, v.bridge_key())
            # 檔案未被修改
            self.assertEqual(sorted(p.name for p in (root1 / '斗南鎮' / '3. 12-001 測試橋').iterdir()),
                             ['P1.png', 'P10.png', 'P2.png', '說明.txt'])
            v.shutdown()
            v.deleteLater()

    def test_prior_and_current_roots_pinned_together(self):
        """7.3.002：捷徑資料夾標記本期／前期，定位本橋時兩期都釘在最上方（本期在前，預設開本期）。"""
        from bridgefill.ui.own_photo_viewer import OwnPhotoViewer, RootsDialog
        with TemporaryDirectory() as d:
            d = Path(d)
            prior, current = d / '113年委外', d / '115年委外'
            png(prior / '斗南鎮' / '12-001 測試橋' / 'old.png')
            for i in (1, 2):
                png(current / '斗南鎮' / '27185 12-001 測試橋' / f'new{i}.png')     # 本期分數較高也不影響期別順序
            periods = {str(prior): '前期', str(current): '本期'}
            found = own_photos.find_bridge_folders([str(prior), str(current)], name='測試橋', code='12-001',
                                                   inventory='27185', periods=periods)
            self.assertEqual([m.period for m in found], ['本期', '前期'])
            found = own_photos.find_bridge_folders([str(current), str(prior)], name='測試橋',
                                                   periods={str(prior): '本期', str(current): '前期'})
            self.assertEqual([m.root for m in found], [str(prior), str(current)])
            v = OwnPhotoViewer()
            saved = []
            v.roots_changed.connect(lambda roots, marks: saved.append(marks))
            v.set_roots([str(prior), str(current)], periods=periods, emit=True)
            self.assertEqual(saved[-1], periods)
            self.assertIn('【前期】', v.tree.topLevelItem(0).text(0))
            v.set_bridge('測試橋', '12-001', '')
            match = v.locate_bridge(interactive=False)
            self.assertEqual(match.period, '本期')
            self.assertEqual(v.tree.topLevelItemCount(), 4)            # 2 個釘選 + 2 個根資料夾
            self.assertTrue(v.tree.topLevelItem(0).text(0).startswith('📌 本期：'))
            self.assertTrue(v.tree.topLevelItem(1).text(0).startswith('📌 前期：'))
            self.assertTrue(self.pump(lambda: v.thumbs.count() == 2))  # 預設開本期
            v.tree.setCurrentItem(v.tree.topLevelItem(1))             # 點一下切到前期
            self.assertTrue(self.pump(lambda: v.thumbs.count() == 1 and v.thumbs.item(0).text() == 'old.png'))
            # 設定視窗：標記與取消標記
            dlg = RootsDialog(v.roots(), None, v.periods())
            self.assertEqual(dlg.roots(), [str(prior), str(current)])
            self.assertEqual(dlg.periods(), periods)
            dlg.listing.setCurrentRow(0)
            dlg._mark('')
            self.assertEqual(dlg.periods(), {str(current): '本期'})
            self.assertTrue(dlg.listing.item(0).text().startswith('【不分期】'))
            dlg.deleteLater()
            v.shutdown()
            v.deleteLater()

    def test_not_found_stays_at_roots(self):
        from bridgefill.ui.own_photo_viewer import OwnPhotoViewer
        with TemporaryDirectory() as d:
            root1, root2 = self.make_tree(d)
            v = OwnPhotoViewer()
            v.set_roots([str(root1), str(root2)])
            v.set_bridge('不存在橋')
            self.assertIsNone(v.locate_bridge(interactive=False))
            self.assertEqual(v.tree.topLevelItemCount(), 2)
            item = v.tree.topLevelItem(0)
            item.setExpanded(True)
            self.assertEqual(item.child(0).text(0), '斗南鎮')
            v.shutdown()
            v.deleteLater()

    def test_detach_and_reattach_keeps_state(self):
        from PySide6.QtWidgets import QStackedWidget, QWidget
        from bridgefill.ui.own_photos_mixin import OwnPhotosMixin

        class Host(OwnPhotosMixin, QWidget):
            def __init__(self, settings):
                super().__init__()
                self.settings, self.logs, self.mode = settings, [], 0
                self.current_header = {'橋梁名稱': '測試橋', '橋梁編號': '12-001'}
                self.inventory = ''
                self.mode_stack = QStackedWidget(self)
                self.mode_stack.addWidget(self.build_own_photo_page())

            def layout_ratios(self):
                return dict(self.settings)

            def remember_setting(self, k, v):
                self.settings[k] = v

            def log(self, text):
                self.logs.append(text)

            def set_workspace_mode(self, i):
                self.mode = i
                self.show_own_photos()

        with TemporaryDirectory() as d:
            root1, root2 = self.make_tree(d)
            host = Host({'own_photo_roots': [str(root1)]})
            v = host.own_photo_viewer
            self.assertEqual(v.roots(), [str(root1)])
            host.open_own_photos()
            self.assertEqual(host.mode, 3)
            self.assertTrue(self.pump(lambda: v.thumbs.count() == 3))
            v.thumbs.setCurrentRow(2)
            v.detach_btn.setChecked(True)                    # 分離
            self.assertIsNotNone(host.own_photo_window)
            self.assertIs(host.own_photo_page.currentWidget(), host.own_photo_page.placeholder)
            self.assertIs(v.window(), host.own_photo_window)
            self.assertEqual(v.detach_btn.text(), '⇲ 收回主視窗')
            host.own_photo_window.close()                    # 按 × 自動收回
            self.assertIsNone(host.own_photo_window)
            self.assertIs(host.own_photo_page.currentWidget(), v)
            self.assertEqual(v.thumbs.currentRow(), 2)       # 瀏覽狀態保留
            self.assertFalse(v.detach_btn.isChecked())
            v.set_roots([str(root1), str(root2)], emit=True)
            self.assertEqual(host.settings['own_photo_roots'], [str(root1), str(root2)])
            host.close_own_photos()
            host.deleteLater()

    def test_multiple_prior_roots_sorted_descending_and_renamed_label(self):
        """7.5：按鈕改名「照片資料夾關聯」；多個前期依數字由大到小排序（113年排次序2、111年排次序3）。"""
        from bridgefill.ui.own_photo_viewer import OwnPhotoViewer, RootsDialog
        with TemporaryDirectory() as d:
            d = Path(d)
            r111 = d / '111年雲林照片'
            r113 = d / '113年雲林照片'
            r115 = d / '115年雲林照片'
            for root in (r111, r113, r115):
                png(root / '斗南鎮' / '12-001 測試橋' / 'a.png')
            periods = {str(r111): '前期', str(r113): '前期', str(r115): '本期'}
            found = own_photos.find_bridge_folders([str(r111), str(r113), str(r115)],
                                                   name='測試橋', code='12-001', periods=periods)
            self.assertEqual([Path(m.root).name for m in found], ['115年雲林照片', '113年雲林照片', '111年雲林照片'])
            v = OwnPhotoViewer()
            self.assertIn('照片資料夾關聯', v.roots_btn.text())
            v.set_roots([str(r111), str(r113), str(r115)], periods=periods)
            self.assertIn('照片資料夾關聯（3）', v.roots_btn.text())
            v.set_bridge('測試橋', '12-001', '')
            v.locate_bridge(interactive=False)
            self.assertIn('113年雲林照片', v.tree.topLevelItem(1).text(0))
            self.assertIn('111年雲林照片', v.tree.topLevelItem(2).text(0))
            dlg = RootsDialog(v.roots(), None, v.periods())
            self.assertIn('照片資料夾關聯', dlg.windowTitle())
            dlg.deleteLater()
            v.shutdown()
            v.deleteLater()


if __name__ == '__main__':
    unittest.main()
