const {chromium}=require('playwright');
(async()=>{const b=await chromium.launch();const p=await b.newPage({viewport:{width:1940,height:600},deviceScaleFactor:1});
for(const n of ['A','B','C']){await p.goto('file://'+process.cwd()+'/'+n+'.html');await p.waitForTimeout(300);await p.setViewportSize({width:1920,height:1040});await p.screenshot({path:n+'.png'});}
const html=n=>`<html><body style="margin:0;background:#0f172a;font-family:'Noto Sans CJK TC';color:#fff;width:1940px">
<div style="display:flex;gap:20px;padding:20px 0 0 0;justify-content:center"><div><div style="font-size:20px;font-weight:700;margin:0 0 8px">目前（v7.1）</div><img src="now.png" style="width:950px;border:1px solid #334155"></div>
<div><div style="font-size:20px;font-weight:700;margin:0 0 8px">改版後：方案 ${n}</div><img src="${n}.png" style="width:950px;border:1px solid #334155"></div></div><div style="height:20px"></div></body></html>`;
for(const n of ['A','B','C']){require('fs').writeFileSync('cmp_'+n+'.html',html(n));await p.setViewportSize({width:1940,height:600});await p.goto('file://'+process.cwd()+'/cmp_'+n+'.html');await p.waitForTimeout(300);await p.screenshot({path:'對照_方案'+n+'.png',fullPage:true});}
await b.close();})();
