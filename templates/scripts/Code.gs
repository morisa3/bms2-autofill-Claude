/**
 * 公路橋梁填報助手 v6.12.0 — Google 試算表直寫端點（Google Apps Script）
 *
 * 使用方式：
 * 1. 開啟《115年北雲林自檢橋梁總表(請每日更新)》→ 上方選單「擴充功能」→「Apps Script」
 * 2. 將本檔全部程式碼貼入 Code.gs，把下方 SECRET_TOKEN 改成你們團隊自訂的密碼字串
 * 3. 右上角「部署」→「新增部署作業」→ 類型選「網頁應用程式」
 *    - 執行身分：「我」
 *    - 誰可以存取：「所有人」
 * 4. 複製部署後的「網頁應用程式網址」與你設定的 SECRET_TOKEN，貼進填報助手「工作進度溫度計 → 同步設定」即可。
 */

// 版本：程式「測試連線」時比對，太舊會提醒重新部署（改這個檔案時請一併加大版本號）
const SCRIPT_VERSION = '6.12.0';


const SECRET_TOKEN = 'yunlin-bridge-115';
const GUIDE_SHEET = '說明';
const GENERATED_TAG = '填報助手產生';
const NO_NEW_DEFECT_TEXT = '本期無新增劣化';
const FIX_TAG = '填報助手校正';           // 人工填寫校正的附註開頭（與 core/manual_fix.py 相同）
const COLOR_FIX = '#fff2cc';          // 人工填寫校正：淺黃底，待檢查
const COLOR_CHECK = '#f8cbad';        // 與系統資料不同：橘底
const COLOR_DONE = '#93c47d';         // 三大類皆完整（下橋路徑＋劣化＆淨高＋橋名牌＆限重牌）：飽滿綠
const COLOR_MAIN_DONE = '#d9ead3';    // 主體完成（下橋路徑＋劣化＆淨高），僅缺橋名牌／限重牌：淺薄荷綠
const COLOR_CORE_ONLY = '#cfe2f3';    // 內業完成（劣化＆淨高），僅缺下橋路徑：淺藍
const COLOR_PATH = '#ffff00';         // 僅填下橋路徑（缺劣化或跨水橋淨高）：亮黃
const COLOR_CUSTOM_ONLY = '#efefef';  // 僅填橋名牌／限重牌（主體未開始）：淺灰

function doPost(e) {
  try {
    const raw = (e && e.postData && e.postData.contents) ? e.postData.contents : '{}';
    const req = JSON.parse(raw);
    if (SECRET_TOKEN && req.token !== SECRET_TOKEN) {
      return jsonOut({ ok: false, error: '金鑰驗證失敗，請確認填報助手與 Apps Script 的金鑰一致' });
    }
    const action = String(req.action || '');
    if (action === 'ping') return jsonOut(handlePing());
    if (action === 'stats') return jsonOut(handleStats(req.sheet || ''));
    if (action === 'list_bridges') return jsonOut(handleListBridges(req.sheet || ''));
    if (action === 'sync_bridge') return jsonOut(handleSyncBridge(req));
    if (action === 'batch_inspect_dates') return jsonOut(handleBatchInspectDates(req));
    if (action === 'export_all') return jsonOut(handleExportAll());
    if (action === 'read_new_defects') return jsonOut(handleReadNewDefects());
    if (action === 'write_new_defects') return jsonOut(handleWriteNewDefects(req));
    return jsonOut({ ok: false, error: '不支援的操作：' + action });
  } catch (err) {
    return jsonOut({ ok: false, error: String(err && err.message ? err.message : err) });
  }
}

function doGet() {
  return jsonOut({ ok: true, message: '公路橋梁填報助手 Apps Script 運作中（請使用 POST 呼叫）' });
}

function jsonOut(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}

/** 與 bridgefill/core/bridge_list.py 的 key() 完全一致的表頭正規化 */
function normKey(text) {
  let s = String(text == null ? '' : text).normalize('NFKC');
  s = s.replace(/\s+/g, '');
  s = s.replace(/\(?\d{2,3}年\)?/g, '');
  s = s.replace(/須修正/g, '').replace(/檢測新增/g, '新增').replace(/≦/g, '<=').replace(/≧/g, '>=');
  s = s.replace(/\(列出過去維修紀錄\)|\(橋長\*淨寬\)|\(V\)|\(是[\/／、]?否\)|\(ch\d+(?:\.\d+)?\)/gi, '');
  s = s.replace(/[\/、]/g, '');
  return s.replace(/梁下橋下淨高/g, '梁下淨高');
}

/** 計算與 Python hashlib.sha1(...).hexdigest()[:8] 一致的內容識別碼 */
function contentStamp(value) {
  const text = String(value == null ? '' : value).normalize('NFKC').trim();
  const digest = Utilities.computeDigest(Utilities.DigestAlgorithm.SHA_1, text, Utilities.Charset.UTF_8);
  return digest.slice(0, 4).map(b => ('0' + ((b + 256) % 256).toString(16)).slice(-2)).join('');
}

function generatedState(val, note) {
  const m = String(note || '').match(/填報助手產生[\s\S]*?識別碼\s*([0-9a-f]{8})/);
  if (!m) return null;
  return contentStamp(val) === m[1] ? 'same' : 'edited';
}

function sameValue(a, b) {
  const sa = String(a == null ? '' : a).normalize('NFKC').trim();
  const sb = String(b == null ? '' : b).normalize('NFKC').trim();
  if (sa !== '' && sb !== '' && !isNaN(Number(sa)) && !isNaN(Number(sb))) {
    return Number(sa) === Number(sb);
  }
  return sa.replace(/\s+/g, '') === sb.replace(/\s+/g, '');
}

function toValue(v) {
  const s = String(v == null ? '' : v);
  if (/^-?\d+(?:\.\d+)?$/.test(s)) return Number(s);
  return s;
}

function sheetHeadersMap(sheet) {
  const lastCol = sheet.getLastColumn();
  if (lastCol < 1) return {};
  const row = sheet.getRange(1, 1, 1, lastCol).getValues()[0];
  const map = {};
  for (let i = 0; i < row.length; i++) {
    const k = normKey(row[i]);
    if (k && !map[k]) map[k] = i + 1;
  }
  return map;
}

const EXEMPT_KEYWORDS = [
  '已拆除', '已改建', '原橋改建', '重複建檔', '重覆建檔',
  '已移交', '待移交', '移交', '已損毀', '解除管養', '免檢',
];
const EMPTY_MARKERS = { '': 1, '無': 1, '無新增': 1, '-': 1, '—': 1, '–': 1, 'N/A': 1, 'n/a': 1, 'NA': 1, 'na': 1 };

function isGreenHex(hex) {
  let s = String(hex || '').trim().replace(/^#/, '');
  if (s.length === 8) s = s.slice(2);
  if (s.length !== 6) return false;
  const r = parseInt(s.slice(0, 2), 16);
  const g = parseInt(s.slice(2, 4), 16);
  const b = parseInt(s.slice(4, 6), 16);
  if (isNaN(r) || isNaN(g) || isNaN(b)) return false;
  return g >= 120 && g >= r + 10 && g >= b + 10;
}

function hasMeaningfulValue(val) {
  const s = String(val == null ? '' : val).trim();
  return s !== '' && !EMPTY_MARKERS[s];
}

function findExemptReason(specialNote, name, serial, nameStrike) {
  const hay = [specialNote, name, serial].map(v => String(v == null ? '' : v)).join(' ');
  for (const kw of EXEMPT_KEYWORDS) {
    if (hay.indexOf(kw) >= 0) return kw;
  }
  if (nameStrike) return '刪除線異動';
  return '';
}

function findColByKeyword(heads, exactLabel, keyword) {
  const exact = heads[normKey(exactLabel)];
  if (exact) return exact;
  for (const k in heads) {
    if (k.indexOf(keyword) >= 0) return heads[k];
  }
  return 0;
}

function findSpecialCol(heads) {
  return findColByKeyword(heads, '其他檢測特殊情形\nex:水深無法檢測..', '特殊情形');
}

function isNonWaterBridge(name, crossover) {
  const bname = String(name || '');
  if (/陸橋|高架橋|立交橋|人行天橋|車行地下道/.test(bname)) return true;
  const cross = String(crossover || '').trim();
  if (cross && /道路|公路|省道|縣道|鄉道|街道|鐵路|鐵道|高鐵|台鐵|臺鐵|快速道路|國道/.test(cross)
      && !/溪|河|溝|圳|排水|海|湖|池|水|港|潭|渠/.test(cross)) {
    return true;
  }
  return false;
}

function statusColumns(heads) {
  return {
    doneCol: heads[normKey('系統填寫完成')] || 0,
    pathCol: heads[normKey('下橋路徑(ABCD)')] || 0,
    crossCol: heads[normKey('跨越物體')] || 0,
    heightCol: heads[normKey('本期梁下/橋下淨高(m)')] || 0,
    new1Col: heads[normKey('新增劣化(U=1)')] || 0,
    new2Col: heads[normKey('新增劣化(U=2)')] || 0,
    new3Col: heads[normKey('新增劣化(U≧3)')] || 0,
    plateCol: findColByKeyword(heads, '橋名牌損壞、遺失\n或內容錯誤', '橋名牌'),
    weightCol: findColByKeyword(heads, '是否有限重牌', '限重牌'),
    specialCol: findSpecialCol(heads),
  };
}

function classifyRowStatus(r, nameBg, name, serial, cols, nameStrike) {
  const specialVal = cols.specialCol ? String(r[cols.specialCol - 1] || '').trim() : '';
  const exemptReason = findExemptReason(specialVal, name, serial, !!nameStrike);
  if (exemptReason) {
    return { done: false, done_kind: 'exempt', done_reason: '', exempt: true, exempt_reason: exemptReason };
  }
  const doneVal = cols.doneCol ? String(r[cols.doneCol - 1] || '').trim() : '';
  if (doneVal) {
    return { done: true, done_kind: 'program', done_reason: '系統填寫完成', exempt: false, exempt_reason: '' };
  }
  const reasons = [];
  if (isGreenHex(nameBg)) reasons.push('橋名綠底');
  if (cols.heightCol && hasMeaningfulValue(r[cols.heightCol - 1])) reasons.push('本期淨高');
  const newCols = [cols.new1Col, cols.new2Col, cols.new3Col];
  for (const nc of newCols) {
    if (nc && hasMeaningfulValue(r[nc - 1])) {
      reasons.push('新增劣化');
      break;
    }
  }
  if (reasons.length > 0) {
    return { done: true, done_kind: 'manual', done_reason: reasons.join('、'), exempt: false, exempt_reason: '' };
  }
  return { done: false, done_kind: '', done_reason: '', exempt: false, exempt_reason: '' };
}

function computeProgressStats(ss, onlySheet) {
  const sheets = ss.getSheets().filter(s => s.getName() !== GUIDE_SHEET && (!onlySheet || s.getName() === onlySheet));
  let total = 0, done = 0, doneProgram = 0, doneManual = 0, exempt = 0, withPath = 0;
  const bySheet = [];
  for (const sheet of sheets) {
    const lastRow = sheet.getLastRow();
    const lastCol = sheet.getLastColumn();
    if (lastRow < 2 || lastCol < 1) continue;
    const heads = sheetHeadersMap(sheet);
    const idCol = heads[normKey('二代系統ID')] || 0;
    const nameCol = heads[normKey('橋梁名稱')] || 0;
    if (!idCol && !nameCol) continue;
    const serialCol = heads[normKey('序號')] || 0;
    const cols = statusColumns(heads);
    const vals = sheet.getRange(2, 1, lastRow - 1, lastCol).getDisplayValues();
    const nameBgs = nameCol ? sheet.getRange(2, nameCol, lastRow - 1, 1).getBackgrounds() : null;
    const nameLines = nameCol ? sheet.getRange(2, nameCol, lastRow - 1, 1).getFontLines() : null;
    let sTotal = 0, sDone = 0, sProg = 0, sMan = 0, sEx = 0, sPath = 0;
    for (let i = 0; i < vals.length; i++) {
      const r = vals[i];
      const id = idCol ? String(r[idCol - 1] || '').trim() : '';
      const name = nameCol ? String(r[nameCol - 1] || '').trim() : '';
      if (!id && !name) continue;
      const serial = serialCol ? String(r[serialCol - 1] || '').trim() : '';
      const bg = nameBgs ? nameBgs[i][0] : '';
      const isStrike = nameLines ? (nameLines[i][0] === 'line-through') : false;
      const st = classifyRowStatus(r, bg, name, serial, cols, isStrike);
      sTotal++;
      if (st.exempt) sEx++;
      else if (st.done_kind === 'program') { sDone++; sProg++; }
      else if (st.done_kind === 'manual') { sDone++; sMan++; }
      if (cols.pathCol && String(r[cols.pathCol - 1] || '').trim()) sPath++;
    }
    total += sTotal;
    done += sDone;
    doneProgram += sProg;
    doneManual += sMan;
    exempt += sEx;
    withPath += sPath;
    bySheet.push({
      sheet: sheet.getName(),
      total: sTotal,
      active_total: sTotal - sEx,
      done: sDone,
      done_program: sProg,
      done_manual: sMan,
      exempt: sEx,
      with_path: sPath,
    });
  }
  return {
    total: total,
    active_total: total - exempt,
    done: done,
    done_program: doneProgram,
    done_manual: doneManual,
    exempt: exempt,
    with_path: withPath,
    by_sheet: bySheet,
  };
}

function handlePing() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const names = ss.getSheets().map(s => s.getName()).filter(n => n !== GUIDE_SHEET);
  return { ok: true, version: SCRIPT_VERSION, title: ss.getName(), sheets: names, sheet_url: ss.getUrl() };
}

function handleStats(onlySheet) {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  return { ok: true, title: ss.getName(), stats: computeProgressStats(ss, onlySheet) };
}

function handleListBridges(onlySheet) {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const sheets = ss.getSheets().filter(s => s.getName() !== GUIDE_SHEET && (!onlySheet || s.getName() === onlySheet));
  const bridges = [];
  let total = 0, done = 0, doneProgram = 0, doneManual = 0, exempt = 0, withPath = 0;
  const bySheet = [];
  for (const sheet of sheets) {
    const lastRow = sheet.getLastRow();
    const lastCol = sheet.getLastColumn();
    if (lastRow < 2 || lastCol < 1) continue;
    const heads = sheetHeadersMap(sheet);
    const idCol = heads[normKey('二代系統ID')] || 0;
    const nameCol = heads[normKey('橋梁名稱')] || 0;
    if (!idCol && !nameCol) continue;
    const serialCol = heads[normKey('序號')] || 0;
    const codeCol = heads[normKey('橋梁編號')] || 0;
    const spansCol = heads[normKey('跨數')] || heads[normKey('總橋孔數')] || 0;
    const auxCol = heads[normKey('輔助設備(A/B)')] || 0;
    const crossCol = heads[normKey('跨越物體')] || 0;
    const guardCol = heads[normKey('護欄高度不足(是/否)')] || 0;
    const wasteCol = heads[normKey('橋下堆積物(是/否)')] || 0;
    const saltCol = heads[normKey('疑似鹽害橋梁(是/否)')] || 0;
    const photoCol = heads[normKey('六張基本照片拍攝(是/否)')] || 0;
    const inspectDateCol = heads[normKey('系統檢測完成日期')] || heads[normKey('檢測完成日期')] || 0;
    const cols = statusColumns(heads);
    // 收集除核心基本／劣化欄以外的自訂欄位索引（單次 list_bridges 請求附帶已填布林／精簡值供表單完整性檢核）
    const coreIdxSet = {};
    [idCol, nameCol, serialCol, codeCol, spansCol, auxCol, crossCol, guardCol, wasteCol, saltCol, photoCol,
      inspectDateCol, cols.doneCol, cols.pathCol, cols.heightCol, cols.new1Col, cols.new2Col, cols.new3Col, cols.specialCol]
      .forEach(c => { if (c) coreIdxSet[c] = true; });
    const headEntries = Object.keys(heads).map(k => [k, heads[k]]).filter(pair => pair[1] && !coreIdxSet[pair[1]]);
    const vals = sheet.getRange(2, 1, lastRow - 1, lastCol).getDisplayValues();
    const nameBgs = nameCol ? sheet.getRange(2, nameCol, lastRow - 1, 1).getBackgrounds() : null;
    const nameLines = nameCol ? sheet.getRange(2, nameCol, lastRow - 1, 1).getFontLines() : null;
    let sTotal = 0, sDone = 0, sProg = 0, sMan = 0, sEx = 0, sPath = 0;
    for (let i = 0; i < vals.length; i++) {
      const r = vals[i];
      const id = idCol ? String(r[idCol - 1] || '').trim() : '';
      const name = nameCol ? String(r[nameCol - 1] || '').trim() : '';
      if (!id && !name) continue;
      const serial = serialCol ? String(r[serialCol - 1] || '').trim() : '';
      const doneVal = cols.doneCol ? String(r[cols.doneCol - 1] || '').trim() : '';
      const inspectDateVal = inspectDateCol ? String(r[inspectDateCol - 1] || '').trim().slice(0, 10) : '';
      const pathVal = cols.pathCol ? String(r[cols.pathCol - 1] || '').trim() : '';
      const specialVal = cols.specialCol ? String(r[cols.specialCol - 1] || '').trim() : '';
      const bg = nameBgs ? nameBgs[i][0] : '';
      const isStrike = nameLines ? (nameLines[i][0] === 'line-through') : false;
      const st = classifyRowStatus(r, bg, name, serial, cols, isStrike);
      sTotal++;
      if (st.exempt) sEx++;
      else if (st.done_kind === 'program') { sDone++; sProg++; }
      else if (st.done_kind === 'manual') { sDone++; sMan++; }
      if (pathVal) sPath++;
      const rowValues = {};
      if (st.done) {
        for (let h = 0; h < headEntries.length; h++) {
          const hk = headEntries[h][0];
          const cIdx = headEntries[h][1];
          const cv = String(r[cIdx - 1] || '').trim();
          if (cv) rowValues[hk] = cv.length > 40 ? cv.slice(0, 40) : cv;
        }
      }
      bridges.push({
        sheet: sheet.getName(),
        row: i + 2,
        serial: serial,
        id: id,
        code: codeCol ? String(r[codeCol - 1] || '').trim() : '',
        spans: spansCol ? String(r[spansCol - 1] || '').trim() : '',
        name: name,
        done: doneVal || (st.done_kind === 'manual' ? 'manual' : ''),
        done_date: doneVal,
        inspect_date: inspectDateVal,
        done_kind: st.done_kind,
        done_reason: st.done_reason,
        exempt: st.exempt,
        exempt_reason: st.exempt_reason,
        special_note: specialVal,
        name_strike: isStrike,
        name_bg: bg || '',
        access_path: pathVal,
        access_aux: auxCol ? String(r[auxCol - 1] || '').trim() : '',
        crossover: crossCol ? String(r[crossCol - 1] || '').trim() : '',
        new2: cols.new2Col ? String(r[cols.new2Col - 1] || '').trim().slice(0, 40) : '',
        height_now: cols.heightCol ? String(r[cols.heightCol - 1] || '').trim() : '',
        guard: guardCol ? String(r[guardCol - 1] || '').trim() : '',
        waste: wasteCol ? String(r[wasteCol - 1] || '').trim() : '',
        salt: saltCol ? String(r[saltCol - 1] || '').trim() : '',
        photos: photoCol ? String(r[photoCol - 1] || '').trim() : '',
        row_values: rowValues,
        has_completeness: true,
      });
    }
    total += sTotal;
    done += sDone;
    doneProgram += sProg;
    doneManual += sMan;
    exempt += sEx;
    withPath += sPath;
    bySheet.push({
      sheet: sheet.getName(),
      total: sTotal,
      active_total: sTotal - sEx,
      done: sDone,
      done_program: sProg,
      done_manual: sMan,
      exempt: sEx,
      with_path: sPath,
    });
  }
  return {
    ok: true,
    sheets: sheets.map(s => s.getName()),
    bridges: bridges,
    stats: {
      total: total,
      active_total: total - exempt,
      done: done,
      done_program: doneProgram,
      done_manual: doneManual,
      exempt: exempt,
      with_path: withPath,
      by_sheet: bySheet,
    },
  };
}

function findBridgeRow(ss, invId, code, name, onlySheet) {
  const sheets = ss.getSheets().filter(s => s.getName() !== GUIDE_SHEET && (!onlySheet || s.getName() === onlySheet));
  const tries = [
    [String(invId || '').trim(), normKey('二代系統ID')],
    [String(code || '').trim(), normKey('橋梁編號')],
    [String(name || '').trim(), normKey('橋梁名稱')],
  ];
  for (const [wanted, colKey] of tries) {
    if (!wanted) continue;
    for (const sheet of sheets) {
      const heads = sheetHeadersMap(sheet);
      const col = heads[colKey];
      const lastRow = sheet.getLastRow();
      if (!col || lastRow < 2) continue;
      const colVals = sheet.getRange(2, col, lastRow - 1, 1).getDisplayValues();
      for (let i = 0; i < colVals.length; i++) {
        if (colVals[i][0] !== '' && sameValue(colVals[i][0], wanted)) {
          return { sheet: sheet, row: i + 2, heads: heads };
        }
      }
    }
  }
  return null;
}

function colToLetter(col) {
  let n = Number(col) || 0;
  let s = '';
  while (n > 0) {
    const rem = (n - 1) % 26;
    s = String.fromCharCode(65 + rem) + s;
    n = Math.floor((n - 1) / 26);
  }
  return s;
}

const MAX_FORMULA_SPANS = 8;

function isHeightPlaceholderText(val) {
  const s = String(val == null ? '' : val).normalize('NFKC').trim();
  return !s || /[=_：:]\s*[_＿]+\s*m?/i.test(s) || /【.*】/.test(s);
}

function heightColumns(heads) {
  return {
    nowCol: heads[normKey('本期梁下/橋下淨高(m)')] || heads[normKey('梁下淨高(m)')] || 0,
    priCol: heads[normKey('前期梁下/橋下淨高(m)')] || 0,
    rtbCol: heads[normKey('欄杆至河床高度(m)')] || 0,
    rCol: heads[normKey('欄杆高度(m)')] || 0,
    sCol: heads[normKey('橋面板厚(m)')] || 0,
    gCol: heads[normKey('大梁高度(m)')] || 0,
  };
}

/** 正向公式（自檢）：欄杆至河床高度(m) ＝ 梁下淨高 ＋（欄杆高度＋橋面板厚＋大梁高度）；相容 Excel 與 Google 試算表。 */
function buildRailingToBedFormula(row, hCols) {
  const nowRef = hCols.nowCol ? `${colToLetter(hCols.nowCol)}${row}` : '';
  const priRef = hCols.priCol ? `${colToLetter(hCols.priCol)}${row}` : '';
  const s = (nowRef && priRef) ? `IF(${nowRef}="",${priRef},${nowRef})` : (nowRef || priRef);
  if (!s || !hCols.rCol || !hCols.sCol || !hCols.gCol) return '';
  const u = `${colToLetter(hCols.rCol)}${row}`;
  const v = `${colToLetter(hCols.sCol)}${row}`;
  const w = `${colToLetter(hCols.gCol)}${row}`;
  const extra = `(${u}+${v}+${w})`;
  const text = `SUBSTITUTE(SUBSTITUTE(SUBSTITUTE(${s},"：","="),":","="),"m","")`;
  const pieces = [];
  for (let k = 1; k <= MAX_FORMULA_SPANS; k++) {
    const line = `TRIM(MID(SUBSTITUTE(${text},CHAR(10),REPT(" ",99)),${(k - 1) * 99 + 1},99))`;
    const lead = k === 1 ? '' : 'CHAR(10)&';
    const val = `TEXT(ROUND(VALUE(MID(${line},FIND("=",${line})+1,20))+${extra},2),"0.00")`;
    pieces.push(`IF(${line}="","",${lead}IFERROR(LEFT(${line},FIND("=",${line}))&${val},${line}))`);
  }
  return `=IF(OR(${s}="",COUNT(${u},${v},${w})<3),"",IFERROR(ROUND(${s}+${extra},2),${pieces.join('&')}))`;
}

/** 反向公式（委外檢測）：本期梁下淨高(m) ＝ 欄杆至河床高度(m) －（欄杆高度＋橋面板厚＋大梁高度）；相容 Excel 與 Google 試算表。 */
function buildHeightFromRailingFormula(row, hCols) {
  if (!hCols.rtbCol || !hCols.rCol || !hCols.sCol || !hCols.gCol) return '';
  const s = `${colToLetter(hCols.rtbCol)}${row}`;
  const u = `${colToLetter(hCols.rCol)}${row}`;
  const v = `${colToLetter(hCols.sCol)}${row}`;
  const w = `${colToLetter(hCols.gCol)}${row}`;
  const extra = `(${u}+${v}+${w})`;
  const text = `SUBSTITUTE(SUBSTITUTE(SUBSTITUTE(${s},"：","="),":","="),"m","")`;
  const pieces = [];
  for (let k = 1; k <= MAX_FORMULA_SPANS; k++) {
    const line = `TRIM(MID(SUBSTITUTE(${text},CHAR(10),REPT(" ",99)),${(k - 1) * 99 + 1},99))`;
    const lead = k === 1 ? '' : 'CHAR(10)&';
    const val = `TEXT(ROUND(VALUE(MID(${line},FIND("=",${line})+1,20))-${extra},2),"0.00")`;
    pieces.push(`IF(${line}="","",${lead}IFERROR(LEFT(${line},FIND("=",${line}))&${val},${line}))`);
  }
  return `=IF(OR(${s}="",COUNT(${u},${v},${w})<3),"",IFERROR(ROUND(${s}-${extra},2),${pieces.join('&')}))`;
}

function computeRailingToBed(heightVal, railing, slab, girder) {
  if (!heightVal || railing === '' || slab === '' || girder === '') return '';
  const r = Number(railing), s = Number(slab), g = Number(girder);
  if (isNaN(r) || isNaN(s) || isNaN(g)) return '';
  const extra = r + s + g;
  const text = String(heightVal).normalize('NFKC').trim();
  const piers = [...text.matchAll(/\bP\s*0*(\d+)\s*[=:]\s*(\d+(?:\.\d+)?)/gi)];
  if (piers.length > 0) {
    return piers.map(m => 'P' + String(Number(m[1])).padStart(2, '0') + '=' + (Number(m[2]) + extra).toFixed(2)).join('\n');
  }
  const m = text.match(/\bH\s*[=:]\s*(\d+(?:\.\d+)?)/i) || text.match(/^(\d+(?:\.\d+)?)\s*m?$/i);
  if (m) return Number((Number(m[1]) + extra).toFixed(2));
  return '';
}

function computeHeightFromRailing(rtbVal, railing, slab, girder) {
  if (!rtbVal || railing === '' || slab === '' || girder === '') return '';
  const r = Number(railing), s = Number(slab), g = Number(girder);
  if (isNaN(r) || isNaN(s) || isNaN(g)) return '';
  const extra = r + s + g;
  const text = String(rtbVal).normalize('NFKC').trim();
  const piers = [...text.matchAll(/\bP\s*0*(\d+)\s*[=:]\s*(\d+(?:\.\d+)?)/gi)];
  if (piers.length > 0) {
    return piers.map(m => 'P' + String(Number(m[1])).padStart(2, '0') + '=' + (Number(m[2]) - extra).toFixed(2)).join('\n');
  }
  const m = text.match(/\bH\s*[=:]\s*(\d+(?:\.\d+)?)/i) || text.match(/^(\d+(?:\.\d+)?)\s*m?$/i);
  if (m) return Number((Number(m[1]) - extra).toFixed(2));
  return '';
}

/**
 * 雙向高度公式自動判讀（防循環參照）：
 * - 委外檢測（欄杆至河床高度為實填值，且本期梁下淨高為空或原本就是公式，或 preferOutsourced=true）→ 本期梁下淨高寫入反推公式（>8 墩直接算）
 * - 自檢（本期梁下淨高為實填值，且欄杆至河床高度為空或原本就是公式）→ 欄杆至河床高度寫入正向公式（>8 墩直接算）
 * - 兩者皆空（例：僅有前期淨高或新列）→ 欄杆至河床高度寫入正向公式（自動參照本期或前期淨高）
 * - 兩者皆為人工實填值 → 均保留不覆蓋
 * 回傳 'forward' | 'reverse' | ''。
 */
function applyHeightFormulaToRow(row, hCols, lastCol, displayVals, formulas, writeVals, preferOutsourced) {
  if (!hCols.rtbCol || !hCols.nowCol || !hCols.rCol || !hCols.sCol || !hCols.gCol) return '';
  if (Math.max(hCols.rtbCol, hCols.nowCol, hCols.rCol, hCols.sCol, hCols.gCol) > lastCol) return '';

  const nowIdx = hCols.nowCol - 1;
  const rtbIdx = hCols.rtbCol - 1;
  const nowF = String(formulas[nowIdx] || '').trim();
  const rtbF = String(formulas[rtbIdx] || '').trim();
  const nowV = String(displayVals[nowIdx] || '').trim();
  const rtbV = String(displayVals[rtbIdx] || '').trim();
  const priV = (hCols.priCol && hCols.priCol <= lastCol) ? String(displayVals[hCols.priCol - 1] || '').trim() : '';
  const rV = String(displayVals[hCols.rCol - 1] || '').trim();
  const sV = String(displayVals[hCols.sCol - 1] || '').trim();
  const gV = String(displayVals[hCols.gCol - 1] || '').trim();

  const nowIsLiteral = !nowF && nowV !== '' && !isHeightPlaceholderText(nowV);
  const rtbIsLiteral = !rtbF && rtbV !== '' && !isHeightPlaceholderText(rtbV);

  if (rtbIsLiteral && (preferOutsourced || !nowIsLiteral)) {
    // 委外檢測：欄杆至河床高度有實值 → 反推寫入「本期梁下淨高(m)」公式
    const piers = [...rtbV.normalize('NFKC').matchAll(/\bP\s*0*(\d+)\s*[=:]/gi)];
    let targetVal = '';
    if (piers.length > MAX_FORMULA_SPANS) {
      targetVal = computeHeightFromRailing(rtbV, rV, sV, gV);
    } else {
      targetVal = buildHeightFromRailingFormula(row, hCols);
    }
    if (targetVal !== '' && String(writeVals[nowIdx] || '') !== String(targetVal)) {
      writeVals[nowIdx] = targetVal;
      formulas[nowIdx] = String(targetVal).startsWith('=') ? targetVal : '';
      return 'reverse';
    }
    return '';
  }

  if (nowIsLiteral && !rtbIsLiteral) {
    // 自檢：本期梁下淨高有實值 → 正向寫入「欄杆至河床高度(m)」公式
    const piers = [...nowV.normalize('NFKC').matchAll(/\bP\s*0*(\d+)\s*[=:]/gi)];
    let targetVal = '';
    if (piers.length > MAX_FORMULA_SPANS) {
      targetVal = computeRailingToBed(nowV, rV, sV, gV);
    } else {
      targetVal = buildRailingToBedFormula(row, hCols);
    }
    if (targetVal !== '' && String(writeVals[rtbIdx] || '') !== String(targetVal)) {
      writeVals[rtbIdx] = targetVal;
      formulas[rtbIdx] = String(targetVal).startsWith('=') ? targetVal : '';
      return 'forward';
    }
    return '';
  }

  if (!nowIsLiteral && !rtbIsLiteral) {
    // 兩者皆未填實值：確保欄杆至河床高度具備正向公式（可吃前期淨高；避免兩邊互指循環）
    if (nowF) return '';
    const activePri = !isHeightPlaceholderText(priV) ? priV : '';
    const piers = [...activePri.normalize('NFKC').matchAll(/\bP\s*0*(\d+)\s*[=:]/gi)];
    let targetVal = '';
    if (piers.length > MAX_FORMULA_SPANS) {
      targetVal = computeRailingToBed(activePri, rV, sV, gV);
    } else {
      targetVal = buildRailingToBedFormula(row, hCols);
    }
    if (targetVal !== '' && String(writeVals[rtbIdx] || '') !== String(targetVal)) {
      writeVals[rtbIdx] = targetVal;
      formulas[rtbIdx] = String(targetVal).startsWith('=') ? targetVal : '';
      return 'forward';
    }
  }
  return '';
}

function handleSyncBridge(req) {
  const lock = LockService.getDocumentLock();
  lock.waitLock(25000);
  try {
    const ss = SpreadsheetApp.getActiveSpreadsheet();
    const found = findBridgeRow(ss, req.inventory_id, req.code, req.name, req.sheet || '');
    if (!found) {
      return { ok: false, error: `總表中找不到這座橋（二代系統ID ${req.inventory_id}、${req.name}）` };
    }
    const { sheet, row, heads } = found;
    const lastCol = Math.max(sheet.getLastColumn(), 1);
    const rowRange = sheet.getRange(row, 1, 1, lastCol);

    // 單次整列讀取（保留公式不被蓋掉），記憶體中完成所有變更後再單次批次寫回，速度提升 5~10 倍
    const displayVals = rowRange.getDisplayValues()[0];
    const formulas = rowRange.getFormulas()[0];
    const rawVals = rowRange.getValues()[0];
    const writeVals = rawVals.map((v, idx) => (formulas[idx] ? formulas[idx] : v));
    const bgs = rowRange.getBackgrounds()[0];
    const notes = rowRange.getNotes()[0];
    let dirtyVal = false, dirtyBg = false, dirtyNote = false;

    const setVal = (col, v) => {
      const idx = col - 1;
      const converted = toValue(v);
      writeVals[idx] = converted;
      displayVals[idx] = String(v == null ? '' : v);
      formulas[idx] = '';
      dirtyVal = true;
    };
    const setBg = (col, color) => {
      const idx = col - 1;
      const next = color || '#ffffff';
      if (String(bgs[idx] || '').toLowerCase() !== String(next).toLowerCase()) {
        bgs[idx] = color;
        dirtyBg = true;
      }
    };
    const setNote = (col, text) => {
      const idx = col - 1;
      const next = String(text || '');
      if (String(notes[idx] || '') !== next) {
        notes[idx] = next;
        dirtyNote = true;
      }
    };

    const today = Utilities.formatDate(new Date(), Session.getScriptTimeZone(), 'yyyy-MM-dd');
    const colKeys = req.column_keys || {};
    const colLabels = req.column_labels || {};
    const ticks = new Set(req.ticks || []);
    const preserveManual = req.preserve_manual !== false;
    const locked = new Set(req.locked || ['prior1', 'prior2', 'prior3', 'height_prior', 'repairs']);
    const forceUpdate = new Set(req.force_update || []);
    const report = [`${sheet.getName()} 第 ${row} 列：${req.name || req.inventory_id}`];

    // 1. 系統資料核對（空白填入；不同標橘底加附註，不覆寫）
    for (const [name, val] of Object.entries(req.system || {})) {
      const col = heads[colKeys[name]];
      if (!col || col > lastCol || val === '' || val == null) continue;
      const cur = String(displayVals[col - 1] || '').trim();
      if (cur === '') {
        setVal(col, val);
        report.push(`${colLabels[name] || name}：填入系統值 ${val}`);
      } else if (!sameValue(cur, val)) {
        setBg(col, COLOR_CHECK);
        setNote(col, `系統值：${val}（${today} 填報助手核對）`);
        report.push(`${colLabels[name] || name}：清單 ${cur} 與系統 ${val} 不同（已標橘底，未修改）`);
      }
    }

    // 2. 程式整理欄位（只寫入程式欄位，人工修改或既有無記號文字保留不覆寫；forceUpdate 時更新前期已維修）
    for (const [name, val] of Object.entries(req.values || {})) {
      const col = heads[colKeys[name]];
      if (!col || col > lastCol) continue;
      const cur = String(displayVals[col - 1] || '').trim();
      const note = String(notes[col - 1] || '');
      const state = generatedState(cur, note);

      if (!locked.has(name)) {
        // 本期資料不鎖定：每次以最新覆寫，移除舊的程式附註與「淨高與前期不同」橘底
        if (ticks.has(name) && !val && cur !== '') continue;
        if (name === 'photos' && cur === '是') continue;       // 六張基本照片已為「是」時不再重複寫入
        if (name === 'height_now' && !val) continue;
        if (cur !== String(val)) setVal(col, val);
        if (note.indexOf(FIX_TAG) >= 0) {                      // 改由程式填寫：校正的附註與淺黃底不需要了
          setNote(col, '');
          if (String(bgs[col - 1] || '').toLowerCase() === COLOR_FIX) setBg(col, null);
        } else if (note && (note.indexOf(GENERATED_TAG) >= 0 || note.indexOf('淨高與前期不同') >= 0)) {
          setNote(col, '');
          if (String(bgs[col - 1] || '').toLowerCase() === String(COLOR_CHECK).toLowerCase()) setBg(col, null);
        }
        continue;
      }
      if (ticks.has(name) && !val && state === null && cur !== '') continue;
      if (state === 'edited') {
        report.push(`${colLabels[name] || name}：已人工修正，保留不覆寫`);
        continue;
      }
      if (!forceUpdate.has(name) && preserveManual && state === null && cur !== '' && cur !== '無' && name !== 'done' && !ticks.has(name)) {
        report.push(`${colLabels[name] || name}：已有人工內容，保留不覆寫`);
        continue;
      }
      if (name === 'height_prior' && cur !== '' && state === null) continue;

      if (cur !== String(val)) {
        setVal(col, val);
      }
      const stamp = contentStamp(val);
      setNote(col, `${GENERATED_TAG} ${today}｜識別碼 ${stamp}（修改這格後，程式同步時不會覆寫）`);
    }

    // 2b. 新增橋梁防漏：若三個「前期觀測劣化」欄在雲端全部空白，才由 prior_if_blank 補填一次
    const priorIfBlank = req.prior_if_blank || {};
    const priorKeys = ['prior1', 'prior2', 'prior3'].filter(k => Object.prototype.hasOwnProperty.call(priorIfBlank, k));
    if (priorKeys.length === 3) {
      const pCols = priorKeys.map(k => heads[colKeys[k]] || 0);
      if (pCols.every(c => c > 0 && c <= lastCol && String(displayVals[c - 1] || '').trim() === '')) {
        for (let i = 0; i < priorKeys.length; i++) {
          const val = String(priorIfBlank[priorKeys[i]] || '');
          if (val !== '') {
            setVal(pCols[i], val);
            setNote(pCols[i], `${GENERATED_TAG} ${today}｜識別碼 ${contentStamp(val)}（修改這格後，程式同步時不會覆寫）`);
          }
        }
        report.push('前期觀測劣化：雲端原為空白（新增橋），已自動補填前期劣化資料');
      }
    }

    // 2c. 本期有前期缺失標記「已維修」：追加至「過去維修紀錄」（保留原本歷史紀錄且不重複追加）
    const appendRepairs = Array.isArray(req.append_repairs) ? req.append_repairs.filter(s => String(s || '').trim()) : [];
    const repCol = heads[colKeys['repairs']];
    if (appendRepairs.length > 0 && repCol && repCol <= lastCol) {
      const curText = String(displayVals[repCol - 1] || '').trim();
      const existingLines = curText && curText !== '無' ? curText.split(/\r?\n/).map(s => s.trim()).filter(Boolean) : [];
      const normSet = new Set(existingLines.map(s => s.normalize('NFKC').replace(/\s+/g, '')));
      let addedCount = 0;
      for (const line of appendRepairs) {
        const clean = String(line).trim();
        const norm = clean.normalize('NFKC').replace(/\s+/g, '');
        if (!normSet.has(norm)) {
          existingLines.push(clean);
          normSet.add(norm);
          addedCount++;
        }
      }
      if (addedCount > 0) {
        const merged = existingLines.join('\n');
        setVal(repCol, merged);
        setNote(repCol, `${GENERATED_TAG} ${today}｜識別碼 ${contentStamp(merged)}（修改這格後，程式同步時不會覆寫）`);
        report.push(`過去維修紀錄：已追加 ${addedCount} 筆本期已維修項目（保留原有歷史紀錄）`);
      }
    }

    // 3. 雙向高度公式自動導入（自檢填本期淨高 → 欄杆至河床高度正向公式；委外填欄杆至河床高度 → 本期淨高反推公式）
    const hCols = heightColumns(heads);
    const preferOutsourced = Object.keys(req.values || {}).some(k => {
      const ck = colKeys[k] || '';
      return ck === normKey('欄杆至河床高度(m)') && String(req.values[k] || '').trim() !== '';
    });
    const fDir = applyHeightFormulaToRow(row, hCols, lastCol, displayVals, formulas, writeVals, preferOutsourced);
    if (fDir) {
      dirtyVal = true;
      report.push(fDir === 'reverse'
        ? '本期梁下淨高(m)：已依委外「欄杆至河床高度(m)」導入反推公式'
        : '欄杆至河床高度(m)：已依梁下淨高導入計算公式');
    }

    // 4. 橋梁名稱兩階段自動上色（與 onEdit / syncAllBridgeColors 規則完全一致）：
    //    系統填寫完成有日期（程式處理）或本期劣化／淨高有填（手動填寫）→ 綠底（優先）；否則下橋路徑有填 → 黃底；異動／免檢保留原底色
    const nameCol = heads[normKey('橋梁名稱')];
    if (nameCol && nameCol <= lastCol) {
      const serialCol = heads[normKey('序號')] || 0;
      const serial = serialCol && serialCol <= lastCol ? String(displayVals[serialCol - 1] || '').trim() : '';
      const nameVal = String(displayVals[nameCol - 1] || '').trim();
      const nameStrike = sheet.getRange(row, nameCol).getFontLine() === 'line-through';
      const colorRes = computeBridgeNameColor(displayVals, serial, nameVal, statusColumns(heads), nameStrike);
      if (!colorRes.skip && colorRes.color) {
        setBg(nameCol, colorRes.color);
      }
    }

    // 單次整列批次寫回（至多 3 次 API 呼叫，大幅降低鎖定時間）
    if (dirtyVal) rowRange.setValues([writeVals]);
    if (dirtyBg) rowRange.setBackgrounds([bgs]);
    if (dirtyNote) rowRange.setNotes([notes]);

    return { ok: true, sheet: sheet.getName(), row: row, report: report };
  } finally {
    lock.releaseLock();
  }
}

function normIsoDate(v) {
  const s = String(v == null ? '' : v).trim().slice(0, 10);
  const m = s.match(/^(\d{4})[-/](\d{1,2})[-/](\d{1,2})$/);
  if (!m) return '';
  return m[1] + '-' + String(Number(m[2])).padStart(2, '0') + '-' + String(Number(m[3])).padStart(2, '0');
}

/** v6.0.0：單次批次寫入多座橋的「系統檢測完成日期」至各工作表動態末欄（只需 1 次網路呼叫，全程 LockService 保護）。 */
function handleBatchInspectDates(req) {
  const lock = LockService.getDocumentLock();
  lock.waitLock(25000);
  try {
    const ss = SpreadsheetApp.getActiveSpreadsheet();
    const header = String(req.header || '系統檢測完成日期').trim() || '系統檢測完成日期';
    const headerKey = normKey(header);
    const items = Array.isArray(req.items) ? req.items : [];
    if (items.length === 0) {
      return { ok: true, updated: 0, skipped: 0, not_found: 0, columns_added: [], report: ['無待寫入項目'] };
    }

    // 一次讀取各工作表身分欄建立索引（只讀 1 次）
    const sheetInfos = [];
    const bySheetId = {};
    const byId = {};
    const bySheetCode = {};
    const bySheetName = {};
    const byName = {};
    const nameCounts = {};

    for (const sheet of ss.getSheets()) {
      if (sheet.getName() === GUIDE_SHEET) continue;
      const lastRow = sheet.getLastRow();
      const lastCol = sheet.getLastColumn();
      if (lastRow < 2 || lastCol < 1) continue;
      const heads = sheetHeadersMap(sheet);
      const idCol = heads[normKey('二代系統ID')] || 0;
      const codeCol = heads[normKey('橋梁編號')] || 0;
      const nameCol = heads[normKey('橋梁名稱')] || 0;
      if (!idCol && !nameCol) continue;

      const sname = sheet.getName();
      const idVals = idCol ? sheet.getRange(2, idCol, lastRow - 1, 1).getDisplayValues() : null;
      const codeVals = codeCol ? sheet.getRange(2, codeCol, lastRow - 1, 1).getDisplayValues() : null;
      const nameVals = nameCol ? sheet.getRange(2, nameCol, lastRow - 1, 1).getDisplayValues() : null;

      const info = {
        sheet: sheet,
        name: sname,
        lastRow: lastRow,
        lastCol: lastCol,
        heads: heads,
        pending: {},    // row (2..lastRow) -> inspect_date
      };
      sheetInfos.push(info);

      for (let i = 0; i < lastRow - 1; i++) {
        const rowNum = i + 2;
        const bid = idVals ? String(idVals[i][0] || '').trim().replace(/\.0+$/, '') : '';
        const bcode = codeVals ? String(codeVals[i][0] || '').trim() : '';
        const bname = nameVals ? String(nameVals[i][0] || '').trim().replace(/\s+/g, '') : '';
        if (!bid && !bname) continue;
        const target = { info: info, row: rowNum };
        if (bid) {
          bySheetId[sname + '|' + bid] = target;
          if (!byId[bid]) byId[bid] = target;
        }
        if (bcode) bySheetCode[sname + '|' + bcode] = target;
        if (bname) {
          bySheetName[sname + '|' + bname] = target;
          nameCounts[bname] = (nameCounts[bname] || 0) + 1;
          byName[bname] = target;
        }
      }
    }

    let notFound = 0;
    for (const item of items) {
      if (!item || typeof item !== 'object') continue;
      const newDate = normIsoDate(item.inspect_date);
      if (!newDate) continue;
      const sname = String(item.sheet || '').trim();
      const bid = String(item.inventory_id || item.id || '').trim().replace(/\.0+$/, '');
      const bcode = String(item.code || '').trim();
      const bname = String(item.name || '').trim().replace(/\s+/g, '');

      const hit =
        (sname && bid && bySheetId[sname + '|' + bid]) ||
        (bid && byId[bid]) ||
        (sname && bcode && bySheetCode[sname + '|' + bcode]) ||
        (sname && bname && bySheetName[sname + '|' + bname]) ||
        (bname && nameCounts[bname] === 1 && byName[bname]) ||
        null;
      if (!hit) {
        notFound++;
        continue;
      }
      const prev = hit.info.pending[hit.row] || '';
      if (!prev || newDate > prev) {
        hit.info.pending[hit.row] = newDate;
      }
    }

    let updated = 0;
    let skipped = 0;
    const columnsAdded = [];
    const sheetCounts = [];

    for (const info of sheetInfos) {
      const pendingRows = Object.keys(info.pending);
      if (pendingRows.length === 0) continue;

      let col = info.heads[headerKey] || 0;
      if (!col) {
        col = info.lastCol + 1;
        const headCell = info.sheet.getRange(1, col);
        headCell.setValue(header);
        if (col > 1) {
          info.sheet.getRange(1, col - 1).copyFormatToRange(info.sheet, col, col, 1, 1);
        }
        info.sheet.setColumnWidth(col, 118);
        columnsAdded.push(info.name);
      }

      const colRange = info.sheet.getRange(2, col, info.lastRow - 1, 1);
      const disp = colRange.getDisplayValues();
      const writeVals = colRange.getValues();
      let sheetUpd = 0;
      for (const rowKey of pendingRows) {
        const rNum = Number(rowKey);
        const idx = rNum - 2;
        const newDate = info.pending[rowKey];
        const curDate = normIsoDate(disp[idx][0]);
        if (curDate && curDate >= newDate) {
          skipped++;
          continue;
        }
        writeVals[idx][0] = newDate;
        updated++;
        sheetUpd++;
      }
      if (sheetUpd > 0) {
        colRange.setNumberFormat('@');
        colRange.setValues(writeVals);
        sheetCounts.push(`${info.name}：寫入 ${sheetUpd} 座`);
      }
    }

    const report = [`共更新 ${updated} 座橋梁之「${header}」（略過無須更新 ${skipped} 座，總表未找到 ${notFound} 座）`];
    if (columnsAdded.length > 0) {
      report.push(`已動態於末欄新增「${header}」工作表：${columnsAdded.join('、')}`);
    }
    return {
      ok: true,
      updated: updated,
      skipped: skipped,
      not_found: notFound,
      columns_added: columnsAdded,
      report: report.concat(sheetCounts),
    };
  } finally {
    lock.releaseLock();
  }
}

/** v6.12.0：人工填寫校正——讀各橋「本期新增劣化」三格的內容、附註與底色。 */
function handleReadNewDefects() {
  const out = [];
  for (const sheet of SpreadsheetApp.getActiveSpreadsheet().getSheets()) {
    if (sheet.getName() === GUIDE_SHEET) continue;
    const lastRow = sheet.getLastRow(), lastCol = sheet.getLastColumn();
    if (lastRow < 2 || lastCol < 1) continue;
    const heads = sheetHeadersMap(sheet), cols = statusColumns(heads);
    const idCol = heads[normKey('二代系統ID')] || 0;
    const three = [cols.new1Col, cols.new2Col, cols.new3Col];
    if (!idCol || three.some(c => !c)) continue;
    const pick = (col, name) => sheet.getRange(2, col, lastRow - 1, 1)[name]();
    const ids = pick(idCol, 'getDisplayValues');
    const vals = three.map(c => pick(c, 'getDisplayValues'));
    const notes = three.map(c => pick(c, 'getNotes'));
    const fills = three.map(c => pick(c, 'getBackgrounds'));
    const rows = [];
    for (let i = 0; i < ids.length; i++) {
      const id = String(ids[i][0] || '').trim();
      if (!id) continue;
      rows.push([id].concat(vals.map(v => v[i][0]), notes.map(v => v[i][0]), fills.map(v => v[i][0])));
    }
    out.push({ name: sheet.getName(), rows: rows });
  }
  return { ok: true, sheets: out };
}

function fixNote(old, before, today) {
  const mark = '原內容：';
  const prev = String(before || '');
  const at = prev.indexOf(mark);
  const kept = prev.indexOf(FIX_TAG) >= 0 && at >= 0
    ? prev.slice(at + mark.length)                     // 重複校正：保留最早的原內容
    : (String(old || '').trim() || '（空白）') + (prev.trim() ? '\n原附註：' + prev : '');
  return `${FIX_TAG} ${today}｜請檢查，確認後清除底色\n${mark}${kept}`;
}

/** v6.12.0：人工填寫校正——三格仍是比對時的內容才寫入；標淺黃底，原內容存附註，並重算橋名底色。 */
function handleWriteNewDefects(req) {
  const lock = LockService.getDocumentLock();
  lock.waitLock(25000);
  try {
    const ss = SpreadsheetApp.getActiveSpreadsheet();
    const today = Utilities.formatDate(new Date(), Session.getScriptTimeZone(), 'yyyy-MM-dd');
    const clean = v => String(v == null ? '' : v).normalize('NFKC').trim();
    const results = [];
    for (const item of (Array.isArray(req.items) ? req.items : [])) {
      const found = item.sheet && item.inventory_id ? findBridgeRow(ss, item.inventory_id, '', '', item.sheet) : null;
      const cols = found ? statusColumns(found.heads) : null;
      const three = cols ? [cols.new1Col, cols.new2Col, cols.new3Col] : [0];
      if (three.some(c => !c)) { results.push('missing'); continue; }
      const { sheet, row, heads } = found;
      const cells = three.map(c => sheet.getRange(row, c, 1, 1));
      const keys = ['new1', 'new2', 'new3'];
      const current = cells.map(c => String(c.getDisplayValues()[0][0] || ''));
      if (current.some((v, i) => clean(v) !== clean((item.expect || {})[keys[i]]))) { results.push('changed'); continue; }
      cells.forEach((cell, i) => {
        const note = fixNote(current[i], cell.getNotes()[0][0], today);
        cell.setValues([[String(item.values[keys[i]] || '')]]);
        cell.setBackgrounds([[COLOR_FIX]]);
        cell.setNotes([[note]]);
      });
      const nameCol = heads[normKey('橋梁名稱')] || 0;
      if (nameCol) {
        const shown = sheet.getRange(row, 1, 1, sheet.getLastColumn()).getDisplayValues()[0];
        three.forEach((c, i) => { shown[c - 1] = String(item.values[keys[i]] || ''); });
        const nameCell = sheet.getRange(row, nameCol, 1, 1);
        const serialCol = heads[normKey('序號')] || 0;
        const res = computeBridgeNameColor(shown, serialCol ? String(shown[serialCol - 1] || '').trim() : '',
          String(shown[nameCol - 1] || '').trim(), cols, nameCell.getFontLines()[0][0] === 'line-through');
        if (!res.skip && res.color) nameCell.setBackgrounds([[res.color]]);
      }
      results.push('ok');
    }
    return { ok: true, results: results };
  } finally {
    lock.releaseLock();
  }
}

function handleExportAll() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const out = [];
  for (const sheet of ss.getSheets()) {
    if (sheet.getName() === GUIDE_SHEET) continue;
    const lastRow = sheet.getLastRow();
    const lastCol = sheet.getLastColumn();
    if (lastRow < 1 || lastCol < 1) continue;
    const headers = sheet.getRange(1, 1, 1, lastCol).getDisplayValues()[0];
    if (lastRow < 2) {
      out.push({ name: sheet.getName(), headers: headers, rows: [], fills: [], notes: [], strikes: [] });
      continue;
    }
    const range = sheet.getRange(2, 1, lastRow - 1, lastCol);
    const fontLines = range.getFontLines();
    const sheetFormulas = range.getFormulas();
    const heads = sheetHeadersMap(sheet);
    const hCols = heightColumns(heads);
    const heightModes = {};
    if (hCols.nowCol && hCols.rtbCol && hCols.nowCol <= lastCol && hCols.rtbCol <= lastCol) {
      const disp = range.getDisplayValues();
      for (let i = 0; i < sheetFormulas.length; i++) {
        const nowF = String(sheetFormulas[i][hCols.nowCol - 1] || '').trim();
        const rtbF = String(sheetFormulas[i][hCols.rtbCol - 1] || '').trim();
        const rtbV = String(disp[i][hCols.rtbCol - 1] || '').trim();
        if (nowF && !rtbF && rtbV) {
          heightModes[String(i)] = 'rtb';   // 委外檢測：欄杆至河床高度為實值、本期淨高為反推公式
        }
      }
      out.push({
        name: sheet.getName(),
        headers: headers,
        rows: disp,
        fills: range.getBackgrounds(),
        notes: range.getNotes(),
        strikes: fontLines.map(row => row.map(fl => fl === 'line-through' ? 1 : 0)),
        height_modes: heightModes,
      });
    } else {
      out.push({
        name: sheet.getName(),
        headers: headers,
        rows: range.getDisplayValues(),
        fills: range.getBackgrounds(),
        notes: range.getNotes(),
        strikes: fontLines.map(row => row.map(fl => fl === 'line-through' ? 1 : 0)),
        height_modes: heightModes,
      });
    }
  }
  return { ok: true, title: ss.getName(), sheets: out };
}

/**
 * v6.10.0：開啟試算表時建立「填報助手」選單，提供一鍵溯及既往修正既有總表。
 */
function onOpen() {
  try {
    SpreadsheetApp.getUi()
      .createMenu('填報助手')
      .addItem('🚀 一鍵修正既有總表（補無新增劣化＋公式＋重算6色）', 'upgradeExistingSheets')
      .addSeparator()
      .addItem('一鍵重算全部橋名底色（6色規則＋清除舊條件式格式）', 'syncAllBridgeColors')
      .addItem('一鍵補齊淨高／欄杆至河床高度公式（自檢＋委外）', 'syncAllHeightFormulas')
      .addItem('一鍵補齊已完成列之「本期無新增劣化」(U=1/2/≧3)', 'backfillNoNewDefects')
      .addToUi();
  } catch (err) {
    // 非互動式環境略過
  }
}

function isManagedBridgeColor(hex) {
  const cur = String(hex || '').toLowerCase();
  const managed = [
    COLOR_DONE, COLOR_MAIN_DONE, COLOR_CORE_ONLY, COLOR_PATH, COLOR_CUSTOM_ONLY, '#b7e1cd',
  ].map(c => c.toLowerCase());
  return managed.indexOf(cur) >= 0 || isGreenHex(cur);
}

/**
 * 依三大類完整度判斷橋名目標底色（精簡合併版 6 色規則；絕不修改任何儲存格文字，
 * 完整保留「系統填寫完成有日期＝程式處理、未填＝手動填寫」識別）：
 * ① 下橋路徑：下橋路徑(ABCD) 有填
 * ② 新增劣化＋橋下淨高：U=1/2/≧3 任一欄有實質內容（含「本期無新增劣化」），且非跨水橋免填淨高／跨水橋已填本期淨高
 * ③ 自訂項目（次要）：橋名牌＋限重牌皆有填
 * 顏色對應：
 * - ①+②+③ 全齊 → 飽滿綠 (#93c47d)
 * - ①+② 完成、缺 ③ → 淺薄荷綠 (#d9ead3)
 * - ② 完成、缺 ① → 淺藍 (#cfe2f3)
 * - 僅 ① 完成、缺 ② → 亮黃 (#ffff00)
 * - 僅 ③ 完成（①② 皆缺）→ 淺灰 (#efefef)
 * - 皆未填 → 無底色（白）
 * - 異動／免檢（刪除線或關鍵字）→ 略過保留原底色
 */
function computeBridgeNameColor(r, serial, name, cols, nameStrike) {
  const specialVal = cols.specialCol ? String(r[cols.specialCol - 1] || '').trim() : '';
  if (findExemptReason(specialVal, name, serial, !!nameStrike)) {
    return { skip: true, kind: 'exempt', color: null };
  }
  const hasPath = cols.pathCol ? String(r[cols.pathCol - 1] || '').trim() !== '' : false;
  const hasNew = [cols.new1Col, cols.new2Col, cols.new3Col].some(c => c && hasMeaningfulValue(r[c - 1]));
  const crossover = cols.crossCol ? String(r[cols.crossCol - 1] || '').trim() : '';
  const nonWater = isNonWaterBridge(name, crossover);
  const heightRaw = cols.heightCol ? String(r[cols.heightCol - 1] || '').trim() : '';
  const hasHeight = nonWater || (!isHeightPlaceholderText(heightRaw) && hasMeaningfulValue(heightRaw));
  const hasCore = hasNew && hasHeight;

  let hasCustom = false;
  const hasPlateCol = !!(cols.plateCol && cols.plateCol > 0);
  const hasWeightCol = !!(cols.weightCol && cols.weightCol > 0);
  if (hasPlateCol || hasWeightCol) {
    const plateOk = !hasPlateCol || String(r[cols.plateCol - 1] || '').trim() !== '';
    const weightOk = !hasWeightCol || String(r[cols.weightCol - 1] || '').trim() !== '';
    hasCustom = plateOk && weightOk;
  }

  if (hasPath && hasCore && hasCustom) {
    return { skip: false, kind: 'full', color: COLOR_DONE };
  }
  if (hasPath && hasCore) {
    return { skip: false, kind: 'main', color: COLOR_MAIN_DONE };
  }
  if (!hasPath && hasCore) {
    return { skip: false, kind: 'core_only', color: COLOR_CORE_ONLY };
  }
  if (hasPath) {
    return { skip: false, kind: 'path', color: COLOR_PATH };
  }
  if (hasCustom) {
    return { skip: false, kind: 'custom_only', color: COLOR_CUSTOM_ONLY };
  }
  return { skip: false, kind: 'empty', color: null };
}

/**
 * v6.10.0：手動編輯試算表時的簡易觸發器（不需額外設定）。
 * - 編輯高度／板厚／大梁／護欄高度 → 依位置即時導入正向或反向高度公式
 * - 編輯路徑／劣化／淨高／橋名牌／限重牌／系統填寫完成 → 即時套用 6 色完整度橋名底色
 */
function onEdit(e) {
  try {
    if (!e || !e.range) return;
    const sheet = e.range.getSheet();
    if (!sheet || sheet.getName() === GUIDE_SHEET) return;
    const startRow = Math.max(e.range.getRow(), 2);
    const endRow = e.range.getLastRow();
    if (endRow < 2) return;
    const heads = sheetHeadersMap(sheet);
    const nameCol = heads[normKey('橋梁名稱')] || 0;
    const serialCol = heads[normKey('序號')] || 0;
    const cols = statusColumns(heads);
    const hCols = heightColumns(heads);
    if (!nameCol) return;

    // 使用者改了「人工填寫校正」標淺黃的格子：視為已檢查，清掉底色（原內容仍留在附註）
    [cols.new1Col, cols.new2Col, cols.new3Col].forEach(c => {
      if (!c || c < e.range.getColumn() || c > e.range.getLastColumn()) return;
      const cells = sheet.getRange(startRow, c, endRow - startRow + 1, 1);
      const cellBgs = cells.getBackgrounds(), cellNotes = cells.getNotes();
      for (let i = 0; i < cellBgs.length; i++) {
        if (String(cellBgs[i][0] || '').toLowerCase() === COLOR_FIX && String(cellNotes[i][0] || '').indexOf(FIX_TAG) >= 0) {
          sheet.getRange(startRow + i, c).setBackground(null);
        }
      }
    });

    const colorWatch = [
      cols.doneCol, cols.pathCol, cols.heightCol, cols.new1Col, cols.new2Col, cols.new3Col,
      cols.plateCol, cols.weightCol,
    ].filter(c => c > 0);
    const heightWatch = [hCols.nowCol, hCols.rtbCol, hCols.rCol, hCols.sCol, hCols.gCol].filter(c => c > 0);
    const startCol = e.range.getColumn();
    const endCol = e.range.getLastColumn();
    const touchedColor = colorWatch.some(c => c >= startCol && c <= endCol);
    const touchedHeight = heightWatch.some(c => c >= startCol && c <= endCol);
    if (!touchedColor && !touchedHeight) return;

    const lastCol = Math.max(sheet.getLastColumn(), 1);
    const numRows = endRow - startRow + 1;
    const blockRange = sheet.getRange(startRow, 1, numRows, lastCol);
    const vals = blockRange.getDisplayValues();

    // 1) 手動填寫高度或尺寸時：依填寫位置自動於另一欄導入對應公式（自檢正向 / 委外反向）
    if (touchedHeight && hCols.nowCol && hCols.rtbCol && hCols.rCol && hCols.sCol && hCols.gCol) {
      const fMatrix = blockRange.getFormulas();
      const rawMatrix = blockRange.getValues();
      const touchedRtb = hCols.rtbCol >= startCol && hCols.rtbCol <= endCol;
      for (let i = 0; i < numRows; i++) {
        const rNum = startRow + i;
        const writeRow = rawMatrix[i].map((v, idx) => (fMatrix[i][idx] ? fMatrix[i][idx] : v));
        const dir = applyHeightFormulaToRow(rNum, hCols, lastCol, vals[i], fMatrix[i], writeRow, touchedRtb);
        if (dir === 'reverse') {
          sheet.getRange(rNum, hCols.nowCol).setValue(writeRow[hCols.nowCol - 1]);
        } else if (dir === 'forward') {
          sheet.getRange(rNum, hCols.rtbCol).setValue(writeRow[hCols.rtbCol - 1]);
        }
      }
    }

    // 2) 橋名 6 色完整度即時上色（若同時剛補上高度公式，重讀最新顯示值）
    if (touchedColor || touchedHeight) {
      const latestVals = touchedHeight ? blockRange.getDisplayValues() : vals;
      const nameRange = sheet.getRange(startRow, nameCol, numRows, 1);
      const bgs = nameRange.getBackgrounds();
      const lines = nameRange.getFontLines();
      let changed = false;
      for (let i = 0; i < numRows; i++) {
        const r = latestVals[i];
        const name = String(r[nameCol - 1] || '').trim();
        if (!name) continue;
        const serial = serialCol ? String(r[serialCol - 1] || '').trim() : '';
        const res = computeBridgeNameColor(r, serial, name, cols, lines[i][0] === 'line-through');
        if (res.skip) continue;
        const cur = String(bgs[i][0] || '').toLowerCase();
        const target = (res.color || '#ffffff').toLowerCase();
        if (res.color === null && !isManagedBridgeColor(cur)) {
          continue;   // 非本程式管理底色時保留原本人工特殊底色
        }
        if (cur !== target) {
          bgs[i][0] = res.color;
          changed = true;
        }
      }
      if (changed) nameRange.setBackgrounds(bgs);
    }
  } catch (err) {
    // 手動編輯觸發器靜默保護，不中斷使用者輸入
  }
}

/**
 * v6.10.0：一鍵將「已完成填報」之既有列中，空白或「無」的 新增劣化(U=1 / U=2 / U≧3) 補寫為「本期無新增劣化」。
 * 未開始／僅填路徑列及異動免檢列一律略過不改。
 */
function backfillNoNewDefects(silent) {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  let sheetsTouched = 0, rowsUpdated = 0, cellsUpdated = 0;
  for (const sheet of ss.getSheets()) {
    if (sheet.getName() === GUIDE_SHEET) continue;
    const lastRow = sheet.getLastRow();
    const lastCol = sheet.getLastColumn();
    if (lastRow < 2 || lastCol < 1) continue;
    const heads = sheetHeadersMap(sheet);
    const nameCol = heads[normKey('橋梁名稱')] || 0;
    const idCol = heads[normKey('二代系統ID')] || 0;
    const serialCol = heads[normKey('序號')] || 0;
    const cols = statusColumns(heads);
    const newCols = [cols.new1Col, cols.new2Col, cols.new3Col].filter(c => c > 0 && c <= lastCol);
    if (!nameCol || !newCols.length) continue;

    const numRows = lastRow - 1;
    const vals = sheet.getRange(2, 1, numRows, lastCol).getDisplayValues();
    const nameBgs = sheet.getRange(2, nameCol, numRows, 1).getBackgrounds();
    const nameLines = sheet.getRange(2, nameCol, numRows, 1).getFontLines();
    const colBuffers = {};
    const colDirty = {};
    for (const c of newCols) {
      colBuffers[c] = sheet.getRange(2, c, numRows, 1).getValues();
      colDirty[c] = false;
    }
    let sheetDirty = false;
    for (let i = 0; i < numRows; i++) {
      const r = vals[i];
      const id = idCol ? String(r[idCol - 1] || '').trim() : '';
      const name = String(r[nameCol - 1] || '').trim();
      if (!id && !name) continue;
      const serial = serialCol ? String(r[serialCol - 1] || '').trim() : '';
      const st = classifyRowStatus(r, nameBgs[i][0], name, serial, cols, nameLines[i][0] === 'line-through');
      if (st.exempt || !st.done) continue;
      let rowHit = false;
      for (const c of newCols) {
        const cur = String(r[c - 1] || '').trim();
        if (cur === '' || cur === '無') {
          colBuffers[c][i][0] = NO_NEW_DEFECT_TEXT;
          colDirty[c] = true;
          sheetDirty = true;
          rowHit = true;
          cellsUpdated++;
        }
      }
      if (rowHit) rowsUpdated++;
    }
    if (sheetDirty) {
      for (const c of newCols) {
        if (colDirty[c]) sheet.getRange(2, c, numRows, 1).setValues(colBuffers[c]);
      }
      sheetsTouched++;
    }
  }
  const msg = `已完成列「本期無新增劣化」補寫完成！\n・更新工作表：${sheetsTouched} 張\n・更新橋梁列：${rowsUpdated} 座（共補寫 ${cellsUpdated} 格）`;
  if (!silent) {
    try {
      SpreadsheetApp.getUi().alert('填報助手 — 補寫「本期無新增劣化」', msg, SpreadsheetApp.getUi().ButtonSet.OK);
    } catch (err) {
      Logger.log(msg);
    }
  }
  return msg;
}

/**
 * v6.10.0：一鍵溯及既往重算全部工作表的 6 色橋名底色，並自動移除橋名欄衝突的舊黃底條件式格式（如 =$K2<>""）。
 */
function syncAllBridgeColors(silent) {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  let sheetsTouched = 0, fullCnt = 0, mainCnt = 0, coreOnlyCnt = 0, pathCnt = 0, customOnlyCnt = 0, exemptCnt = 0, changedCells = 0;
  let cfRemovedSheets = 0, cfRemovedRules = 0;
  for (const sheet of ss.getSheets()) {
    if (sheet.getName() === GUIDE_SHEET) continue;
    const lastRow = sheet.getLastRow();
    const lastCol = sheet.getLastColumn();
    if (lastRow < 2 || lastCol < 1) continue;
    const heads = sheetHeadersMap(sheet);
    const nameCol = heads[normKey('橋梁名稱')] || 0;
    const idCol = heads[normKey('二代系統ID')] || 0;
    const serialCol = heads[normKey('序號')] || 0;
    if (!nameCol) continue;

    // 自動移除橋名欄衝突的舊條件式格式（例如 =$K2<>"" → 黃底，避免覆蓋新 6 色底色）
    const cfRules = sheet.getConditionalFormatRules() || [];
    const keptRules = cfRules.filter(rule => !rule.getRanges().some(rg => rg.getColumn() <= nameCol && rg.getLastColumn() >= nameCol));
    if (keptRules.length < cfRules.length) {
      sheet.setConditionalFormatRules(keptRules);
      cfRemovedSheets++;
      cfRemovedRules += (cfRules.length - keptRules.length);
    }

    const cols = statusColumns(heads);
    const numRows = lastRow - 1;
    const vals = sheet.getRange(2, 1, numRows, lastCol).getDisplayValues();
    const nameRange = sheet.getRange(2, nameCol, numRows, 1);
    const bgs = nameRange.getBackgrounds();
    const lines = nameRange.getFontLines();
    let dirty = false;

    for (let i = 0; i < numRows; i++) {
      const r = vals[i];
      const id = idCol ? String(r[idCol - 1] || '').trim() : '';
      const name = String(r[nameCol - 1] || '').trim();
      if (!id && !name) continue;
      const serial = serialCol ? String(r[serialCol - 1] || '').trim() : '';
      const res = computeBridgeNameColor(r, serial, name, cols, lines[i][0] === 'line-through');
      if (res.skip) { exemptCnt++; continue; }
      if (res.kind === 'full') fullCnt++;
      else if (res.kind === 'main') mainCnt++;
      else if (res.kind === 'core_only') coreOnlyCnt++;
      else if (res.kind === 'path') pathCnt++;
      else if (res.kind === 'custom_only') customOnlyCnt++;
      const cur = String(bgs[i][0] || '').toLowerCase();
      const target = (res.color || '#ffffff').toLowerCase();
      if (res.color === null && !isManagedBridgeColor(cur)) {
        continue;
      }
      if (cur !== target) {
        bgs[i][0] = res.color;
        dirty = true;
        changedCells++;
      }
    }
    if (dirty) {
      nameRange.setBackgrounds(bgs);
      sheetsTouched++;
    }
  }

  let msg = `橋名 6 色底色重算完成！\n` +
    `・更新工作表：${sheetsTouched} 張（變更 ${changedCells} 格）\n` +
    `・飽滿綠（①路徑＋②劣化淨高＋③橋名牌限重牌全齊）：${fullCnt} 座\n` +
    `・淺薄荷綠（①②主體完成，缺橋名牌／限重牌）：${mainCnt} 座\n` +
    `・淺藍（②劣化淨高完成，缺下橋路徑）：${coreOnlyCnt} 座\n` +
    `・亮黃（僅①下橋路徑，缺劣化或跨水橋淨高）：${pathCnt} 座\n` +
    `・淺灰（僅填次要自訂項目）：${customOnlyCnt} 座\n` +
    `・略過異動／免檢列：${exemptCnt} 座`;
  if (cfRemovedRules > 0) {
    msg += `\n・已自動移除 ${cfRemovedSheets} 張工作表共 ${cfRemovedRules} 條舊橋名條件式格式`;
  }
  if (!silent) {
    try {
      SpreadsheetApp.getUi().alert('填報助手 — 橋名底色重算結果', msg, SpreadsheetApp.getUi().ButtonSet.OK);
    } catch (err) {
      Logger.log(msg);
    }
  }
  return msg;
}

/**
 * v6.10.0：一鍵補齊全部工作表的「欄杆至河床高度(m)」與「本期梁下淨高(m)」雙向公式：
 * - 自檢（本期梁下淨高為實填值）→ 欄杆至河床高度導入正向公式（＋欄杆＋板厚＋大梁）
 * - 委外檢測（欄杆至河床高度為實填值）→ 本期梁下淨高導入反向公式（－欄杆－板厚－大梁）
 * - 兩者皆空（例：僅有前期淨高）→ 欄杆至河床高度導入正向公式
 * - 兩者皆為人工實填值 → 保留不動，不覆蓋
 */
function syncAllHeightFormulas(silent) {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  let sheetsTouched = 0, forwardCnt = 0, reverseCnt = 0;
  for (const sheet of ss.getSheets()) {
    if (sheet.getName() === GUIDE_SHEET) continue;
    const lastRow = sheet.getLastRow();
    const lastCol = sheet.getLastColumn();
    if (lastRow < 2 || lastCol < 1) continue;
    const heads = sheetHeadersMap(sheet);
    const hCols = heightColumns(heads);
    const nameCol = heads[normKey('橋梁名稱')] || 0;
    const idCol = heads[normKey('二代系統ID')] || 0;
    if (!hCols.nowCol || !hCols.rtbCol || !hCols.rCol || !hCols.sCol || !hCols.gCol) continue;

    const numRows = lastRow - 1;
    const blockRange = sheet.getRange(2, 1, numRows, lastCol);
    const displayVals = blockRange.getDisplayValues();
    const formulas = blockRange.getFormulas();
    const rawVals = blockRange.getValues();
    const nowWrite = rawVals.map((r, i) => [formulas[i][hCols.nowCol - 1] || r[hCols.nowCol - 1]]);
    const rtbWrite = rawVals.map((r, i) => [formulas[i][hCols.rtbCol - 1] || r[hCols.rtbCol - 1]]);
    let nowDirty = false, rtbDirty = false;

    for (let i = 0; i < numRows; i++) {
      const id = idCol ? String(displayVals[i][idCol - 1] || '').trim() : '';
      const name = nameCol ? String(displayVals[i][nameCol - 1] || '').trim() : '';
      if (!id && !name) continue;
      const writeRow = rawVals[i].map((v, idx) => (formulas[i][idx] ? formulas[i][idx] : v));
      const dir = applyHeightFormulaToRow(i + 2, hCols, lastCol, displayVals[i], formulas[i], writeRow, false);
      if (dir === 'forward') {
        rtbWrite[i][0] = writeRow[hCols.rtbCol - 1];
        rtbDirty = true;
        forwardCnt++;
      } else if (dir === 'reverse') {
        nowWrite[i][0] = writeRow[hCols.nowCol - 1];
        nowDirty = true;
        reverseCnt++;
      }
    }
    if (nowDirty) sheet.getRange(2, hCols.nowCol, numRows, 1).setValues(nowWrite);
    if (rtbDirty) sheet.getRange(2, hCols.rtbCol, numRows, 1).setValues(rtbWrite);
    if (nowDirty || rtbDirty) sheetsTouched++;
  }

  const msg = `高度公式補齊完成！\n` +
    `・更新工作表：${sheetsTouched} 張\n` +
    `・自檢正向公式（淨高 ➜ 欄杆至河床高度）：${forwardCnt} 筆\n` +
    `・委外反向公式（欄杆至河床高度 ➜ 本期梁下淨高）：${reverseCnt} 筆`;
  if (!silent) {
    try {
      SpreadsheetApp.getUi().alert('填報助手 — 高度公式補齊結果', msg, SpreadsheetApp.getUi().ButtonSet.OK);
    } catch (err) {
      Logger.log(msg);
    }
  }
  return msg;
}

/**
 * v6.10.0：既有總表一鍵完整升級（依序執行：補齊「本期無新增劣化」→ 補齊雙向高度公式 → 重算 6 色橋名底色並清舊條件式格式）。
 */
function upgradeExistingSheets() {
  const m1 = backfillNoNewDefects(true);
  const m2 = syncAllHeightFormulas(true);
  SpreadsheetApp.flush();   // 確保新公式計算完成後再依最新淨高值重算顏色
  const m3 = syncAllBridgeColors(true);
  const fullMsg = `=== 1. 補寫本期無新增劣化 ===\n${m1}\n\n=== 2. 補齊雙向高度公式 ===\n${m2}\n\n=== 3. 重算 6 色橋名底色 ===\n${m3}`;
  try {
    SpreadsheetApp.getUi().alert('填報助手 — 既有總表一鍵升級完成', fullMsg, SpreadsheetApp.getUi().ButtonSet.OK);
  } catch (err) {
    Logger.log(fullMsg);
  }
  return fullMsg;
}
