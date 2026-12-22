"""單位主管 → 負責機關對照（個人資料，程式內不附名單）。

存在 user_data\\keys\\單位主管.json；換版或換電腦時 user_data 一起保留／複製，開啟程式即自動讀取。
格式：{"type": "bridgefill-supervisors", "supervisors": {"姓名": ["機關", …]}}；keys 內不限檔名，以 type 辨識，多份時用最新的。
"""
import json
from pathlib import Path

from .storage import atomic_write_json

SUPERVISOR_TYPE = 'bridgefill-supervisors'
SUPERVISOR_FILE = '單位主管.json'


def parse(data):
    """設定內容 → {姓名: [機關]}；不是主管設定或格式錯誤回傳 None。"""
    if not isinstance(data, dict) or data.get('type') != SUPERVISOR_TYPE or not isinstance(data.get('supervisors'), dict):
        return None
    return _clean(data['supervisors'])


def _clean(values):
    if any(not isinstance(v, list) for v in values.values()):
        return None
    return {str(k).strip(): [str(x).strip() for x in v if str(x).strip()] for k, v in values.items() if str(k).strip()}


def _read(path):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return None


def load(path):
    """讀主管設定：path 所在資料夾內最新的一份；沒有設定回傳空 dict（單位主管沿用前期或自行填寫）。"""
    found = []
    for item in Path(path).parent.glob('*.json'):
        values = parse(_read(item))
        if values is not None:
            try:
                found.append((item.stat().st_mtime_ns, item.name, values))
            except OSError:
                continue
    return max(found, key=lambda x: x[:2])[2] if found else {}


def save(path, values):
    """儲存主管設定；姓名或機關空白時拋出 ValueError。"""
    if not values or any(not str(k).strip() or not v or not all(str(x).strip() for x in v) for k, v in values.items()):
        raise ValueError('主管姓名與負責機關不可空白')
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(path, {'type': SUPERVISOR_TYPE, 'supervisors': values}, indent=2, ensure_ascii=False)
    return values


def migrate(path, old_paths):
    """舊版存在 templates\\rules、data 的 supervisors.json 搬進 keys（已有新設定時不搬、不覆蓋）。回傳是否搬移。"""
    if load(path):
        return False
    for old in old_paths:
        data = _read(old)
        values = _clean(data) if isinstance(data, dict) else None
        if not values:
            continue
        try:
            save(path, values)
            Path(old).unlink()
        except (OSError, ValueError):
            continue
        return True
    return False
