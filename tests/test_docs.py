"""說明文件：圖片與目錄連結都存在、不含管理者內容、說明按鈕依使用模式開對應的一份。"""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / 'templates' / 'docs'
SHIPPED = [*sorted(DOCS.glob('操作說明*.md')), DOCS / 'Google試算表同步設定.md', DOCS / '規則表雲端同步設定.md', DOCS / '核對紀錄共用設定.md']


class DocsTests(unittest.TestCase):
    def test_links_and_images_exist(self):
        for doc in SHIPPED:
            text = doc.read_text(encoding='utf-8')
            anchors = {re.sub(r'[^\w\- ]', '', head.strip().lower()).replace(' ', '-')
                       for head in re.findall(r'^#+ (.+)$', text, re.M)}
            for target in re.findall(r'\]\(([^)]+)\)', text):
                with self.subTest(doc=doc.name, target=target):
                    if target.startswith('#'):
                        self.assertIn(target[1:], anchors)
                    else:
                        self.assertTrue((DOCS / target).is_file())

    def test_no_admin_content(self):
        for doc in SHIPPED:
            text = doc.read_text(encoding='utf-8')
            for word in ('ADMIN_TOKEN', '管理員金鑰', '發佈到雲端'):
                self.assertNotIn(word, text, doc.name)

    def test_pdf_uses_full_image_path(self):
        sys.path.insert(0, str(ROOT / 'tools'))
        try:
            import make_docs_pdf
        except ImportError:
            self.skipTest('沒有安裝 markdown')
        html = make_docs_pdf.to_html(DOCS / '操作說明_簡易版.md')
        self.assertNotIn('src="images/', html)           # html 在暫存資料夾，圖片要用完整路徑
        self.assertIn('file://', html)


if __name__ == '__main__':
    unittest.main()
