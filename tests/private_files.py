"""找使用者存下的實際檔案（fixtures/private，不進版控）：檔名含真實橋名，測試只寫共同的後段。"""
from pathlib import Path

PRIVATE = Path(__file__).resolve().parents[1] / 'fixtures' / 'private'


def private_file(pattern, folder=PRIVATE / 'pages'):
    """符合樣式的第一個檔案；沒有時回傳不存在的路徑（測試據此略過）。"""
    return next(iter(sorted(Path(folder).glob(pattern))), Path(folder) / '沒有檔案')
