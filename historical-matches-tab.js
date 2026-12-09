(function (root, factory) {
  const tab = factory(root);
  if (typeof module === "object" && module.exports) module.exports = tab;
  if (root) root.historicalMatchesTab = tab;
})(typeof globalThis !== "undefined" ? globalThis : this, function (root) {
  "use strict";
  const FRAMES = [{id:"5m",sec:300},{id:"15m",sec:900},{id:"1h",sec:3600},{id:"4h",sec:14400},{id:"1d",sec:86400}];
  const HORIZONS = [3, 12, 48, 288];
  const stamp = (time) => new Date(time * 1000).toLocaleString("sv-SE", {timeZone:"Asia/Seoul"}) + " KST";
  const RELATIVE_ZERO=946684800;
  const RELATIVE_GRID=Array.from({length:577},(_,i)=>RELATIVE_ZERO-86400+i*300);
  const relativeLabel=time=>{
    const minutes=Math.round((Number(time)-RELATIVE_ZERO)/60);
    if(minutes===0)return "0 · setup";
    const abs=Math.abs(minutes),hours=Math.floor(abs/60),mins=abs%60;
    return `${minutes>0?"+":"−"}${hours?hours+"h":""}${mins?mins+"m":""}`;
  };
  function relativeSeries(series,anchor,asof,sec){
    const values=new Map(series.filter(p=>p.time+sec<=asof&&p.time>=anchor-86400&&p.time<=anchor+86400).map(p=>[RELATIVE_ZERO+p.time-anchor,p]));
    return RELATIVE_GRID.map(time=>values.has(time)?{...values.get(time),time}:{time});
  }
  const signed = (n) => Number.isFinite(n) ? (n >= 0 ? "+" : "") + n.toFixed(2) + "%" : "—";
  function classify(signal, hist, diff) {
    if (signal < 0) return hist < 0 ? (diff >= 0 ? 1 : 7) : (diff >= 0 ? 2 : 8);
    return hist < 0 ? (diff >= 0 ? 6 : 5) : (diff >= 0 ? 3 : 4);
  }
  function parse(rows, sec, asof) {
    if (!Array.isArray(rows)) throw Error("Candle endpoint returned invalid data");
    const bars = rows.map(r => ({time:Number(r[0])/1000,open:Number(r[1]),high:Number(r[2]),low:Number(r[3]),close:Number(r[4])}))
      .filter(b => b.time + sec <= asof);
    const sorted = [...new Map(bars.map(b => [b.time,b])).values()].sort((a,b) => a.time-b.time);
    if (!sorted.length || sorted.some(b => ![b.time,b.open,b.high,b.low,b.close].every(Number.isFinite) || b.low <= 0 || b.low > Math.min(b.open,b.close) || b.high < Math.max(b.open,b.close))) throw Error("Invalid or empty completed candles");
    if (sorted.some((b,i) => i && b.time-sorted[i-1].time !== sec)) throw Error("Historical candle gap. Retry the search.");
    return sorted;
  }
  function points(bars, frame, math, periods=[12,26,9]) {
    const macd = math.calculateMacd(bars,...periods);
    const sig = new Map(macd.signal.map(p => [p.time,p]));
    const atr = new Map(math.calculateAtr(bars,14).map(p => [p.time,p.value]));
    return macd.histogram.flatMap(h => {
      const s = sig.get(h.time), a = atr.get(h.time);
      if (!a || ![s?.value,s?.diff,s?.diff2,h.value,h.diff,h.diff2].every(Number.isFinite)) return [];
      return [{time:h.time,closeTime:h.time+frame.sec,state:classify(s.value,h.value,h.diff),
        vector:[s.value,h.value,s.diff,h.diff,s.diff2,h.diff2].map(v => v/a)}];
    });
  }
  function at(series, time) {
    let low=0, high=series.length;
    while (low<high) { const mid=(low+high)>>>1; if (series[mid].closeTime<=time) low=mid+1; else high=mid; }
    return low ? series[low-1] : null;
  }
  function snapshot(series, frames, time) {
    const values=frames.map(f => at(series[f.id],time));
    return values.every((p,i) => p && p.closeTime > time-frames[i].sec) ? values : null;
  }
  function compare(query, candidate) {
    let depth=0;
    while(depth<query.length && query[depth].state===candidate[depth].state) depth++;
    const error=query.reduce((sum,q,i) => sum+q.vector.reduce((s,v,j) => s+(v-candidate[i].vector[j])**2,0),0);
    return {depth,distance:Math.sqrt(error/(query.length*6))};
  }
  function outcomes(bars,index,side,cost,asof) {
    const entry=bars[index+1];
    return HORIZONS.map(hold => {
      const exit=bars[index+1+hold];
      if (!entry || !exit || exit.time>asof) return null;
      const path=bars.slice(index+1,index+1+hold);
      const net=(side*(exit.open/entry.open-1)-cost/10000)*100;
      const favorable=Math.max(...path.map(b => side*((side>0?b.high:b.low)/entry.open-1)))*100;
      const adverse=Math.min(...path.map(b => side*((side>0?b.low:b.high)/entry.open-1)))*100;
      return {net,favorable,adverse};
    });
  }
  function search(bars,series,frames,settings) {
    const asof=bars.at(-1).time+300;
    const query=snapshot(series,frames,asof);
    if (!query) throw Error("Selected timeframes have insufficient aligned history");
    const candidates=[];
    for(let i=0;i<bars.length-1;i++) {
      const time=bars[i].time+300;
      // All analogs finish their one-day outcome before the query. The query and its immediate neighborhood are excluded.
      if (time<asof-settings.days*86400 || time+86700>asof) continue;
      const context=snapshot(series,frames,time);
      if (!context) continue;
      const metric=compare(query,context);
      if (settings.mode==="exact" && metric.depth!==frames.length) continue;
      candidates.push({index:i,time,states:context.map(p=>p.state),...metric});
    }
    candidates.sort((a,b) => b.depth-a.depth || a.distance-b.distance || a.time-b.time);
    const selected=[];
    for(const row of candidates) {
      if (selected.every(other => Math.abs(other.time-row.time)>=settings.separation*60)) selected.push(row);
      if (selected.length===50) break;
    }
    return {query,asof,scanned:candidates.length,rows:selected.map(r => ({...r,outcomes:outcomes(bars,r.index,settings.side,settings.cost,asof)}))};
  }
  const CSS=`
    .hm{background:#f8fafc;border:1px solid #cbd5e1;border-radius:12px;padding:18px;color:#0f172a}
    .hm h2{margin:0 0 10px}.hm-controls{display:flex;flex-wrap:wrap;gap:12px;align-items:end}
    .hm label{display:flex;flex-direction:column;gap:4px;font-size:12px}.hm input,.hm select,.hm button{padding:7px;border:1px solid #94a3b8;border-radius:5px;background:white;color:#0f172a}
    .hm-frames{display:flex;gap:12px;flex-wrap:wrap;margin:14px 0}.hm-frames label{flex-direction:row;align-items:center}
    .hm-note{font-size:12px;color:#475569;line-height:1.6;margin:12px 0;overflow-wrap:anywhere}
    .hm-scroll{overflow:auto;margin:12px 0}.hm table{border-collapse:collapse;width:100%;font-size:12px;white-space:nowrap}
    .hm th,.hm td{padding:9px;border-bottom:1px solid #cbd5e1;text-align:right}.hm th:first-child,.hm td:first-child{text-align:left}
    .hm tr[data-match]{cursor:pointer}.hm tr[data-match]:hover{background:#e0f2fe}.hm tr.selected{background:#dbeafe}
    .hm .up{color:#15803d}.hm .down{color:#b91c1c}.hm-chart{height:420px;min-width:0}.hm button{cursor:pointer}
    .hm-controls button{width:auto;flex:0 0 auto}
    .hm-gallery{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}
    .hm-panel{min-width:0;border:1px solid #cbd5e1;border-radius:8px;padding:10px;scroll-margin-top:60px}
    .hm-panel.selected{border-color:#0284c7}.hm-panel header strong{font-size:13px}.hm-panel header .hm-note{margin:6px 0}
    .hm-panel-price,.hm-panel-macd{position:relative;min-width:0;height:240px}.hm-panel-macd{height:140px}
    .hm-zero{position:absolute;z-index:2;top:0;bottom:26px;border-left:1px dashed #64748b;pointer-events:none}
    @media(max-width:1050px){.hm-gallery{grid-template-columns:minmax(0,1fr)}}
    .hm-error{color:#b91c1c}.hm input[type=number]{width:85px}
    @media(max-width:650px){.hm{padding:10px}.hm-chart{height:340px}}
  `;
  class MatchesTab {
    constructor() { this.loaded=false;this.loading=false;this.error="";this.sequence=0;this.data=null;this.result=null;this.active=false;this.panels=[];this.galleryGeneration=0; }
    mount() {
      if(this.mounted) return;
      const host=document.getElementById("tabContentHistoricalMatches");
      if(!host) return;
      const webSymbol=root.multiSpanTab?.symbol || root.cryptoEngine?.selectedSymbol || "BTCUSDT";
      const symbol=["BTCUSDT","ETHUSDT","SOLUSDT","XRPUSDT","BNBUSDT","DOGEUSDT"].includes(webSymbol)?webSymbol:"BTCUSDT";
      host.innerHTML=`<style>${CSS}</style><section class="hm"><h2>Historical Matches</h2>
      <div class="hm-controls">
      <label>Coin<select id="hmSymbol">${["BTCUSDT","ETHUSDT","SOLUSDT","XRPUSDT","BNBUSDT","DOGEUSDT"].map(v=>`<option ${v===symbol?"selected":""}>${v}</option>`).join("")}</select></label>
      <label>Market<select id="hmMarket"><option value="futures">Binance perpetual</option><option value="spot">Binance spot</option></select></label>
      <label>History<select id="hmDays"><option value="7">7 days</option><option value="30" selected>30 days</option><option value="90">90 days</option></select></label>
      <label>MACD fast<input id="hmFast" type="number" min="2" max="99" value="12"></label>
      <label>MACD slow<input id="hmSlow" type="number" min="3" max="100" value="26"></label>
      <label>MACD signal<input id="hmSignal" type="number" min="2" max="50" value="9"></label>
      <label>Match mode<select id="hmMode"><option value="similar">Similar shape</option><option value="exact">Exact states</option></select></label>
      <label>Simulated side<select id="hmSide"><option value="1">Long</option><option value="-1">Short</option></select></label>
      <label>Round-trip cost (bps)<input id="hmCost" type="number" min="0" max="500" value="10" step="0.5"></label>
      <label>Match separation (min)<input id="hmSeparation" type="number" min="5" max="1440" value="60" step="5"></label>
      <button id="hmSearch">Search / refresh</button></div>
      <div class="hm-frames">${FRAMES.map(f=>`<label><input type="checkbox" name="hmFrame" value="${f.id}" ${f.id!=="1d"?"checked":""}>${f.id}</label>`).join("")}</div>
      <div id="hmStatus" class="hm-note" role="status">Ready to search.</div>
      <div id="hmQuery" class="hm-note"></div>
      <p class="hm-note">Read-only research · S-state uses signal, histogram and histogram direction. Historical snapshots use completed candles at each 5m close. Similar shape compares signal, histogram, slopes and acceleration in ATR14 units, ranking consecutive state matches from the narrowest timeframe first. State +/− uses zero as positive. Up to 50 nearest examples, separated by the selected time gap. Separated examples can still have overlapping outcomes. These are historical analogs, not independent validation samples.</p>
      <div id="hmFeatures" class="hm-scroll"></div>
      <div id="hmSummary" class="hm-scroll"></div>
      <div class="hm-controls"><label>Chart interval<select id="hmChartInterval"><option>5m</option><option>15m</option><option>1h</option></select></label><button id="hmViewCurrent">Go to current setup</button><button id="hmViewMatch">Go to selected match</button><button id="hmResetView">Reset all chart views</button></div>
      <div id="hmChartCaption" class="hm-note"></div>
      <p class="hm-note">Every match is shown below. Scroll or zoom any price or MACD pane to move them all. The dashed line is the exact completed setup time (0); axis labels show elapsed time from it. Coarser candles can straddle 0. Empty areas are unavailable data, including the current setup’s future.</p>
      <div id="hmChartProgress" class="hm-note" role="status"></div><div id="hmGallery" class="hm-gallery"></div>
      <div id="hmRows" class="hm-scroll"></div>
      <p class="hm-note">Simulated outcomes enter at the next 5m open and exit after 15m / 1h / 4h / 1d. The default 10 bps is an editable research assumption, not your account fee rate. Costs are modeled on entry notional. Funding and intrabar order execution are excluded. Excursions are price movements before costs. All examples end before the query snapshot.</p></section>`;
      document.getElementById("hmSearch").onclick=()=>this.load();
      ["hmSymbol","hmMarket","hmDays"].forEach(id=>document.getElementById(id).onchange=()=>this.load());
      ["hmMode","hmSide","hmCost","hmSeparation","hmFast","hmSlow","hmSignal"].forEach(id=>document.getElementById(id).onchange=()=>this.recompute());
      host.querySelectorAll('[name="hmFrame"]').forEach(el=>el.onchange=()=>this.recompute());
      document.getElementById("hmChartInterval").onchange=()=>this.draw();
      document.getElementById("hmViewCurrent").onclick=()=>this.focusPanel(-1);
      document.getElementById("hmViewMatch").onclick=()=>this.focusPanel(this.selected);
      document.getElementById("hmResetView").onclick=()=>this.rangeLink?.setRange({from:239.5,to:RELATIVE_GRID.length-0.5});
      document.getElementById("hmRows").onclick=e=>{
        const row=e.target.closest("[data-match]");
        if(row){this.selected=Number(row.dataset.match);this.renderRows();this.renderFeatures();this.updatePanelHeaders();}
      };
      try {
        const saved=JSON.parse(localStorage.getItem("hyperion_historical_matches")||"null");
        if(saved){
          ["hmSymbol","hmMarket","hmDays","hmMode","hmSide","hmCost","hmSeparation","hmFast","hmSlow","hmSignal","hmChartInterval"].forEach(id=>{
            if(saved[id]!==undefined)document.getElementById(id).value=saved[id];
          });
          if(Array.isArray(saved.frames))host.querySelectorAll('[name="hmFrame"]').forEach(el=>el.checked=saved.frames.includes(el.value));
        }
      }catch(_){}
      this.mounted=true;
    }
    settings() {
      const value=id=>document.getElementById(id).value;
      const frames=FRAMES.filter(f=>document.querySelector(`[name="hmFrame"][value="${f.id}"]`).checked);
      const cost=Number(value("hmCost")), separation=Number(value("hmSeparation"));
      const periods=["hmFast","hmSlow","hmSignal"].map(id=>Number(value(id)));
      if(!periods.every(Number.isInteger)||periods[0]<2||periods[1]<=periods[0]||periods[1]>100||periods[2]<2||periods[2]>50)throw Error("MACD: 2 ≤ fast < slow ≤ 100; signal 2–50");
      if(!frames.length) throw Error("Select at least one timeframe");
      if(!["BTCUSDT","ETHUSDT","SOLUSDT","XRPUSDT","BNBUSDT","DOGEUSDT"].includes(value("hmSymbol"))||!["futures","spot"].includes(value("hmMarket"))||![7,30,90].includes(Number(value("hmDays"))))throw Error("Select a supported coin, market and history range");
      if(!Number.isFinite(cost)||cost<0||cost>500||!Number.isFinite(separation)||separation<5||separation>1440) throw Error("Use cost 0–500 bps and separation 5–1440 minutes");
      try {
        const saved=Object.fromEntries(["hmSymbol","hmMarket","hmDays","hmMode","hmSide","hmCost","hmSeparation","hmFast","hmSlow","hmSignal","hmChartInterval"].map(id=>[id,value(id)]));
        saved.frames=frames.map(f=>f.id);localStorage.setItem("hyperion_historical_matches",JSON.stringify(saved));
      }catch(_){}
      return {symbol:value("hmSymbol"),market:value("hmMarket"),days:Number(value("hmDays")),mode:value("hmMode"),side:Number(value("hmSide")),cost,separation,frames,periods};
    }
    clearResult() {
      ["hmQuery","hmSummary","hmRows","hmFeatures","hmChartCaption","hmChartProgress"].forEach(id=>{const node=document.getElementById(id);if(node)node.textContent="";});
      this.disposeGallery();
      this.result=null;
    }
    status(message,error=false) {
      this.error=error?message:"";
      const node=document.getElementById("hmStatus");
      if(node){node.textContent=message;node.classList.toggle("hm-error",error);}
      root.updateMainTabLoading?.("historicalMatches");
    }
    async fetchPage(settings,frame,end,signal) {
      const params=new URLSearchParams({symbol:settings.symbol,interval:frame.id,limit:settings.market==="spot"?"1000":"1500",endTime:String(end)});
      const read=async(url,deadline)=>{
        const controller=new AbortController(),relay=()=>controller.abort();
        signal.addEventListener("abort",relay,{once:true});if(signal.aborted)relay();
        const timer=setTimeout(relay,deadline);
        try{
          const response=await fetch(url,{signal:controller.signal,credentials:"omit"});
          if(!response.ok)throw Error(`Candle request failed (${response.status})`);
          const rows=await response.json();
          if(!Array.isArray(rows)||!rows.length)throw Error("Empty candle response");
          return rows;
        }finally{clearTimeout(timer);signal.removeEventListener("abort",relay);}
      };
      // Same public venue and end time on both paths; no account credentials involved.
      const direct=settings.market==="spot"?"https://api.binance.com/api/v3/klines":"https://fapi.binance.com/fapi/v1/klines";
      try{return await read(`${direct}?${params}`,6000);}
      catch(error){if(signal.aborted)throw error;}
      params.set("market",settings.market);
      return read(`api/klines?${params}`,30000);
    }
    async load() {
      const seq=++this.sequence;
      this.controller?.abort();
      const controller=this.controller=new AbortController();
      this.loading=false;
      let settings;
      try { settings=this.settings(); } catch(e){this.clearResult();this.status(e.message,true);return;}
      this.clearResult();
      this.loading=true;
      const timeout=setTimeout(()=>controller.abort(),180000);
      const asof=Math.floor(Date.now()/300000)*300;
      this.status(`Loading ${settings.symbol} completed candles…`);
      try {
        // End times are fixed completed-bar boundaries, so pages can load independently.
        // A small shared worker pool bounds API concurrency across all timeframes.
        const pageSize=settings.market==="spot"?1000:1500;
        const plans=FRAMES.map(frame=>{
          const close=Math.floor(asof/frame.sec)*frame.sec;
          const since=asof-settings.days*86400-200*frame.sec;
          const pages=Math.ceil((close-since)/(pageSize*frame.sec));
          return {frame,since,close,pages,rows:[]};
        });
        const jobs=plans.flatMap(plan=>Array.from({length:plan.pages},(_,page)=>({plan,end:(plan.close-page*pageSize*plan.frame.sec)*1000-1})));
        let cursor=0,done=0;
        const worker=async()=>{
          while(cursor<jobs.length){
            const {plan,end}=jobs[cursor++];
            let bars;
            for(let attempt=0;attempt<2;attempt++){
              try{bars=parse(await this.fetchPage(settings,plan.frame,end,controller.signal),plan.frame.sec,asof);break;}
              catch(e){if(attempt||controller.signal.aborted)throw e;}
            }
            if(seq!==this.sequence||controller.signal.aborted)throw Error("Search canceled");
            plan.rows.push(...bars);
            this.status(`Loading ${settings.symbol} · ${++done}/${jobs.length} candle pages · 3 minute timeout…`);
          }
        };
        await Promise.all(Array.from({length:Math.min(3,jobs.length)},worker));
        const frames=plans.map(({frame,since,close,rows})=>{
          rows=[...new Map(rows.map(b=>[b.time,b])).values()].sort((a,b)=>a.time-b.time);
          if(!rows.length||rows[0].time>since||rows.at(-1).time+frame.sec!==close)throw Error(`${frame.id} history is incomplete or stale. Retry.`);
          if(rows.some((b,i)=>i&&b.time-rows[i-1].time!==frame.sec))throw Error(`${frame.id} candle gap. Retry.`);
          return [frame.id,rows];
        });
        if(seq!==this.sequence)return;
        this.data=Object.fromEntries(frames);this.market=settings;this.loaded=true;this.loadedAt=Date.now();
        this.recompute();
      } catch(e) { controller.abort();if(seq===this.sequence){this.status(e.name==="AbortError"?"Search timed out or was canceled. Search / refresh to retry.":e.message,true);} }
      finally { clearTimeout(timeout);if(seq===this.sequence){this.loading=false;root.updateMainTabLoading?.("historicalMatches");} }
    }
    recompute() {
      if(!this.data)return;
      try {
        const s=this.settings();
        if(s.symbol!==this.market.symbol||s.market!==this.market.market||s.days!==this.market.days)throw Error("Search / refresh to load the selected market.");
        this.series=Object.fromEntries(FRAMES.map(f=>[f.id,points(this.data[f.id],f,root.multiSpanTab,s.periods)]));
        this.result=search(this.data["5m"],this.series,s.frames,s);this.selected=0;
        this.status(`${s.symbol} · ${s.market} · ${s.days} days · ${this.result.rows.length} separated matches · loaded ${stamp(this.loadedAt/1000)}`);
        document.getElementById("hmQuery").textContent=`MACD ${s.periods.join("/")} · Query completed ${stamp(this.result.asof)} · ${s.frames.map((f,i)=>f.id+" S"+this.result.query[i].state).join(" · ")}`;
        this.renderSummary();this.renderRows();this.renderFeatures();this.draw();
      }catch(e){this.clearResult();this.status(e.message,true);}
    }
    renderFeatures() {
      const frames=this.settings().frames, match=this.result.rows[this.selected];
      const values=match?snapshot(this.series,frames,match.time):null;
      const numbers=p=>p.vector.map(v=>v.toFixed(4)).join(" / ");
      document.getElementById("hmFeatures").innerHTML=`<table><caption>Query vs selected analog · S / H / ΔS / ΔH / Δ²S / Δ²H, all in ATR14 units</caption><thead><tr><th>Timeframe</th><th>Query state · values</th><th>Analog state · values</th></tr></thead><tbody>${frames.map((f,i)=>`<tr><td>${f.id}</td><td>S${this.result.query[i].state} · ${numbers(this.result.query[i])}</td><td>${values?"S"+values[i].state+" · "+numbers(values[i]):"—"}</td></tr>`).join("")}</tbody></table>`;
    }
    renderSummary() {
      const rows=this.result.rows;
      const header=["15m","1h","4h","1d"];
      const columns=HORIZONS.map((_,i)=>{
        const values=rows.map(r=>r.outcomes[i]).filter(Boolean);
        if(!values.length)return "<td>—</td>";
        const sorted=values.map(v=>v.net).sort((a,b)=>a-b);
        const median=(sorted[(sorted.length-1)>>1]+sorted[sorted.length>>1])/2;
        return `<td>n=${values.length} · mean ${signed(values.reduce((s,v)=>s+v.net,0)/values.length)}<br>median ${signed(median)} · wins ${(100*values.filter(v=>v.net>0).length/values.length).toFixed(0)}%<br>min ${signed(sorted[0])} / max ${signed(sorted.at(-1))}</td>`;
      });
      document.getElementById("hmSummary").innerHTML=`<table><caption>Outcomes of the ${rows.length} displayed analogs after modeled cost</caption><thead><tr>${header.map(h=>"<th>"+h+"</th>").join("")}</tr></thead><tbody><tr>${columns.join("")}</tr></tbody></table>`;
    }
    renderRows() {
      document.getElementById("hmRows").innerHTML=`<table><thead><tr><th>Historical close (KST)</th><th>Narrowest matches</th><th>ATR distance ↓</th><th>States, narrow → wide</th><th>15m net</th><th>1h net</th><th>4h net</th><th>1d net</th></tr></thead><tbody>${this.result.rows.map((r,i)=>`<tr data-match="${i}" tabindex="0" class="${i===this.selected?"selected":""}"><td><button data-match="${i}">${stamp(r.time)}</button></td><td>${r.depth}/${this.result.query.length}</td><td>${r.distance.toFixed(3)}</td><td>${r.states.map(s=>"S"+s).join(" · ")}</td>${r.outcomes.map(v=>`<td class="${v?.net>=0?"up":"down"}" title="${v?"Favorable "+signed(v.favorable)+" / adverse "+signed(v.adverse):"Unavailable"}">${signed(v?.net)}</td>`).join("")}</tr>`).join("")||'<tr><td colspan="8">No matches. Try similar shape, fewer timeframes, or a longer search.</td></tr>'}</tbody></table>`;
    }
    disposeGallery() {
      ++this.galleryGeneration;
      this.viewRange=this.rangeLink?.getRange()||this.viewRange;
      this.rangeLink?.dispose();this.crosshairLink?.dispose();
      this.rangeLink=null;this.crosshairLink=null;
      (this.panels||[]).forEach(p=>{p.observer?.disconnect();p.chart.remove();p.macdChart.remove();});
      this.panels=[];this.galleryKey=null;this.rendering=false;
      const host=document.getElementById("hmGallery");if(host)host.replaceChildren();
    }
    focusPanel(index) {
      this.selected=index<0?this.selected:index;
      this.renderRows();this.renderFeatures();this.updatePanelHeaders();
      this.panels?.find(p=>p.index===index)?.host.scrollIntoView({block:"start",behavior:"smooth"});
    }
    updatePanelHeaders() {
      (this.panels||[]).forEach(p=>{
        const row=p.index<0?null:this.result?.rows[p.index];
        p.host.classList.toggle("selected",p.index===this.selected);
        p.title.textContent=p.index<0?`Current setup · ${stamp(p.anchor)}`:`#${p.index+1} · ${stamp(p.anchor)} · ${row.depth}/${this.result.query.length} states · distance ${row.distance.toFixed(3)}`;
        p.detail.textContent=row?`15m ${signed(row.outcomes[0]?.net)} · 1h ${signed(row.outcomes[1]?.net)} · 4h ${signed(row.outcomes[2]?.net)} · 1d ${signed(row.outcomes[3]?.net)} net`:`${this.market.symbol} · completed candles only · future unavailable`;
      });
    }
    draw() {
      if(!this.result||!this.active)return;
      const s=this.settings(),interval=document.getElementById("hmChartInterval").value;
      const key=[this.result.asof,this.market.symbol,this.market.market,interval,s.periods.join('/'),s.side,this.result.rows.map(r=>r.time).join(',')].join('|');
      if(this.galleryKey===key){this.updatePanelHeaders();return;}
      this.disposeGallery();this.galleryKey=key;this.rendering=true;
      const generation=this.galleryGeneration;
      document.getElementById("hmChartCaption").textContent=`${this.market.symbol} · ${interval} · current setup + all ${this.result.rows.length} matches · synchronized elapsed-time scrolling, zoom and crosshair · each price axis scales independently`;
      const task=this.renderGallery(generation,s,interval).catch(e=>{
        if(generation===this.galleryGeneration){this.disposeGallery();this.status(`Chart rendering failed: ${e.message}. Search / refresh to retry.`,true);}
      }).finally(()=>{if(generation===this.galleryGeneration){this.rendering=false;root.updateMainTabLoading?.("historicalMatches");}});
      this.renderPromise=task;
    }
    async renderGallery(generation,s,interval) {
      const all=this.data[interval],sec=FRAMES.find(f=>f.id===interval).sec;
      // Indicators are computed once over full history, then cropped for each analog.
      const macd=root.multiSpanTab.calculateMacd(all,...s.periods);
      const mas=[7,24,60].map(period=>{
        let sum=0;return all.flatMap((b,i)=>{sum+=b.close;if(i>=period)sum-=all[i-period].close;return i>=period-1?[{time:b.time,value:sum/period}]:[];});
      });
      const entries=[{index:-1,anchor:this.result.asof},...this.result.rows.map((r,index)=>({index,anchor:r.time}))];
      const host=document.getElementById("hmGallery"),progress=document.getElementById("hmChartProgress");
      const charts=[],crosshairs=[];
      for(const entry of entries){
        if(generation!==this.galleryGeneration)return;
        const card=document.createElement("article");card.className="hm-panel";card.dataset.panel=entry.index;
        card.innerHTML=`<header><strong></strong><div class="hm-note"></div></header><div class="hm-panel-price"><span class="hm-zero" aria-hidden="true"></span></div><div class="hm-panel-macd"><span class="hm-zero" aria-hidden="true"></span></div><div class="hm-panel-hover hm-note">Hover: elapsed time from setup · actual dates in KST</div>`;
        host.appendChild(card);
        const ph=card.querySelector('.hm-panel-price'),mh=card.querySelector('.hm-panel-macd');
        const options={width:ph.clientWidth,height:240,rightPriceScale:{minimumWidth:90},timeScale:{timeVisible:true,secondsVisible:false,tickMarkFormatter:relativeLabel,minBarSpacing:0.5,rightOffset:0,lockVisibleTimeRangeOnResize:true},localization:{timeFormatter:relativeLabel},layout:{background:{type:"solid",color:"#f8fafc"},textColor:"#334155"}};
        const chart=LightweightCharts.createChart(ph,options),macdChart=LightweightCharts.createChart(mh,{...options,height:140});
        const price=chart.addCandlestickSeries();
        const maSeries=mas.map((_,i)=>chart.addLineSeries({color:["#d97706","#7c3aed","#0891b2"][i],lineWidth:1,priceLineVisible:false,lastValueVisible:false}));
        const hist=macdChart.addHistogramSeries({priceLineVisible:false});
        const macdLine=macdChart.addLineSeries({color:"#0284c7",lineWidth:1,priceLineVisible:false});
        const signalLine=macdChart.addLineSeries({color:"#d97706",lineWidth:1,priceLineVisible:false});
        // Every pane has the exact same timeline. Missing/forming/future quotes stay whitespace.
        const aligned=relativeSeries(all,entry.anchor,this.result.asof,sec);
        price.setData(aligned);
        maSeries.forEach((series,i)=>series.setData(relativeSeries(mas[i],entry.anchor,this.result.asof,sec)));
        const hs=relativeSeries(macd.histogram,entry.anchor,this.result.asof,sec);
        hist.setData(hs);macdLine.setData(relativeSeries(macd.macd,entry.anchor,this.result.asof,sec));signalLine.setData(relativeSeries(macd.signal,entry.anchor,this.result.asof,sec));
        const candle=aligned.find(p=>p.close!==undefined&&p.time<=RELATIVE_ZERO&&p.time+sec>RELATIVE_ZERO);
        if(entry.index>=0&&candle)price.setMarkers([{time:candle.time,position:s.side>0?"belowBar":"aboveBar",color:"#0284c7",shape:s.side>0?"arrowUp":"arrowDown",text:"Setup bar"}]);
        const panel={...entry,host:card,title:card.querySelector('strong'),detail:card.querySelector('header div'),chart,macdChart,price,maSeries,hist,macdLine,signalLine};
        this.panels.push(panel);charts.push(chart,macdChart);
        const prices=new Map(aligned.filter(p=>p.close!==undefined).map(p=>[p.time,p.close]));
        const histValues=new Map(hs.filter(p=>p.value!==undefined).map(p=>[p.time,p.value]));
        crosshairs.push({chart,series:price,valueAtTime:t=>prices.get(t)},{chart:macdChart,series:hist,valueAtTime:t=>histValues.get(t)});
        const hover=param=>{
          if(!param.time){card.querySelector('.hm-panel-hover').textContent="Hover: elapsed time from setup · actual dates in KST";return;}
          const offset=param.time-RELATIVE_ZERO;
          card.querySelector('.hm-panel-hover').textContent=`${relativeLabel(param.time)} · ${stamp(entry.anchor+offset)} · ${prices.has(param.time)?"price "+prices.get(param.time).toLocaleString("en-US",{maximumFractionDigits:8}):"no completed quote"}`;
        };
        chart.subscribeCrosshairMove(hover);macdChart.subscribeCrosshairMove(hover);
        const zero=(c,h)=>{
          const x=c.timeScale().timeToCoordinate(RELATIVE_ZERO),line=h.querySelector('.hm-zero');
          line.style.display=x!=null&&x>=0&&x<=h.clientWidth?'block':'none';if(x!=null)line.style.left=`${x}px`;
        };
        chart.timeScale().subscribeVisibleLogicalRangeChange(()=>zero(chart,ph));
        macdChart.timeScale().subscribeVisibleLogicalRangeChange(()=>zero(macdChart,mh));
        panel.observer=new ResizeObserver(()=>{
          if(generation===this.galleryGeneration&&ph.clientWidth){chart.applyOptions({width:ph.clientWidth});macdChart.applyOptions({width:mh.clientWidth});zero(chart,ph);zero(macdChart,mh);}
        });panel.observer.observe(ph);
        progress.textContent=`Rendering ${this.panels.length}/${entries.length} chart pairs…`;
        if(this.panels.length%4===0)await new Promise(resolve=>requestAnimationFrame(resolve));
      }
      if(generation!==this.galleryGeneration)return;
      this.rangeLink=root.StrategyExecutionChartController.linkTimeScales(charts,{hasLeftScale:false,rightWidth:90},callback=>requestAnimationFrame(()=>{if(generation===this.galleryGeneration)callback();}));
      this.crosshairLink=root.StrategyExecutionChartController.linkCrosshairs(crosshairs);
      const range=this.viewRange||{from:240-0.5,to:RELATIVE_GRID.length-0.5};
      this.rangeLink.setRange(range);
      this.updatePanelHeaders();
      progress.textContent=`All ${entries.length} chart pairs shown · price + MA7 / MA24 / MA60 · MACD blue / signal amber / histogram green-red`;
    }
    onTabActivated() { this.active=true;this.mount();if(!this.loading&&(!this.loaded||this.data?.["5m"]?.at(-1)?.time+300<Math.floor(Date.now()/300000)*300))this.load();else {this.draw();root.updateMainTabLoading?.("historicalMatches");} }
    onTabDeactivated() { this.active=false;if(this.rendering)this.disposeGallery();if(this.loading){++this.sequence;this.controller?.abort();this.loading=false;this.status("Search interrupted. Search / refresh to retry.",true);} }
  }
  const instance=new MatchesTab();
  Object.assign(instance,{FRAMES,parse,points,snapshot,compare,outcomes,search,classify,relativeSeries,relativeLabel,RELATIVE_ZERO,RELATIVE_GRID});
  return instance;
});
