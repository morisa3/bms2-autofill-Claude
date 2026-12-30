// 測試用：在 node 執行 ReviewCode.gs，試算表放在記憶體。每行一個請求，輸出一行回應。
const fs = require('fs'), vm = require('vm'), readline = require('readline');
class Sheet {
  constructor(name) { this.name = name; this.cells = []; this.hidden = []; }
  getName() { return this.name; }
  getLastRow() { let n = this.cells.length; while (n && !(this.cells[n - 1] || []).some(v => v !== '' && v != null)) n--; return n; }
  getLastColumn() { return Math.max(0, ...this.cells.map(r => { let n = (r || []).length; while (n && (r[n - 1] === '' || r[n - 1] == null)) n--; return n; })); }
  getMaxRows() { return 1000; } getMaxColumns() { return 26; }
  setFrozenRows() {} hideColumns(at, n) { this.hidden = [at, n]; }
  insertColumnAfter(n) { this.cells.forEach(r => { while (r.length < n) r.push(''); r.splice(n, 0, ''); }); } showColumns() {}
  deleteRow(n) { this.cells.splice(n - 1, 1); }
  getRange(row, col, rows, cols) {
    const sheet = this;
    const read = () => Array.from({ length: rows }, (_, r) => Array.from({ length: cols }, (_, c) => (sheet.cells[row - 1 + r] || [])[col - 1 + c] ?? ''));
    const range = new Proxy({
      getValues: read, getDisplayValues: () => read().map(r => r.map(String)),
      setValues(values) {
        if (values.length !== rows || values.some(v => v.length !== cols)) throw new Error('資料大小與範圍不符');
        values.forEach((line, r) => { const at = row - 1 + r; while (sheet.cells.length <= at) sheet.cells.push([]);
          line.forEach((v, c) => {
            if (typeof v === 'string' && v.length > 50000) throw new Error('一格超過 5 萬字');
            sheet.cells[at][col - 1 + c] = typeof v === 'string' && v[0] === "'" ? v.slice(1) : v; }); });
        return range;
      },
      sort(rules) {
        const lines = sheet.cells.slice(row - 1, row - 1 + rows);
        const rank = v => (v === '' || v == null ? 2 : typeof v === 'number' ? 0 : 1);       // Google：數字、文字、空白
        lines.sort((a, b) => { for (const { column } of rules) { const x = a[column - 1], y = b[column - 1];
          if (rank(x) !== rank(y)) return rank(x) - rank(y); if (x < y) return -1; if (x > y) return 1; } return 0; });
        sheet.cells.splice(row - 1, rows, ...lines);
      },
    }, { get: (t, k) => t[k] || (() => range) });
    return range;
  }
}
const sheets = [new Sheet('工作表1')];
const book = {
  getSheets: () => sheets, getSheetByName: n => sheets.find(s => s.name === n) || null, getName: () => '範例核對紀錄', getUrl: () => 'https://example.test/review',
  insertSheet(name, at) { const s = new Sheet(name); sheets.splice(at, 0, s); return s; },
};
const context = vm.createContext({
  SpreadsheetApp: { getActiveSpreadsheet: () => book, flush() {} },
  LockService: { getDocumentLock: () => ({ waitLock() {}, releaseLock() {} }) },
  Utilities: { formatDate: () => '2026-12-30 09:00' },
  ContentService: { MimeType: { JSON: 'json' }, createTextOutput: text => ({ text, setMimeType() { return this; } }) },
});
vm.runInContext(fs.readFileSync(process.argv[2], 'utf8').replace("const SECRET_TOKEN = '';", `const SECRET_TOKEN = ${JSON.stringify(process.argv[3] || '')};`), context);
readline.createInterface({ input: process.stdin }).on('line', line => {
  if (JSON.parse(line).look) { console.log(JSON.stringify(sheets.map(s => [s.name, s.cells.slice(1).map(r => r.slice(0, 12))]))); return; }
  if (JSON.parse(line).old) { sheets.forEach(s => s.cells.forEach(r => r.splice(11, 1))); console.log('{}'); return; }
  console.log(context.doPost({ postData: { contents: line } }).text);
});
