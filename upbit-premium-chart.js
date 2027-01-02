/* Per-market Upbit two-way premiums. Time is the scanner timestamp, including gaps. */
(function (root) {
  "use strict";
  const BLUE = "#245bce", TEAL = "#008477", GOLD = "#bb650b";
  const BUY = "#be3158", BUY_SPOT = "#995311";
  const GAP = 65000;
  const windows = [[15,"15m"],[60,"1h"],[360,"6h"],[1440,"24h"]];
  const fmt = v => Number.isFinite(v) ? (v > 0 ? "+" : "") + v.toFixed(3) + "%" : "—";
  const esc = s => String(s).replaceAll("&","&amp;").replaceAll("<","&lt;").replaceAll(">","&gt;").replaceAll('"',"&quot;");
  const kst = t => new Date(t + 32400000).toISOString().slice(5,19).replace("T"," ");
  const sourceName = s => ({
    LIGHTER_BOOK:"Lighter perpetual", BINANCE_FUT_BOOK:"Binance perpetual", "LIGHTER_0BP (BN fut proxy)":"Binance perpetual · Lighter proxy",
    LIGHTER_SPOT_PROXY:"Binance spot · Lighter proxy", SPOT_ONLY:"Binance spot only"
  })[s] || "No current quote";

  function prepare(points, buys = []) {
    // Keep historical sell indices intact. Missing buy scans have no synthetic spread.
    const window = [];
    return points.map((p,i) => {
      const prev = points[i-1];
      if (!prev || prev[3] !== p[3] || p[0]-prev[0] > GAP || p[1] == null) window.length = 0;
      if (Number.isFinite(p[1])) window.push(p[1]);
      if (window.length > 7) window.shift();
      return [...p, window.length === 7 ? window.reduce((x,y)=>x+y,0)/7 : null,
        buys[i]?.[0] ?? null, buys[i]?.[1] ?? null];
    });
  }

  function line(points, column, x, y, color, width, dotted=false) {
    let path = "", dots = "", length = 0, last;
    function end() {
      if (length === 1) dots += `<circle cx="${x(last[0])}" cy="${y(last[column])}" r="${width+0.6}" fill="${color}"/>`;
      length = 0;
    }
    for (const p of points) {
      if (!Number.isFinite(p[column])) { end(); continue; }
      if (length && (p[0]-last[0] > GAP || (![2,7].includes(column) && p[3] !== last[3]))) end();
      path += (length ? "L" : "M") + x(p[0]).toFixed(2) + "," + y(p[column]).toFixed(2);
      last = p;
      length++;
    }
    end();
    return path ? `<path data-series="${column}" d="${path}" fill="none" stroke="${color}" stroke-linejoin="round" stroke-width="${width}" ${dotted ? 'stroke-dasharray="4 3"' : ""}/>${dots}` : "";
  }

  function miniature(m, times) {
    const vs = m.preview.filter(Number.isFinite);
    if (!vs.length) return "<span>—</span>";
    const lo = Math.min(...vs), hi = Math.max(...vs);
    const x = t => 2 + 86*(t-times[0])/Math.max(1,times.at(-1)-times[0]);
    const y = v => hi === lo ? 12 : 21-18*(v-lo)/(hi-lo);
    const data = times.map((t,i)=>[t,m.preview[i]]);
    return `<svg aria-hidden="true" width="90" height="24" viewBox="0 0 90 24">${line(data,1,x,y,m.carry == null ? TEAL : BLUE,1.3)}</svg>`;
  }

  const css = `
    #korean-premium {font-variant-numeric:tabular-nums;scroll-margin-top:64px}
    #korean-premium .kp-shell {display:grid;grid-template-columns:268px minmax(0,1fr);gap:15px;margin-top:10px}
    #korean-premium .kp-side {border:1px solid #e2e8f0;border-radius:8px;overflow:hidden;min-width:0}
    #korean-premium .kp-head,#korean-premium .kp-tools {display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
    #korean-premium .kp-head {padding:6px 8px;background:#f8fafc;font-size:11px;color:#475569}
    #korean-premium input[type=search] {padding:6px 8px;margin:0;width:130px;min-width:0;background:white;color:#0f172a;border:1px solid #cbd5e1;border-radius:5px;font:inherit;font-size:12px}
    #korean-premium .kp-list {height:320px;overflow-y:auto;overscroll-behavior:contain}
    #korean-premium .kp-coin {display:grid;grid-template-columns:minmax(0,1fr) 90px 70px;align-items:center;gap:4px;padding:5px 8px;width:100%;min-width:0;height:36px;cursor:pointer;background:#fff;border:0;border-radius:0;border-bottom:1px solid #f1f5f9;color:#0f172a;font:inherit;font-size:12px;text-align:left}
    #korean-premium .kp-coin strong {overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
    #korean-premium .kp-coin:hover {background:#f8fafc}
    #korean-premium .kp-coin[aria-pressed=true] {background:#eff6ff;box-shadow:inset 3px 0 #245bce}
    #korean-premium .kp-coin span {text-align:right}
    #korean-premium .kp-main {min-width:0}
    #korean-premium .kp-main b {font-size:17px}
    #korean-premium .kp-stat {line-height:1.6;font-size:12px;color:#475569}
    #korean-premium .kp-plot {margin-top:4px;cursor:crosshair;touch-action:pan-y;height:276px;position:relative;user-select:none}
    #korean-premium .kp-plot svg {display:block;width:100%;height:100%;overflow:visible}
    #korean-premium .kp-read {display:flex;align-items:center;gap:5px 15px;flex-wrap:wrap;min-height:23px;font-size:12px;font-weight:600}
    #korean-premium .kp-note {margin-top:8px;line-height:1.55;font-size:11.5px;color:#64748b}
    #korean-premium .kp-empty {text-align:center;padding:30px 10px;color:#64748b}
    .uab button.kp-link {font:inherit;font-weight:700;color:#245bce;cursor:pointer;background:none;min-width:0;width:auto;margin:0;padding:0;border:0;border-bottom:1px dotted #93b2eb;border-radius:0}
    @media(max-width:780px) {
      #korean-premium .kp-shell {grid-template-columns:minmax(0,1fr);gap:9px}
      #korean-premium .kp-list {height:112px}
      #korean-premium .kp-plot {height:232px}
    }
  `;

  class PremiumChart {
    constructor(host) {
      this.host = host;
      this.symbol = "";
      this.minutes = 60;
      try {
        this.symbol = localStorage.getItem("kimchi.premium.coin") || "";
        const duration = Number(localStorage.getItem("kimchi.premium.minutes"));
        if (windows.some(([v])=>v===duration)) this.minutes = duration;
      } catch (_) {}
      host.innerHTML = `<style>${css}</style>
        <h3><span>Korean premium · Upbit</span><span class="uab-sub" data-kp="status" role="status">Loading premium history…</span></h3>
        <div class="kp-shell">
          <div class="kp-side">
            <div class="kp-head"><input type="search" aria-label="Find a coin" placeholder="Find a coin" autocomplete="off"><span data-kp="count">Markets</span></div>
            <div class="kp-list"></div>
          </div>
          <div class="kp-main">
            <div class="kp-tools"><b data-kp="selection">—</b><div class="uab-presets">
              ${windows.map(([n,l])=>`<button type="button" class="uab-btn" data-min="${n}">${l}</button>`).join("")}
              <button type="button" class="uab-btn" data-kp="reset" title="Return to the latest scan">Latest</button>
            </div></div>
            <div class="kp-stat"></div><div class="kp-plot"></div><div class="kp-read"></div>
          </div>
        </div>
        <div class="kp-note">$1,000 Upbit reference quotes before fees, converted at the KRW/USDT midpoint. Buy uses the Upbit ask VWAP against the hedge or spot bid. Sell uses the bid VWAP against the ask. Missing buys stay blank. Portfolio fills use actual sizes. Orange dots mark new spikes. MA7 uses seven consecutive hedge sell quotes. Mini charts show up to 30 scans. Drag to pan, scroll to zoom, or double-click to reset.</div>`;
      this.q = s=>host.querySelector(s);
      this.list = this.q(".kp-list");
      this.plot = this.q(".kp-plot");
      this.input = this.q("input");
      this.input.oninput = ()=>this.renderMarkets(true);
      this.input.onkeydown = e=>{
        if (e.key === "Enter") this.list.querySelector("button")?.click();
      };
      host.addEventListener("click",e=>{
        const b = e.target.closest("button");
        if (!b) return;
        if (b.dataset.coin) this.choose(b.dataset.coin);
        else if (b.dataset.min) this.choose(this.symbol, Number(b.dataset.min));
        else if (b.dataset.kp === "reset") this.reset();
        else if (b.dataset.kp === "retry") this.load();
      });
      this.plot.ondblclick = ()=>this.reset();
      this.plot.onpointerleave = ()=>{if (!this.drag) this.inspect(null);};
      this.plot.onpointerdown = e=>{
        if (!this.geometry || e.button !== 0) return;
        const {from,span,w}=this.geometry;
        this.drag = {startX:e.clientX, from, span, w};
        this.plot.setPointerCapture(e.pointerId);
        this.inspect(e.clientX);
      };
      this.plot.onpointerup = this.plot.onpointercancel = ()=>{this.drag=null;};
      this.plot.onpointermove = e=>{
        const d = this.drag;
        if (d) this.range(d.from-(e.clientX-d.startX)*d.span/d.w, d.span);
        this.inspect(e.clientX);
      };
      this.plot.addEventListener("wheel",e=>{
        const g=this.geometry;
        if (!g || e.ctrlKey || this.points.length < 4) return;
        e.preventDefault();
        const f=Math.min(1,Math.max(0,(e.clientX-this.plot.getBoundingClientRect().left)/g.w));
        const span=g.span*(e.deltaY>0?1.25:0.8);
        this.range(g.from+(g.span-span)*f,span);
        this.inspect(e.clientX);
      }, {passive:false});
      this.observer = new ResizeObserver(()=>this.draw());
      this.observer.observe(this.plot);
      this.buttons();
    }
    buttons() {
      for (const b of this.host.querySelectorAll("[data-min]")) {
        b.classList.toggle("active", Number(b.dataset.min)===this.minutes);
        b.setAttribute("aria-pressed",String(Number(b.dataset.min)===this.minutes));
      }
    }
    choose(symbol, minutes=this.minutes) {
      this.symbol = symbol;
      this.minutes = minutes;
      this.bounds = null;
      this.drag = null;
      this.buttons();
      try {
        localStorage.setItem("kimchi.premium.coin",symbol);
        localStorage.setItem("kimchi.premium.minutes",String(minutes));
      } catch (_) {}
      if (!this.points || this.preview || this.data?.symbol!==symbol || this.loadedMinutes!==minutes) {
        // Draw the already received mini-chart samples while the full history is in flight.
        // They contain a single series and no spike flags or historical source metadata.
        const market=this.data?.markets.find(m=>m.symbol===symbol);
        this.preview=Boolean(market && market.preview.some(Number.isFinite));
        this.points = this.preview ? market.preview.map((v,i)=>[
          this.data.preview_ms[i],market.carry==null?null:v,market.carry==null?v:null,null,false,null
        ]) : null;
        this.geometry = null;
        this.cursor=null;
        this.q('[data-kp=selection]').textContent = symbol;
        this.q(".kp-stat").textContent = "";
        this.q(".kp-read").textContent = "";
        this.plot.innerHTML = '<div class="kp-empty">Loading quotes…</div>';
        this.renderMarkets();
        if (this.preview) this.draw();
        this.load();
      } else this.draw();
    }
    start() {
      this.stop();
      this.load();
      this.timer = setInterval(()=>{if (!this.controller) this.load();},20000);
    }
    stop() {
      clearInterval(this.timer);
      this.controller?.abort();
      this.controller = null;
    }
    async load() {
      this.controller?.abort();
      const ctrl = this.controller = new AbortController();
      const timer=setTimeout(()=>ctrl.abort(),15000);
      try {
        const p = new URLSearchParams({minutes:this.minutes,symbol:this.symbol});
        const response = await fetch("api/upbit/open-wallet-arb/premiums?"+p,{signal:ctrl.signal,cache:"no-store"});
        if (!response.ok) throw Error("Premium history HTTP "+response.status);
        const body=await response.json();
        if (this.controller!==ctrl) return;
        if (!body.ok) throw Error(body.error);
        const same = this.points && !this.preview && body.last_scan_ms===this.data?.last_scan_ms && this.loadedMinutes===this.minutes && body.symbol===this.symbol;
        this.preview=false;
        this.symbol = body.symbol;
        this.loadedMinutes = this.minutes;
        this.data = body;
        const age = Date.now()-body.last_scan_ms;
        const warning=body.warning || (age>GAP || age < -10000 ? "Stale scan" : "");
        this.status(warning,body.last_scan_ms);
        if (!same) {
          this.points=prepare(body.points, body.buys);
          this.renderMarkets();
          this.draw();
        }
      } catch (err) {
        if (this.controller!==ctrl) return;
        this.status(ctrl.signal.aborted?"Premium request timed out":err.message,this.points && this.data?.last_scan_ms);
        if (!this.points) this.plot.innerHTML='<div class="kp-empty">Premium history unavailable</div>';
      } finally {
        clearTimeout(timer);
        if (this.controller===ctrl) this.controller=null;
      }
    }
    status(warning, timestamp) {
      const node = this.q("[data-kp=status]");
      node.className=warning?"uab-stale":"uab-sub";
      node.innerHTML = [warning?esc(warning):"",timestamp?"Last scan "+kst(timestamp)+" KST":"",
        warning?'<button type="button" class="uab-btn" data-kp="retry">Retry</button>':""].filter(Boolean).join(" · ");
    }
    renderMarkets(reset=false) {
      if (!this.data) return;
      const query=this.input.value.trim().toUpperCase();
      const rows=this.data.markets.filter(m=>m.symbol.includes(query));
      rows.sort((a,b)=>Number(b.symbol===query)-Number(a.symbol===query));
      this.q("[data-kp=count]").textContent=rows.length+(rows.length===1?" coin":" coins");
      const top = reset?0:this.list.scrollTop;
      this.list.innerHTML=rows.map(m=>{
        const v=m.carry??m.spot;
        return `<button type="button" class="kp-coin" data-coin="${esc(m.symbol)}" aria-pressed="${m.symbol===this.symbol}" title="${esc(m.symbol)} · ${sourceName(m.source)}">
          <strong>${esc(m.symbol)}</strong>${miniature(m,this.data.preview_ms)}
          <span style="color:${v==null?"#64748b":m.carry==null?TEAL:BLUE}">${fmt(v)}</span></button>`;
      }).join("") || '<div class="kp-empty">No matching markets</div>';
      this.list.scrollTop=top;
    }
    reset() {
      this.bounds=null;
      this.draw();
    }
    range(from,span) {
      const first=this.firstTime(), end=this.points.at(-1)[0];
      span=Math.min(end-first, Math.max(60000,span));
      from=Math.min(end-span, Math.max(first,from));
      this.bounds = span>=end-first ? null : [from,span];
      this.draw();
    }
    firstTime() {
      return this.points.find(p=>p[1]!=null || p[2]!=null)?.[0] ?? this.points[0][0];
    }
    draw() {
      if (!this.points || !this.plot.clientWidth) return;
      const total=this.points.length, last=this.points.at(-1);
      this.geometry=null;
      this.q('[data-kp=selection]').textContent=this.symbol+(last?.[1]!=null?" · Hedge":" · Spot")+
        " · Buy "+fmt(last?.[1]!=null?last?.[6]:last?.[7])+" · Sell "+fmt(last?.[1]??last?.[2]);
      this.q(".kp-read").textContent="";
      this.q(".kp-stat").textContent="";
      if (!total || !this.points.some(p=>p[1]!=null || p[2]!=null)) {
        this.plot.innerHTML='<div class="kp-empty">No verified quotes for this coin in the selected period.</div>';
        return;
      }
      const first=this.firstTime();
      const span=Math.max(20000,Math.min(this.bounds?.[1]??Infinity,last[0]-first));
      const from=Math.max(first,Math.min(this.bounds?.[0]??first,last[0]-span));
      const visible=this.points.filter(p=>p[0]>=from && p[0]<=from+span);
      const width=this.plot.clientWidth, height=this.plot.clientHeight;
      const w=width-80, h=height-48;
      if (w<60) return;
      const all=visible.flatMap(p=>[p[1],p[2],p[5],p[6],p[7]]).filter(Number.isFinite);
      const spikes=visible.filter(p=>p[4] && p[1]!=null);
      const cutoff=this.data.spike_pct;
      const hedge=visible.map(p=>p[1]).filter(Number.isFinite);
      const values=hedge.length?hedge:visible.map(p=>p[2]).filter(Number.isFinite);
      const source=sourceName(last[3]);
      const stats=values.length?`Low ${fmt(Math.min(...values))} · High ${fmt(Math.max(...values))}`:"No quotes";
      this.q(".kp-stat").textContent=this.preview ? "Recent scans only · Waiting for full history and spike markers…" :
        `${source} · Visible ${hedge.length?"hedge":"spot"} sells · ${stats} · ${values.length} samples · ${spikes.length} spike starts ≥ ${cutoff.toFixed(2)}%`;
      if (!all.length) {
        this.plot.innerHTML='<div class="kp-empty">No scans in this window. Select Latest to return.</div>';
        return;
      }
      const min=Math.min(...all), max=Math.max(...all);
      const padding=Math.max((max-min)*0.13,0.006);
      const lo=min-padding, hi=max+padding;
      const x=t=>5+w*(t-from)/span;
      const y=v=>14+h*(hi-v)/(hi-lo);
      const text=(l,t,s,anchor="start",color="#64748b")=>`<text x="${l}" y="${t}" text-anchor="${anchor}" font-size="11" fill="${color}">${esc(s)}</text>`;
      const guide=(v,color,dash)=>`<line x1="5" y1="${y(v)}" x2="${w+5}" y2="${y(v)}" stroke="${color}" stroke-dasharray="${dash}"/>`;
      let grid="";
      for(let i=0;i<=4;i++){
        const v=lo+(hi-lo)*i/4;
        grid+=guide(v,"#e2e8f0","none")+text(width-1,y(v)+4,fmt(v),"end");
      }
      const ticks=Math.max(1,Math.floor(w/135));
      for(let i=0;i<=ticks;i++){
        const t=from+span*i/ticks, label=kst(t);
        grid+=text(x(t),height-10,span>3600000?label.slice(0,11):label.slice(6),i===0?"start":i===ticks?"end":"middle");
      }
      if (lo<0 && hi>0) grid+=guide(0,"#94a3b8","3 3");
      if (hedge.length && lo<cutoff && hi>cutoff) grid+=guide(cutoff,GOLD,"5 4");
      const markers=spikes.map(p=>`<circle data-spike="${p[0]}" cx="${x(p[0])}" cy="${y(p[1])}" r="3.8" fill="${GOLD}" stroke="#fff" stroke-width="1"/>`).join("");
      this.plot.innerHTML=`<svg role="img" aria-label="${esc(this.symbol)} Korean premium in percent, KST" viewBox="0 0 ${width} ${height}">
        ${grid}
        ${line(visible,2,x,y,TEAL,1.35)}
        ${line(visible,1,x,y,BLUE,1.6)}
        ${line(visible,7,x,y,BUY_SPOT,1.15,true)}
        ${line(visible,6,x,y,BUY,1.5)}
        ${line(visible,5,x,y,"#8754c1",1.25,true)}
        ${markers}
        <g data-kp="cursor" pointer-events="none"></g>
      </svg>`;
      this.geometry={from,span,w,h,x,y,visible};
      this.inspect(this.cursor??null);
    }
    inspect(clientX) {
      this.cursor=clientX;
      const g=this.geometry;
      if (!g) return;
      const cursor=this.q("[data-kp=cursor]");
      let p=g.visible.at(-1);
      cursor.innerHTML="";
      if (clientX!=null) {
        const t=g.from+(clientX-this.plot.getBoundingClientRect().left-5)*g.span/g.w;
        p=g.visible.reduce((a,b)=>Math.abs(a[0]-t)<=Math.abs(b[0]-t)?a:b);
        const l=g.x(p[0]);
        cursor.innerHTML=`<line x1="${l}" y1="10" x2="${l}" y2="${g.h+14}" stroke="#64748b" stroke-dasharray="3 3"/>`+
          [[2,TEAL],[1,BLUE],[7,BUY_SPOT],[6,BUY]].map(([j,c])=>p[j]==null?"":`<circle cx="${l}" cy="${g.y(p[j])}" r="3.2" fill="${c}" stroke="white"/>`).join("");
      }
      this.q(".kp-read").innerHTML=`<span>${kst(p[0])} KST</span>
        <span style="color:${BUY}">Buy · Hedge ${fmt(p[6])}</span><span style="color:${BLUE}">Sell · Hedge ${fmt(p[1])}</span>
        <span style="color:${BUY_SPOT}">Buy · Spot ${fmt(p[7])}</span><span style="color:${TEAL}">Sell · Spot ${fmt(p[2])}</span>
        <span style="color:#8754c1">Sell MA7 ${fmt(p[5])}</span>
        ${p[4]?'<span style="color:#bb650b">● Spike start</span>':""}
        ${clientX==null||this.preview?"":"<span>"+esc(sourceName(p[3]))+"</span>"}`;
    }
  }
  if (typeof module === "object" && module.exports) module.exports={PremiumChart, prepare, line, miniature, fmt};
  root.UpbitPremiumChart=PremiumChart;
})(globalThis);
