// Read-only indication of the daemon switch. The viewed replay never controls it.
const HourlyStatus = (() => {
  const strategies = {
    hold: {id:"release_hold_pool", name:"Hold · All idle hours"},
    "confirmed-turns": {id:"hold_frequency_retrace_one", name:"Confirmed turns · shared"},
    histgb: {id:"sz_r48_gb_percoin_cv", name:"Burst HistGB"}
  };
  const keys = Object.keys(strategies);
  const clock = new Intl.DateTimeFormat("en-GB", {timeZone:"Asia/Seoul", timeStyle:"medium"});

  function paint(data) {
    const bot = data?.binance;
    const key = keys.find(k=>strategies[k].id === bot?.strategy);
    for (const k of keys) {
      const badge = document.getElementById("live-"+k);
      const known = key === k && typeof bot.enabled === "boolean";
      badge.hidden = !known;
      badge.textContent = !known ? "" : !bot.enabled ? "Off" : bot.attention ? "Enabled · Check" : "Active";
      badge.dataset.state = !known || !bot.enabled ? "off" : bot.attention ? "warn" : "on";
    }
    return key ? strategies[key].name : null;
  }

  function watch(button, render) {
    let pending, expiry;
    function display(data) {
      clearTimeout(expiry);
      if (data) {
        const age = Date.now() - data.server_time_ms;
        if (!Number.isFinite(data.server_time_ms) || Math.abs(age) >= 30000) data = null;
        else expiry = setTimeout(()=>display(null),30000-Math.max(0,age));
      }
      render(data,paint(data));
      button.textContent = data ? "↻  "+clock.format(data.server_time_ms)+" KST" : "↻  Retry status";
    }
    async function refresh() {
      if (pending || document.hidden) return;
      const request = new AbortController();
      pending = request;
      button.disabled = true;
      const timeout = setTimeout(()=>request.abort(),15000);
      try {
        const response = await fetch("./api/strategy-desk/status", {cache:"no-store",signal:request.signal});
        if (!response.ok) throw Error("Status unavailable");
        const data = await response.json();
        if (pending === request) display(data);
      } catch {
        if (pending === request) display(null);
      } finally {
        clearTimeout(timeout);
        if (pending === request) {
          pending = null;
          button.disabled = false;
        }
      }
    }
    function suspend() {
      pending?.abort();
      pending = null;
      button.disabled = false;
      display(null);
    }
    button.onclick = refresh;
    document.addEventListener("visibilitychange",()=>document.hidden ? suspend() : refresh());
    window.addEventListener("pagehide",suspend);
    window.addEventListener("pageshow",refresh);
    setInterval(refresh,20000);
  }
  return {strategies,watch};
})();
