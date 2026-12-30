const assert = require("node:assert/strict");
const fs = require("node:fs");

const source = fs.readFileSync("lighter-btc-scalp-tab.js", "utf8");
const index = fs.readFileSync("index.html", "utf8");
const micro = fs.readFileSync("lighter-micro-tab.js", "utf8");

assert.match(source, /const API = "\.\/api\/lighter-btc-research"/);
assert.match(source, /this\.request\("\/status"\)/);
assert.match(source, /this\.request\("\/replay\?limit=10000"\)/);
assert.match(source, /entry_signal/);
assert.match(source, /setExternalEntryMarkers/);
assert.match(source, /Replay cannot model live-only checks/);
assert.match(source, /Optional strategy conditions/);
assert.match(source, /data-lbs-enabled/);
assert.match(source, /BTC lead-lag paper replay/);
assert.match(source, /Collector · recent capture/);
assert.match(source, /Paper replay · simulated account/);
assert.match(source, /trading_pnl_usd/);
assert.match(source, /Latest decision · paper only/);
assert.match(index, /lighter-btc-scalp-tab\.js/);
assert.match(index, /lighterBtcScalpEngine/);
assert.match(micro, /setExternalEntryMarkers\(markers\)/);
assert.match(micro, /externalEntryMarkers/);

console.log("Lighter BTC scalp UI/API wiring checks passed");
