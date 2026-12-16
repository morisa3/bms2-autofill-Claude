"""前後期並排比對檢核核心引擎（純核心模組，不依賴 Qt）。

用途：
- 將同一座橋的「前期檢測紀錄」與「本期填寫完成（含人工修改與套用規則後最新值）」
  依官方構件順序逐構件左右並排整理，提供如同報表左右攤開般的最終檢核體驗。
- 構件內位置名稱統一格式化為：橋頭(A1)、橋尾(A2)、P1、P2…、S1、S2…
  （含細部子編號如 P1/P01N-1、S1/G1；河道顯示河川名稱；其他顯示設施類別），
  並嚴格依照「橋頭(A1) → 橋尾(A2) → P1、P2… → S1、S2… → 其他」順序排列。
- 差異判定忽略純屬基本規則格式微調（補句號「。」、全半形括號與空格差異），避免整表誤報變動。
- 同一構件內優先依配對關係、次依文字模糊匹配將同一劣化對齊於同一水平列；
  遇新增或漏建／已維修時，對側自動補上「前期無缺失」或「本期無缺失」佔位格，
  以單一 21 欄統一表格確保左右每一列高度 100% 完全切齊。
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from difflib import SequenceMatcher

from .config import COMPONENTS
from .locations import short_code
from .matching import KIND_REPAIRED, defect_id, match_scans
from .prior_sheet import canonical_component, display_component
from .report import final_values, number as parse_number, u_value
from .review import KIND_GONE, Review

# 官方構件順序（比照網站缺失主頁面由上到下：引道路堤 → 引道路堤護欄 → 引道路堤保護措施 → 河道 → 橋台基礎 → 橋台 → …）
_COMPONENT_ORDER = {canonical_component(k): i for i, k in enumerate(COMPONENTS.keys())}

_NATURAL_RE = re.compile(r'(\d+)')
_NON_DECIMAL_DOT_RE = re.compile(r'(?<!\d)\.(?!\d)')
_MULT_RE = re.compile(r'(?<=[0-9a-zA-Z])\s*[×xX＊]\s*(?=\d)')
_DIM_CHAIN_RE = re.compile(r'(\d+(?:\.\d+)?[a-zA-Z]*(?:\*\d+(?:\.\d+)?[a-zA-Z]*)+)')
_COUNT_TAG_RE = re.compile(r'(\d+(?:\.\d+)?)\s*(處|個|支|條|根|片|塊|組|孔|盞|座)')
_COSMETIC_PUNCT_RE = re.compile(r'[。．、，,;；:：\(\)（）\[\]【】\s]+')

FUZZY_MATCH_THRESHOLD = 0.45


def _sort_dim_chain(match: re.Match) -> str:
    """將長寬高連乘順序正規化（例：3m*0.5m 與 0.5m*3m 視為相同尺寸，不計為變動）。"""
    parts = match.group(1).split('*')

    def _dim_key(token: str):
        m = re.match(r'^(\d+(?:\.\d+)?)(.*)$', token)
        return (float(m.group(1)), m.group(2).casefold()) if m else (0.0, token.casefold())

    return '*'.join(sorted(parts, key=_dim_key))


def _natural_key(text: str) -> tuple:
    parts = _NATURAL_RE.split(str(text or '').strip())
    return tuple((0, int(p)) if p.isdigit() else (1, p.casefold()) for p in parts if p)


def component_sort_key(component: str) -> tuple[int, str]:
    canon = canonical_component(component)
    return (_COMPONENT_ORDER.get(canon, 999), canon)


def format_position_label(component: str, columns: dict | None = None, fallback_label: str = '') -> str:
    """將構件位置格式化為：橋頭(A1)、橋尾(A2)、P1、P2…、S1、S2…（河道／其他保留原名）。"""
    cols = columns or {}
    canon = canonical_component(component)
    if canon == '河道':
        for k, v in cols.items():
            if '河川' in str(k) and str(v or '').strip():
                return str(v).strip()
    if canon == '其他':
        for k, v in cols.items():
            if '設施類別' in str(k) and str(v or '').strip():
                return str(v).strip()

    code = short_code(canon, cols).strip()
    if not code:
        raw = str(fallback_label or '').strip()
        if '橋頭' in raw:
            code = 'A1'
        elif '橋尾' in raw:
            code = 'A2'
        else:
            m = re.search(r'\b([APS])0*(\d+)\b', raw, re.I)
            if m:
                code = f'{m.group(1).upper()}{int(m.group(2))}'
            else:
                cleaned = re.sub(r'(?:位置|編號|河川名稱|設施類別)\s*[：:]\s*', '', raw).strip()
                return cleaned or '—'

    m_a = re.match(r'^A0*(\d+)(/.*)?$', code, re.I)
    if m_a:
        num = int(m_a.group(1))
        rest = m_a.group(2) or ''
        if num == 1:
            return f'橋頭(A1){rest}'
        if num == 2:
            return f'橋尾(A2){rest}'
        return f'A{num}{rest}'

    m_ps = re.match(r'^([PS])0*(\d+)(/.*)?$', code, re.I)
    if m_ps:
        return f'{m_ps.group(1).upper()}{int(m_ps.group(2))}{m_ps.group(3) or ""}'

    if code == '橋頭':
        return '橋頭(A1)'
    if code == '橋尾':
        return '橋尾(A2)'
    return code


def position_sort_key(pos_label: str) -> tuple:
    """排序規則：橋頭(A1) → 橋尾(A2) → A3… → P1、P2… → S1、S2… → 其他。"""
    s = str(pos_label or '').strip()
    if s.startswith('橋頭(A1)'):
        rest = s[len('橋頭(A1)'):].lstrip('/')
        return (0, 1, _natural_key(rest))
    if s.startswith('橋尾(A2)'):
        rest = s[len('橋尾(A2)'):].lstrip('/')
        return (0, 2, _natural_key(rest))
    m_a = re.match(r'^A0*(\d+)(?:/(.*))?$', s, re.I)
    if m_a:
        return (0, int(m_a.group(1)), _natural_key(m_a.group(2) or ''))
    m_p = re.match(r'^P0*(\d+)(?:/(.*))?$', s, re.I)
    if m_p:
        return (1, int(m_p.group(1)), _natural_key(m_p.group(2) or ''))
    m_s = re.match(r'^S0*(\d+)(?:/(.*))?$', s, re.I)
    if m_s:
        return (2, int(m_s.group(1)), _natural_key(m_s.group(2) or ''))
    return (3, 0, _natural_key(s))


def _split_deru(deru_str: str, status: str = '') -> tuple[str, str, str, str]:
    """將 DERU 字串拆成 (D, E, R, U) 四格（與網站報表一致：良好顯示 D=1；無法檢測顯示 E=0）。"""
    raw = re.sub(r'\s+', '', str(deru_str or ''))
    if len(raw) >= 4:
        chars = [c if c not in ('_', '＿', '-') else '' for c in raw[:4]]
        return (chars[0], chars[1], chars[2], chars[3])
    if status == '良好':
        return ('1', '', '', '')
    if status == '無法檢測':
        return ('', '0', '', '')
    if raw:
        chars = [c if c not in ('_', '＿', '-') else '' for c in raw]
        while len(chars) < 4:
            chars.append('')
        return (chars[0], chars[1], chars[2], chars[3])
    return ('', '', '', '')


def normalize_compare_text(value: str) -> str:
    """比較文字用正規化：忽略基本規則補句號「。」、全半形括號、多餘空白、乘號寫法與長寬對調（如 3m*1m ↔ 1m*3m）差異，保留實質字詞與數字。"""
    s = unicodedata.normalize('NFKC', str(value or '')).strip()
    if not s:
        return ''
    s = _MULT_RE.sub('*', s)
    s = _DIM_CHAIN_RE.sub(_sort_dim_chain, s)
    s = _NON_DECIMAL_DOT_RE.sub('', s)
    s = _COSMETIC_PUNCT_RE.sub('', s)
    return s.casefold()


def same_substantive_text(a: str, b: str) -> bool:
    """判斷兩段備註／劣化／工法是否僅差在基本規則標點（。）、括號或空白，實質內容一致。"""
    return normalize_compare_text(a) == normalize_compare_text(b)


def _same_amount(a: str, b: str) -> bool:
    sa, sb = str(a or '').strip(), str(b or '').strip()
    if sa == sb:
        return True
    na, nb = parse_number(sa), parse_number(sb)
    return na is not None and nb is not None and abs(na - nb) < 1e-9


def _extract_dim_chains(text: str) -> list[tuple[tuple[float, str], ...]]:
    """擷取備註中的連乘尺寸組合並正規化排序（例：1.5m*0.5m 與 0.5m*1.5m 皆為 ((0.5,'m'),(1.5,'m'))）。"""
    s = _MULT_RE.sub('*', unicodedata.normalize('NFKC', str(text or '')).strip())
    chains: list[tuple[tuple[float, str], ...]] = []
    for raw in _DIM_CHAIN_RE.findall(s):
        factors = []
        for token in raw.split('*'):
            m = re.match(r'^(\d+(?:\.\d+)?)(.*)$', token)
            if m:
                factors.append((float(m.group(1)), m.group(2).casefold()))
        if factors:
            chains.append(tuple(sorted(factors)))
    chains.sort()
    return chains


def _extract_count_tags(text: str) -> list[tuple[float, str]]:
    """擷取備註內附帶計數標籤（例：(13處)、(4個)），防止單位為「式」時漏抓括號內處數改變。"""
    s = unicodedata.normalize('NFKC', str(text or '')).strip()
    return sorted((float(num), unit) for num, unit in _COUNT_TAG_RE.findall(s))


def same_remark_under_rules(p_row: CompareRow, c_row: CompareRow) -> bool:
    """判斷已配對前後期列的備註是否實質一致：
    1) 基本規則標點／括號／空白／長寬對調一致；或
    2) 數量與單位一致（非空），且未發生實體尺寸改形（如 1m*4m → 2m*2m）或括號處數變動（如 13處 → 10處），
       則認定僅為規則修正寫法（如去構件贅字、同義詞統一、補 (1式) 等），不列為差異。"""
    if same_substantive_text(p_row.remark, c_row.remark):
        return True
    if not (str(p_row.remark or '').strip() and str(c_row.remark or '').strip()):
        return False
    if not (str(p_row.amount or '').strip() and _same_amount(p_row.amount, c_row.amount)):
        return False
    if not same_substantive_text(p_row.unit, c_row.unit):
        return False
    # 若雙方皆寫出明確連乘尺寸但幾何數值不同（例 1m*4m vs 2m*2m），仍視為實質差異
    p_dims = _extract_dim_chains(p_row.remark)
    c_dims = _extract_dim_chains(c_row.remark)
    if p_dims and c_dims and p_dims != c_dims:
        return False
    # 若雙方皆寫出明確處數／個數標籤但數字不同（例單位皆「1 式」但 (13處) → (10處)），仍視為實質差異
    p_cnts = _extract_count_tags(p_row.remark)
    c_cnts = _extract_count_tags(c_row.remark)
    if p_cnts and c_cnts and p_cnts != c_cnts:
        return False
    return True


@dataclass
class CompareRow:
    position: str
    d: str = ''
    e: str = ''
    r: str = ''
    u: str = ''
    deterioration: str = ''
    method: str = ''
    amount: str = ''
    unit: str = ''
    remark: str = ''
    row_kind: str = 'defect'        # defect | good | unable | uninspected
    diff_status: str = 'same'       # same | changed | added | repaired | removed | gone
    diff_fields: set[str] = field(default_factory=set)
    u_delta: int = 0                # +1 U值上升, -1 U值下降, 0 不變
    damage_url: str = ''
    der_id: str = ''
    pair_key: str = ''
    _match_id: str = ''             # 內部配對追蹤用

    @property
    def is_defect(self) -> bool:
        return self.row_kind == 'defect'

    @property
    def has_diff(self) -> bool:
        return self.diff_status != 'same' or bool(self.diff_fields)


@dataclass
class AlignedCompareRow:
    """左右 1 對 1 水平對齊的一列（若某側無對應資料，則為 None，渲染時補「前期無缺失」或「本期無缺失」）。"""
    left: CompareRow | None = None
    right: CompareRow | None = None

    @property
    def position(self) -> str:
        ref = self.right or self.left
        return ref.position if ref is not None else ''

    @property
    def is_defect(self) -> bool:
        return bool((self.left and self.left.is_defect) or (self.right and self.right.is_defect))

    @property
    def has_diff(self) -> bool:
        if self.left is None or self.right is None:
            return True
        if self.left.has_diff or self.right.has_diff:
            return True
        return (self.left.row_kind, self.left.d, self.left.e) != (self.right.row_kind, self.right.d, self.right.e)


@dataclass
class CompareSection:
    component: str                  # 正規化構件鍵名
    display_name: str               # 顯示名稱（例：引道路堤保護措施）
    prior_rows: list[CompareRow] = field(default_factory=list)
    current_rows: list[CompareRow] = field(default_factory=list)
    aligned_rows: list[AlignedCompareRow] = field(default_factory=list)

    @property
    def has_diff(self) -> bool:
        if self.aligned_rows:
            return any(ar.has_diff for ar in self.aligned_rows)
        if any(r.has_diff for r in self.prior_rows) or any(r.has_diff for r in self.current_rows):
            return True
        p_sig = [(r.position, r.row_kind, r.d, r.e) for r in self.prior_rows if not r.is_defect]
        c_sig = [(r.position, r.row_kind, r.d, r.e) for r in self.current_rows if not r.is_defect]
        return p_sig != c_sig

    @property
    def has_any_defect(self) -> bool:
        return any(r.is_defect for r in self.prior_rows) or any(r.is_defect for r in self.current_rows)

    def badge_text(self) -> tuple[str, str]:
        """回傳 (徽章文字, 類型: 'same'|'changed'|'added'|'removed')。"""
        added = sum(1 for r in self.current_rows if r.diff_status == 'added')
        changed = sum(1 for r in self.current_rows if r.diff_status == 'changed')
        removed = sum(1 for r in self.prior_rows if r.diff_status in ('removed', 'repaired', 'gone'))
        parts = []
        if added:
            parts.append(f'+{added} 新增')
        if changed:
            parts.append(f'{changed} 變動')
        if removed:
            parts.append(f'-{removed} 減少')
        if parts:
            kind = 'changed' if changed else ('added' if added else 'removed')
            return '／'.join(parts), kind
        if self.has_diff:
            return '狀態變動', 'changed'
        return '一致', 'same'


@dataclass
class SideCompareModel:
    bridge: str
    inventory_id: str
    prior_date: str
    current_date: str
    sections: list[CompareSection] = field(default_factory=list)
    stats: dict = field(default_factory=dict)


def _row_key_of(row_dict: dict) -> tuple[str, str]:
    keys = row_dict.get('keys') or {}
    return (str(keys.get('component_form') or ''), str(keys.get('component_id') or ''))


def _build_damage_url(row_dict: dict, defect_dict: dict, *, edit: bool) -> str:
    keys = row_dict.get('keys') or {}
    der_id = str(defect_dict.get('der_id') or '').strip()
    iid = str(keys.get('inspect_id') or '').strip()
    form = str(keys.get('component_form') or '').strip()
    cid = str(keys.get('component_id') or '').strip()
    if not (der_id and iid and form and cid):
        return ''
    page = 'edit_damage' if edit else 'view_damage'
    return (f'https://bms2.iot.gov.tw/bms3/inspect/damage/{page}/der_id,{der_id}/inspect_id,{iid}/'
            f'component_form,{form}/component_id,{cid}/_popup,1/')


def _compare_pair_rows(p_row: CompareRow, c_row: CompareRow):
    """比對已對齊的前期與本期 CompareRow，寫入雙側 diff_fields、diff_status 與 u_delta（忽略基本規則標點／括號差異）。"""
    diffs: set[str] = set()
    if p_row.d != c_row.d:
        diffs.add('d')
    if p_row.e != c_row.e:
        diffs.add('e')
    if p_row.r != c_row.r:
        diffs.add('r')
    if p_row.u != c_row.u:
        diffs.add('u')
    if not same_substantive_text(p_row.deterioration, c_row.deterioration):
        diffs.add('deterioration')
    if not same_substantive_text(p_row.method, c_row.method):
        diffs.add('method')
    if not _same_amount(p_row.amount, c_row.amount):
        diffs.add('amount')
    if not same_substantive_text(p_row.unit, c_row.unit):
        diffs.add('unit')
    if not same_remark_under_rules(p_row, c_row):
        diffs.add('remark')

    status = 'changed' if diffs else 'same'
    p_row.diff_fields = set(diffs)
    c_row.diff_fields = set(diffs)
    p_row.diff_status = status
    c_row.diff_status = status

    bu = u_value(f'{p_row.d}{p_row.e}{p_row.r}{p_row.u}')
    au = u_value(f'{c_row.d}{c_row.e}{c_row.r}{c_row.u}')
    if bu is not None and au is not None and au != bu:
        c_row.u_delta = 1 if au > bu else -1
        p_row.u_delta = c_row.u_delta
    else:
        c_row.u_delta = 0
        p_row.u_delta = 0


def _fuzzy_similarity(p_row: CompareRow, c_row: CompareRow) -> float:
    """計算前期與本期兩筆缺失的文字模糊相似度（0.0～1.0），用於讓同一劣化對齊於同一水平列。"""
    p_rem = normalize_compare_text(p_row.remark)
    c_rem = normalize_compare_text(c_row.remark)
    p_det = normalize_compare_text(p_row.deterioration)
    c_det = normalize_compare_text(c_row.deterioration)
    p_meth = normalize_compare_text(p_row.method)
    c_meth = normalize_compare_text(c_row.method)

    rem_sim = SequenceMatcher(None, p_rem, c_rem).ratio() if (p_rem or c_rem) else 0.0
    det_sim = SequenceMatcher(None, p_det, c_det).ratio() if (p_det or c_det) else 0.0
    meth_sim = SequenceMatcher(None, p_meth, c_meth).ratio() if (p_meth or c_meth) else 0.0
    pos_bonus = 0.20 if p_row.position == c_row.position else 0.0
    return pos_bonus + 0.50 * rem_sim + 0.20 * det_sim + 0.10 * meth_sim


def _align_section_rows(
    prior_rows: list[CompareRow],
    current_rows: list[CompareRow],
    explicit_links: dict[str, str],
) -> list[AlignedCompareRow]:
    """將同一構件的前期列與本期列對齊成左右 1 對 1 清單：
    1) 優先依 match_scans / Review 配對直接對齊同一列；
    2) 剩餘未配對缺失以文字模糊匹配對齊同一列；
    3) 良好／無法檢測／未檢列依位置對齊；
    4) 獨有列以 None 補位（渲染為「前期無缺失」／「本期無缺失」），最後統一依 A1→A2→P→S 排序。"""
    aligned: list[AlignedCompareRow] = []
    used_p: set[int] = set()
    used_c: set[int] = set()

    # 1) 既有配對（pair.prior <-> pair.current）
    c_by_id = {r._match_id: idx for idx, r in enumerate(current_rows) if r.is_defect and r._match_id}
    for pi, p_row in enumerate(prior_rows):
        if not p_row.is_defect or not p_row._match_id:
            continue
        target_cid = explicit_links.get(p_row._match_id)
        if target_cid and target_cid in c_by_id:
            ci = c_by_id[target_cid]
            if ci not in used_c:
                used_p.add(pi)
                used_c.add(ci)
                _compare_pair_rows(p_row, current_rows[ci])
                aligned.append(AlignedCompareRow(left=p_row, right=current_rows[ci]))

    # 2) 未配對缺失 → 貪婪最佳文字模糊匹配（僅同構件內，且位置相同或高度相似時對齊）
    rem_p_def = [pi for pi, r in enumerate(prior_rows) if pi not in used_p and r.is_defect]
    rem_c_def = [ci for ci, r in enumerate(current_rows) if ci not in used_c and r.is_defect]
    if rem_p_def and rem_c_def:
        scored: list[tuple[float, int, int]] = []
        for pi in rem_p_def:
            for ci in rem_c_def:
                # 避免把明確標記為「已維修／已消失」的舊缺失硬配到本期不同劣化
                if prior_rows[pi].diff_status in ('repaired', 'gone'):
                    continue
                if prior_rows[pi].position != current_rows[ci].position:
                    continue
                sim = _fuzzy_similarity(prior_rows[pi], current_rows[ci])
                if sim >= FUZZY_MATCH_THRESHOLD:
                    scored.append((sim, pi, ci))
        scored.sort(key=lambda x: -x[0])
        for _sim, pi, ci in scored:
            if pi in used_p or ci in used_c:
                continue
            used_p.add(pi)
            used_c.add(ci)
            _compare_pair_rows(prior_rows[pi], current_rows[ci])
            aligned.append(AlignedCompareRow(left=prior_rows[pi], right=current_rows[ci]))

    # 3) 非缺失列（良好／無法檢測／未檢）依位置對齊
    for pi, p_row in enumerate(prior_rows):
        if pi in used_p or p_row.is_defect:
            continue
        match_ci = next(
            (ci for ci, c_row in enumerate(current_rows)
             if ci not in used_c and not c_row.is_defect and c_row.position == p_row.position),
            None,
        )
        if match_ci is not None:
            used_p.add(pi)
            used_c.add(match_ci)
            aligned.append(AlignedCompareRow(left=p_row, right=current_rows[match_ci]))

    # 3b) 同位置「良好／無法檢測 ↔ 缺失」放同一列：前期良好、本期新增劣化（或前期缺失、本期良好）
    #     不再拆成「前期無缺失」與「本期無缺失（疑似漏建）」兩列重複出現（例：鋼梁 S1/1G2 前期 D=1、本期新增塗裝劣化）
    for ci, c_row in enumerate(current_rows):
        if ci in used_c or not c_row.is_defect:
            continue
        pi = next((pi for pi, p_row in enumerate(prior_rows)
                   if pi not in used_p and not p_row.is_defect and p_row.position == c_row.position), None)
        if pi is not None:
            used_p.add(pi)
            used_c.add(ci)
            if c_row.diff_status == 'same':
                c_row.diff_status = 'added'
            aligned.append(AlignedCompareRow(left=prior_rows[pi], right=c_row))
    for pi, p_row in enumerate(prior_rows):
        if pi in used_p or not p_row.is_defect:
            continue
        ci = next((ci for ci, c_row in enumerate(current_rows)
                   if ci not in used_c and not c_row.is_defect and c_row.position == p_row.position), None)
        if ci is not None:
            used_p.add(pi)
            used_c.add(ci)
            if p_row.diff_status == 'same':
                p_row.diff_status = 'removed'
            aligned.append(AlignedCompareRow(left=p_row, right=current_rows[ci]))

    # 4) 剩餘獨有列：補另一側空白佔位格（前期無缺失／本期無缺失）
    for pi, p_row in enumerate(prior_rows):
        if pi not in used_p:
            if p_row.is_defect and p_row.diff_status == 'same':
                p_row.diff_status = 'removed'
            aligned.append(AlignedCompareRow(left=p_row, right=None))
    for ci, c_row in enumerate(current_rows):
        if ci not in used_c:
            if c_row.is_defect and c_row.diff_status == 'same':
                c_row.diff_status = 'added'
            aligned.append(AlignedCompareRow(left=None, right=c_row))

    def _aligned_sort_key(ar: AlignedCompareRow) -> tuple:
        ref = ar.right or ar.left
        assert ref is not None
        kind_rank = {'defect': 0, 'good': 1, 'unable': 2, 'uninspected': 3}.get(ref.row_kind, 4)
        # 同位置內：既有配對／變動排前面，本期新增排後面，方便順序核對
        status_rank = 1 if (ar.left is None and ar.right is not None and ar.right.is_defect) else 0
        rem_txt = (ar.left.remark if ar.left else '') or (ar.right.remark if ar.right else '')
        det_txt = (ar.left.deterioration if ar.left else '') or (ar.right.deterioration if ar.right else '')
        return (position_sort_key(ref.position), kind_rank, status_rank, _natural_key(rem_txt), _natural_key(det_txt))

    aligned.sort(key=_aligned_sort_key)
    return aligned


def build_side_compare(
    prior_scan: dict,
    current_scan: dict,
    *,
    pairs: list | None = None,
    review: Review | None = None,
    planned=None,
) -> SideCompareModel:
    """從前期與本期掃描資料（含可選的 pairs／review／planned 最新填寫值）建構並排比對模型。"""
    prior_scan = prior_scan or {}
    current_scan = current_scan or {}
    p_head = prior_scan.get('header') or {}
    c_head = current_scan.get('header') or {}

    if pairs is None:
        pairs = match_scans(prior_scan, current_scan).pairs
    if review is None:
        review = Review(
            str(c_head.get('橋梁名稱') or p_head.get('橋梁名稱') or ''),
            str(c_head.get('檢測日期') or ''),
            str(p_head.get('檢測日期') or ''),
        )

    prior_pair_map: dict[str, object] = {}
    current_pair_map: dict[str, object] = {}
    current_final_map: dict[str, dict] = {}
    explicit_links: dict[str, str] = {}
    for pair in pairs:
        pid = defect_id(pair.prior) if pair.prior is not None else ''
        cid = defect_id(pair.current) if pair.current is not None else ''
        if pid:
            prior_pair_map[pid] = pair
        if cid:
            current_pair_map[cid] = pair
            current_final_map[cid] = final_values(pair, review, planned)
        if pid and cid:
            explicit_links[pid] = cid

    def _defect_identity(row_dict: dict, d: dict, *, is_current: bool) -> str:
        mid = str(d.get('method_id') or '').strip()
        did = str(d.get('der_id') or '').strip()
        primary = (mid or did) if is_current else (did or mid)
        if primary:
            return primary
        rk = _row_key_of(row_dict)
        return f"{rk[0]}:{rk[1]}:{d.get('deterioration', '')}:{d.get('fields', {}).get('remark', '')}"

    def _extract_side_rows(scan: dict, is_current: bool) -> dict[str, list[CompareRow]]:
        by_comp: dict[str, list[CompareRow]] = {}
        for row_dict in (scan.get('rows') or []):
            if not isinstance(row_dict, dict):
                continue
            comp_raw = str(row_dict.get('component') or '').strip()
            if not comp_raw:
                continue
            canon = canonical_component(comp_raw)
            cols = row_dict.get('columns') or {}
            pos = format_position_label(canon, cols, fallback_label=str(row_dict.get('label') or ''))
            defects = [
                d for d in (row_dict.get('defects') or [])
                if isinstance(d, dict) and (d.get('status') == '缺失' or str(d.get('deterioration') or '').strip())
            ]
            bucket = by_comp.setdefault(canon, [])
            if defects:
                for d in defects:
                    ident = _defect_identity(row_dict, d, is_current=is_current)
                    f = d.get('fields') or {}
                    deru_raw = str(d.get('deru') or '')
                    det_val = str(d.get('deterioration') or f.get('deterioration') or '').strip()
                    meth_val = str(f.get('method') or '').strip()
                    amt_val = str(f.get('amount') or '').strip()
                    unit_val = str(f.get('unit') or '').strip()
                    rem_val = str(f.get('remark') or '').strip()
                    pair_obj = current_pair_map.get(ident) if is_current else prior_pair_map.get(ident)
                    if is_current and ident in current_final_map:
                        fv = current_final_map[ident]
                        deru_raw = ''.join(fv.get(ch) or '_' for ch in 'deru')
                        det_val = fv.get('deterioration') or det_val
                        meth_val = fv.get('method') or meth_val
                        amt_val = fv.get('amount') if fv.get('amount') != '' else amt_val
                        unit_val = fv.get('unit') or unit_val
                        rem_val = fv.get('remark') if fv.get('remark') != '' else rem_val
                    dd, ee, rr, uu = _split_deru(deru_raw)
                    crow = CompareRow(
                        position=pos, d=dd, e=ee, r=rr, u=uu,
                        deterioration=det_val, method=meth_val,
                        amount=amt_val, unit=unit_val, remark=rem_val,
                        row_kind='defect',
                        damage_url=_build_damage_url(row_dict, d, edit=is_current),
                        der_id=str(d.get('der_id') or '').strip(),
                        pair_key=getattr(pair_obj, 'key', '') if pair_obj is not None else '',
                        _match_id=ident,
                    )
                    if pair_obj is not None:
                        if is_current and pair_obj.prior is None:
                            crow.diff_status = 'added'
                        elif not is_current and pair_obj.current is None:
                            dec_kind = review.decision(pair_obj).kind if hasattr(review, 'decision') else pair_obj.kind
                            if dec_kind == KIND_REPAIRED or getattr(pair_obj.prior, 'repaired', False):
                                crow.diff_status = 'repaired'
                            elif dec_kind == KIND_GONE:
                                crow.diff_status = 'gone'
                            else:
                                crow.diff_status = 'removed'
                    bucket.append(crow)
            else:
                status = str(row_dict.get('status') or '').strip()
                uninspected = bool(row_dict.get('uninspected'))
                dd, ee, rr, uu = _split_deru(str(row_dict.get('deru') or ''), status=status)
                if uninspected:
                    rkind = 'uninspected'
                    rem_txt = '（未檢／無紀錄）'
                elif status == '無法檢測' or ee == '0':
                    rkind = 'unable'
                    rem_txt = ''
                else:
                    rkind = 'good'
                    rem_txt = ''
                bucket.append(CompareRow(
                    position=pos, d=dd, e=ee, r=rr, u=uu,
                    remark=rem_txt, row_kind=rkind,
                ))
        return by_comp

    prior_by_comp = _extract_side_rows(prior_scan, is_current=False)
    current_by_comp = _extract_side_rows(current_scan, is_current=True)

    all_comps = sorted(set(prior_by_comp) | set(current_by_comp), key=component_sort_key)
    sections: list[CompareSection] = []
    for comp in all_comps:
        p_list = prior_by_comp.get(comp, [])
        c_list = current_by_comp.get(comp, [])
        aligned = _align_section_rows(p_list, c_list, explicit_links)
        # 依對齊後順序同步 prior_rows / current_rows，方便測試與統計一致
        ordered_p = [ar.left for ar in aligned if ar.left is not None]
        ordered_c = [ar.right for ar in aligned if ar.right is not None]
        sections.append(CompareSection(
            component=comp,
            display_name=display_component(comp),
            prior_rows=ordered_p,
            current_rows=ordered_c,
            aligned_rows=aligned,
        ))

    prior_defects = sum(1 for s in sections for r in s.prior_rows if r.is_defect)
    current_defects = sum(1 for s in sections for r in s.current_rows if r.is_defect)
    added_cnt = sum(1 for s in sections for r in s.current_rows if r.diff_status == 'added')
    changed_cnt = sum(1 for s in sections for r in s.current_rows if r.diff_status == 'changed')
    repaired_cnt = sum(1 for s in sections for r in s.prior_rows if r.diff_status == 'repaired')
    removed_cnt = sum(1 for s in sections for r in s.prior_rows if r.diff_status in ('removed', 'gone'))
    diff_sections = sum(1 for s in sections if s.has_diff)

    inv = ''
    for scan in (current_scan, prior_scan):
        for r in (scan.get('rows') or []):
            if isinstance(r, dict) and (r.get('keys') or {}).get('inventory_id'):
                inv = str(r['keys']['inventory_id']).strip()
                break
        if inv:
            break

    return SideCompareModel(
        bridge=str(c_head.get('橋梁名稱') or p_head.get('橋梁名稱') or '').strip() or '（未命名橋梁）',
        inventory_id=inv,
        prior_date=str(p_head.get('檢測日期') or '').strip() or '—',
        current_date=str(c_head.get('檢測日期') or '').strip() or '—',
        sections=sections,
        stats={
            'sections': len(sections),
            'diff_sections': diff_sections,
            'prior_defects': prior_defects,
            'current_defects': current_defects,
            'added': added_cnt,
            'changed': changed_cnt,
            'repaired': repaired_cnt,
            'removed': removed_cnt,
        },
    )


# ---------------------------------------------------------------- HTML 並排檢核報表產出（單一 21 欄統一對齊表）


# ── 已拆到其他模組的名稱：舊的 from side_compare import … 寫法照常可用（延後載入，不循環 import） ──
_MOVED_TO = {'_aligned_matches_search': 'side_compare_html', '_esc': 'side_compare_html', '_row_matches_search': 'side_compare_html', 'render_side_compare_html': 'side_compare_html'}


def __getattr__(name):
    if name in _MOVED_TO:
        from importlib import import_module
        return getattr(import_module(f'.{_MOVED_TO[name]}', __package__), name)
    raise AttributeError(f'module {__name__!r} has no attribute {name!r}')
