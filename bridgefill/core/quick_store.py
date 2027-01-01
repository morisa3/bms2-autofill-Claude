"""快速檢查的結果（user_data\\schedule\\快速檢查.json，以二代系統ID 為鍵）與歷史紀錄的合併。

快速檢查只讀本期主頁面：看得到檢測員意見與漏檢的構件，看不到每筆缺失的欄位。"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from . import fill_check
from .errors import FILE_ERRORS
from .storage import atomic_write_json

FILE = '快速檢查.json'


def load(folder) -> dict:
    try:
        data = json.loads((Path(folder) / FILE).read_text(encoding='utf-8'))
    except FILE_ERRORS:
        return {}
    return {k: v for k, v in data.items() if isinstance(v, dict)} if isinstance(data, dict) else {}


def save(folder, results):
    atomic_write_json(Path(folder) / FILE, results, ensure_ascii=False, indent=1)


def result_of(date, page=None, unchecked=0) -> dict:
    """page：本期主頁面（parse_inspection）；None＝網站還沒有本期檢測。"""
    out = {'at': datetime.now().isoformat(timespec='seconds'), 'date': date if page is not None else ''}
    if page is None:
        return {**out, 'none': True}
    kind, height = fill_check.opinion_kind(page.header.get('檢測員意見'))
    return {**out, 'opinion': kind, 'height': height, 'rows': len(page.rows), 'unchecked': unchecked}


def gaps_of(found) -> dict:
    """只有快速檢查、沒有掃描檔時的結果。"""
    if found.get('none'):
        return {'need': False, 'text': '還沒有本期檢測', 'rank': 5, 'note': ''}
    gaps = fill_check.gaps(found)
    if not gaps['need'] and gaps['rank'] == 4:
        gaps['text'] = '✓ 意見與構件都有'
    gaps['note'] = '；'.join(x for x in (gaps['note'], '沒有檢查缺失欄位，掃描後才知道有沒有漏填') if x)
    return gaps


def apply(item, results):
    """歷史紀錄一筆：快速檢查比掃描新時，用它的意見與漏檢；缺失漏填仍以掃描檔為準。"""
    found = results.get(str(item.get('inventory_id') or item.get('list_id') or '').strip())
    if not found:
        return
    day, mine = found.get('date') or '', str(item.get('date') or '')
    when = f"快速檢查 {found['at'][5:16].replace('T', ' ')}"
    if item.get('unscanned'):
        if day < mine:                                 # 之後總表又有更新的檢測日期（含檢查時還沒有本期）：結果已過時
            return
        gaps = gaps_of(found)
        item['date'] = mine or day
    else:
        if day != mine or found['at'] <= str(item.get('scanned_at') or ''):
            return
        gaps = fill_check.gaps({**(item.get('site_fill') or {}), **found}, item.get('written'))
    item['site_gaps'] = {**gaps, 'note': '；'.join(x for x in (gaps['note'], when) if x)}
    item['checked_at'] = found['at']
