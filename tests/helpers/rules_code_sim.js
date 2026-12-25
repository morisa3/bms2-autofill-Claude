// 測試用：在 node 執行 RulesCode.gs，試算表放在記憶體（只做到規則同步用得到的部分）。每行輸入一個請求，輸出一行回應。
const fs = require('fs'), vm = require('vm'), crypto = require('crypto'), readline = require('readline');
const [, , file, adminToken] = process.argv;
const chain = () => new Proxy(function () {}, { get: (_t, k) => (k === Symbol.toPrimitive ? () => '' : chain()), apply: () => chain() });
const store = {}, sheets = [];
class Sheet {
  constructor(name) { this.name = name; this.cells = []; this.guards = []; this.fr = 0; this.fc = 0; }
  getName() { return this.name; }
  getLastRow() { let n = this.cells.length; while (n && !(this.cells[n - 1] || []).some(v => v !== '' && v != null)) n--; return n; }
  getLastColumn() { return Math.max(0, ...this.cells.map(r => { let n = (r || []).length; while (n && (r[n - 1] === '' || r[n - 1] == null)) n--; return n; })); }
  clear() { this.cells = []; }
  setFrozenRows(n) { this.fr = n; } setFrozenColumns(n) { this.fc = n; }
  getFrozenRows() { return this.fr; } getFrozenColumns() { return this.fc; }
  setColumnWidth() {}
  getProtections() { return this.guards; }
  protect() {
    const guard = { setDescription() {}, getEditors: () => ['colleague'], removeEditors() { this.locked = true; }, canDomainEdit: () => false };
    this.guards.push(guard); return guard;
  }
  getRange(row, col, rows, cols) {
    const sheet = this;
    const read = () => Array.from({ length: rows }, (_, r) => Array.from({ length: cols }, (_, c) => (sheet.cells[row - 1 + r] || [])[col - 1 + c] ?? ''));
    const range = new Proxy({
      getValues: read, getDisplayValues: () => read().map(r => r.map(String)), getBackgrounds: () => read().map(r => r.map(() => '#ffffff')),
      getMergedRanges: () => [],
      setValues(values) {
        values.forEach((line, r) => { const at = row - 1 + r; while (sheet.cells.length <= at) sheet.cells.push([]); line.forEach((v, c) => { sheet.cells[at][col - 1 + c] = v; }); });
        return range;
      },
    }, { get: (t, k) => t[k] || (() => range) });
    return range;
  }
}
const book = {
  getSheets: () => sheets, getSheetByName: n => sheets.find(s => s.name === n) || null, getName: () => '測試規則表', getUrl: () => 'https://example.test/sheet',
  insertSheet(name, at) { const s = new Sheet(name); sheets.splice(typeof at === 'number' ? at : sheets.length, 0, s); return s; },
};
const enums = new Proxy({}, { get: () => new Proxy({}, { get: () => 'x' }) });
const context = vm.createContext({
  SpreadsheetApp: new Proxy({ getActiveSpreadsheet: () => book }, { get: (t, k) => t[k] || enums[k] }),
  LockService: { getDocumentLock: () => ({ waitLock() {}, releaseLock() {} }) },
  PropertiesService: { getDocumentProperties: () => ({ getProperty: k => store[k] ?? null, setProperty: (k, v) => { store[k] = v; }, deleteProperty: k => { delete store[k]; } }) },
  Utilities: {
    getUuid: () => crypto.randomUUID(), formatDate: () => '2026-12-25 09:00', DigestAlgorithm: { MD5: 'md5' }, Charset: { UTF_8: 'utf8' },
    computeDigest: (_a, text) => crypto.createHash('md5').update(text).digest(), base64Encode: b => Buffer.from(b).toString('base64'),
  },
  Session: { getScriptTimeZone: () => 'Asia/Taipei' },
  ContentService: { MimeType: { JSON: 'json' }, createTextOutput: text => ({ text, setMimeType() { return this; } }) },
});
vm.runInContext(fs.readFileSync(file, 'utf8').replace("const ADMIN_TOKEN = '';", `const ADMIN_TOKEN = ${JSON.stringify(adminToken || '')};`), context);
readline.createInterface({ input: process.stdin }).on('line', line => {
  const req = JSON.parse(line);
  if (req.edit) { const [name, row, col, value] = req.edit; book.getSheetByName(name).cells[row - 1][col - 1] = value; console.log('{}'); return; }
  if (req.locks) { console.log(JSON.stringify(sheets.map(s => [s.name, s.guards.some(g => g.locked)]))); return; }
  console.log(context.doPost({ postData: { contents: line } }).text);
});
