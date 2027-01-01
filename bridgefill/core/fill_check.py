"""本期資料填了沒有：只看掃描檔（不連網），判斷檢測員意見是否空白、缺失有沒有漏填、構件有沒有漏檢。

意見分四種：空白、只有淨高（自檢橋梁核對前常見）、委外的一句話「依…」（算有意見，只提醒沒有淨高）、已填。"""
from __future__ import annotations

import re
import unicodedata

OPINION_KEY = '檢測員意見'                # 與 opinion_state.KEY 相同；不引用它，避免循環引用
BLANK, HEIGHT_ONLY, OUTSOURCED, FULL = 'blank', 'height', 'outsourced', 'full'
OPINION_TEXT = {BLANK: '意見空白', HEIGHT_ONLY: '意見只有淨高', OUTSOURCED: '委外意見', FULL: '意見已填'}
HEIGHT_PART = re.compile(r'(?:本期|前期)?(?:[梁橋]下[/／、及與]?)*(?:最小)?淨高.*$')
SPAN_PART = re.compile(r'(?i)(?<![A-Z0-9])(?:P\s*\d+|H)\s*[=:]\s*(?:約\s*)?(?:\d+(?:\.\d+)?|[_【][^、,;；\s]*)?\s*(?:m|公尺)?')
NUMBERING = re.compile(r'^\s*[(（]?\d{1,2}\s*[.、)）]\s*')


def opinion_kind(text) -> tuple[str, bool]:
    """檢測員意見 → (種類, 有沒有寫淨高數值)。"""
    text = unicodedata.normalize('NFKC', str(text or '')).strip()
    after = text[text.find('淨高'):] if '淨高' in text else ''
    has_height = bool(re.search(r'\d+(?:\.\d+)?\s*(?:m|公尺)|[=:]\s*\d', after, re.I))
    left = []
    for line in text.splitlines():
        line = NUMBERING.sub('', SPAN_PART.sub('', HEIGHT_PART.sub('', line))).strip()
        if len(re.findall(r'[\u4e00-\u9fffA-Za-z]', line)) >= 2:      # 只剩標點、編號的不算意見
            left.append(line)
    if not left:                                       # 沒寫「淨高」兩字、只有 P1=3.2m 的也算只有淨高
        has_height = has_height or bool(re.search(r'(?i)(?:P\s*\d+|H)\s*[=:]\s*(?:約\s*)?\d', text))
        return (HEIGHT_ONLY if '淨高' in text or has_height else BLANK), has_height
    if len(left) == 1 and left[0].startswith('依') and len(left[0]) <= 40 and not has_height:
        return OUTSOURCED, False
    return FULL, has_height


def blank_defects(scan) -> list[str]:
    """本期缺失有漏填欄位的 → [建議維修工法 ID 或 der_id]；讀取失敗（沒有欄位）的不算漏填。"""
    from .matching import missing_fields
    found = []
    for row in scan.get('rows') or []:
        for defect in (row.get('defects') or []) if isinstance(row, dict) else []:
            fields = defect.get('fields') if isinstance(defect, dict) else None
            if not fields or defect.get('status') != '缺失':
                continue
            deru = str(defect.get('deru') or '') + '____'

            def value(key, fields=fields, deru=deru):
                text = str(fields.get(key) or '').strip()
                return text or (deru['deru'.index(key)] if key in ('d', 'e', 'r', 'u') else '')
            if missing_fields(value):
                found.append(str(defect.get('method_id') or defect.get('der_id') or ''))
    return found


def summarize(scan) -> dict:
    """掃描檔 → 存進索引的摘要。"""
    rows = [r for r in scan.get('rows') or [] if isinstance(r, dict)]
    kind, height = opinion_kind((scan.get('header') or {}).get('檢測員意見'))
    return {'opinion': kind, 'height': height, 'blank': blank_defects(scan),
            'rows': len(rows), 'unchecked': sum(1 for r in rows if r.get('uninspected'))}


def done_by_program(entries) -> dict:
    """填寫進度檔的 entries → 程式已寫入網站的項目（掃描之後才填的，不再算漏填）。"""
    done = [k for k, e in entries.items() if isinstance(e, dict) and e.get('status') == '已完成']
    return {'opinion': OPINION_KEY in done, 'defects': [k.partition(':')[2] for k in done if k.startswith('本期:')]}


def gaps(summary, done=None) -> dict:
    """摘要＋程式已寫入的項目 → {'need': 有沒有要補的, 'text': 顯示文字, 'rank': 排序（越小越急）, 'note': 補充說明}。"""
    if not summary:
        return {}
    done = done or {}
    kind = FULL if done.get('opinion') else summary.get('opinion')
    left = len([i for i in summary.get('blank') or [] if i not in set(done.get('defects') or [])])
    rows, unchecked = summary.get('rows') or 0, summary.get('unchecked') or 0
    empty = bool(rows) and unchecked == rows
    parts = ['構件都還沒檢測'] if empty else []
    if kind in (BLANK, HEIGHT_ONLY):
        parts.append(OPINION_TEXT[kind])
    if left:
        parts.append(f'漏填 {left} 筆')
    if unchecked and not empty:
        parts.append(f'漏檢 {unchecked} 個')
    if parts:
        return {'need': True, 'text': '、'.join(parts), 'rank': 0 if empty else 1 if kind in (BLANK, HEIGHT_ONLY) else 2, 'note': ''}
    no_height = not done.get('opinion') and not summary.get('height')
    return {'need': False, 'text': '✓ 委外，沒有淨高' if kind == OUTSOURCED else '✓ 都有資料', 'rank': 3 if kind == OUTSOURCED else 4,
            'note': '意見裡沒有淨高' if no_height else ''}


def early_text(header) -> str:
    """本期主頁面一讀到就能說的一句話。"""
    kind, height = opinion_kind(header.get('檢測員意見'))
    return OPINION_TEXT[kind] + ('' if height or kind == BLANK else '（沒有淨高）')
