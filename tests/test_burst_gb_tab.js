const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const root = path.join(__dirname, "..");
const html = fs.readFileSync(path.join(root, "index.html"), "utf8");
const js = fs.readFileSync(path.join(root, "burst-gb-tab.js"), "utf8");

// 1. index.html wiring
assert.match(html, /id="navTabBurstGb"/, "Missing nav button for Burst HistGB tab");
assert.match(html, /id="navPillBurstGb"[^>]*>—</, "Do not claim the bot is off before status loads");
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

function verifyMissingStatus() {
  const elements = {};
  const get = id => elements[id] ||= { style:{}, classList:{toggle(){}} };
  global.document = {getElementById:get};
  try {
    const instance = new tab.constructor();
    instance.errors.status = "Timed out";
    instance.renderHeaderAndAccount();
    assert.equal(get("bgbStateBadge").textContent,"UNKNOWN");
    assert.equal(get("bgbBtnToggle").disabled,true);
    assert.match(get("bgbAccountStrip").innerHTML,/Unavailable/);
    instance.renderScanner();
    assert.equal(get("bgbArchive").hidden,true);
    instance.draftConfig = {strategy_id:"release_hold_pool"};
    instance.renderScanner();
    assert.equal(get("bgbArchive").hidden,false);
    assert.equal(get("bgbArchive").href,"binance-hourly-replay.html?strategy=hold&coin=ETH");
    instance.draftConfig = {strategy_id:"sz_r48_gb_percoin_cv"};
    instance.renderScanner();
    assert.equal(get("bgbArchive").href,"binance-hourly-replay.html?strategy=histgb&coin=ETH");
    assert.match(get("bgbArchive").textContent,/proxy/);
    instance.draftConfig = {strategy_id:"hold_frequency_retrace_one"};
    instance.selectedSymbol = "XRPUSDT";
    instance.renderScanner();
    assert.equal(get("bgbArchive").href,"binance-hourly-replay.html?strategy=confirmed-turns&coin=XRP");
    instance.statusPayload = {enabled:true, strategy_id:"release_hold_pool",account:{authenticated:false}};
    instance.renderHeaderAndAccount();
    assert.equal(get("bgbStateBadge").textContent,"UNKNOWN");
    assert.equal(get("bgbBtnToggle").disabled,false,"A known armed bot can still be paused");
    instance.errors.status = null;
    instance.renderHeaderAndAccount();
    assert.equal(get("bgbStateBadge").textContent,"LIVE · ARMED");
    for (const skew of [-60000, 3100]) {
      const server = Date.now() + skew;
      instance.statusPayload = {server_time_ms:server,account:{authenticated:true,timestamp_ms:server-100}};
      assert.ok(instance._freshAccount(), "A browser clock offset must not change account age");
      instance._statusClock -= 15000;
      assert.ok(!instance._freshAccount(), "Delayed data expires before enabling live changes");
      instance.statusPayload = {server_time_ms:server,server_elapsed_ms:20000,account:{authenticated:true,timestamp_ms:server-100}};
      instance._setResponseClock(Date.now()-20500);
      assert.ok(instance._freshAccount(), "Waiting for a new snapshot does not make it old");
      instance._setResponseClock(Date.now()-36000);
      assert.ok(!instance._freshAccount(), "A delayed delivery does consume the deadline");
    }
  } finally { delete global.document; }
}
verifyMissingStatus();

// Run the confirmation logic against an in-memory terminal. No network access.
async function verifyHoldPreview(original, target) {
  const turns = target === "hold_frequency_retrace_one";
  const settings = {
    strategy_id:target, enabled_coins:["ETHUSDT","XRPUSDT"], direction_mode:"both",
    exchange_leverage:5, risk_scale:1, per_coin_cap:2.5, max_gross_leverage:4.5
  };
  if (turns) Object.assign(settings, {turn_pct:10, use_turn_tp:true, turn_tp_pct:0.6, use_turn_sl:true, turn_sl_pct:3});
  const live = {strategy_id:original, enabled:true, account:{authenticated:true}, hold_ready:true, hold_bar_s:3600};
  const preview = {config:{...settings}, strategy_id:target, summary:{end_time_s:3600}};
  const fake = new tab.constructor();
  const requests = [];
  let dialogs = 0;
  global.window = {terminalLockManager:{}, confirm: text => {
    assert.match(text, /XRPUSDT/);
    assert.match(text, turns ? /Confirmed turns · shared.*LIVE Binance/ : /No automatic stop loss/);
    if (turns) assert.match(text, /Turn profit 0.6%, loss 3%/);
    return ++dialogs === 2;
  }};
  global.fetch = async (url, opts) => {
    requests.push({url, body:JSON.parse(opts.body), auth:opts.headers.Authorization});
    return {ok:true, json:async()=>({status:{enabled:true,strategy_id:target,config:settings}})};
  };
  Object.assign(fake,{statusPayload:live, replayPayload:preview, draftConfig:{...settings},
    _readDraftFromDom(){return this.draftConfig;}, _setToast(){}, _updateNavPill(){}, renderAll(){}});
  await fake._replace();
  window.terminalLockManager.token = "mock";
  await fake._replace();
  live.account.timestamp_ms = Date.now() - 16000;
  await fake._replace();
  assert.equal(dialogs, 0);
  live.account.timestamp_ms = Date.now();
  fake.draftConfig.risk_scale = 0.7;
  await fake._replace();
  fake.draftConfig.risk_scale = 1;
  live.hold_ready = false;
  await fake._replace();
  assert.equal(dialogs, 0);
  live.hold_ready = true;
  await fake._replace();
  assert.equal(dialogs, 1);
  assert.equal(requests.length, 0);
  assert.equal(fake.statusPayload.strategy_id, original);
  await fake._replace();
  assert.deepEqual(requests,[{url:"/api/burst-gb/toggle",auth:"Bearer mock",body:{
    enabled:true, confirm_live_trading:true, strategy_id:target, replace_strategy:original, config:settings
  }}]);
  assert.equal(fake.statusPayload.strategy_id,target);
  const review = {symbol:"XRPUSDT",qty:3,order:"112",side:1,time:1700000000};
  fake.statusPayload = {...live, tab4_review:review, market_conflicts:{XRPUSDT:"Tab 4 busy"}};
  const prompts = [];
  const choices = [false, true, false, true, true];
  window.confirm = t=>{ prompts.push(t); return choices.shift(); };
  await fake._replace();
  assert.equal(requests.length,1);
  await fake._replace();
  assert.equal(requests.length,1);
  assert.match(prompts[0],/Archive this entry/);
  assert.match(prompts[2],/LIVE Binance/);
  await fake._replace();
  assert.equal(requests.length,2);
  assert.deepEqual(requests[1].body.archive_tab4,review);
  assert.equal(requests[1].body.confirm_archive_tab4,true);
  assert.equal(requests[1].body.confirm_live_trading,true);
  console.log("Hold preview and authenticated replacement checks passed");
}
verifyHoldPreview("sz_r48_gb_percoin_cv", "release_hold_pool")
  .then(() => verifyHoldPreview("release_hold_pool", "hold_frequency_retrace_one"))
  .catch(e=>{ console.error(e); process.exitCode=1; });
