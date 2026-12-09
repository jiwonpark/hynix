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
  const sleep=ms=>new Promise(r=>setTimeout(r,ms));
  function check(value,message){if(!value)throw Error(message);}
  async function screenshot(name){
    await evaluate(`document.getElementById('hmChart').scrollIntoView({block:'center'})`);
    await sleep(150);
    const r=await send("Page.captureScreenshot",{format:"png"});
    fs.writeFileSync(`/tmp/historical_matches_${name}.png`,Buffer.from(r.result.data,"base64"));
  }
  async function diagnostics(){return evaluate(`(()=>{
    const e=historicalMatchesTab,h=document.getElementById('hmChart'),c=e.chart,s=e.price;
    const p=s?.data?.()[Math.floor((s?.data?.().length||0)/2)];
    const x=p&&c.timeScale().timeToCoordinate(p.time),y=p&&s.priceToCoordinate(p.close);
    return {loading:e.loading,error:e.error,rows:e.result?.rows.length,query:e.result?.asof,
      status:document.getElementById('hmStatus')?.textContent,now:Date.now()/1000,
      period:document.getElementById('hmChartInterval')?.value,price:s?.data?.().length||0,
      mas:e.mas?.map(m=>m.series.data().length),hist:e.hist?.data?.().length||0,
      chartVisible:Number.isFinite(x)&&Number.isFinite(y)&&x>=0&&x<=h.clientWidth&&y>=0&&y<=h.clientHeight,
      busy:document.getElementById('tabContentHistoricalMatches').getAttribute('aria-busy'),
      frames:e.result?.query.map(p=>({state:p.state,closeTime:p.closeTime})),
      macd:["hmFast","hmSlow","hmSignal"].map(id=>Number(document.getElementById(id)?.value)),side:Number(document.getElementById("hmSide")?.value),
      first:e.result?.rows[0]&&{time:e.result.rows[0].time,net:e.result.rows[0].outcomes[0]?.net},
      range:c?.timeScale().getVisibleRange(),macdRange:e.macdChart?.timeScale().getVisibleRange()
    };
  })()`);}
  async function ready(label,started){
    let d;
    while(Date.now()-started<185000){
      d=await diagnostics();
      if(!d.loading&&d.error)throw Error(`${label}: ${d.error}`);
      if(!d.loading&&d.price>1&&d.hist>1&&d.mas?.every(n=>n>1)&&d.chartVisible&&d.busy==='false'){
        console.log(label,JSON.stringify({elapsedMs:Date.now()-started,...d}));return d;
      }
      await sleep(400);
    }
    throw Error(`${label} timed out: ${JSON.stringify(d)}`);
  }
  try{
    await send("Page.addScriptToEvaluateOnNewDocument",{source:`localStorage.setItem('skhynix_active_tab','historicalMatches');`});
    let started=Date.now();await send('Page.navigate',{url:targetUrl});
    // Wait for the page's script registration before polling readiness.
    while(Date.now()-started<20000&&!await evaluate(`Boolean(window.historicalMatchesTab?.mounted)`))await sleep(200);
    const initial=await ready('Cold load',started);
    check(initial.rows>0,'Expected populated matches');
    check(initial.now-initial.query<650,'Stale query');
    check(initial.frames.every(p=>p.closeTime<=initial.query),'Forming candle leaked into query');
    await screenshot('5m');
    const current=await evaluate(`(()=>{document.getElementById('hmViewCurrent').click();const e=historicalMatchesTab;return e.price.data().at(-1).time+300===e.result.asof;})()`);
    check(current,'Current setup chart did not reach the completed query');
    await screenshot('current');
    await evaluate(`document.getElementById('hmViewMatch').click()`);
    // Costs and side must change outcomes without changing the analog ranking.
    const cost=await evaluate(`(()=>{const e=historicalMatchesTab,old=e.result.rows[0].outcomes[0].net,time=e.result.rows[0].time;document.getElementById('hmCost').value=20;document.getElementById('hmCost').dispatchEvent(new Event('change'));return {difference:e.result.rows[0].outcomes[0].net-old,same:time===e.result.rows[0].time};})()`);
    check(cost.same&&Math.abs(cost.difference+0.1)<1e-8,'Cost control did not apply');
    await evaluate(`document.getElementById('hmSide').value='-1';document.getElementById('hmSide').dispatchEvent(new Event('change'));`);
    const side=await diagnostics();check(side.side===-1,'Short control failed');
    check(Math.abs(side.first.net+initial.first.net+0.3)<1e-8,'Short outcome did not invert gross return');
    await evaluate(`document.querySelector('#hmRows tr[data-match="1"] button')?.click();document.getElementById('hmChartInterval').value='15m';document.getElementById('hmChartInterval').dispatchEvent(new Event('change'));`);
    const switched=await ready('Analog and interval switch',Date.now());check(switched.period==='15m','Interval did not switch');
    await screenshot('15m');
    const sync=await evaluate(`(()=>{const e=historicalMatchesTab,r=e.chart.timeScale().getVisibleRange();e.chart.timeScale().setVisibleRange({from:r.from+3600,to:r.to-3600});return {a:e.chart.timeScale().getVisibleRange(),b:e.macdChart.timeScale().getVisibleRange()};})()`);
    check(sync.a.from===sync.b.from&&sync.a.to===sync.b.to,'Price and MACD navigation not synchronized');
    await evaluate(`document.getElementById('hmFast').value=8;document.getElementById('hmFast').dispatchEvent(new Event('change'));`);
    check((await diagnostics()).macd[0]===8,'MACD period did not apply');
    await evaluate(`document.querySelectorAll('[name="hmFrame"]').forEach(n=>n.checked=false);historicalMatchesTab.recompute();`);
    check((await diagnostics()).error?.includes('Select at least'),'Invalid settings missing error');
    await evaluate(`document.querySelectorAll('[name="hmFrame"]').forEach(n=>n.checked=n.value!=='1d');historicalMatchesTab.recompute();switchMainTab('multiSpan');`);
    await sleep(500);started=Date.now();await evaluate(`switchMainTab('historicalMatches')`);
    await sleep(150);await ready('Navigation return',started);
    started=Date.now();await send('Page.reload',{ignoreCache:true});await sleep(700);
    while(Date.now()-started<20000&&!await evaluate(`Boolean(window.historicalMatchesTab?.mounted)`))await sleep(200);
    const reload=await ready('Reload',started);check(reload.macd[0]===8&&reload.side===-1,'Controls were not restored');
    await screenshot('reload');
    check(!runtimeExceptions.length,`Browser exceptions: ${runtimeExceptions.join('; ')}`);
    console.log('Historical Matches browser checks passed');
  }finally{try{ws.close();}catch(_){}cleanup();}
}
run().catch(e=>{console.error(e);process.exit(1);});
