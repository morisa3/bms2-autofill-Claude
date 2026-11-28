"""v5.0 統一資料夾分類與檔名規範（純核心模組，不依賴 Qt）。

scan\\（前期與基本資料，長期跨橋共用）：
  scan\\{縣市政府}\\{表中鄉鎮市(帶入數字)}\\pre-brigdedata\\{日期}-{橋名}-前期.json
  scan\\{縣市政府}\\{表中鄉鎮市(帶入數字)}\\pre-brigdeFEdata\\{日期}-{橋名}-基本資料.json

temp\\（本期作業資料，比照相同縣市／鄉鎮市階層）：
  temp\\{縣市政府}\\{表中鄉鎮市(帶入數字)}\\now-brigdedata\\{日期}-{橋名}-本期.json
  temp\\{縣市政府}\\{表中鄉鎮市(帶入數字)}\\now-check\\{日期}-{橋名}-核對.json
  temp\\{縣市政府}\\{表中鄉鎮市(帶入數字)}\\now-output\\{日期}-{橋名}-完成.json
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

from .bridge_photos import government

# scan\ 下層資料夾（使用者指定名稱）
PRIOR_FOLDER = 'pre-brigdedata'
BASIC_FOLDER = 'pre-brigdeFEdata'

# temp\ 下層資料夾（使用者指定名稱）
NOW_DATA_FOLDER = 'now-brigdedata'
NOW_CHECK_FOLDER = 'now-check'
NOW_OUTPUT_FOLDER = 'now-output'

DEFAULT_COUNTY = '未分縣市'
DEFAULT_TOWNSHIP = '未分鄉鎮'


def safe_segment(name: str) -> str:
    return ''.join('_' if ch in '\\/:*?"<>|' else ch for ch in str(name or '').strip())


def resolve_county(agency: str = '', header: dict | None = None, fallback: str = '') -> str:
    """解析縣市政府資料夾名稱（例：雲林縣政府、南投縣政府）。"""
    header = header or {}
    for candidate in (
        agency,
        header.get('管理機關'),
        header.get('所在地'),
        header.get('所在縣市'),
        fallback,
    ):
        gov = government(str(candidate or '').strip())
        if gov:
            return safe_segment(gov)
    return DEFAULT_COUNTY


def resolve_township_folder(sheet: str = '', header: dict | None = None, fallback: str = '') -> str:
    """解析表中鄉鎮市資料夾名稱（保留總表前綴歸類數字，例：13.莿桐、01.斗六）。"""
    header = header or {}
    for candidate in (
        sheet,
        header.get('總表鄉鎮'),
        header.get('工作表'),
        fallback,
        header.get('所在鄉區'),
        header.get('所在區鄉'),
    ):
        txt = str(candidate or '').strip()
        if txt:
            return safe_segment(txt)
    place = str(header.get('所在地') or '').strip()
    if place:
        m = re.match(r'^.{2,3}[縣市]\s*(.+)$', place)
        if m and m.group(1).strip():
            return safe_segment(m.group(1).strip())
    return DEFAULT_TOWNSHIP


def scan_bucket(store_dir: str | Path, county: str, township: str, kind: str) -> Path:
    """scan\\{縣市政府}\\{表中鄉鎮市}\\{pre-brigdedata|pre-brigdeFEdata}。"""
    c = safe_segment(county) or DEFAULT_COUNTY
    t = safe_segment(township) or DEFAULT_TOWNSHIP
    return Path(store_dir) / c / t / kind


def temp_bucket(temp_dir: str | Path, county: str, township: str, kind: str) -> Path:
    """temp\\{縣市政府}\\{表中鄉鎮市}\\{now-brigdedata|now-check|now-output}。"""
    c = safe_segment(county) or DEFAULT_COUNTY
    t = safe_segment(township) or DEFAULT_TOWNSHIP
    return Path(temp_dir) / c / t / kind


def prior_file_path(store_dir: str | Path, county: str, township: str, date: str, bridge: str) -> Path:
    d = str(date or '').strip() or datetime.now().strftime('%Y-%m-%d')
    fname = safe_segment(f'{d}-{bridge}-前期.json')
    return scan_bucket(store_dir, county, township, PRIOR_FOLDER) / fname


def basic_file_path(store_dir: str | Path, county: str, township: str, date: str, bridge: str) -> Path:
    d = str(date or '').strip() or datetime.now().strftime('%Y-%m-%d')
    fname = safe_segment(f'{d}-{bridge}-基本資料.json')
    return scan_bucket(store_dir, county, township, BASIC_FOLDER) / fname


def current_file_path(temp_dir: str | Path, county: str, township: str, date: str, bridge: str) -> Path:
    d = str(date or '').strip() or datetime.now().strftime('%Y-%m-%d')
    fname = safe_segment(f'{d}-{bridge}-本期.json')
    return temp_bucket(temp_dir, county, township, NOW_DATA_FOLDER) / fname


def check_file_path(temp_dir: str | Path, county: str, township: str, date: str, bridge: str) -> Path:
    d = str(date or '').strip() or datetime.now().strftime('%Y-%m-%d')
    fname = safe_segment(f'{d}-{bridge}-核對.json')
    return temp_bucket(temp_dir, county, township, NOW_CHECK_FOLDER) / fname


def output_file_path(temp_dir: str | Path, county: str, township: str, date: str, bridge: str) -> Path:
    d = str(date or '').strip() or datetime.now().strftime('%Y-%m-%d')
    fname = safe_segment(f'{d}-{bridge}-完成.json')
    return temp_bucket(temp_dir, county, township, NOW_OUTPUT_FOLDER) / fname


def temp_root_of(scan_dir: str | Path) -> Path:
    """從 scan_dir（如 temp\\scan 或自訂測試路徑）推回 temp 根目錄。"""
    p = Path(scan_dir)
    return p.parent if p.name.lower() == 'scan' else p


def sibling_check_for_current(current_path: str | Path, bridge: str, date: str) -> Path | None:
    """若 current_path 位於 ...\\{縣市}\\{鄉鎮}\\now-brigdedata\\，回傳對應 ...\\now-check\\{日期}-{橋名}-核對.json。"""
    p = Path(current_path)
    if p.parent.name == NOW_DATA_FOLDER:
        fname = safe_segment(f'{date}-{bridge}-核對.json')
        return p.parent.parent / NOW_CHECK_FOLDER / fname
    return None


def sibling_output_for_current(current_path: str | Path, bridge: str, date: str) -> Path | None:
    """若 current_path 位於 ...\\{縣市}\\{鄉鎮}\\now-brigdedata\\，回傳對應 ...\\now-output\\{日期}-{橋名}-完成.json。"""
    p = Path(current_path)
    if p.parent.name == NOW_DATA_FOLDER:
        fname = safe_segment(f'{date}-{bridge}-完成.json')
        return p.parent.parent / NOW_OUTPUT_FOLDER / fname
    return None


def write_completed_output(path: str | Path, payload: dict) -> Path:
    """將核對完成之單一整合資料（比對結果＋淨高＋下橋路徑＋自訂項目＋意見）原子寫入 now-output\\{日期}-{橋名}-完成.json。"""
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix('.tmp')
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding='utf-8')
    tmp.replace(out)
    return out
