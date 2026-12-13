const {chromium}=require('playwright');
(async()=>{const b=await chromium.launch();const p=await b.newPage({viewport:{width:1920,height:1040},deviceScaleFactor:1});
for(const n of ['A','B','C']){await p.goto('file://'+process.cwd()+'/'+n+'.html');await p.waitForTimeout(300);await p.screenshot({path:n+'.png'});}
await b.close();})();
