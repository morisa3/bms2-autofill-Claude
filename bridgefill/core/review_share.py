"""核對紀錄共用：把一座橋的核對結果（判定、配對、修改值、意見、送出紀錄）轉成可上傳的內容，以及帶回到另一台電腦。

- 不含照片、帳號密碼、前後期掃描內容。
- 以網站的缺失 ID 對應；核對後網站又改過的缺失不帶回，仍列為待核對。
- 送出紀錄一起帶回：同事已寫入的不會再送一次，結果不明的仍要先核對。
"""
from __future__ import annotations

import base64
import copy
import gzip
import hashlib
import json
import re
import zlib
from pathlib import Path

from .bridge_files import ident_of, scan_inventory
from .cloud_call import call
from .county import COUNTIES, county_in
from .errors import FILE_ERRORS
from .fill import DONE, FILL_FIELDS, PENDING, compare, site_fields
from .matching import defects_from_scan, defect_id
from .opinion_state import KEY as OPINION
from .storage import NOW_CHECK_FOLDER, NOW_DATA_FOLDER, book_segment

REVIEW_SCRIPT_VERSION = '1.1.0'                    # templates/scripts/ReviewCode.gs 至少要這個版本
OPEN, CHECKED, FINISHED = '核對中', '已核對', '已完成'
OUTSIDE = '未列入總表'
LINKS_TYPE = 'bridgefill-review-links'             # 連線檔的種類
MAX_SIZE = 8 * 1024 * 1024                         # 解開後的大小上限
BATCH = 20                                         # 補傳：一次上傳的座數
READ_ACTIONS = ('ping', 'get_review', 'list_reviews')
PER_KEY = ('decisions', 'edits', 'manual', 'kept')  # Review 中以缺失 ID 存放的內容


class ReviewShareError(ValueError):
    network = False


class ReviewCloudClient:
    """與「核對紀錄」試算表的 ReviewCode.gs 溝通。"""

    def __init__(self, url, token='', timeout=60):
        self.url, self.token, self.timeout = str(url or '').strip(), str(token or '').strip(), timeout

    def _call(self, payload):
        return call(self.url, {**payload, 'token': self.token}, timeout=self.timeout, error_type=ReviewShareError,
                    name='核對紀錄', read_only=payload.get('action') in READ_ACTIONS)

    def ping(self):
        return self._call({'action': 'ping'})

    def get(self, ident, date):
        """一座橋的核對紀錄；沒有就回傳 None。"""
        return self._call({'action': 'get_review', 'id': str(ident), 'date': str(date)}).get('record')

    def listing(self):
        """全部紀錄的摘要（不含核對內容）。"""
        return self._call({'action': 'list_reviews'}).get('records') or []

    def put(self, records):
        """上傳；回傳每一筆的結果 [{id, date, rev} 或 {id, date, conflict: 雲端摘要}]。"""
        return self._call({'action': 'put_reviews', 'records': list(records)}).get('results') or []

    def arrange(self, book, bridges):
        """依這份總表的鄉鎮與序號重新排列；只動位置與橋名，不動同一份試算表裡其他總表的橋。"""
        return self._call({'action': 'arrange_book', 'book': str(book), 'bridges': list(bridges)})


# ---------------------------------------------------------------- 內容
def build(review, entries, scan):
    """review：Review.to_dict()；entries：填寫進度檔的內容；scan：本期掃描。"""
    site = {f'本期:{defect_id(d)}': [site_fields(d)[k] for k in FILL_FIELDS] for d in defects_from_scan(scan or {}, '本期')}
    sent = {}
    for key, entry in (entries or {}).items():
        if entry.get('status') in (DONE, PENDING) or entry.get('written'):
            sent[key] = {k: entry[k] for k in ('status', 'at', 'target', 'written') if entry.get(k)}
    return {'v': 1, 'review': copy.deepcopy(review), 'sent': sent, 'site': site,
            'site_opinion': str(((scan or {}).get('header') or {}).get(OPINION) or '').strip()}


def _human(content):
    """人做過的內容：程式自動判定、還沒確認的不算。"""
    review = content.get('review') or {}
    found = {'decisions': {k: v for k, v in (review.get('decisions') or {}).items() if v.get('at')}}
    for name in ('edits', 'manual', 'kept', 'links', 'splits', 'skipped'):
        if review.get(name):
            found[name] = review[name]
    found['sent'] = {k: [v.get('status'), v.get('written') or v.get('target')] for k, v in (content.get('sent') or {}).items()}
    return {k: v for k, v in found.items() if v}


def has_work(content) -> bool:
    return bool(_human(content))


def digest(content) -> str:
    """核對內容的指紋：用來判斷這台電腦的內容和上次上傳／帶回時是否相同。"""
    review = content.get('review') or {}
    data = {**_human(content), 'finished': finished(content)}          # 意見草稿開 ③ 就會重組，不算；寫入網站後在 sent
    done = set(data.get('sent') or ()) | set(review.get('manual') or ())
    data['edits'] = {k: v for k, v in (review.get('edits') or {}).items() if k not in done}      # 重新掃描後會清掉已寫入的修改
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()[:24]


def finished(content) -> bool:
    """同步總表時 ①②③ 都已完成（已填入系統填寫完成日期）。"""
    state = (content.get('review') or {}).get('list_sync') or {}
    return bool(state.get('time')) and not state.get('pending')


def left_count(content) -> int:
    """還沒確認的筆數；整座認可已完成時為 0。"""
    review = content.get('review') or {}
    if 'fix' in (review.get('skipped') or {}):
        return 0
    return sum(not v.get('at') for v in (review.get('decisions') or {}).values())


def status_of(content) -> str:
    return FINISHED if finished(content) else OPEN if left_count(content) else CHECKED


def worth_sharing(content) -> bool:
    """全部核對完、已送出過或同步過總表才上傳；核對到一半的不傳。"""
    review = content.get('review') or {}
    return has_work(content) and (not left_count(content) or bool(content.get('sent')) or bool(review.get('list_sync')))


def pack(content) -> str:
    raw = json.dumps(content, ensure_ascii=False, separators=(',', ':'), sort_keys=True).encode('utf-8')
    return base64.b64encode(gzip.compress(raw, mtime=0)).decode('ascii')


def unpack(text) -> dict:
    try:
        opened = zlib.decompressobj(16 + zlib.MAX_WBITS)
        raw = opened.decompress(base64.b64decode(str(text or ''), validate=True), MAX_SIZE)
        if opened.unconsumed_tail or not opened.eof:
            raise ReviewShareError('核對紀錄的內容過大或不完整')
        content = json.loads(raw.decode('utf-8'))
    except (ValueError, zlib.error) as error:
        raise ReviewShareError(f'核對紀錄的內容讀不出來：{error}') from error
    if not isinstance(content, dict) or not isinstance(content.get('review'), dict):
        raise ReviewShareError('核對紀錄的內容格式不正確')
    if content.get('v') != 1:
        raise ReviewShareError('這份核對紀錄由較新版的程式上傳，請先更新程式')
    return content


def make_record(content, *, ident, date, name, person, place=('', '', ''), rev=0, book='') -> dict:
    """上傳用的一筆。place：總表的（工作表, 序號, 橋名）。"""
    sheet, serial, listed = place
    return {'id': ident_of(ident), 'date': str(date), 'book': book_segment(book) if book else '', 'name': str(listed or name), 'sheet': str(sheet), 'serial': str(serial),
            'person': str(person), 'status': status_of(content), 'count': len((content.get('review') or {}).get('decisions') or {}),
            'left': left_count(content), 'base_rev': int(rev or 0), 'data': pack(content)}


# ---------------------------------------------------------------- 帶回
def _same(actual, expected) -> bool:
    return isinstance(expected, dict) and not compare(actual, expected)


def adopt(content, scan):
    """依這台電腦的本期掃描帶回：回傳（審查內容, 送出紀錄, 網站改過而不帶回的筆數）。"""
    review, sent = copy.deepcopy(content['review']), copy.deepcopy(content.get('sent') or {})
    base = content.get('site') or {}
    changed = 0
    for defect in defects_from_scan(scan or {}, '本期'):
        key, now = f'本期:{defect_id(defect)}', site_fields(defect)
        if key not in base:
            continue                                # 核對後才新增的缺失：本來就沒有核對結果
        entry = sent.get(key) or {}
        planned = {**dict(zip(FILL_FIELDS, base[key])), **((review.get('manual') or {}).get(key) or (review.get('edits') or {}).get(key) or {})}
        if _same(now, dict(zip(FILL_FIELDS, base[key]))) or _same(now, entry.get('written') or entry.get('target')) or _same(now, planned):
            continue
        changed += 1
        sent.pop(key, None)
        for part in PER_KEY:
            (review.get(part) or {}).pop(key, None)
    entry, now = sent.get(OPINION) or {}, str(((scan or {}).get('header') or {}).get(OPINION) or '').strip()
    wrote = str(((entry.get('written') or entry.get('target') or {}).get(OPINION)) or '').strip()
    if entry and now not in ('', str(content.get('site_opinion') or '').strip(), wrote):
        sent.pop(OPINION)                           # 網站的意見又改過：以網站為準
        review['opinion'] = {}
        changed += 1
    if changed:
        review['list_sync'] = {}
        review['skipped'] = {}
    return review, sent, changed


# ---------------------------------------------------------------- 本機檔案
def files_of(scan_path):
    """本期掃描檔 → （核對檔, 填寫進度檔）。"""
    path = Path(scan_path)
    if path.parent.name != NOW_DATA_FOLDER or not path.name.endswith('-本期.json'):
        return None
    folder, stem = path.parent.parent / NOW_CHECK_FOLDER, path.name[:-len('本期.json')]
    return folder / f'{stem}核對.json', folder / f'{stem}填寫.json'


def fill_file_of(check):
    check = Path(check)
    return check.with_name(check.name.replace('-核對.json', '-填寫.json'))


def local_content(check, scan):
    """本機核對檔與填寫進度檔 → 內容；沒有核對檔時丟出 FileNotFoundError。"""
    fill = fill_file_of(check)
    entries = json.loads(fill.read_text(encoding='utf-8')).get('entries') or {} if fill.is_file() else {}
    return build(json.loads(Path(check).read_text(encoding='utf-8')), entries, scan)


def read_local(scan_path):
    """讀一座橋的本機檔案 → （內容, 二代系統ID, 檢測日期, 橋名）；沒有核對檔時丟出 FileNotFoundError。"""
    pair = files_of(scan_path)
    if pair is None:
        raise FileNotFoundError(f'舊版位置的掃描檔，需要重新下載：{Path(scan_path).name}')
    scan = json.loads(Path(scan_path).read_text(encoding='utf-8'))
    head = scan.get('header') or {}
    return local_content(pair[0], scan), scan_inventory(scan), str(head.get('檢測日期') or ''), str(head.get('橋梁名稱') or '')


def place_in(index, ident) -> tuple[str, str, str]:
    """總表（檢測進度計算的索引）中這座橋的（工作表, 序號, 橋名）；沒有總表資料時全空白，總表沒有這座橋時放到「未列入總表」。"""
    rows = (index or {}).get('bridges') or []
    if not rows:
        return '', '', ''
    row = next((r for r in rows if ident_of(r.get('id')) == ident_of(ident)), None)
    if row is None:
        return OUTSIDE, '', ''
    return str(row.get('sheet') or ''), str((index.get('serial_by_id') or {}).get(ident_of(ident)) or ''), str(row.get('name') or '')


def order_of(index) -> list[dict]:
    """重新排列用：總表每座橋的鄉鎮、序號與橋名。"""
    serials = (index or {}).get('serial_by_id') or {}
    return [{'id': ident_of(r.get('id')), 'name': str(r.get('name') or ''), 'sheet': str(r.get('sheet') or ''),
             'serial': str(serials.get(ident_of(r.get('id'))) or '')} for r in (index or {}).get('bridges') or [] if ident_of(r.get('id'))]


# ---------------------------------------------------------------- 連線
def clean_links(raw) -> dict:
    """{組名: {url, token, sheet_url, books: 另外歸到這裡的總表, skip: 不歸到這裡的總表}}；沒有網址的略過。
    組名是「臺中市」（不分年度）或「116年臺中市」（只給 116 年度的總表）。
    10.3.000.0 以總表名稱為單位的連線（名稱不是縣市）照樣可用。"""
    found = {}
    for name, entry in (raw.items() if isinstance(raw, dict) else ()):
        if isinstance(entry, dict) and str(entry.get('url') or '').strip().lower().startswith(('https://', 'http://')) and str(name).strip():
            found[str(name).strip()] = {**{k: str(entry.get(k) or '').strip() for k in ('url', 'token', 'sheet_url', 'list_url')},
                                        **{k: _names(entry.get(k)) for k in ('books', 'skip')}}
    return found


def _names(raw) -> list[str]:
    return [str(n).strip() for n in raw if str(n).strip()] if isinstance(raw, (list, tuple)) else []


def _listed(link, field, book) -> bool:
    return book_segment(book) in {book_segment(n) for n in _names(link.get(field))}


def year_in(text) -> str:
    """名稱裡唯一的民國年度（116年、116年度、開頭的 116，或 2027 年）；沒有或超過一個回傳空白。"""
    text = str(text or '')
    found = {y for y in re.findall(r'(?<!\d)(1\d\d)(?=\s*年)', text)} | {str(int(y) - 1911) for y in re.findall(r'(?<!\d)(20[2-9]\d)(?=\s*年)', text)}
    if not found:
        found = set(re.findall(r'^\s*(1\d\d)(?!\d)', text))
    return found.pop() if len(found) == 1 else ''


def group_name(county, year='') -> str:
    return f'{year}年{county}' if year else county


def split_group(name) -> tuple[str, str]:
    """組名 →（縣市, 年度）；不是「116年臺中市」這種寫法時年度空白。"""
    found = re.fullmatch(r'(1\d\d)年(.+)', str(name))
    return (found[2], found[1]) if found and found[2] in COUNTIES else (name, '')


def group_of(links, book, list_url='') -> str:
    """這份總表歸到哪一組：先看指定的，再比連線名稱，再從總表名稱判斷；縣市與年度都相同的優先，沒有才用該縣市不分年度的。
    都沒有就回傳空白。"""
    links = links or {}
    if book:
        chosen = next((k for k, v in links.items() if _listed(v, 'books', book)), '')
        named = next((k for k in links if book_segment(k) == book_segment(book)), '')
        county = county_in(book)
        for name in (chosen, named, group_name(county, year_in(book)), county):
            if name in links and (name == chosen or not _listed(links[name], 'skip', book)):
                return name
    return next((k for k, v in links.items() if list_url and v.get('list_url') == list_url and not (book and _listed(v, 'skip', book))), '')


def link_for(links, book, list_url=''):
    """這份總表的核對紀錄連線；沒有回傳 None。"""
    links = {k: v for k, v in (links or {}).items() if v.get('url')}
    return links.get(group_of(links, book, list_url))


def assign(links, book, group, on=True, every=None):
    """把一份總表歸到某一組，或從這一組拿掉（直接改 links）。every：連同還沒填網址的各組，指定的總表只留在一組。"""
    def drop(entry, field):
        entry[field] = [n for n in _names(entry.get(field)) if book_segment(n) != book_segment(book)]

    if on:
        for entry in (every or links).values():
            drop(entry, 'books')
        drop(links[group], 'skip')
        if group_of(links, book) != group:
            links[group]['books'].append(book)
        return
    drop(links[group], 'books')
    if group_of(links, book) == group:
        links[group].setdefault('skip', []).append(book)


def by_county(links) -> dict:
    """把 10.3.000.0 以總表為單位的連線改成以縣市為單位；看不出縣市，或同縣市已有另一個網址時維持原樣。"""
    found = {}
    for name, entry in links.items():
        county = '' if split_group(name)[1] else county_in(name)
        if county and county != name and (links.get(county) or found.get(county) or entry).get('url') == entry.get('url'):
            found.setdefault(county, links.get(county) or {**entry, 'list_url': ''})
        else:
            found[name] = entry
    return found


def read_links(path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8-sig'))
    except FILE_ERRORS as error:
        raise ReviewShareError(f'無法讀取連線設定檔：{error}') from error
    links = clean_links(data.get('review_links')) if isinstance(data, dict) else {}
    if not links:
        raise ReviewShareError('這個檔案不是核對紀錄的連線設定')
    return links


def write_links(path, links):
    from .storage import atomic_write_json
    return atomic_write_json(path, {'type': LINKS_TYPE, 'review_links': clean_links(links)})
