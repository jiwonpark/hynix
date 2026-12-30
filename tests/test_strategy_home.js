const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const read = file => fs.readFileSync(path.join(__dirname, "..", file), "utf8");
const html = read("strategies.html");
const terminal = read("index.html");
const routes = [...html.matchAll(/<a [^>]*href="([^"]+)"/g)].map(m => m[1]);
assert.equal(routes.length, 11);
assert.equal(new Set(routes).size, 11);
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
for (const route of routes.slice(slugs.length)) assert.match(read(route.split("?")[0]), /strategies\.html/);
assert.doesNotMatch(html, /localStorage|<iframe|127\.0\.0\.1/);
assert.deepEqual([...html.matchAll(/fetch\("([^"]+)"/g)].map(m=>m[1]), ["./api/strategy-desk/status"]);
assert.ok(routes.includes("hold-replay.html") && routes.includes("confirmed-turns-replay.html"));
assert.equal(read("hold-replay.html"), read("confirmed-turns-replay.html"));

async function switches() {
  const nodes = {};
  const data = {
    binance:{strategy:"release_hold_pool",enabled:true},
    pair:{strategy:"ou_quant",enabled:true,retrying:true},
    quant:{enabled:false}, server_time_ms:Date.now()
  };
  const env = {
    document:{getElementById:id=>nodes[id] ??= {dataset:{}},addEventListener(){}},
    window:{addEventListener(){}}, time:{format:()=>"10:00:00"}, setInterval(){},
    setTimeout,clearTimeout,AbortController,fetch:async()=>({ok:true,json:async()=>data})
  };
  vm.runInNewContext([...html.matchAll(/<script>([^]*?)<\/script>/g)].at(-1)[1],env);
  await nodes.sync.onclick();
  assert.equal(nodes.binanceName.textContent,"Hold · All idle hours");
  assert.equal(nodes.binance.textContent,"Enabled");
  assert.equal(nodes.pair.textContent,"Enabled · Retrying");
  assert.equal(nodes.quant.textContent,"Off");
  data.binance.strategy="hold_frequency_retrace_one";
  data.binance.attention=true;
  await nodes.sync.onclick();
  assert.equal(nodes.binanceName.textContent,"Confirmed turns · shared");
  assert.equal(nodes.binance.textContent,"Enabled · Check");
  data.server_time_ms-=60000;
  await nodes.sync.onclick();
  assert.equal(nodes.binance.textContent,"Unavailable");
  env.fetch=async()=>{throw Error("timeout")};
  await nodes.sync.onclick();
  assert.equal(nodes.quant.textContent,"Unavailable");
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
