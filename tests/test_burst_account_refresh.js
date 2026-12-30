// Run the browser's account lifecycle without a network or live credentials.
const assert = require("node:assert/strict");
const tab = require("../burst-gb-tab.js");

async function check() {
  const el = {};
  const get = id => el[id] ||= { style:{}, classList:{toggle(){}} };
  global.document = {hidden:false, getElementById:get, removeEventListener(){}};
  const ui = new tab.constructor();
  ui.active = ui.mounted = true;
  ui.activeSubTab = "positions";
  let scans = 0;
  ui.loadStatus = () => { scans++; };
  ui.renderReplayAndChart = () => assert.fail("Account polling redrew the paper chart");
  const now = Date.now();
  const sample = (ts, equity) => ({
    success:true, server_time_ms:ts, server_elapsed_ms:0, enabled:true,
    strategy_id:"release_hold_pool", config:{max_gross_leverage:4.5}, positions:{},
    safeguards:[{key:"account_fresh", label:"Account", status:"PASS", measured:"fresh"}],
    account:{authenticated:true, timestamp_ms:ts, equity_usd:equity, wallet_balance_usd:100,
      available_margin_usd:99, unrealized_pnl_usd:1, positions:[]}
  });
  const requests = [];
  global.fetch = (url, opts) => new Promise(resolve => {
    assert.equal(url, "/api/burst-gb/account");
    assert.equal(opts.cache, "no-store");
    requests.push({opts, finish: data => resolve({ok:true, json:async()=>data})});
  });
  const send = async data => {
    const request = ui.loadAccount();
    requests.at(-1).finish(data);
    await request;
  };
  try {
    ui.active = false;
    ui.primeAccount();
    assert.equal(requests.length,1, "Start the read before the dashboard mounts");
    ui.active = true;
    ui.loadingStatus = true;
    const initial = ui.loadAccount();
    await ui.loadAccount();
    assert.equal(requests.length, 1, "Reuse the early read without a second request");
    requests[0].finish(sample(now,101));
    await initial;
    assert.ok(ui._verifiedAccount());
    assert.ok(!ui._freshAccount(), "An account-only reply must not enable strategy changes");
    assert.match(get("bgbAccountStrip").innerHTML,/101\.00/);
    assert.match(get("bgbSubBody").innerHTML,/No open/);
    assert.ok(ui._accountTimer._idleTimeout <= 6000);
    ui.loadingStatus = false;
    ui.statusPayload = sample(now-2000, 98);
    assert.equal(ui.accountSnapshot.account.equity_usd,101,"A late scan cannot rewind the account");
    assert.ok(ui._freshAccount());
    const late = ui.loadAccount();
    ui.statusPayload = sample(now+1, 102);
    requests.at(-1).finish(sample(now,101));
    await late;
    assert.equal(ui.accountSnapshot.account.equity_usd,102);
    const changed = sample(now+2,103);
    changed.config.max_gross_leverage = 3;
    await send(changed);
    assert.equal(scans,1);
    assert.ok(ui._verifiedAccount() && !ui._freshAccount());
    ui.statusPayload = changed;
    assert.ok(ui._freshAccount());
    ui.errors.status = "Scanner offline";
    assert.ok(ui._verifiedAccount() && !ui._freshAccount());
    ui.errors.status = null;
    await send({success:false, error:"Timeout"});
    assert.ok(!ui._verifiedAccount());
    assert.match(get("bgbAccountStrip").innerHTML,/STALE/);
    assert.doesNotMatch(get("bgbSubBody").innerHTML,/No open/);
    assert.match(get("bgbSafeguards").innerHTML,/UNAVAILABLE/);
    await send(sample(now+3,104));
    assert.ok(ui._verifiedAccount());
    ui._accountClock -= 15001;
    assert.ok(!ui._verifiedAccount());
    const deactivated = ui.loadAccount();
    const pending = requests.at(-1);
    document.hidden = true;
    ui._onVisibility();
    assert.ok(pending.opts.signal.aborted);
    pending.finish(sample(now+4,999));
    await deactivated;
    assert.equal(ui.accountSnapshot.account.equity_usd,104);
    const n = requests.length;
    await ui.loadAccount();
    assert.equal(requests.length,n,"A hidden tab must not poll");
    document.hidden = false;
    ui._onVisibility();
    assert.equal(requests.length,n+1,"Returning should refresh immediately");
    ui.onTabDeactivated();
    assert.ok(requests.at(-1).opts.signal.aborted);
    requests.at(-1).finish(sample(now+5,105));
  } finally {
    ui.onTabDeactivated();
    delete global.document;
  }
}
check().then(()=>console.log("Hourly account refresh lifecycle passed")).catch(err=>{
  console.error(err);
  process.exitCode = 1;
});
