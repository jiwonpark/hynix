const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const read = file => fs.readFileSync(path.join(__dirname, "..", file), "utf8");
const html = read("strategies.html");
const terminal = read("index.html");
const routes = [...html.matchAll(/<a [^>]*href="([^"]+)"/g)].map(m => m[1]);
assert.equal(routes.length, 12);
assert.equal(new Set(routes).size, 12);
const config = terminal.match(/<script>([^]*?const strategyView = [^]*?)<\/script>/)[1];
const restore = terminal.match(/\/\/ Restore saved tab on load([^]*?)\$\("refresh"\)/)[1];
function open(search) {
  let active, scoped = false;
  const context = {
    location:{search}, URLSearchParams,
    document:{documentElement:{classList:{add:() => { scoped = true; }}}},
    localStorage:{getItem:() => "lighterCrypto"},
    switchMainTab(tab) { active = tab; }
  };
  vm.runInNewContext(config+restore, context);
  return [active, scoped];
}
const slugs = ["hold","lighter-ou","btc-scalping","ema-trend","quant-4h","kimchi-squeeze","perp-arb"];
const tabs = ["burstGb","lighter","lighterMicro","emaTrend","priceForecast","upbitArb","perpArb"];
slugs.forEach((slug,i) => {
  assert.ok(routes.includes("./?desk="+slug));
  assert.deepEqual(open("?desk="+slug), [tabs[i], true]);
});
for (const search of ["", "?desk=trading", "?desk=constructor", "?desk=__proto__"]) {
  assert.deepEqual(open(search), ["lighterCrypto", false]);
}
assert.match(terminal, /if \(!strategyView\) localStorage.setItem\("skhynix_active_tab", tab\)/);
// A dashboard and its own replay links must share one group even when stacked
// for mobile or when the daemon has not returned the saved strategy name.
const linksIn = nav => [...nav.matchAll(/<a [^>]*href="([^"]+)"/g)].map(m=>m[1]);
const groups = [...html.matchAll(/<nav class="paired [^"]+"[^>]*>([^]*?)<\/nav>/g)].map(m=>linksIn(m[1]));
assert.deepEqual(groups, [
  ["./?desk=hold",...["hold","confirmed-turns","histgb"].map(key=>"binance-hourly-replay.html?strategy="+key)],
  ["./?desk=ema-trend","ema-trend-yearly-replay.html?from=strategies"],
  ["./?desk=quant-4h","forecast-trader-yearly-replay.html?from=strategies"]
]);
const other = html.match(/<nav class="others"[^>]*>([^]*?)<\/nav>/)[1];
assert.deepEqual(linksIn(other),["./?desk=lighter-ou","./?desk=btc-scalping","./?desk=kimchi-squeeze","./?desk=perp-arb"]);
for (const route of groups.flatMap(group => group.slice(1))) assert.match(read(route.split("?")[0]), /strategies\.html/);
assert.doesNotMatch(html, /localStorage|<iframe|127\.0\.0\.1/);
const sharedStatus=read("hourly-status.js");
assert.deepEqual([...sharedStatus.matchAll(/fetch\("([^"]+)"/g)].map(m=>m[1]), ["./api/strategy-desk/status"]);
assert.match(html, /Monthly overlay · 43 complete months/);
const unified=read("binance-hourly-replay.html");
for(const alias of ["hold-replay.html","confirmed-turns-replay.html"]) assert.equal(read(alias),unified);
for(const key of ["hold","confirmed-turns","histgb"]) {
  for(const source of [html,unified]) assert.ok(source.includes('id="live-'+key+'" hidden'));
  assert.ok(unified.includes('data-strategy="'+key+'"'));
}

async function switches() {
  const nodes = {};
  const data = {
    binance:{strategy:"release_hold_pool",enabled:true},
    pair:{strategy:"ou_quant",enabled:true,retrying:true},
    quant:{enabled:false},
    kimchi_squeeze:{
      score:80,grade:"B+",delta_score:1,total_spikes:303,rail_survivable:32,active_spikes:0,
      insight:"92% of >=120s transfer-survivable spikes match Backwardation <= -0.5% or 8h FR <= -0.05%",
      peak_kst_hours:[9,19,21],top_symbols:["RED","ID","COW"]
    },
    server_time_ms:Date.now()
  };
  let expiry;
  const env = {
    document:{getElementById:id=>nodes[id] ??= {dataset:{}},addEventListener(){}},
    window:{addEventListener(){}}, time:{format:()=>"10:00:00"}, setInterval(){},
    setTimeout:(fn,ms)=>{if(ms>15000) expiry=fn},clearTimeout(){},AbortController,fetch:async()=>({ok:true,json:async()=>data})
  };
  vm.runInNewContext(sharedStatus,env);
  vm.runInNewContext([...html.matchAll(/<script>([^]*?)<\/script>/g)].at(-1)[1],env);
  await nodes.sync.onclick();
  assert.equal(nodes.binanceName.textContent,"Configured · Hold · All idle hours");
  assert.equal(nodes.binance.textContent,"Enabled");
  assert.equal(nodes["live-hold"].textContent,"Active");
  assert.equal(nodes["live-confirmed-turns"].hidden,true);
  assert.equal(nodes.kimchiScore.textContent,"80/100 · B+");
  assert.equal(nodes.kimchiScore.dataset.state,"on");
  assert.equal(nodes.kimchiInsight.textContent,"92% of >=120s transfer-survivable spikes match Backwardation <= -0.5% or 8h FR <= -0.05%");
  assert.equal(nodes.kimchiMeta.textContent,"303 spikes · 32 rail-surv · Peak 09/19/21 KST · RED, ID, COW");
  expiry();
  assert.ok(nodes["live-hold"].hidden);
  assert.equal(nodes.binance.textContent,"Unavailable");
  assert.equal(nodes.kimchiScore.textContent,"Unavailable");
  assert.equal(nodes.kimchiScore.dataset.state,"warn");
  assert.equal(nodes.kimchiMeta.textContent,"");
  data.kimchi_squeeze.active_spikes=2;
  await nodes.sync.onclick();
  assert.equal(nodes.kimchiScore.textContent,"80/100 · B+ · 2 live");
  assert.equal(nodes.pair.textContent,"Enabled · Retrying");
  assert.equal(nodes.quant.textContent,"Off");
  data.kimchi_squeeze={score:null,grade:null,total_spikes:0,rail_survivable:0,active_spikes:0,insight:null,peak_kst_hours:[],top_symbols:[]};
  data.binance.strategy="hold_frequency_retrace_one";
  await nodes.sync.onclick();
  assert.equal(nodes.kimchiScore.textContent,"Warming up");
  assert.equal(nodes.kimchiScore.dataset.state,"off");
  assert.equal(nodes["live-confirmed-turns"].textContent,"Active");
  assert.ok(nodes["live-hold"].hidden);
  data.binance.enabled=false;
  await nodes.sync.onclick();
  assert.equal(nodes["live-confirmed-turns"].textContent,"Off");
  data.binance.enabled=true;
  data.binance.attention=true;
  await nodes.sync.onclick();
  assert.equal(nodes.binanceName.textContent,"Configured · Confirmed turns · shared");
  assert.equal(nodes.binance.textContent,"Enabled · Check");
  assert.equal(nodes["live-confirmed-turns"].textContent,"Enabled · Check");
  data.binance.strategy="sz_r48_gb_percoin_cv";
  await nodes.sync.onclick();
  assert.equal(nodes.binanceName.textContent,"Configured · Burst HistGB");
  data.server_time_ms-=60000;
  await nodes.sync.onclick();
  assert.equal(nodes.binanceName.textContent,"Configured strategy unavailable");
  assert.ok(nodes["live-histgb"].hidden);
  assert.equal(nodes.binance.textContent,"Unavailable");
  assert.equal(nodes.kimchiScore.textContent,"Unavailable");
  env.fetch=async()=>{throw Error("timeout")};
  await nodes.sync.onclick();
  assert.equal(nodes.quant.textContent,"Unavailable");
  assert.equal(nodes.kimchiScore.textContent,"Unavailable");
  assert.equal(nodes.sync.disabled,false);
}
switches().catch(error=>{ console.error(error); process.exitCode = 1; });

const replay = JSON.parse(read("confirmed-turns-360.json"));
const assets = Object.values(replay.coins);
assert.equal(assets.length, 6);
assert.equal(replay.equity.length, 8641);
assert.equal(replay.end - replay.start, 360 * 1440);
assert.equal(replay.coins.ETH.trades.length, 77);
const all = assets.flatMap(c => c.trades);
assert.equal(all.length, 452);
assert.equal(all.filter(t => !t[11]).length, 450);
assert.equal(assets.flatMap(c => c.entry_signals).length, 2063);
assert.equal(all.reduce((s,t) => s+t[10], 0), 1542);
assert.ok(Math.abs(all.reduce((s,t) => s+t[8], 1000)-replay.stop) < .01);
for (const asset of assets) {
  assert.equal(asset.bars.length, replay.equity.length-2);
  assert.ok(asset.entry_signals.every(([tick,side]) => asset.bars[(tick-replay.first)/12] && Math.abs(side) === 1));
}
const hold = JSON.parse(read("hold-360.json"));
for (const key of ["first","start","end"]) assert.equal(hold[key],replay[key]);
assert.equal(hold.equity.length, replay.equity.length);
for(const [symbol,asset] of Object.entries(replay.coins)) {
  const other = hold.coins[symbol];
  assert.deepEqual(other.bars, asset.bars);
  assert.ok(other.entry_signals.every(([tick,side,kind]) =>
    other.bars[(tick-hold.first)/12] && Math.abs(side) === 1 && kind === "signals"));
}
const positions = Object.values(hold.coins).flatMap(c=>c.trades);
assert.equal(positions.length,350);
assert.equal(positions.filter(t=>!t[11]).length,348);
assert.equal(Object.values(hold.coins).flatMap(c=>c.entry_signals).length,1649);
assert.equal(positions.reduce((s,t)=>s+t[10],0),1290);
assert.ok(Math.abs(positions.reduce((s,t)=>s+t[8],1000)-hold.stop)<.01);
console.log("Strategy home routes and both six-coin simulations verified");

const periods = JSON.parse(read("burst-years.json"));
const archive = Object.fromEntries([2023,2024,2025].map(y => [y,JSON.parse(read("burst-"+y+".json"))]));
const mark = JSON.parse(read("research/burst-yearly-replay/marks.json")).marks.release_hold_pool[0];
assert.ok(Math.abs(periods.hold[2023].stop-mark) < 1e-6);
assert.equal(archive[2023].hold.coins.BTC.trades.at(-1)[11],1);
assert.equal(archive[2024].hold.coins.BTC.trades[0][14],true);
assert.equal(archive[2024].hold.coins.BTC.trades[0][0],0);
assert.equal(archive[2024].hold.coins.BTC.trades[0][12],archive[2023].bars.BTC.at(-1)[3]);
for (const [name,years] of Object.entries(periods)) {
  assert.deepEqual(Object.keys(years),["2023","2024","2025","2026"]);
  assert.equal(years[2023].stop,years[2024].initial);
  assert.equal(years[2023].end,years[2024].start);
  for (const [key,p] of Object.entries(years)) {
    const year = Number(key);
    const data = name==="histgb" ? JSON.parse(read("histgb-"+year+".json")) :
      year === 2026 ? (name === "hold" ? hold : replay) : archive[year][name];
    const days = [365,335,335,360][year-2023];
    assert.equal(p.end-p.start,days*1440);
    assert.equal(p.initial,data.equity[0]);
    if (year !== 2024) assert.equal(p.initial,1000);
    assert.equal(p.stop,data.stop);
    assert.equal(data.equity.length,days*24+1);
    assert.ok(Math.abs(data.equity.at(-1)-p.stop)<.001);
    const series = Object.entries(data.coins);
    assert.equal(series.length,name==="histgb" ? 5 : 6);
    if(name==="histgb") assert.ok(!data.coins.XRP);
    for (const [coin,asset] of series) {
      const bars = asset.bars || (year===2026 ? hold.coins[coin].bars : archive[year].bars[coin]);
      assert.equal(bars.length,days*24-(year===2023 ? 0 : 1));
      if (year===2024) assert.deepEqual(asset.warmup,archive[2023].bars[coin].slice(-59).map(b=>b[3]));
      assert.ok(asset.entry_signals.every(([tick,side,kind]) =>
        bars[(tick-data.first)/12] && Math.abs(side) === 1 && (name !== "hold" || kind === "signals")));
      assert.equal(asset.fills,asset.trades.reduce((s,t)=>s+t[10],0));
      assert.ok(Math.abs(asset.trades.reduce((s,t)=>s+t[8],0)-asset.net)<.001);
    }
    const ledger = series.flatMap(([,c])=>c.trades);
    assert.equal(ledger.filter(t=>!t[14]).length,p.opened);
    assert.equal(ledger.filter(t=>!t[11]).length,p.closed);
    assert.equal(ledger.filter(t=>!t[11] && t[8]>0).length,p.wins);
    assert.equal(ledger.reduce((s,t)=>s+t[10],0),p.fills);
    assert.equal(series.flatMap(([,c])=>c.entry_signals).length,p.signals);
    assert.ok(Math.abs(ledger.reduce((s,t)=>s+t[8],p.initial)-p.stop)<.001);
    assert.ok(Math.abs(ledger.reduce((s,t)=>s+t[6],0)-data.fees)<.001);
    assert.ok(Math.abs(ledger.reduce((s,t)=>s+t[7],0)-data.fund)<.001);
  }
}
assert.deepEqual(Object.values(periods.hold).map(p=>(100*(p.stop/p.initial-1)).toFixed(2)),
  ["511.55","237.78","348.81","463.45"]);
assert.deepEqual(Object.values(periods.hold).map(p=>p.drawdown.toFixed(2)),
  ["-27.01","-31.39","-26.42","-30.79"]);
console.log("All three hourly replays reconcile on every coin, including carried positions");
