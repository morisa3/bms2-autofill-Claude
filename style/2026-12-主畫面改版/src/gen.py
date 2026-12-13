import sys
from pathlib import Path
out=Path(sys.argv[1])
CSS='<link rel="stylesheet" href="base.css">'
ROWS=[('sel','橋台','A1','整體-河道淤積。(80m*30m*3m)','—','已維修（未確認）','c-sug','高'),
('pend','橋台','A1','整體-河道淤積。(80m*30m*3m)','—','疑似漏建','c-warn','需確認'),
('pend','橋台','A1','—','A1 混凝土剝落。(1m*1m)','新增','c-warn','需確認'),
('pend','橋台','A1','—','A1 基礎裸露。(1處)','新增','c-warn','需確認'),
('pend','引道路堤','橋頭','—','A1 AC龜裂。(8m*5m)','新增','c-warn','需確認')]
def table(compact=False):
    h='<table><tr><th>#</th><th>構件</th><th>編號</th><th>前期備註</th><th>本期備註</th><th>判定</th><th>信心</th></tr>'
    for i,(cls,a,b,c,d,e,chip,f) in enumerate(ROWS,1):
        h+=f'<tr class="{cls}"><td>{i}</td><td>{a}</td><td>{b}</td><td>{c}</td><td>{d}</td><td><span class="chip {chip}">{e}</span></td><td>{f}</td></tr>'
    return h+'</table>'
CHIPS='<span class="chip c-warn">需人工判讀 4</span><span class="chip c-sug">程式建議 1</span><span class="chip c-ok">可送出 0</span><span class="chip c-sent">已送出 0</span><span class="chip c-err">送出異常 0</span><span class="chip c-none">無需修改 0</span><span class="chip c-all">全部 5</span>'
FIELDS=[('DERU','3 3 2 2'),('劣化類型','河道沖淤或變遷'),('損壞位置','整體-'),('維修工法','持續追蹤'),('數量','1'),('單位','式'),('單價','2000'),('備註','整體- 河道淤積。(80m*30m*3m)')]
def detail(cols=True):
    g='<div class="fieldgrid"><div></div><div class="muted" style="font-weight:600">前期</div><div class="muted" style="font-weight:600">本期（將填寫）</div>'
    for k,v in FIELDS: g+=f'<div class="muted">{k}</div><div class="v">{v}</div><div class="n">（無）</div>'
    return g+'</div>'
REVIEW=lambda: f'''<div class="row" style="justify-content:space-between;margin-bottom:8px"><div class="row"><b style="font-size:15px">橋台｜A1</b><span class="chip c-sug">程式判定：已維修（高）</span><span class="muted">第 1／5 組</span></div>
<div class="row"><span class="muted">判定</span><span class="btn">已維修 ▾</span><span class="btn">改配對…</span><span class="btn">◀ 上一筆</span><span class="btn">下一筆 ▶</span><span class="btn pri">確認並下一筆 ⏎</span></div></div>
<div class="muted" style="margin-bottom:10px">理由：待確認：程式判定「已維修」</div>{detail()}'''
SITE='''<div class="site"><b>橋梁名稱</b> 測試橋 <b>檢測日期</b> 2026-11-05<br><b>道路等級</b> 鄉道 &nbsp; <b>總橋孔數</b> 3<br><br>
<b>狀態 橋台位置 編號 DERU 動作 維修狀態</b><br>橋頭 A001 3 3 2 2 <a>詳細資料(2)</a> 部分未維修<br>橋尾 A002 1 _ _ _ <a>詳細資料(1)</a><br>引道路堤<br>
<b>引道路堤位置 回填料質 DERU 動作</b><br>橋頭 土方 2 2 1 1 <a>詳細資料(1)</a><br>橋尾 土方 _ 0 _ _ <a>詳細資料(1)</a></div>'''
STEPS=lambda on=1,vert=False: ''.join(f'<div class="step {"on" if i==on else ""}"><span class="n">{n}</span>{t}{(" <span class=badge>"+b+"</span>") if b else ""}</div>' for i,(n,t,b) in enumerate([('1','核對缺失','4'),('2','回填網站','1'),('3','填寫意見','10'),('4','基本照片','0/6'),('5','下橋路徑／匯出','')],1))
LOG='<div class="muted" style="font-size:12px">ⓘ 05:50:52 偵測到未收錄劣化（既有規則擴建 1 條），因尚未設定 Google 規則管理表連線暫未寫入雲端</div>'

def page(name, body, label):
    (out/f'{name}.html').write_text(f'<!doctype html><html><head><meta charset="utf-8">{CSS}</head><body>{body}<div class="label">{label}</div></body></html>',encoding='utf-8')

# ── 方案 A：精修（保留左右結構，網站可收合） ──
top=f'''<div class="row" style="height:56px;padding:0 16px;background:#fff;border-bottom:1px solid #e2e8f0;justify-content:space-between">
<div class="row"><b style="font-size:15px;color:#1e3a8a">🌉 公路橋梁填報助手</b><span class="input" style="width:300px;margin-left:12px">🔍 橋名或二代系統ID</span><span class="btn pri">▶ 開始掃描</span><span class="btn">總表／排程 ▾</span><span class="btn">歷史 ▾</span></div>
<div class="seg"><span class="on">填報作業</span><span>並排檢核</span><span>工作進度</span><span>自行拍攝照片</span></div>
<div class="row"><span class="btn">🌐 網站：本期 ▾</span><span class="btn">⇔ 隱藏網站</span><span class="btn">🖥 副螢幕</span><span class="btn ghost">⋯ 其他</span><span class="btn ghost">？</span></div></div>'''
hdr='''<div class="row" style="height:46px;padding:0 16px;background:#eff6ff;border-bottom:1px solid #dbeafe;gap:14px"><b style="font-size:15px">📌 測試橋</b><span class="tag" style="background:#dbeafe;color:#1e40af">ID 8</span><span class="muted">前期 2024-12-05 → 本期 2026-11-05</span><span class="muted">｜共 5 組，審查與修改自動存檔</span></div>'''
A=top+hdr+f'''<div class="row" style="align-items:stretch;height:{1040-56-46-28}px;gap:0">
<div style="width:760px;border-right:1px solid #e2e8f0;display:flex;flex-direction:column;background:#fff"><div class="row" style="padding:6px 12px;border-bottom:1px solid #e2e8f0;background:#f8fafc;justify-content:space-between"><span><b>本期網站</b> <span class="muted">測試橋（2026-11-05）✓ 已載入</span></span><span class="btn sm">◀ 收合</span></div>{SITE}</div>
<div style="flex:1;padding:12px 16px;display:flex;flex-direction:column;gap:10px">
<div class="stepper">{STEPS()}</div>
<div class="card" style="padding:10px 12px"><div class="row" style="justify-content:space-between"><div class="row">{CHIPS}</div><span class="btn ok">確認全部 (1)</span></div>
<div class="row" style="margin-top:8px"><span class="btn sm">📷 開啟缺失照片 ▾</span><span class="btn sm">認可已完成</span><span class="btn sm">重新掃描本期</span><span class="btn sm">回到缺失主頁</span><span class="muted" style="margin-left:auto">進階篩選</span><span class="btn sm">全部 ▾</span></div></div>
<div class="card" style="overflow:hidden">{table()}</div>
<div class="card" style="padding:14px;flex:1">{REVIEW()}</div></div></div>
<div class="row" style="height:28px;padding:0 16px;background:#fff;border-top:1px solid #e2e8f0;justify-content:space-between">{LOG}<span class="muted" style="font-size:12px">網頁縮放 100%</span></div>'''
page('A','<div>'+A+'</div>','方案 A｜精修：保留左右結構＋步驟列＋篩選卡片')

# ── 方案 B：隱藏網站，工作區全寬（清單｜詳細 並排） ──
B=top.replace('⇔ 隱藏網站','⇔ 顯示網站')+hdr+f'''<div class="row" style="align-items:stretch;height:{1040-56-46-28}px;gap:0">
<div style="width:34px;background:#e2e8f0;border-right:1px solid #cbd5e1;display:flex;flex-direction:column;align-items:center;padding-top:12px;gap:6px;color:#334155;font-weight:600"><span>▶</span><span style="writing-mode:vertical-rl;letter-spacing:4px">🌐 本期網站（已隱藏）</span></div>
<div style="flex:1;padding:12px 16px;display:flex;flex-direction:column;gap:10px">
<div class="row" style="justify-content:space-between"><div class="stepper">{STEPS()}</div><div class="row">{CHIPS}<span class="btn ok">確認全部 (1)</span></div></div>
<div class="row" style="align-items:stretch;gap:12px;flex:1">
<div class="card" style="width:46%;overflow:hidden;display:flex;flex-direction:column"><div class="row" style="padding:8px 10px;border-bottom:1px solid #e2e8f0"><b>缺失清單</b><span class="muted">5 組</span><span class="btn sm" style="margin-left:auto">📷 照片 ▾</span><span class="btn sm">重新掃描</span><span class="btn sm">篩選：全部 ▾</span></div>{table()}</div>
<div class="card" style="flex:1;padding:14px">{REVIEW()}
<div class="card" style="margin-top:14px;padding:10px;background:#f8fafc"><b>📷 缺失照片</b><div class="row" style="margin-top:8px">{''.join('<div style="width:150px;height:110px;border-radius:6px;background:linear-gradient(135deg,#94a3b8,#cbd5e1)"></div>' for _ in range(4))}</div><div class="muted" style="margin-top:6px">網站隱藏時，照片直接顯示在詳細區（點擊放大）</div></div></div></div></div></div>
<div class="row" style="height:28px;padding:0 16px;background:#fff;border-top:1px solid #e2e8f0;justify-content:space-between">{LOG}<span class="muted" style="font-size:12px">網站已隱藏（背景仍保持登入，可隨時展開）</span></div>'''
page('B','<div>'+B+'</div>','方案 B｜隱藏網站：工作區全寬，清單與詳細左右並排')

# ── 方案 C：左側導覽列（模式＋步驟），網站變成可開關的側欄 ──
nav='''<div style="width:208px;background:#0f172a;color:#cbd5e1;display:flex;flex-direction:column;padding:14px 10px;gap:4px">
<b style="color:#fff;font-size:15px;padding:0 6px 12px">🌉 橋梁填報助手</b>
<div style="font-size:11px;color:#64748b;padding:6px">模式</div>'''+''.join(f'<div style="padding:8px 10px;border-radius:7px;{"background:#1e40af;color:#fff;font-weight:700" if i==0 else ""}">{t}</div>' for i,t in enumerate(['📝 填報作業','⇄ 並排檢核','🌡 工作進度','📷 自行拍攝照片']))+'''
<div style="font-size:11px;color:#64748b;padding:14px 6px 6px">本橋步驟</div>'''+''.join(f'<div class="row" style="padding:7px 10px;border-radius:7px;{"background:#1e293b;color:#fff;font-weight:700" if i==0 else ""}"><span style="width:20px;height:20px;border-radius:10px;background:{"#2563eb" if i==0 else "#334155"};display:inline-flex;align-items:center;justify-content:center;font-size:11px;color:#fff">{i+1}</span>{t}<span style="margin-left:auto;font-size:11px;color:#fbbf24">{b}</span></div>' for i,(t,b) in enumerate([('核對缺失','4'),('回填網站','1'),('填寫意見','10'),('基本照片','0/6'),('路徑／匯出','')]))+'''
<div style="margin-top:auto;font-size:12px;color:#64748b;padding:6px">⋯ 其他功能<br>？ 操作速查<br>⎋ 登出網站</div></div>'''
C=f'''<div class="row" style="align-items:stretch;height:1040px;gap:0">{nav}
<div style="flex:1;display:flex;flex-direction:column">
<div class="row" style="height:56px;padding:0 16px;background:#fff;border-bottom:1px solid #e2e8f0;justify-content:space-between"><div class="row"><span class="input" style="width:320px">🔍 橋名或二代系統ID</span><span class="btn pri">▶ 開始掃描</span><span class="btn">總表／排程 ▾</span><span class="btn">歷史 ▾</span></div>
<div class="row"><b style="font-size:15px">📌 測試橋</b><span class="tag" style="background:#dbeafe;color:#1e40af">ID 8</span><span class="muted">2024-12-05 → 2026-11-05</span></div>
<div class="row"><span class="btn">🌐 網站 ▾</span><span class="btn" style="background:#dbeafe;border-color:#93c5fd">◧ 網站側欄：開</span><span class="btn">🖥 副螢幕</span></div></div>
<div class="row" style="align-items:stretch;flex:1;gap:0">
<div style="flex:1;padding:12px 16px;display:flex;flex-direction:column;gap:10px">
<div class="row" style="justify-content:space-between"><div class="row">{CHIPS}</div><span class="btn ok">確認全部 (1)</span></div>
<div class="card" style="overflow:hidden">{table()}</div>
<div class="card" style="padding:14px;flex:1">{REVIEW()}</div></div>
<div style="width:600px;border-left:1px solid #e2e8f0;background:#fff;display:flex;flex-direction:column"><div class="row" style="padding:6px 12px;border-bottom:1px solid #e2e8f0;background:#f8fafc;justify-content:space-between"><span><b>本期網站</b> <span class="muted">✓ 已載入</span></span><span class="btn sm">收合 ▶</span></div>{SITE}</div></div>
<div class="row" style="height:28px;padding:0 16px;background:#fff;border-top:1px solid #e2e8f0">{LOG}</div></div></div>'''
page('C','<div>'+C+'</div>','方案 C｜左側導覽列：模式＋步驟直列，網站改右側可收合側欄')
