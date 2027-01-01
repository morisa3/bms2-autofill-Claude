"""批次作業（掃描、同步）的結果文字：成功的只寫座數，只列出沒有完成的橋；橋再多，訊息也不會超出螢幕。"""
from __future__ import annotations

from collections import Counter

LIMIT = 15
GOOD = ('已掃描', '完成')


def unique_labels(names, places) -> list[str]:
    """結果以橋名為鍵：同名橋加上鄉鎮（仍相同再加序號），避免互相蓋掉而少算座數。"""
    count, used, out = Counter(names), Counter(), []
    for name, place in zip(names, places):
        label = f'{name}（{place}）' if count[name] > 1 and place else name
        used[label] += 1
        out.append(label if used[label] == 1 else f'{label}-{used[label]}')
    return out


def _kind(text) -> str:
    """失敗：連線逾時 → 失敗；其餘照原文。"""
    return str(text).split('：', 1)[0].replace('（見紀錄）', '')


def _others(results):
    return [(name, text) for name, text in results.items() if text not in GOOD]


def counts(results) -> str:
    """已掃描 296 座、失敗 2 座"""
    return '、'.join(f'{kind} {n} 座' for kind, n in Counter(_kind(v) for v in results.values()).items())


def names_text(names, limit=LIMIT) -> str:
    names = list(names)
    return '、'.join(names[:limit]) + (f'…等 {len(names)} 座' if len(names) > limit else '')


def brief(results) -> str:
    """一行摘要：座數，加上沒有完成的橋名。"""
    others = [name for name, _text in _others(results)]
    return counts(results) + (f'（{names_text(others, 5)}）' if others else '')


def log_text(results) -> str:
    """紀錄用：座數，加上每一座沒有完成的原因。"""
    return counts(results) + ''.join(f'\n　・{name}：{text}' for name, text in _others(results))


def body(results, limit=LIMIT) -> str:
    """對話框用：座數，加上最多 limit 座沒有完成的橋與原因。"""
    others = _others(results)
    lines = [f'・{name}：{" ".join(str(text).split())[:80]}' for name, text in others[:limit]]
    if len(others) > limit:
        lines.append(f'…另 {len(others) - limit} 座，請看下方「紀錄」')
    return counts(results) + ('\n\n' + '\n'.join(lines) if lines else '')


def gaps_text(gaps, limit=LIMIT) -> str:
    """掃描後網站資料還要補的橋：[(橋名, 缺什麼)]；沒有回傳空白。"""
    if not gaps:
        return ''
    lines = [f'・{name}：{text}' for name, text in gaps[:limit]]
    if len(gaps) > limit:
        lines.append(f'…另 {len(gaps) - limit} 座')
    return f'\n\n網站資料待補 {len(gaps)} 座（歷史紀錄按「待補資料」可看全部）：\n' + '\n'.join(lines)
