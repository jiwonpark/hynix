const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const read = file => fs.readFileSync(path.join(__dirname, "..", file), "utf8");
const html = read("strategies.html");
const terminal = read("index.html");
const routes = [...html.matchAll(/<a [^>]*href="([^"]+)"/g)].map(m => m[1]);
assert.equal(routes.length, 8);
assert.equal(new Set(routes).size, 8);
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
const slugs = ["btc-scalping","ema-trend","quant-4h","kimchi-squeeze","perp-arb"];
const tabs = ["lighterMicro","emaTrend","priceForecast","upbitArb","perpArb"];
slugs.forEach((slug,i) => {
  assert.ok(routes.includes("./?desk="+slug));
  assert.deepEqual(open("?desk="+slug), [tabs[i], true]);
});
for (const search of ["", "?desk=trading", "?desk=constructor", "?desk=__proto__"]) {
  assert.deepEqual(open(search), ["lighterCrypto", false]);
}
assert.match(terminal, /if \(!strategyView\) localStorage.setItem\("skhynix_active_tab", tab\)/);
for (const route of routes.slice(5)) assert.match(read(route.split("?")[0]), /strategies\.html/);
assert.doesNotMatch(html, /fetch\(|localStorage|<iframe|127\.0\.0\.1/);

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
console.log("Strategy home routes and six-coin simulation verified");
