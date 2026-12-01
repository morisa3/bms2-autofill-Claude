/**
 * 公路橋梁填報助手 v5.5.0 — 劣化規則與既有規則擴建雲端管理端點（Google Apps Script）
 *
 * 使用步驟：
 * 1. 將「橋梁劣化新規則管理表範本.xlsx」上傳到 Google 雲端硬碟 →「檔案」→「另存為 Google 試算表」
 * 2. 開啟轉換後的 Google 試算表 → 上方選單「擴充功能」→「Apps Script」
 * 3. 將本檔全部程式碼貼入編輯區，並把下方 SECRET_TOKEN 改成你們團隊自訂的金鑰字串
 * 4. 右上角「部署」→「新增部署作業」→ 類型選「網頁應用程式」
 *    - 執行身分：「我」
 *    - 誰可以存取：「所有人」
 * 5. 複製「網頁應用程式網址」與金鑰，貼進填報助手「其他功能 → ⚙ 設定 → 劣化規則與維修單價管理…」即可。
 *
 * 工作表說明：
 * - 「新增規則清單」：表單內沒有的新劣化，程式靜默寫入且檢核時同步讀取生效，累積後導出整理併入 v3.xlsx
 * - 「既有規則擴建」：判讀有相似既有規則的新寫法，程式靜默寫入供日後擴充關鍵字（不更動本機既有表單）
 */

// 版本：程式「測試連線」時比對，太舊會提醒重新部署（改這個檔案時請一併加大版本號）
const SCRIPT_VERSION = '5.5.0';

const SECRET_TOKEN = 'bridge-rule';
const RULES_SHEET = '新增規則清單';
const EXPAND_SHEET = '既有規則擴建';
const COLOR_PENDING = '#fff2cc'; // 待審核黃底

const DEFAULT_HEADERS = [
  '狀態', '新增日期', '來源', '目標工作表', '劣化ID', '適用構件',
  '劣化類型', '劣化樣態', '維修工法',
  '處單價', '平方公尺單價', '公尺單價', '立方公尺單價', '式單價', '其他單位單價',
  '處理方式', '任一關鍵字', '必要關鍵字', '排除關鍵字', '備註範本', '說明',
];

const EXPAND_HEADERS = [
  '狀態', '記錄日期', '來源橋梁與備註', '既有工作表', '既有劣化ID', '適用構件',
  '既有劣化類型', '既有劣化樣態', '既有維修工法', '既有任一關鍵字',
  '本次新劣化類型', '本次新劣化樣態', '本次網站工法／單價',
  '相似度／推薦理由', '建議補充動作', '備註／整理說明',
];

function doPost(e) {
  try {
    const raw = (e && e.postData && e.postData.contents) ? e.postData.contents : '{}';
    const req = JSON.parse(raw);
    if (SECRET_TOKEN && req.token !== SECRET_TOKEN) {
      return jsonOut({ ok: false, error: '金鑰驗證失敗，請確認填報助手與 Apps Script 的金鑰一致' });
    }
    const action = String(req.action || '');
    if (action === 'ping') return jsonOut(handlePing());
    if (action === 'append_rules') return jsonOut(handleAppendRules(req));
    if (action === 'list_rules') return jsonOut(handleListRules());
    if (action === 'append_expansions') return jsonOut(handleAppendExpansions(req));
    if (action === 'list_expansions') return jsonOut(handleListExpansions());
    return jsonOut({ ok: false, error: '不支援的操作：' + action });
  } catch (err) {
    return jsonOut({ ok: false, error: String(err && err.message ? err.message : err) });
  }
}

function doGet() {
  return jsonOut({ ok: true, message: '公路橋梁填報助手規則管理 Apps Script v' + SCRIPT_VERSION + ' 運作中（請使用 POST 呼叫）' });
}

function jsonOut(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}

function ensureSheet(ss, sheetName, expectedHeaders, insertIndex, headerBg) {
  let sheet = ss.getSheetByName(sheetName);
  if (!sheet) {
    sheet = (insertIndex != null) ? ss.insertSheet(sheetName, insertIndex) : ss.insertSheet(sheetName);
  }
  const headers = (expectedHeaders && expectedHeaders.length) ? expectedHeaders : DEFAULT_HEADERS;
  if (sheet.getLastRow() === 0) {
    sheet.getRange(1, 1, 1, headers.length).setValues([headers]);
    sheet.getRange(1, 1, 1, headers.length)
      .setBackground(headerBg || '#1e3a5f')
      .setFontColor('#ffffff')
      .setFontWeight('bold');
    sheet.setFrozenRows(1);
  }
  const lastCol = sheet.getLastColumn();
  const actualHeaders = sheet.getRange(1, 1, 1, lastCol).getDisplayValues()[0].map(h => String(h || '').trim());
  return { sheet, headers: actualHeaders };
}

function norm(v) {
  return String(v == null ? '' : v).normalize('NFKC').replace(/\s+/g, '').trim();
}

function handlePing() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const rInfo = ensureSheet(ss, RULES_SHEET, DEFAULT_HEADERS, 0, '#1e3a5f');
  const eInfo = ensureSheet(ss, EXPAND_SHEET, EXPAND_HEADERS, 1, '#0f5132');
  const count = Math.max(0, rInfo.sheet.getLastRow() - 1);
  const expandCount = Math.max(0, eInfo.sheet.getLastRow() - 1);
  return {
    ok: true,
    version: SCRIPT_VERSION,
    title: ss.getName(),
    sheet: rInfo.sheet.getName(),
    expand_sheet: eInfo.sheet.getName(),
    count: count,
    expand_count: expandCount,
    sheet_url: ss.getUrl(),
  };
}

function readSheetRows(sheet, headers) {
  const lastRow = sheet.getLastRow();
  if (lastRow < 2) return [];
  const vals = sheet.getRange(2, 1, lastRow - 1, headers.length).getDisplayValues();
  return vals.map(r => {
    const obj = {};
    for (let i = 0; i < headers.length; i++) obj[headers[i]] = r[i];
    return obj;
  });
}

function handleListRules() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const { sheet, headers } = ensureSheet(ss, RULES_SHEET, DEFAULT_HEADERS, 0, '#1e3a5f');
  return { ok: true, headers: headers, rows: readSheetRows(sheet, headers), sheet_url: ss.getUrl() };
}

function handleListExpansions() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const { sheet, headers } = ensureSheet(ss, EXPAND_SHEET, EXPAND_HEADERS, 1, '#0f5132');
  return { ok: true, headers: headers, rows: readSheetRows(sheet, headers), sheet_url: ss.getUrl() };
}

function appendUniqueRows(sheetName, defaultHeaders, insertIndex, headerBg, keyFields, dateField, req) {
  const lock = LockService.getDocumentLock();
  lock.waitLock(20000);
  try {
    const ss = SpreadsheetApp.getActiveSpreadsheet();
    const { sheet, headers } = ensureSheet(ss, sheetName, req.headers || defaultHeaders, insertIndex, headerBg);
    const incoming = Array.isArray(req.rows) ? req.rows : [];
    if (!incoming.length) {
      return { ok: true, added: 0, skipped: 0, sheet: sheet.getName(), sheet_url: ss.getUrl() };
    }

    const idxMap = {};
    headers.forEach((h, i) => { if (h) idxMap[h] = i; });
    const existingKeys = new Set();
    const lastRow = sheet.getLastRow();
    if (lastRow >= 2) {
      const vals = sheet.getRange(2, 1, lastRow - 1, headers.length).getDisplayValues();
      for (const r of vals) {
        const k = keyFields.map(f => norm(idxMap[f] != null ? r[idxMap[f]] : '')).join('|');
        if (k.replace(/\|/g, '')) existingKeys.add(k);
      }
    }

    const toInsert = [];
    let skipped = 0;
    const nowStr = Utilities.formatDate(new Date(), Session.getScriptTimeZone(), 'yyyy-MM-dd HH:mm');
    for (const item of incoming) {
      const k = keyFields.map(f => norm(item[f])).join('|');
      if (existingKeys.has(k)) {
        skipped++;
        continue;
      }
      existingKeys.add(k);
      const rowArr = headers.map(h => {
        if (h === '狀態') return item[h] || '待審核';
        if (h === dateField) return item[h] || nowStr;
        const v = item[h];
        if (v === '' || v == null) return '';
        const s = String(v).trim();
        if (/單價$/.test(h) && /^\d+(?:\.\d+)?$/.test(s)) return Number(s);
        return s;
      });
      toInsert.push(rowArr);
    }

    if (toInsert.length > 0) {
      const startRow = sheet.getLastRow() + 1;
      const range = sheet.getRange(startRow, 1, toInsert.length, headers.length);
      range.setValues(toInsert);
      range.setVerticalAlignment('middle').setWrap(true);
      const statusCol = idxMap['狀態'];
      if (statusCol != null) {
        sheet.getRange(startRow, statusCol + 1, toInsert.length, 1)
          .setBackground(COLOR_PENDING)
          .setHorizontalAlignment('center');
      }
    }

    return {
      ok: true,
      added: toInsert.length,
      skipped: skipped,
      sheet: sheet.getName(),
      sheet_url: ss.getUrl(),
      title: ss.getName(),
    };
  } finally {
    lock.releaseLock();
  }
}

function handleAppendRules(req) {
  return appendUniqueRows(
    RULES_SHEET,
    DEFAULT_HEADERS,
    0,
    '#1e3a5f',
    ['目標工作表', '適用構件', '劣化類型', '劣化樣態', '維修工法'],
    '新增日期',
    req
  );
}

function handleAppendExpansions(req) {
  return appendUniqueRows(
    EXPAND_SHEET,
    EXPAND_HEADERS,
    1,
    '#0f5132',
    ['既有劣化ID', '適用構件', '本次新劣化類型', '本次新劣化樣態'],
    '記錄日期',
    req
  );
}
