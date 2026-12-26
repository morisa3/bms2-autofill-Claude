// 測試用：在 node 執行 Code.gs，試算表放在記憶體（內容、底色、附註）。每行一個請求，輸出一行回應。
const fs = require('fs'), vm = require('vm'), readline = require('readline');
const grid = (rows, cols, f) => Array.from({ length: rows }, (_, r) => Array.from({ length: cols }, (_, c) => f(r, c)));
class Sheet {
  constructor(name, cells) { this.name = name; this.v = cells; this.b = {}; this.n = {}; }
  getName() { return this.name; }
  getLastRow() { return this.v.length; }
  getLastColumn() { return Math.max(...this.v.map(r => r.length)); }
  getRange(row, col, rows = 1, cols = 1) {
    const s = this, k = (r, c) => `${row + r},${col + c}`;
    const put = (store) => (values) => { values.forEach((l, r) => l.forEach((x, c) => { store[k(r, c)] = x; })); };
    return {
      getRow: () => row, getColumn: () => col, getLastRow: () => row + rows - 1, getLastColumn: () => col + cols - 1, getSheet: () => s,
      getValues: () => grid(rows, cols, (r, c) => s.v[row - 1 + r][col - 1 + c] ?? ''),
      getDisplayValues: () => grid(rows, cols, (r, c) => String(s.v[row - 1 + r][col - 1 + c] ?? '')),
      getFormulas: () => grid(rows, cols, () => ''), getFontLines: () => grid(rows, cols, () => 'none'), getFontLine: () => 'none',
      getBackgrounds: () => grid(rows, cols, (r, c) => s.b[k(r, c)] || '#ffffff'),
      getNotes: () => grid(rows, cols, (r, c) => s.n[k(r, c)] || ''),
      setValues: values => { values.forEach((l, r) => l.forEach((x, c) => { s.v[row - 1 + r][col - 1 + c] = x; })); },
      setBackgrounds: put(s.b), setNotes: put(s.n), setBackground: x => { s.b[k(0, 0)] = x; },
    };
  }
}
let sheets = [];
const context = vm.createContext({
  SpreadsheetApp: { getActiveSpreadsheet: () => ({ getSheets: () => sheets, getName: () => '範例總表', getUrl: () => '' }) },
  LockService: { getDocumentLock: () => ({ waitLock() {}, releaseLock() {} }) },
  Utilities: { formatDate: () => '2026-12-26' }, Session: { getScriptTimeZone: () => 'Asia/Taipei' },
  ContentService: { MimeType: { JSON: 'json' }, createTextOutput: text => ({ text, setMimeType() { return this; } }) },
});
vm.runInContext(fs.readFileSync(process.argv[2], 'utf8').replace(/const SECRET_TOKEN = .*/, "const SECRET_TOKEN = 'k';"), context);
readline.createInterface({ input: process.stdin }).on('line', line => {
  const req = JSON.parse(line);
  if (req.load) { sheets = Object.entries(req.load).map(([n, c]) => new Sheet(n, c)); console.log('{}'); return; }
  if (req.look) { const s = sheets[0]; console.log(JSON.stringify({ v: s.v, b: s.b, n: s.n })); return; }
  if (req.edit) { const [r, c, x] = req.edit; sheets[0].v[r - 1][c - 1] = x; context.onEdit({ range: sheets[0].getRange(r, c) }); console.log('{}'); return; }
  console.log(context.doPost({ postData: { contents: JSON.stringify({ ...req, token: 'k' }) } }).text);
});
