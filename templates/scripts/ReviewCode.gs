/**
 * 公路橋梁填報助手 v1.1.0 — 核對紀錄共用端點（Google Apps Script）
 *
 * 一個縣市配一份「核對紀錄」試算表，這個縣市各年度的總表都放在這裡，用「總表」欄區分。沒有設定時程式照常使用，只是不共用核對結果。
 *
 * 使用步驟：
 * 1. 新增一份空白 Google 試算表，取名例如「○○縣核對紀錄」（不要放進橋梁總表）
 * 2. 上方選單「擴充功能」→「Apps Script」，貼上本檔全部程式碼
 * 3. 把下方 SECRET_TOKEN 的引號內填入你們自訂的金鑰（至少 8 個字，不要和總表的金鑰相同）
 * 4. 右上角「部署」→「新增部署作業」→ 類型選「網頁應用程式」
 *    - 執行身分：「我」
 *    - 誰可以存取：「所有人」
 * 5. 複製「網頁應用程式網址」與金鑰，貼進填報助手「其他功能 → 設定與管理 → 核對紀錄共用…」
 *
 * 鄉鎮分頁由程式依總表建立並排序，不需要自己建名單。「核對內容」是壓縮文字，請不要手動修改。
 */

// 版本：程式「測試連線」時比對，太舊會提醒重新部署（改這個檔案時請一併加大版本號）
const SCRIPT_VERSION = '1.1.0';

const SECRET_TOKEN = '';

const HEADERS = ['序號', '二代系統ID', '橋名', '本期日期', '狀態', '筆數', '未確認', '核對人', '最後更新人', '更新時間', '版次', '總表',
  '核對內容1', '核對內容2', '核對內容3', '核對內容4', '核對內容5'];
const C = { serial: 0, id: 1, name: 2, date: 3, status: 4, count: 5, left: 6, people: 7, last: 8, at: 9, rev: 10, book: 11 };
const META = 12;                 // 前 12 欄是摘要，後面是核對內容
const PARTS = HEADERS.length - META;
const PART_SIZE = 45000;         // 一格最多 5 萬字
const OUTSIDE = '未列入總表';

function doPost(e) {
  try {
    const raw = (e && e.postData && e.postData.contents) ? e.postData.contents : '{}';
    const req = JSON.parse(raw);
    if (SECRET_TOKEN.length < 8) {
      return jsonOut({ ok: false, error: '尚未設定金鑰：請在 ReviewCode.gs 的 SECRET_TOKEN 填入至少 8 個字並重新部署' });
    }
    if (req.token !== SECRET_TOKEN) {
      return jsonOut({ ok: false, error: '金鑰驗證失敗，請確認填報助手與 Apps Script 的金鑰一致' });
    }
    const action = String(req.action || '');
    if (hasOldSheet()) locked(() => null);                // 舊分頁先補上「總表」欄
    if (action === 'ping') return jsonOut(handlePing());
    if (action === 'get_review') return jsonOut(handleGet(req));
    if (action === 'list_reviews') return jsonOut(handleList());
    if (action === 'put_reviews') return jsonOut(locked(() => handlePut(req)));
    if (action === 'arrange') return jsonOut({ ok: false, error: '填報助手版本太舊，請更新程式後再排列核對紀錄' });
    if (action === 'arrange_book') return jsonOut(locked(() => handleArrange(req)));
    return jsonOut({ ok: false, error: '不支援的操作：' + action });
  } catch (err) {
    return jsonOut({ ok: false, error: String(err && err.message ? err.message : err) });
  }
}

function doGet() {
  return jsonOut({ ok: true, message: '公路橋梁填報助手核對紀錄 Apps Script v' + SCRIPT_VERSION + ' 運作中（請使用 POST 呼叫）' });
}

function jsonOut(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}

function locked(work) {
  const lock = LockService.getDocumentLock();
  lock.waitLock(25000);
  try {
    addBookColumn();
    const result = work();
    SpreadsheetApp.flush();
    return result;
  } finally {
    lock.releaseLock();
  }
}

function text(v) { return String(v == null ? '' : v).trim(); }

// 以 = + - @ 開頭的文字前面加單引號，不會被當成公式
function plain(v) {
  const s = text(v);
  return /^[=+\-@]/.test(s) ? "'" + s : s;
}

function serialValue(v) {
  const s = text(v);
  return /^\d+$/.test(s) ? Number(s) : plain(s);
}

function isReviewSheet(sheet) {
  if (sheet.getLastRow() < 1 || sheet.getLastColumn() < META) return false;
  const heads = sheet.getRange(1, 1, 1, META).getDisplayValues()[0].map(text);
  return heads[C.id] === HEADERS[C.id] && heads[C.date] === HEADERS[C.date] && heads[C.rev] === HEADERS[C.rev] && heads[C.book] === HEADERS[C.book];
}

// v1.0.0 建立的分頁沒有「總表」欄：在「版次」後面補一欄，原有內容不動
function addBookColumn() {
  for (const sheet of SpreadsheetApp.getActiveSpreadsheet().getSheets()) {
    if (sheet.getLastRow() < 1 || sheet.getLastColumn() < META) continue;
    const heads = sheet.getRange(1, 1, 1, META).getDisplayValues()[0].map(text);
    if (heads[C.id] !== HEADERS[C.id] || heads[C.rev] !== HEADERS[C.rev] || heads[C.book] !== '核對內容1') continue;
    sheet.insertColumnAfter(C.rev + 1);
    sheet.showColumns(META);
    sheet.getRange(1, META, sheet.getMaxRows(), 1).setNumberFormat('@');
    sheet.getRange(1, META, 1, 1).setValues([[HEADERS[C.book]]]);
  }
}

function hasOldSheet() {
  return SpreadsheetApp.getActiveSpreadsheet().getSheets().some(s => s.getLastRow() > 0 && s.getLastColumn() >= META
    && text(s.getRange(1, META, 1, 1).getDisplayValues()[0][0]) === '核對內容1');
}

function reviewSheets() {
  return SpreadsheetApp.getActiveSpreadsheet().getSheets().filter(isReviewSheet);
}

// 全部紀錄的摘要，[{sheet, row, meta}]
function readAll() {
  const found = [];
  for (const sheet of reviewSheets()) {
    const last = sheet.getLastRow();
    if (last < 2) continue;
    sheet.getRange(2, 1, last - 1, META).getDisplayValues().forEach((meta, i) => {
      if (text(meta[C.id])) found.push({ sheet: sheet, row: i + 2, meta: meta.map(text) });
    });
  }
  return found;
}

function keyOf(id, date) { return text(id) + '|' + text(date); }

function metaOut(hit) {
  const m = hit.meta;
  return {
    id: m[C.id], date: m[C.date], name: m[C.name], sheet: hit.sheet.getName(), status: m[C.status],
    count: Number(m[C.count]) || 0, left: Number(m[C.left]) || 0, person: m[C.people], last: m[C.last], at: m[C.at], book: m[C.book],
    rev: Number(m[C.rev]) || 0,
  };
}

function dataOf(hit) {
  return hit.sheet.getRange(hit.row, META + 1, 1, PARTS).getDisplayValues()[0].join('');
}

function handlePing() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  return { ok: true, version: SCRIPT_VERSION, kind: 'review', title: ss.getName(), sheet_url: ss.getUrl(), count: readAll().length };
}

function handleGet(req) {
  const key = keyOf(req.id, req.date);
  const hit = readAll().find(h => keyOf(h.meta[C.id], h.meta[C.date]) === key);
  if (!hit) return { ok: true, record: null };
  return { ok: true, record: Object.assign(metaOut(hit), { data: dataOf(hit) }) };
}

function handleList() {
  return { ok: true, records: readAll().map(metaOut) };
}

// 自然排序：數字依大小；「未列入總表」在最後
function before(a, b) {
  if ((a === OUTSIDE) !== (b === OUTSIDE)) return b === OUTSIDE;
  const pa = a.match(/\d+|\D+/g) || [], pb = b.match(/\d+|\D+/g) || [];
  for (let i = 0; i < Math.min(pa.length, pb.length); i++) {
    if (pa[i] === pb[i]) continue;
    const na = /^\d/.test(pa[i]), nb = /^\d/.test(pb[i]);
    if (na && nb && Number(pa[i]) !== Number(pb[i])) return Number(pa[i]) < Number(pb[i]);
    if (na !== nb) return na;
    return pa[i] < pb[i];
  }
  return pa.length < pb.length;
}

function townSheet(name) {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  const wanted = (text(name) || OUTSIDE).slice(0, 100);
  let sheet = ss.getSheetByName(wanted);
  if (sheet && isReviewSheet(sheet)) return sheet;
  if (sheet && sheet.getLastRow() > 0) throw new Error('工作表「' + wanted + '」已有其他內容，請改名後再試');
  if (!sheet) {
    const all = ss.getSheets();
    let at = all.findIndex(s => isReviewSheet(s) && before(wanted, s.getName()));
    if (at < 0) at = all.length;
    sheet = ss.insertSheet(wanted, at);
  }
  const wide = sheet.getMaxColumns();
  if (wide < HEADERS.length) sheet.insertColumnsAfter(wide, HEADERS.length - wide);
  sheet.getRange(1, 2, sheet.getMaxRows(), HEADERS.length - 1).setNumberFormat('@');    // 日期、ID 維持文字
  sheet.getRange(1, 1, 1, HEADERS.length).setValues([HEADERS]);
  sheet.getRange(1, 1, 1, HEADERS.length).setBackground('#1e3a5f').setFontColor('#ffffff').setFontWeight('bold');
  sheet.setFrozenRows(1);
  sheet.hideColumns(META + 1, PARTS);
  return sheet;
}

function addRow(sheet, values) {
  const row = sheet.getLastRow() + 1;
  if (row > sheet.getMaxRows()) sheet.insertRowsAfter(sheet.getMaxRows(), 50);
  sheet.getRange(row, 2, 1, HEADERS.length - 1).setNumberFormat('@');
  sheet.getRange(row, 1, 1, HEADERS.length).setValues([values]);
}

function sortSheet(sheet) {
  const last = sheet.getLastRow();
  if (last > 2) {
    sheet.getRange(2, 1, last - 1, HEADERS.length).sort([{ column: C.book + 1, ascending: true }, { column: 1, ascending: true }, { column: 3, ascending: true }, { column: 4, ascending: true }]);
  }
}

function split(data) {
  const parts = [];
  for (let i = 0; i < PARTS; i++) parts.push(data.slice(i * PART_SIZE, (i + 1) * PART_SIZE));
  return parts;
}

function handlePut(req) {
  const records = Array.isArray(req.records) ? req.records : [];
  if (records.length > 50) throw new Error('一次最多上傳 50 座');
  const known = {}, results = [], fresh = {}, touched = {};
  for (const hit of readAll()) known[keyOf(hit.meta[C.id], hit.meta[C.date])] = hit;
  const removals = [];
  const now = Utilities.formatDate(new Date(), 'Asia/Taipei', 'yyyy-MM-dd HH:mm');
  for (const r of records) {
    const id = text(r.id), date = text(r.date), data = text(r.data), key = keyOf(id, date);
    if (!id || !date || !data) { results.push({ id: id, date: date, error: '缺少二代系統ID、檢測日期或核對內容' }); continue; }
    if (data.length > PARTS * PART_SIZE) { results.push({ id: id, date: date, error: '核對內容過大，無法上傳' }); continue; }
    if (fresh[key]) { results.push({ id: id, date: date, error: '同一座橋重複上傳' }); continue; }
    const hit = known[key];
    const rev = hit ? Number(hit.meta[C.rev]) || 0 : 0;
    if (hit && dataOf(hit) === data) { fresh[key] = 1; results.push({ id: id, date: date, rev: rev }); continue; }   // 內容相同（例：重送）
    if (rev > Number(r.base_rev || 0)) { results.push({ id: id, date: date, conflict: metaOut(hit) }); continue; }    // 別人先上傳過
    fresh[key] = 1;
    const person = text(r.person) || '未填姓名';
    const people = hit ? hit.meta[C.people].split('、').filter(Boolean) : [];
    if (people.indexOf(person) < 0) people.push(person);
    const at = hit ? hit.sheet.getName() : '';
    const place = text(r.sheet) || at || OUTSIDE;
    const serial = text(r.serial) || (hit && place === at ? hit.meta[C.serial] : '');
    const values = [serialValue(serial), id, plain(r.name), date, text(r.status), Number(r.count) || 0, Number(r.left) || 0,
      plain(people.join('、')), plain(person), now, rev + 1, plain(r.book) || (hit ? plain(hit.meta[C.book]) : '')].concat(split(data));
    const sheet = townSheet(place);
    if (hit && at === sheet.getName()) {
      sheet.getRange(hit.row, 1, 1, HEADERS.length).setValues([values]);
    } else {
      addRow(sheet, values);                              // 先寫好新位置再刪舊的，中斷也不會遺失
      if (hit) removals.push(hit);
    }
    touched[sheet.getName()] = sheet;
    results.push({ id: id, date: date, rev: rev + 1 });
  }
  removeRows(removals);
  Object.keys(touched).forEach(n => sortSheet(touched[n]));
  return { ok: true, results: results };
}

function removeRows(hits) {
  hits.sort((a, b) => b.row - a.row).forEach(h => h.sheet.deleteRow(h.row));       // 由下往上刪，列號不會跑掉
}

// 總表的鄉鎮、序號或橋名有變動：移到對應分頁並重排；不改核對內容與版次，也不動其他總表的橋
function handleArrange(req) {
  const wanted = {}, book = text(req.book);
  (Array.isArray(req.bridges) ? req.bridges : []).forEach(b => { if (text(b.id)) wanted[text(b.id)] = b; });
  if (!book || !Object.keys(wanted).length) return { ok: true, moved: 0, updated: 0 };
  const removals = [], touched = {};
  let updated = 0;
  for (const hit of readAll()) {
    const b = wanted[hit.meta[C.id]], own = hit.meta[C.book];
    if (own ? own !== book : !b) continue;                 // 別份總表的橋；舊版沒記總表的，在名單內才認領
    const place = b ? (text(b.sheet) || OUTSIDE) : OUTSIDE;
    const serial = b ? text(b.serial) : '', name = b ? (text(b.name) || hit.meta[C.name]) : hit.meta[C.name];
    if (place === hit.sheet.getName()) {
      if (own && serial === hit.meta[C.serial] && name === hit.meta[C.name]) continue;
      hit.sheet.getRange(hit.row, C.book + 1, 1, 1).setValues([[plain(book)]]);
      hit.sheet.getRange(hit.row, 1, 1, 1).setValues([[serialValue(serial)]]);
      hit.sheet.getRange(hit.row, 3, 1, 1).setValues([[plain(name)]]);
      touched[hit.sheet.getName()] = hit.sheet;
      updated++;
      continue;
    }
    const values = hit.meta.map(plain).concat(hit.sheet.getRange(hit.row, META + 1, 1, PARTS).getDisplayValues()[0]);
    values[C.serial] = serialValue(serial);
    values[C.name] = plain(name);
    values[C.book] = plain(book);
    const sheet = townSheet(place);
    addRow(sheet, values);
    touched[sheet.getName()] = sheet;
    removals.push(hit);
  }
  removeRows(removals);
  Object.keys(touched).forEach(n => sortSheet(touched[n]));
  return { ok: true, moved: removals.length, updated: updated };
}
