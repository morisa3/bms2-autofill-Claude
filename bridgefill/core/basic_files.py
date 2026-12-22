"""基本資料檔的橋梁識別：同鄉鎮同名的橋（含改建換新 ID）存檔不互相覆蓋、讀取不拿錯、清舊檔不誤刪。

檔名平常是 {日期}-{橋名}-基本資料.json；同一天已有另一座同名橋的檔案時，改用 {日期}-{二代系統ID}-{橋名}-基本資料.json。
"""
import json
import re
from pathlib import Path

SUFFIX = '-基本資料.json'
_DATE = r'\d{4}-\d{2}-\d{2}-'


def _values(data):
    values = data.get('values')
    return values if isinstance(values, dict) else data


def basic_inventory(data):
    """基本資料檔的二代系統ID：存檔時記錄的 ID，沒有時用網頁上的「系統ID」欄；都沒有回傳空白。"""
    if not isinstance(data, dict):
        return ''
    values = _values(data)
    found = data.get('inventory_id') or values.get('inventory_id')
    for key in ('cad', 'site_fields'):
        fields = values.get(key)
        if not found and isinstance(fields, dict):
            found = fields.get('系統ID')
    return str(found or '').strip()


def same_bridge(one, two):
    """兩份同名的基本資料是不是同一座橋：True／False；資料不足以判斷回傳 None。
    兩邊都有 ID 時只看 ID；缺 ID 時，橋長與跨距分配都有值且完全相同才算同一座。"""
    a, b = basic_inventory(one), basic_inventory(two)
    if a and b:
        return a == b
    if not isinstance(one, dict) or not isinstance(two, dict):
        return None
    pairs = [(str(_values(one).get(k) or '').strip(), str(_values(two).get(k) or '').strip())
             for k in ('total_length', 'distribution')]
    return True if all(x and x == y for x, y in pairs) else None


def read_basic(path):
    """讀基本資料檔。內容損壞回傳空 dict；檔案暫時讀不到（被占用等）拋出 OSError。"""
    try:
        data = json.loads(Path(path).read_text(encoding='utf-8'))
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def basic_target(path, data):
    """這份基本資料要存的位置：同名檔案已存在且不能確認是同一座橋時，檔名加上二代系統ID，不覆蓋對方。"""
    path = Path(path)
    ident = basic_inventory(data)
    if not ident or not path.exists():
        return path
    try:
        saved = read_basic(path)
    except OSError:
        saved = None
    if saved == {} or same_bridge(saved, data):       # 損壞的檔案、同一座橋：直接更新
        return path
    return path.with_name(f'{path.name[:11]}{ident}-{path.name[11:]}')


def older_basics(new_path, data):
    """同資料夾內、同一座橋較舊的基本資料檔 → ([(路徑, 內容)], [無法確認是否同一座而保留的路徑])。"""
    new_path = Path(new_path)
    ident = basic_inventory(data)
    tail = new_path.name[11:]
    if ident and tail.startswith(f'{ident}-'):
        tail = tail[len(ident) + 1:]
    pattern = re.compile(_DATE + r'(\d+-)?' + re.escape(tail) + r'$')
    old, unsure = [], []
    for path in sorted(new_path.parent.glob(f'*{SUFFIX}'), reverse=True):
        match = pattern.match(path.name)
        if path == new_path or not match:
            continue
        try:
            saved = read_basic(path)
        except OSError:
            continue
        if match[1] and basic_inventory(saved) != match[1][:-1]:
            continue                                  # 橋名本身以數字開頭的另一座橋
        same = True if saved == {} else same_bridge(saved, data)
        if same:
            old.append((path, saved))
        elif same is None:
            unsure.append(path)
    return old, unsure


def pick_basic(paths, inventory=''):
    """依序讀候選檔，回傳第一份可用的 (路徑, 基本資料)；已知這座橋的 ID 時，ID 相符的優先，記錄為別座橋的不用。
    都沒有回傳 (None, {})。"""
    inventory, spare = str(inventory or '').strip(), (None, {})
    for path in paths:
        try:
            data = read_basic(path)
        except OSError:
            continue
        if not data:
            continue
        found = basic_inventory(data)
        if not inventory or found == inventory:
            return path, data
        if not found and spare[0] is None:
            spare = path, data
    return spare
