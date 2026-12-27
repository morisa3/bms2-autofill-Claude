"""7.1：照片核對（委外掃描檔）——捷徑解析、多根資料夾定位本橋、檢視器與分離到副螢幕。"""
import os
import struct
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from bridgefill.core import lnk, own_photos
from bridgefill.core.county import county_of_path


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
            (a / '北港鎮' / '14. 98-065 葵例橋 1150130').mkdir(parents=True)
            (a / '北港鎮' / '15. 98-070 其他橋').mkdir(parents=True)
            target = d / 'NAS' / '掃描' / '葵例橋'
            target.mkdir(parents=True)
            b.mkdir()
            (b / '葵例橋 捷徑.lnk').write_bytes(lnk_bytes(str(target)))
            (b / '壞掉.lnk').write_bytes(b'xx')
            found = own_photos.find_bridge_folders([str(a), str(b), str(d / '不存在')], name='葵 例橋')
            paths = {str(m.entry.path) for m in found}
            self.assertEqual(paths, {str(a / '北港鎮' / '14. 98-065 葵例橋 1150130'), str(target)})
            via = [m for m in found if m.entry.via_link]
            self.assertEqual(via[0].trail, '葵例橋 捷徑')
            # 二代系統ID 精準比對，不會被較長的數字誤中
            (a / '北港鎮' / '20. 97185 測丙N2').mkdir()
            (a / '北港鎮' / '21. 271850 別座').mkdir()
            hit = own_photos.find_bridge_folders([str(a)], inventory='97185')
            self.assertEqual([m.entry.name for m in hit], ['20. 97185 測丙N2'])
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
            png(root1 / '斗南鎮' / '3. 92-001 測試橋' / f'P{i}.png')
        (root1 / '斗南鎮' / '3. 92-001 測試橋' / '說明.txt').write_text('x', encoding='utf-8')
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
            v.set_bridge('測試橋', '92-001', '')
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
            self.assertEqual(sorted(p.name for p in (root1 / '斗南鎮' / '3. 92-001 測試橋').iterdir()),
                             ['P1.png', 'P10.png', 'P2.png', '說明.txt'])
            v.shutdown()
            v.deleteLater()

    def test_prior_and_current_roots_pinned_together(self):
        """7.3.002：捷徑資料夾標記本期／前期，定位本橋時兩期都釘在最上方（本期在前，預設開本期）。"""
        from bridgefill.ui.own_photo_viewer import OwnPhotoViewer, RootsDialog
        with TemporaryDirectory() as d:
            d = Path(d)
            prior, current = d / '113年委外', d / '115年委外'
            png(prior / '斗南鎮' / '92-001 測試橋' / 'old.png')
            for i in (1, 2):
                png(current / '斗南鎮' / '97185 92-001 測試橋' / f'new{i}.png')     # 本期分數較高也不影響期別順序
            periods = {str(prior): '前期', str(current): '本期'}
            found = own_photos.find_bridge_folders([str(prior), str(current)], name='測試橋', code='92-001',
                                                   inventory='97185', periods=periods)
            self.assertEqual([m.period for m in found], ['本期', '前期'])
            found = own_photos.find_bridge_folders([str(current), str(prior)], name='測試橋',
                                                   periods={str(prior): '本期', str(current): '前期'})
            self.assertEqual([m.root for m in found], [str(prior), str(current)])
            v = OwnPhotoViewer()
            saved = []
            v.roots_changed.connect(lambda roots, marks: saved.append(marks))
            v.set_roots([str(prior), str(current)], periods=periods, emit=True)
            self.assertEqual(saved[-1], periods)
            self.assertIn('【本期】', v.tree.topLevelItem(0).text(0))            # 本期在前，不論加入順序
            v.set_bridge('測試橋', '92-001', '')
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
            self.assertEqual(dlg.roots(), [str(current), str(prior)])
            self.assertEqual(dlg.periods(), periods)
            dlg.listing.setCurrentRow(1)
            dlg._mark('')
            self.assertEqual(dlg.periods(), {str(current): '本期'})
            self.assertTrue(dlg.listing.item(1).text().startswith('【不分期】'))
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
                self.current_header = {'橋梁名稱': '測試橋', '橋梁編號': '92-001'}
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
                png(root / '斗南鎮' / '92-001 測試橋' / 'a.png')
            periods = {str(r111): '前期', str(r113): '前期', str(r115): '本期'}
            found = own_photos.find_bridge_folders([str(r111), str(r113), str(r115)],
                                                   name='測試橋', code='92-001', periods=periods)
            self.assertEqual([Path(m.root).name for m in found], ['115年雲林照片', '113年雲林照片', '111年雲林照片'])
            v = OwnPhotoViewer()
            self.assertIn('照片資料夾關聯', v.roots_btn.text())
            v.set_roots([str(r111), str(r113), str(r115)], periods=periods)
            self.assertIn('照片資料夾關聯（3）', v.roots_btn.text())
            v.set_bridge('測試橋', '92-001', '')
            v.locate_bridge(interactive=False)
            self.assertIn('113年雲林照片', v.tree.topLevelItem(1).text(0))
            self.assertIn('111年雲林照片', v.tree.topLevelItem(2).text(0))
            self.assertEqual([Path(r).name[:4] for r in v.roots()], ['115年', '113年', '111年'])
            dlg = RootsDialog(v.roots(), None, v.periods())
            self.assertIn('照片資料夾關聯', dlg.windowTitle())
            dlg.deleteLater()
            v.shutdown()
            v.deleteLater()

    def test_year_and_county_of_folder(self):
        for root, trail, want in (('D:/照片/113年委外', '', 113), ('D:/照片/113', '', 113), ('D:/115年/雲林', '', 115),
                                  ('D:/2024年照片', '', 113), ('D:/委外', '111年 › 測試橋', 111), ('D:/委外', '98-065 測試橋', -1),
                                  ('D:/IMG1150001', '', -1)):
            self.assertEqual(own_photos.year_of(root, trail), want, (root, trail))
        for path, want in ((r'D:\照片\雲林縣政府\113年', '雲林縣'), (r'D:\台中\115年', '臺中市'), (r'D:\嘉義\115年', ''),
                           (r'D:\嘉義市\115年', '嘉義市'), (r'D:\雲林苗栗', ''), (r'D:\照片', '')):
            self.assertEqual(county_of_path(path), want, path)

    def test_counties_are_separated(self):
        """依縣市區分：開橋、切換帳號只看該縣市與共用的資料夾，同名橋不混到別縣市；年度新到舊。"""
        from bridgefill.ui.own_photo_viewer import OwnPhotoViewer, RootsDialog
        with TemporaryDirectory() as d:
            d = Path(d)
            made = [d / '雲林縣' / '111年', d / '苗栗縣' / '115年', d / '雲林縣' / '115年', d / '雲林縣' / '113年', d / '其他']
            for root in made:
                png(root / '測試橋' / 'a.png')
            y111, m115, y115, y113, other = map(str, made)
            marks = {y111: '前期', y113: '前期', y115: '本期', m115: '本期'}
            v = OwnPhotoViewer()
            v.set_roots([str(r) for r in made], periods=marks)
            self.assertEqual(v.roots(), [m115, y115, y113, y111, other])
            self.assertEqual(v.available_counties(), ['苗栗縣', '雲林縣'])
            self.assertFalse(v.county_box.isHidden())
            v.set_bridge('測試橋', county='雲林縣')
            v.locate_bridge(interactive=False)
            tops = [v.tree.topLevelItem(i).data(0, 256) for i in range(v.tree.topLevelItemCount())]
            self.assertEqual(tops, [str(Path(r) / '測試橋') for r in (y115, y113, y111, other)] + [y115, y113, y111, other])
            v.show_county('苗栗縣')                                      # 切換帳號
            self.assertEqual([v.tree.topLevelItem(i).data(0, 256) for i in range(v.tree.topLevelItemCount())], [m115, other])
            v.set_bridge('測試橋', county='雲林縣')                       # 同一座橋重新帶入：不改回
            self.assertEqual(v.county(), '苗栗縣')
            v.show_county('南投縣')
            self.assertEqual(v.county(), '')                            # 沒有關聯的縣市：顯示全部
            v.set_bridge('別座橋', county='南投縣')
            self.assertIsNone(v.locate_bridge(interactive=False))
            dlg = RootsDialog(v.roots(), None, v.periods(), v.counties(), '雲林縣')
            self.assertEqual([dlg.listing.item(i).isHidden() for i in range(5)], [True, False, False, False, True])
            self.assertEqual(dlg.counties(), {})
            dlg._set_county(dlg.listing.item(4), '南投縣')
            self.assertEqual(dlg.counties(), {other: '南投縣'})
            v.set_roots(dlg.roots(), periods=dlg.periods(), counties=dlg.counties())
            self.assertEqual(v.available_counties(), ['苗栗縣', '南投縣', '雲林縣'])
            self.assertEqual(own_photos.load_counties({own_photos.SETTINGS_KEY: v.roots(), own_photos.COUNTIES_KEY: v.counties()}),
                             {other: '南投縣'})
            dlg.deleteLater()
            v.shutdown()
            v.deleteLater()


if __name__ == '__main__':
    unittest.main()
