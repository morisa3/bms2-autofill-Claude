"""正式規則表的新舊判斷與發佈：雲端與本機誰比較新、能不能覆蓋、發佈前檢查。

- 版號（rules_rev）：管理員每次發佈加 1，寫在雲端與規則表檔案屬性裡，跟著檔案走。
- 內容指紋：上次同步時兩邊的內容，用來判斷之後是哪一邊改過（版號相同但有人直接改 Excel 或試算表時也看得出來）。
分不出新舊時一律保留本機，不自動覆蓋。"""
from __future__ import annotations

import hashlib
import json
import re
import zipfile
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.packaging.custom import IntProperty

from .rule_cloud import CLOUD_AUX_SHEETS, RulesCloudError, read_local_rules_workbook_for_upload
from .rules_v2 import V3_UNIT_COLUMNS

REV_NAME = 'rules_rev'
class NewerCloud(RulesCloudError):
    """雲端版號比本機新：發佈會蓋掉別人（或另一台電腦）發佈的內容，需要管理員確認。"""


SAME, DOWNLOAD, KEEP = 'same', 'download', 'keep'
BATCH = 6


def _cell(value) -> str:
    if value is None or value == '':
        return ''
    if isinstance(value, bool):
        return 'TRUE' if value else 'FALSE'
    if isinstance(value, (int, float)):
        return f'{float(value):.6g}'
    return str(value).replace('\r\n', '\n').strip()


def fingerprint(sheets) -> str:
    """規則內容的指紋：只看儲存格內容，不看底色、欄寬與尾端空白列。"""
    digest = hashlib.sha256()
    for sheet in sorted(sheets or (), key=lambda s: str(s.get('name'))):
        name = str(sheet.get('name') or '').strip()
        if not name or name in CLOUD_AUX_SHEETS:
            continue
        rows = []
        for row in sheet.get('rows') or ():
            cells = [_cell(v) for v in row]
            while cells and not cells[-1]:
                cells.pop()
            rows.append(cells)
        while rows and not rows[-1]:
            rows.pop()
        digest.update(json.dumps([name, rows], ensure_ascii=False).encode('utf-8'))
    return digest.hexdigest()


def local_fingerprint(path) -> str:
    return fingerprint(read_local_rules_workbook_for_upload(path))


def read_rev(path) -> int:
    """規則表檔案裡的版號；沒有發佈過或讀不到時是 0。"""
    try:
        with zipfile.ZipFile(path) as package:
            text = package.read('docProps/custom.xml').decode('utf-8')
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        return 0
    found = re.search(rf'<(?:\w+:)?property\b[^>]*\bname="{REV_NAME}"[^>]*>\s*<[^>]+>\s*(\d+)', text)
    return int(found[1]) if found else 0


def set_rev(book, rev: int):
    if REV_NAME in book.custom_doc_props.names:
        del book.custom_doc_props[REV_NAME]
    if rev:
        book.custom_doc_props.append(IntProperty(name=REV_NAME, value=int(rev)))


def write_rev(path, rev: int):
    from .rule_add import save_workbook
    if read_rev(path) != int(rev):
        book = load_workbook(path)
        set_rev(book, rev)
        save_workbook(book, Path(path))


def decide(local: str, cloud: str, local_rev: int, cloud_rev: int, base: dict | None = None, admin: bool = False) -> tuple[str, str]:
    """(處理方式, 原因)。base：上次同步時兩邊的指紋 {'local', 'cloud'}，沒有同步過是空的。"""
    if local == cloud:
        return SAME, ''
    base = base if base and base.get('local') and base.get('cloud') else None
    edited = bool(base) and local != base['local']
    if cloud_rev > local_rev:
        if admin and (edited or not base):               # 管理員還沒發佈的修改不能被蓋掉
            return KEEP, f'雲端版號較新（{cloud_rev}，本機 {local_rev}），但本機可能有還沒發佈的修改'
        return DOWNLOAD, f'雲端版號較新（{cloud_rev}，本機 {local_rev}）'
    if local_rev > cloud_rev:
        return KEEP, f'本機版號較新（{local_rev}，雲端 {cloud_rev}）'
    if base and not edited:
        return (DOWNLOAD, '雲端內容有更新') if cloud != base['cloud'] else (SAME, '')
    if edited:
        return KEEP, '本機規則表在上次同步後改過'
    return KEEP, '雲端與本機內容不同，無法判斷哪一份較新'


def problems(path) -> list[str]:
    """發佈前檢查：有工法卻沒有劣化ID、單價不是數字、劣化ID 重複，或整份讀不到規則。"""
    from . import rules_v2
    found, seen = [], {}
    book = load_workbook(path, read_only=True, data_only=True)
    try:
        for sheet in book:
            if sheet.title in CLOUD_AUX_SHEETS:
                continue
            rows = sheet.iter_rows(values_only=True)
            heads = [str(h or '').strip() for h in next(rows, ())]
            if '劣化ID' not in heads or '維修工法' not in heads:
                continue
            prices = [heads.index(name) for name, _unit in V3_UNIT_COLUMNS if name in heads]
            for number, row in enumerate(rows, 2):
                method, rule_id = row[heads.index('維修工法')], str(row[heads.index('劣化ID')] or '').strip()
                place = f'{sheet.title} 第 {number} 列'
                if method and not rule_id:
                    found.append(f'{place}：沒有劣化ID')
                for column in prices:
                    value = row[column]
                    try:
                        bad = value not in (None, '') and float(value) < 0
                    except (TypeError, ValueError):
                        bad = True
                    if bad:
                        found.append(f'{place}：{heads[column]}「{value}」不是有效數字')
                if rule_id and rule_id in seen:
                    found.append(f'{place}：劣化ID {rule_id} 與 {seen[rule_id]} 重複')
                elif rule_id:
                    seen[rule_id] = place
    finally:
        book.close()
    if not rules_v2.read_rules(path):
        found.append('讀不到任何規則')
    return found


def _different_sheets(local, cloud) -> str:
    """內容不同的工作表名稱，給確認視窗顯示。"""
    ours = {s['name']: fingerprint([s]) for s in local}
    theirs = {s['name']: fingerprint([s]) for s in cloud}
    names = [n for n in {**ours, **theirs} if ours.get(n) != theirs.get(n)]
    return '、'.join(names[:6]) + (f' 等 {len(names)} 個' if len(names) > 6 else '')


def check_cloud_edits(client, sheets, rev: int, base: dict | None):
    """發佈前先讀雲端：上次同步後有人改過試算表就丟出 NewerCloud，不直接蓋掉。
    （Apps Script 只在被讀取時才知道試算表改過，所以只看版號不夠。）"""
    cloud = client.export_full_rules()
    if not cloud.get('has_full_rules'):                  # 第一次發佈，或上次發佈中斷
        return
    now, cloud_rev = fingerprint(cloud['sheets']), int(cloud.get('rules_rev') or 0)
    if now == fingerprint(sheets):
        return
    edited = bool(base and base.get('cloud')) and now != base['cloud']
    if cloud_rev > rev or edited:
        raise NewerCloud(f'雲端的正式規則在這台電腦上次同步後改過（雲端第 {cloud_rev} 版，本機第 {rev} 版）。\n'
                         f'內容與本機不同的工作表：{_different_sheets(sheets, cloud["sheets"])}')


def publish(client, path, *, base=None, force=False, progress=None) -> dict:
    """管理員把本機規則表發佈成雲端正式版：確認雲端沒有較新的修改 → 開始 → 分批上傳 → 完成（版號加 1、鎖定工作表）。
    途中中斷時雲端標示為發佈中，其他電腦繼續用自己的規則表，重新發佈即可。回傳 {'rev', 'base', 'sheet_url', 'title', 'extra'}。"""
    errors = problems(path)
    if errors:
        more = f'\n…共 {len(errors)} 項' if len(errors) > 8 else ''
        raise RulesCloudError('規則表有問題，沒有發佈：\n' + '\n'.join(errors[:8]) + more)
    sheets = read_local_rules_workbook_for_upload(path)
    rev = read_rev(path)
    if not force:
        check_cloud_edits(client, sheets, rev, base)
    begun = client.begin_publish(rev, force)
    if begun.get('newer'):
        raise NewerCloud(f'雲端是第 {begun.get("rules_rev")} 版，本機是第 {rev} 版')
    for index in range(0, len(sheets), BATCH):
        if progress:
            progress(index, len(sheets))
        client.import_full_rules(sheets[index:index + BATCH], True, begun['publish_id'])
    done = client.finish_publish(begun['publish_id'], [s['name'] for s in sheets], rev)
    cloud = client.export_full_rules()                   # 讀回核對：雲端實際內容，也作為之後判斷新舊的依據
    if not cloud.get('has_full_rules'):
        raise RulesCloudError('已上傳，但讀回時雲端沒有完整規則表，請再發佈一次')
    write_rev(path, int(done['rules_rev']))
    return {'rev': int(done['rules_rev']), 'base': {'local': local_fingerprint(path), 'cloud': fingerprint(cloud['sheets'])},
            'sheet_url': done.get('sheet_url', ''), 'title': done.get('title', ''), 'extra': done.get('extra') or [],
            'count': len(sheets)}
