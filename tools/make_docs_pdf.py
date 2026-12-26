"""操作說明 md → PDF（A4，藍色標題、目錄可點、灰底程式碼；與 6.x 版 PDF 同風格）。

用法（Windows 會自動找 Edge／Chrome；Linux 用 Chromium）：
  pip install markdown
  python tools/make_docs_pdf.py                 # 產生 templates/docs/操作說明_簡易版.pdf、操作說明_詳細版.pdf
  python tools/make_docs_pdf.py --browser <瀏覽器執行檔>
  python tools/make_docs_pdf.py <其他檔案.md>      # PDF 產生在同一個資料夾

只讀取 md、寫出 PDF；不連網（字型用系統內建的思源／微軟正黑體）。
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import markdown

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / 'templates' / 'docs'
GUIDES = ('操作說明_簡易版', '操作說明_詳細版')

CSS = """
@page { size: A4; margin: 16mm 15mm 16mm 15mm; }
html { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
body { font-family: "Microsoft JhengHei", "Noto Sans CJK TC", "Noto Sans TC", "PingFang TC", sans-serif;
       font-size: 10pt; line-height: 1.65; color: #1f2937; }
h1:first-of-type { font-size: 17pt; color: #1e3a8a; border: none; background: none; padding: 0; margin: 0 0 10px; }
h1 { font-size: 14pt; color: #1e3a8a; background: #eff6ff; border-left: 5px solid #2563eb;
     padding: 6px 12px; margin: 22px 0 10px; break-after: avoid; }
h2 { font-size: 12.5pt; color: #1d4ed8; border-bottom: 2px solid #bfdbfe; padding-bottom: 3px;
     margin: 18px 0 8px; break-after: avoid; }
h3 { font-size: 11pt; color: #1e40af; margin: 14px 0 6px; break-after: avoid; }
h4 { font-size: 10.5pt; color: #334155; margin: 12px 0 4px; break-after: avoid; }
p { margin: 6px 0; }
ul, ol { margin: 4px 0 6px; padding-left: 22px; }
li { margin: 2px 0; }
blockquote { margin: 8px 0; padding: 8px 12px; background: #f8fafc; border: 1px solid #e2e8f0;
             border-left: 4px solid #94a3b8; color: #334155; border-radius: 4px; }
blockquote p { margin: 2px 0; }
code { font-family: "Cascadia Mono", Consolas, "Noto Sans Mono CJK TC", monospace; font-size: 8.8pt;
       background: #f1f5f9; border: 1px solid #e2e8f0; border-radius: 3px; padding: 0 4px; }
pre { background: #f1f5f9; border: 1px solid #e2e8f0; border-radius: 4px; padding: 8px 10px;
      white-space: pre-wrap; break-inside: avoid; }
pre code { border: none; padding: 0; background: none; }
table { border-collapse: collapse; width: 100%; margin: 8px 0; font-size: 9pt; break-inside: auto; }
th, td { border: 1px solid #cbd5e1; padding: 4px 6px; vertical-align: top; text-align: left; }
th { background: #e2e8f0; }
tr { break-inside: avoid; }
img { display: block; max-width: 100%; max-height: 150mm; margin: 8px auto; border: 1px solid #cbd5e1; border-radius: 4px; break-inside: avoid; }
hr { border: none; border-top: 1px solid #e2e8f0; margin: 14px 0; }
a { color: #2563eb; text-decoration: none; }
strong { color: #0f172a; }
"""


def slugify(value: str, separator: str = '-') -> str:
    """GitHub 標題錨點規則（md 內目錄的連結就是這種格式）：轉小寫、去標點、空白改 -。"""
    value = re.sub(r'<[^>]+>', '', value).strip().lower()
    value = re.sub(r'[^\w\- ]', '', value)
    return value.replace(' ', separator)


def to_html(md_path: Path) -> str:
    text = md_path.read_text(encoding='utf-8')
    text = re.sub(r'\[(操作說明[^\]]*?)\.md\]', r'[\1.pdf]', text)          # 互相參照（文字與連結）改指向 PDF
    text = re.sub(r'\]\((操作說明[^)]*?)\.md\)', r'](\1.pdf)', text)
    body = markdown.markdown(text, extensions=['tables', 'fenced_code', 'sane_lists', 'toc'],
                             extension_configs={'toc': {'slugify': slugify}}, tab_length=2)   # md 子清單縮排 2～3 格
    body = body.replace('src="images/', f'src="{(md_path.parent / "images").resolve().as_uri()}/')      # html 在暫存資料夾
    return (f'<!doctype html><html lang="zh-Hant"><head><meta charset="utf-8"><title>{md_path.stem}</title>'
            f'<style>{CSS}</style></head><body>{body}</body></html>')


def find_browser(explicit: str = '') -> str:
    candidates = [explicit] if explicit else []
    candidates += [
        r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe',
        r'C:\Program Files\Microsoft\Edge\Application\msedge.exe',
        r'C:\Program Files\Google\Chrome\Application\chrome.exe',
        '/opt/pw-browsers/chromium',
        shutil.which('chromium') or '', shutil.which('chromium-browser') or '', shutil.which('google-chrome') or '',
    ]
    for c in candidates:
        if c and Path(c).is_file():
            return c
    sys.exit('找不到 Edge／Chrome／Chromium，請以 --browser 指定瀏覽器執行檔')


def print_pdf(browser: str, html_file: Path, pdf_file: Path):
    args = [browser, '--headless', '--disable-gpu', '--no-pdf-header-footer', '--run-all-compositor-stages-before-draw',
            f'--print-to-pdf={pdf_file}', html_file.as_uri()]
    if os.name != 'nt':
        args.insert(2, '--no-sandbox')
    subprocess.run(args, check=True, capture_output=True, timeout=180)
    if not pdf_file.is_file() or pdf_file.stat().st_size == 0:
        sys.exit(f'PDF 產生失敗：{pdf_file}')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--browser', default='')
    parser.add_argument('names', nargs='*', default=list(GUIDES))
    args = parser.parse_args(argv)
    browser = find_browser(args.browser)
    with tempfile.TemporaryDirectory() as tmp:
        for name in args.names:
            src = Path(name).resolve() if name.endswith('.md') else DOCS / f'{name}.md'
            html = Path(tmp) / f'{src.stem}.html'
            html.write_text(to_html(src), encoding='utf-8')
            out = src.with_suffix('.pdf')
            print_pdf(browser, html, out)
            print(f'已產生 {out.name}')


if __name__ == '__main__':
    main()
