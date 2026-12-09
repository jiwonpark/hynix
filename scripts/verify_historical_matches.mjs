import { spawn } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

async function run() {
  const profile = fs.mkdtempSync(path.join(os.tmpdir(), "hynix-chart-verify-"));
  const chromeCandidates = process.platform === "win32"
    ? [
        process.env.CHROME_PATH,
        "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
        "C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe",
        path.join(os.homedir(), "AppData", "Local", "Google", "Chrome", "Application", "chrome.exe"),
      ]
    : process.platform === "darwin"
      ? [process.env.CHROME_PATH, "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"]
      : [process.env.CHROME_PATH, "/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser"];
  const chromePath = chromeCandidates.find((candidate) => candidate && fs.existsSync(candidate));
  if (!chromePath) throw new Error("Chrome executable not found; set CHROME_PATH");
  const chrome = spawn(chromePath, [
    "--headless=new",
    `--user-data-dir=${profile}`,
    "--remote-debugging-port=0",
    "--no-sandbox",
    "--disable-gpu",
    "--window-size=1600,1200",
    "about:blank",
  ]);

  chrome.on("exit", () => { try { fs.rmSync(profile, {recursive: true, force: true}); } catch (_) {} });

  const cleanup = () => {
    try { chrome.kill(); } catch (_) {}
  };
  process.on("exit", cleanup);
  process.on("SIGINT", cleanup);
  process.on("SIGTERM", cleanup);

  let wsUrl = null;
  let port = null;
  const handleChunk = (chunk) => {
    const text = chunk.toString();
    const m = text.match(/DevTools listening on (ws:\/\/127\.0\.0\.1:(\d+)\/[^\s]+)/);
    if (m && !wsUrl) {
      wsUrl = m[1];
      port = m[2];
    }
  };
  chrome.stderr.on("data", handleChunk);
  chrome.stdout.on("data", handleChunk);

  const start = Date.now();
  const portFile = path.join(profile, "DevToolsActivePort");
  while ((!port || !wsUrl) && Date.now() - start < 10000) {
    if (fs.existsSync(portFile)) {
      try {
        const lines = fs.readFileSync(portFile, "utf8").trim().split(/\r?\n/);
        if (lines[0] && lines[1]) {
          port = lines[0].trim();
          wsUrl = `ws://127.0.0.1:${port}${lines[1].trim()}`;
          break;
        }
      } catch (_) {}
    }
    await new Promise((r) => setTimeout(r, 100));
  }

  if (!wsUrl || !port) {
    cleanup();
    throw new Error("Could not get Chrome DevTools WebSocket URL");
  }

  const target = await fetch(`http://127.0.0.1:${port}/json/new`, { method: "PUT" }).then((r) => r.json());
  const ws = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((resolve) => ws.onopen = resolve);

  const runtimeExceptions = [];
  let idCounter = 1;
  const pending = new Map();

  ws.onmessage = (event) => {
    const msg = JSON.parse(event.data);
    if (msg.id && pending.has(msg.id)) {
      pending.get(msg.id)(msg);
      pending.delete(msg.id);
    }
    if (msg.method === "Runtime.consoleAPICalled") {
      const args = msg.params.args.map((a) => a.value ?? a.description ?? JSON.stringify(a)).join(" ");
      console.log(`[BROWSER CONSOLE ${msg.params.type}] ${args}`);
    }
    if (msg.method === "Runtime.exceptionThrown") {
      runtimeExceptions.push(msg.params.exceptionDetails.exception?.description || msg.params.exceptionDetails.text);
      console.error("[BROWSER EXCEPTION]", msg.params.exceptionDetails.text, msg.params.exceptionDetails.exception?.description);
    }
    if (msg.method === "Network.responseReceived") {
      const { url, status, statusText } = msg.params.response;
      if (url.includes("/api/")) {
        console.log(`[BROWSER NETWORK] ${status} ${statusText} -> ${url}`);
      }
    }
    if (msg.method === "Network.requestWillBeSent") {
      const { url, method } = msg.params.request;
      if (url.includes("/api/")) console.log("[BROWSER REQUEST]", method, url, msg.params.requestId);
    }
    if (msg.method === "Network.loadingFailed") {
      console.error("[BROWSER NETWORK FAILED]", msg.params.errorText, msg.params.requestId);
    }
  };

  function send(method, params = {}) {
    const id = idCounter++;
    return new Promise((resolve) => {
      pending.set(id, resolve);
      ws.send(JSON.stringify({ id, method, params }));
    });
  }

  await send("Page.enable");
  await send("Runtime.enable");
  await send("Network.enable");


  const targetUrl=process.env.HYPERION_VERIFY_URL || "https://control.jiwonova.com/skhynix/";
  async function evaluate(expression) {
    const reply=await send("Runtime.evaluate",{expression,returnByValue:true,awaitPromise:true});
    if(reply.result?.exceptionDetails)throw Error(reply.result.exceptionDetails.exception?.description);
    return reply.result?.result?.value;
  }
  if(targetUrl.startsWith("http://127.0.0.1"))await send("Network.setBlockedURLs",{urls:["https://fapi.binance.com/*","https://api.binance.com/*"]});
  const sleep=ms=>new Promise(r=>setTimeout(r,ms));
  function check(value,message){if(!value)throw Error(message);}

  async function screenshot(name,index=0){
    await evaluate(`historicalMatchesTab.panels[${index}]?.host.scrollIntoView({block:'start'})`);
    await sleep(180);
    const r=await send("Page.captureScreenshot",{format:"png"});
    fs.writeFileSync(`/tmp/historical_matches_${name}.png`,Buffer.from(r.result.data,"base64"));
  }
  async function diagnostics(){return evaluate(`(()=>{
    const e=historicalMatchesTab,panels=e.panels||[],ranges=panels.flatMap(p=>[p.chart,p.macdChart]).map(c=>c.timeScale().getVisibleLogicalRange());
    const sample=panels[1]||panels[0],h=sample?.host.querySelector('.hm-panel-price');
    const price=sample?.price.data().filter(p=>p.close!==undefined)||[];
    const point=price[Math.floor(price.length/2)],x=point&&sample.chart.timeScale().timeToCoordinate(point.time),y=point&&sample.price.priceToCoordinate(point.close);
    const grid=e.RELATIVE_GRID,probes=[0,1,2,99,287,288,289,575,576];
    const sameTimeline=panels.every(p=>[p.chart,p.macdChart].every(c=>probes.every(i=>{
      const x=c.timeScale().logicalToCoordinate(i);return x!==null&&c.timeScale().coordinateToTime(x)===grid[i];
    })));
    return {loading:e.loading,rendering:e.rendering,error:e.error,rows:e.result?.rows.length,panels:panels.length,query:e.result?.asof,
      status:document.getElementById('hmStatus')?.textContent,now:Date.now()/1000,
      period:document.getElementById('hmChartInterval')?.value,
      price:price.length,allHavePrice:panels.every(p=>p.price.data().filter(v=>v.close!==undefined).length>1),
      allHaveMa:panels.every(p=>p.maSeries.every(m=>m.data().filter(v=>v.value!==undefined).length>1)),
      allHaveMacd:panels.every(p=>p.hist.data().filter(v=>v.value!==undefined).length>1),
      sameTimeline,
      chartVisible:Number.isFinite(x)&&Number.isFinite(y)&&x>=0&&x<=h.clientWidth&&y>=0&&y<=h.clientHeight,
      busy:document.getElementById('tabContentHistoricalMatches').getAttribute('aria-busy'),
      frames:e.result?.query.map(p=>({state:p.state,closeTime:p.closeTime})),
      macd:["hmFast","hmSlow","hmSignal"].map(id=>Number(document.getElementById(id)?.value)),side:Number(document.getElementById("hmSide")?.value),
      first:e.result?.rows[0]&&{time:e.result.rows[0].time,net:e.result.rows[0].outcomes[0]?.net},
      range:ranges[0],sameRange:ranges.every(r=>r&&ranges[0]&&Math.abs(r.from-ranges[0].from)<0.01&&Math.abs(r.to-ranges[0].to)<0.01)
    };
  })()`);}
  async function ready(label,started){
    let d;
    while(Date.now()-started<190000){
      d=await diagnostics();
      if(!d.loading&&!d.rendering&&d.error)throw Error(`${label}: ${d.error}`);
      if(!d.loading&&!d.rendering&&d.panels===d.rows+1&&d.allHavePrice&&d.allHaveMa&&d.allHaveMacd&&d.sameTimeline&&d.chartVisible&&d.sameRange&&d.busy==='false'){
        console.log(label,JSON.stringify({elapsedMs:Date.now()-started,...d}));return d;
      }
      await sleep(400);
    }
    throw Error(`${label} timed out: ${JSON.stringify(d)}`);
  }
  async function assertSync(label){await sleep(180);const d=await diagnostics();check(d.sameRange,label+' lost shared range');return d;}
  try{
    await send("Page.addScriptToEvaluateOnNewDocument",{source:`localStorage.setItem('skhynix_active_tab','historicalMatches');`});
    let started=Date.now();await send('Page.navigate',{url:targetUrl});
    while(Date.now()-started<20000&&!await evaluate(`Boolean(window.historicalMatchesTab?.mounted)`))await sleep(200);
    const initial=await ready('Cold gallery load',started);
    check(initial.rows>0,'Expected populated matches');check(initial.now-initial.query<650,'Stale query');
    check(initial.frames.every(p=>p.closeTime<=initial.query),'Forming candle leaked into query');
    const noFuture=await evaluate(`historicalMatchesTab.panels[0].price.data().filter(p=>p.time>=historicalMatchesTab.RELATIVE_ZERO).every(p=>p.close===undefined)`);
    check(noFuture,'Current setup fabricated future prices');
    await screenshot('gallery_first');await screenshot('gallery_last',initial.panels-1);
    // Start from the last historical MACD pane and verify every price/MA/MACD pane follows.
    await evaluate(`historicalMatchesTab.panels.at(-1).macdChart.timeScale().setVisibleLogicalRange({from:210.5,to:390.5})`);
    let d=await assertSync('Last MACD pan');check(Math.abs(d.range.from-210.5)<0.01,'Last MACD was not the driver');
    await screenshot('gallery_zoomed',initial.panels-1);
    const pointer=await evaluate(`(()=>{const p=historicalMatchesTab.panels.at(-1),r=p.host.querySelector('.hm-panel-price').getBoundingClientRect();return {x:r.left+r.width*.55,y:r.top+120};})()`);
    const before=await diagnostics();
    await send('Input.dispatchMouseEvent',{type:'mouseWheel',x:pointer.x,y:pointer.y,deltaX:0,deltaY:-120});
    d=await assertSync('Wheel zoom');check(Math.abs((d.range.to-d.range.from)-(before.range.to-before.range.from))>0.1,'Wheel zoom did not change range');
    const zoomed=d.range;
    await send('Input.dispatchMouseEvent',{type:'mousePressed',x:pointer.x,y:pointer.y,button:'left',buttons:1,clickCount:1});
    for(let step=10;step<=60;step+=10){await send('Input.dispatchMouseEvent',{type:'mouseMoved',x:pointer.x+step,y:pointer.y,buttons:1});await sleep(40);}
    await send('Input.dispatchMouseEvent',{type:'mouseReleased',x:pointer.x+60,y:pointer.y,button:'left',buttons:0,clickCount:1});
    d=await assertSync('Drag pan');check(Math.abs(d.range.from-zoomed.from)>0.1,'Drag pan did not move range');
    const preserved=d.range;
    await evaluate(`document.querySelector('#hmRows tr[data-match="1"] button')?.click()`);
    d=await assertSync('Match selection');check(Math.abs(d.range.from-preserved.from)<0.01,'Selection reset the viewport');
    const cost=await evaluate(`(()=>{const e=historicalMatchesTab,old=e.result.rows[0].outcomes[0].net,time=e.result.rows[0].time;document.getElementById('hmCost').value=20;document.getElementById('hmCost').dispatchEvent(new Event('change'));return {difference:e.result.rows[0].outcomes[0].net-old,same:time===e.result.rows[0].time};})()`);
    check(cost.same&&Math.abs(cost.difference+0.1)<1e-8,'Cost control did not apply');
    d=await assertSync('Cost change');check(Math.abs(d.range.from-preserved.from)<0.01,'Cost change reset the viewport');
    await send('Emulation.setDeviceMetricsOverride',{width:900,height:1000,deviceScaleFactor:1,mobile:false});
    d=await assertSync('Responsive resize');check(Math.abs(d.range.from-preserved.from)<0.01,'Resize reset the viewport');
    await screenshot('gallery_narrow',initial.panels-1);
    await send('Emulation.clearDeviceMetricsOverride');await sleep(200);
    await evaluate(`document.getElementById('hmChartInterval').value='15m';document.getElementById('hmChartInterval').dispatchEvent(new Event('change'));`);
    const switched=await ready('All-chart interval switch',Date.now());check(switched.period==='15m','Interval did not switch');
    check(Math.abs(switched.range.from-preserved.from)<0.01,'Interval switch changed elapsed window');
    await screenshot('gallery_15m');await screenshot('gallery_15m_last',initial.panels-1);
    await evaluate(`document.getElementById('hmSide').value='-1';document.getElementById('hmSide').dispatchEvent(new Event('change'));`);
    const side=await ready('Short side',Date.now());check(side.side===-1,'Short control failed');
    check(Math.abs(side.first.net+initial.first.net+0.3)<1e-8,'Short outcome did not invert gross return');
    await evaluate(`document.getElementById('hmFast').value=8;document.getElementById('hmFast').dispatchEvent(new Event('change'));`);
    await ready('MACD period',Date.now());
    await evaluate(`document.querySelectorAll('[name="hmFrame"]').forEach(n=>n.checked=false);historicalMatchesTab.recompute();`);
    check((await diagnostics()).error?.includes('Select at least'),'Invalid settings missing error');
    await evaluate(`document.querySelectorAll('[name="hmFrame"]').forEach(n=>n.checked=n.value!=='1d');historicalMatchesTab.recompute();`);
    await ready('After invalid settings',Date.now());
    await evaluate(`switchMainTab('multiSpan')`);await sleep(350);started=Date.now();await evaluate(`switchMainTab('historicalMatches')`);
    await sleep(180);const returned=await ready('Navigation return',started);
    check(Math.abs(returned.range.from-preserved.from)<0.01,'Navigation reset the shared view');
    // Leaving while the gallery is being rebuilt must dispose partial panes and subscriptions.
    await evaluate(`document.getElementById('hmChartInterval').value='1h';document.getElementById('hmChartInterval').dispatchEvent(new Event('change'));switchMainTab('multiSpan')`);
    await sleep(250);await evaluate(`switchMainTab('historicalMatches')`);await sleep(180);
    await ready('Interrupted gallery rebuild',Date.now());
    started=Date.now();await send('Page.reload',{ignoreCache:true});await sleep(700);
    while(Date.now()-started<20000&&!await evaluate(`Boolean(window.historicalMatchesTab?.mounted)`))await sleep(200);
    const reload=await ready('Reload',started);check(reload.macd[0]===8&&reload.side===-1,'Controls were not restored');
    await screenshot('gallery_reload');
    check(!runtimeExceptions.length,`Browser exceptions: ${runtimeExceptions.join('; ')}`);
    console.log('Historical Matches synchronized gallery browser checks passed');
  }finally{try{ws.close();}catch(_){}cleanup();}
}
run().catch(e=>{console.error(e);process.exit(1);});
