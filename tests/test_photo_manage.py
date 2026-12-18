"""8.1：④「照片處理」——照片簿本期照片多於六張基本照片（例：多傳漏電檢測照）時列出全部照片並標出多出的；
8.2：每張可「刪除這張」（使用者逐張確認後只刪這一張，刪完重新讀取）；不傳刪除功能時沒有刪除按鈕。"""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QPushButton, QWidget

from bridgefill.core.bridge_photos import PhotoPlan, extra_photos, period_photos, photo_roles

TITLES = ('橋頭近照', '橋尾遠照', '往外上游', '往外下游', '上游側照', '下游側照')   # 跨水橋


def book(extra=(), year='2026'):
    photos = [{'date': f'{year}-11-20', 'title': t, 'note': '', 'id': str(100 + n),
               'edit_url': f'https://bms2.iot.gov.tw/bms3/basic/inventory_photo/edit/{100 + n}/',
               'image_url': f'https://bms2.iot.gov.tw/bms3/uploads/{100 + n}.jpg'} for n, t in enumerate(TITLES)]
    for n, (title, date) in enumerate(extra):
        photos.insert(0, {'date': date, 'title': title, 'note': '', 'id': str(200 + n),
                          'edit_url': f'https://bms2.iot.gov.tw/bms3/basic/inventory_photo/edit/{200 + n}/',
                          'delete_url': f'https://bms2.iot.gov.tw/bms3/basic/inventory_photo/delete/{200 + n}/',
                          'image_url': f'https://bms2.iot.gov.tw/bms3/uploads/{200 + n}.jpg'})
    photos.append({'date': '2025-10-01', 'title': '橋頭近照', 'note': '', 'id': '9', 'edit_url': '', 'image_url': ''})
    return photos


def plan():
    return PhotoPlan.create('是', kind='跨水橋')


class RolesTests(unittest.TestCase):
    def test_leakage_photo_is_extra(self):
        photos = book([('漏電檢測', '2026-11-21')])
        self.assertEqual(len(period_photos(photos, 2026)), 7)                 # 去年的不算
        roles = photo_roles(plan(), photos, 2026)
        extra = [(p['title'], r) for p, slot, r in roles if not slot]
        self.assertEqual(extra, [('漏電檢測', '不在六張基本照片中')])
        self.assertEqual(sorted(slot for _p, slot, _r in roles if slot), sorted(plan().slots[i].title for i in range(6)))

    def test_same_title_older_is_extra(self):
        photos = book([('往外上游', '2026-11-25')])                           # 重拍：新的那張對應，舊的多出
        extra = extra_photos(plan(), photos, 2026)
        self.assertEqual([(p['title'], p['date']) for p in extra], [('往外上游', '2026-11-20')])
        reason = next(r for p, slot, r in photo_roles(plan(), photos, 2026) if not slot)
        self.assertIn('同標題，較舊的那張', reason)

    def test_unknown_title_never_takes_a_slot(self):
        """有一張標題打錯（不是基本照片標題）又多傳漏電檢測照：兩張都標多出，不會把漏電照依順序補進空格。"""
        photos = [p for p in book([('漏電檢測', '2026-11-21')]) if p['title'] != '下游側照']
        photos.append({'date': '2026-11-20', 'title': '下有側照', 'note': '', 'id': '300', 'edit_url': '', 'image_url': ''})
        roles = photo_roles(plan(), photos, 2026)
        self.assertEqual(sorted(p['title'] for p, slot, _r in roles if not slot), ['下有側照', '漏電檢測'])

    def test_legacy_short_titles_are_basic_photos(self):
        """8.2.001：本期用舊式簡短標題（橋頭、橋尾、橋左側、橋右側、上游河道、下游河道）上傳的六張照片算基本照片，
        依位置對應格子；只有漏電檢測與同標題較舊的那張算多出。"""
        from bridgefill.core.bridge_photos import rename_plan
        short = ('漏電檢測', '橋右側', '橋左側', '下游河道', '上游河道', '橋尾', '橋頭', '上游河道')
        photos = [{'date': '2026-10-27', 'title': t, 'note': '', 'id': str(500 + n), 'edit_url': '', 'image_url': ''}
                  for n, t in enumerate(short)]
        yunlin = PhotoPlan.create('是', kind='雲林縣')
        roles = {(p['id'], p['title']): (slot, r) for p, slot, r in photo_roles(yunlin, photos, 2026)}
        self.assertEqual(roles[('506', '橋頭')][0], '橋頭近端')
        self.assertEqual(roles[('504', '上游河道')][0], '往外上游')
        self.assertEqual(roles[('502', '橋左側')][0], '橋左側照')
        self.assertEqual(sorted(p['title'] for p in extra_photos(yunlin, photos, 2026)), ['上游河道', '漏電檢測'])
        self.assertEqual(len(extra_photos(plan(), photos, 2026)), 2)            # 跨水橋版本也一樣只多兩張
        from bridgefill.core.bridge_photos import mark_uploaded
        self.assertEqual(len(mark_uploaded(yunlin, photos, 2026)), 6)             # 不會再上傳重複照片
        self.assertIn('「橋頭」', yunlin.slots[0].status)
        renames = {i['old']: i['new'] for i in rename_plan([p for p in photos if p['id'] != '500'], 2026, '雲林縣')}
        self.assertEqual((renames['橋頭'], renames['橋尾'], renames['下游河道'], renames['橋右側']),
                         ('橋頭近端', '橋尾遠端', '往外下游', '橋右側照'))

    def test_rename_rows_list_every_photo_and_allow_swap(self):
        """8.2.001：標題改錯成另一個基本照片標題（例：左右側對調）仍可用「修正照片標題」再改：本年度每一張都列出，
        兩張互換標題不算重複；改成照片簿已有（且不改）的標題才算重複。"""
        from bridgefill.core.bridge_photos import rename_clashes, rename_rows
        photos = book([('漏電檢測', '2026-11-21')])
        rows = rename_rows([{'id': '104', 'edit_url': 'x', 'date': '2026-11-20', 'old': '上游側照', 'new': '下游側照'}],
                           photos, 2026)
        self.assertEqual(len(rows), 7)                                         # 去年的、沒有修改網址的不列
        self.assertEqual({r['id']: r['new'] for r in rows}['104'], '下游側照')  # 建議預先帶入
        self.assertEqual({r['id']: r['new'] for r in rows}['105'], '')
        news = ['下游側照' if r['id'] == '104' else '上游側照' if r['id'] == '105' else '' for r in rows]
        self.assertEqual(rename_clashes(rows, news, photos, 2026), [])          # 左右互換
        news = ['下游側照' if r['id'] == '104' else '' for r in rows]
        self.assertEqual(rename_clashes(rows, news, photos, 2026), ['下游側照'])  # 只改一張：會有兩張同標題

    def test_six_is_fine(self):
        self.assertEqual(extra_photos(plan(), book(), 2026), [])
        self.assertEqual(photo_roles(None, book(), 2026)[0][1], '')


class PanelAndDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_button_only_when_extra(self):
        from bridgefill.ui.photo_panel import PhotoPanel
        panel = PhotoPanel()
        panel.set_context('是', '2026-11-20', None, '')
        panel.set_book(book(), 2026)
        self.assertFalse(panel.manage_button.isVisibleTo(panel))
        panel.set_book(book([('漏電檢測', '2026-11-21')]), 2026)
        self.assertTrue(panel.manage_button.isVisibleTo(panel))
        self.assertEqual(panel.manage_button.text(), '照片處理（7 張，多 1 張）')
        panel.set_bridge('別座橋')
        self.assertFalse(panel.manage_button.isVisibleTo(panel))
        panel.set_book([], 2026, error='逾時')
        self.assertFalse(panel.manage_button.isVisibleTo(panel))

    def test_dialog_lists_and_opens_site_only(self):
        from bridgefill.ui.photo_manage_dialog import PhotoManageDialog
        roles = photo_roles(plan(), book([('漏電檢測', '2026-11-21')]), 2026)
        opened, reloads = [], []
        dialog = PhotoManageDialog(None, '王測試橋', roles, {}, lambda: opened.append('list'),
                                   lambda p: opened.append(p['title']),
                                   lambda: reloads.append(1) or (photo_roles(plan(), book(), 2026), {}))
        self.assertFalse(dialog.isModal())                                    # 不鎖主畫面，可操作左側網站
        self.assertEqual(len(dialog.cards), 7)
        self.assertIn('1 張不在六張基本照片中', dialog.summary.text())
        texts = {b.text() for b in dialog.findChildren(QPushButton)}
        self.assertFalse(any('刪除' in t for t in texts))                    # 沒有給刪除功能：沒有刪除按鈕
        dialog.list_button.click()
        first = dialog.cards[0].findChildren(QPushButton)[0]
        first.click()
        self.assertEqual(opened, ['list', '漏電檢測'])
        dialog.reload_button.click()
        self.assertEqual(len(dialog.cards), 6)
        self.assertIn('沒有多出的照片', dialog.summary.text())
        dialog.close()

    def test_dialog_delete_button(self):
        from bridgefill.ui.photo_manage_dialog import PhotoManageDialog
        roles = photo_roles(plan(), book([('漏電檢測', '2026-11-21')]), 2026)
        asked = []

        def delete(photo, slot):
            asked.append((photo['title'], slot))
            return None if len(asked) == 1 else (photo_roles(plan(), book(), 2026), {})   # 第一次：取消

        dialog = PhotoManageDialog(None, '王測試橋', roles, {}, lambda: None, lambda p: None, lambda: None, delete)
        buttons = [b for b in dialog.findChildren(QPushButton) if '刪除這張' in b.text()]
        self.assertEqual(len(buttons), 1)                                     # 只有有刪除網址的那張
        buttons[0].click()
        self.assertEqual((asked, len(dialog.cards)), ([('漏電檢測', '')], 7))   # 取消：清單不變
        buttons[0].click()
        self.assertEqual(len(dialog.cards), 6)                                # 刪除後重新讀取
        dialog.close()


class MixinTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_photo_manage_downloads_thumbs_and_never_deletes(self):
        from bridgefill.ui.photo_export_mixin import PhotoExportMixin
        from bridgefill.ui.photo_panel import PhotoPanel
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            image = QImage(8, 8, QImage.Format.Format_RGB32)
            image.fill(0x336699)
            sample = root / 's.png'
            image.save(str(sample), 'PNG')
            data = sample.read_bytes()

            class Fetcher:
                delay_ms = 0
                urls = []

                def download_file(self, url, dest):
                    self.urls.append(url)
                    Path(dest).parent.mkdir(parents=True, exist_ok=True)
                    Path(dest).write_bytes(data)
                    return Path(dest)

            class Host(QWidget, PhotoExportMixin):
                def __init__(self):
                    super().__init__()
                    self.busy, self.temp_dir, self.logs, self.opened = False, root / 'temp', [], []
                    self.review_dir = root / 'review'
                    self.photo_panel = PhotoPanel()
                    self.photo_panel.set_context('是', '2026-11-20', None, '')
                    self.photo_panel.set_book(book([('漏電檢測', '2026-11-21')]), 2026)
                    self.photo_bridge = {'name': '王測試橋', 'date': '2026-11-20', 'inventory': '123'}
                    self.fetcher = Fetcher()
                    self.view = SimpleNamespace(open=self.opened.append)

                def set_busy(self, on):
                    self.busy = on

                def log(self, text):
                    self.logs.append(text)

                def show_site(self, on=True):
                    pass

                def this_year(self):
                    return '2026'

            host = Host()
            dialog = host.photo_manage()
            self.assertEqual(len(dialog.cards), 7)
            self.assertEqual(len(host.fetcher.urls), 7)                       # 縮圖唯讀下載
            self.assertTrue(all('/uploads/' in u for u in host.fetcher.urls))
            self.assertTrue(any('漏電檢測' in m for m in host.logs))
            dialog.list_button.click()
            self.assertEqual(host.opened, ['https://bms2.iot.gov.tw/bms3/basic/inventory_photo/list/inventory_id,123/'])
            self.assertFalse(any('delete' in u for u in host.opened + host.fetcher.urls))
            again = host.photo_manage()                                       # 再開一次：縮圖沿用，不重新下載
            self.assertEqual(len(host.fetcher.urls), 7)
            again.close()


if __name__ == '__main__':
    unittest.main()
