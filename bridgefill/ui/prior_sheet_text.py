"""建立前期資料視窗用的文字小工具：表格顯示的鄉鎮名稱、下橋路徑精簡預覽。"""
from __future__ import annotations

import re

from ..core.scheduler import display_township


def _extract_clean_township(header: dict, folder_parts: tuple[str, ...] = ()) -> str:
    """萃取純文字鄉鎮名稱（去除如 '13.莿桐' 的前綴數字與縣市字樣）。"""
    town = str(header.get('所在鄉區') or header.get('所在區鄉') or '').strip()
    if town:
        return display_township(town)
    place = str(header.get('所在地') or '').strip()
    if place:
        m = re.match(r'^.{2,3}[縣市]\s*(.+)$', place)
        return display_township(m.group(1) if m else place)
    clean_parts = [p for p in folder_parts if p not in ('pre-brigdedata', 'pre-brigdeFEdata', 'brigde-repair', '未分縣市')]
    if len(clean_parts) >= 2:
        return display_township(clean_parts[-1])
    if clean_parts:
        cand = clean_parts[-1]
        if not cand.endswith(('縣政府', '市政府')):
            return display_township(cand)
    return ''


def _short_access_preview(apath: str, aaux: str) -> str:
    """表格內精簡預覽下橋路徑／輔助設備。"""
    p = ' '.join(line.strip() for line in str(apath or '').splitlines() if line.strip())
    a = ' '.join(line.strip() for line in str(aaux or '').splitlines() if line.strip())
    txt = p or a
    if not txt:
        return '—'
    return txt if len(txt) <= 14 else txt[:13] + '…'
