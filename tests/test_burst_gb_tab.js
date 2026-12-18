const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const root = path.join(__dirname, "..");
const html = fs.readFileSync(path.join(root, "index.html"), "utf8");
const js = fs.readFileSync(path.join(root, "burst-gb-tab.js"), "utf8");

// 1. index.html wiring
assert.match(html, /id="navTabBurstGb"/, "Missing nav button for Burst HistGB tab");
assert.match(html, /id="navPillBurstGb"[^>]*>OFF</, "Nav pill must start OFF");
assert.match(
  html,
  /<div id="tabContentBurstGb"[^>]*mainTabLoading[^>]*aria-busy="true"/,
  "Tab container must participate in shared loading gate"
);
assert.match(html, /burst-gb-tab\.js/, "index.html must load burst-gb-tab.js");
assert.match(html, /burstgb:\s*\{\s*id:\s*"tabContentBurstGb"/, "MAIN_TAB_LOADING_CONFIG must register burstgb");
assert.match(html, /savedTab === "burstGb"/, "localStorage restore must include burstGb");

// 2. Module exports & contract
const tab = require(path.join(root, "burst-gb-tab.js"));
assert.equal(typeof tab.onTabActivated, "function");
assert.equal(typeof tab.onTabDeactivated, "function");
assert.equal(typeof tab.loadStatus, "function");
assert.equal(typeof tab.loadReplay, "function");

// 3. Key UI invariants in source
assert.match(js, /Binance Futures Account Unavailable \(Not Zero\)/, "Must not render missing account as fake zero");
assert.match(js, /entry signals · .* simulated fills/, "Must display entry signals separately from simulated fills");
assert.match(js, /symSigs\.map\(/, "Entry markers must be sourced strictly from entry_signals");
assert.match(js, /Execution Safeguards \(Always Active/, "Safeguards must be separated from optional strategy conditions");
assert.match(js, /confirm_live_trading/, "Arming live trading must send explicit confirmation");
assert.match(js, /id="bgbExpCanvas"/, "Must render custom replay canvas");
assert.match(js, /id="bgbChkTri"/, "Must expose PnL triangles toggle");
assert.match(js, /id="bgbChkZZ"/, "Must expose ZigZag(2%) oracle toggle");
assert.match(js, /niceRelPctTicks/, "Must support cursor-anchored % gridlines");
assert.match(js, /niceRelTimeTicks/, "Must support cursor-anchored time gridlines");
assert.match(js, /sma16d/, "Must plot SMA16d");
assert.match(js, /sma32d/, "Must plot SMA32d");
assert.match(js, /drawTriLR/, "Must use horizontal left/right triangle marker contract");
assert.match(js, /Paper entry \(faint = skipped signal\)/, "Must show left/right paper vs live marker legend");

console.log("Burst HistGB tab wiring and UI invariants passed");
