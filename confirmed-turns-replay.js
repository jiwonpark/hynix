"use strict";

const $ = id => document.getElementById(id);
const fmt = (n, digits = 2) => n.toLocaleString("en-US", {minimumFractionDigits:digits, maximumFractionDigits:digits});
const kst = seconds => new Date((seconds + 9 * 3600) * 1000).toISOString().slice(0,16).replace("T"," ");
const colors = ["#f2bd54", "#92a8ff", "#d38cef"];
const spans = [7, 24, 60];
const strategy = isHold ? "hold" : "confirmed-turns";
const otherReplay = isHold ? "confirmed-turns-replay.html" : "hold-replay.html";
const params = new URLSearchParams(location.search);
const year = ["2023","2024","2025","2026"].includes(params.get("year")) ? params.get("year") : "2026";
const requestedCoin = params.get("coin");
const dateLabel = new Intl.DateTimeFormat("en-GB", {day:"numeric",month:"short",year:"numeric",timeZone:"Asia/Seoul"});
const query = (period, symbol) => "?year=" + period + "&coin=" + encodeURIComponent(symbol);

function updateLinks(symbol) {
  $("compare").href = otherReplay + query(year, symbol);
  for (const link of document.querySelectorAll("#years a")) {
    link.href = query(link.textContent, symbol);
  }
}

function showYears(periods) {
  for (const [label, p] of Object.entries(periods)) {
    const row = $("years").insertRow();
    const link = document.createElement("a");
    link.textContent = label;
    if (label === year) {
      row.className = "active";
      link.setAttribute("aria-current","page");
    }
    row.insertCell().append(link);
    const net = 100 * (p.stop / p.initial - 1);
    const dates = dateLabel.format(p.start * 60000) + " – " + dateLabel.format(p.end * 60000);
    for (const text of [(net > 0 ? "+" : "") + fmt(net) + "%",fmt(p.drawdown) + "%",dates,
      fmt(p.initial),fmt(p.stop),fmt(p.signals,0),fmt(p.fills,0),fmt(p.opened,0),fmt(p.closed,0),
      p.closed ? fmt(100*p.wins/p.closed) + "%" : "—"]) row.insertCell().textContent = text;
    row.cells[1].className = net >= 0 ? "up" : "down";
    row.cells[2].className = "down";
  }
  const p = periods[year];
  $("period").textContent = year + " replay · " + (p.end-p.start)/1440 + " days · " +
    kst(p.start*60) + " – " + kst(p.end*60) + " KST";
  $("basis").textContent = year === "2024" ? "Opening equity carries over from 2023." :
    year === "2023" ? "The closing balance continues into 2024." : "Independent test starting with 1,000 USDT.";
  if (isHold && (year === "2023" || year === "2024")) {
    $("basis").textContent += " One BTC position spans New Year. Its P&L is split at the boundary mark without an extra fill.";
  }
  updateLinks(requestedCoin || "ETH");
  document.querySelector(".annual").hidden = false;
}

function render(data, monthly) {
  const coin = $("coin");
  for (const name of Object.keys(data.coins)) coin.add(new Option(name, name));
  coin.value = Object.hasOwn(data.coins, requestedCoin) ? requestedCoin : "ETH";
  const chart = LightweightCharts.createChart($("chart"), {
    autoSize:true,
    layout:{background:{color:"#0b1521"}, textColor:"#9fb4c9"},
    grid:{vertLines:{color:"#192738"}, horzLines:{color:"#192738"}},
    localization:{timeFormatter:kst},
    timeScale:{timeVisible:true, secondsVisible:false, minBarSpacing:.01, fixLeftEdge:true, fixRightEdge:true,
      lockVisibleTimeRangeOnResize:isHold,
      tickMarkFormatter:(time, type) => type === 0 ? kst(time).slice(0,4) : type >= 3 ? kst(time).slice(11) : kst(time).slice(5,10)},
    rightPriceScale:{scaleMargins:{top:.07,bottom:.32}},
    leftPriceScale:{visible:true,scaleMargins:{top:.78,bottom:.04}}
  });
  const price = chart.addCandlestickSeries({
    upColor:"#28c6a1", downColor:"#f36d81", wickUpColor:"#28c6a1", wickDownColor:"#f36d81",
    borderVisible:false, priceLineVisible:false
  });
  const averages = colors.map(color => chart.addLineSeries({color,lineWidth:1,priceLineVisible:false,lastValueVisible:false,crosshairMarkerVisible:false}));
  const equity = chart.addAreaSeries({priceScaleId:"left", lineColor:"#4ca8fa",lineWidth:1,
    topColor:"rgba(76,168,250,.36)",bottomColor:"rgba(76,168,250,.02)", priceLineVisible:false});
  const scale = chart.timeScale();
  const timestamp = offset => data.start * 60 + offset * 300;
  const at = index => timestamp(data.first + 12 * index);
  // The 2023 end mark coincides with its last bar. Other periods include a partial final hour.
  const marks = data.equity.map((value,i) => ({
    time:i === 0 ? timestamp(0) : i === data.equity.length-1 ? data.end * 60 : at(i-1), value
  }));
  equity.setData(marks);

  let asset, precision, selected, latest, overlay;
  // Draw in series coordinates, including fractional hours for the simulated fills.
  // The chart repaints primitives on both horizontal and vertical scale changes.
  function draw(ctx) {
    if (!asset) return;
    // Lightweight Charts v4 only accepts integer indices. Interpolate
    // between real points, including the two partial endpoint intervals.
    const lastBar = asset.bars.length;
    const lastTick = data.first + (lastBar-1)*12;
    const x = tick => {
      const index = tick < data.first ? tick / data.first :
        tick > lastTick ? lastBar + (tick-lastTick) / ((data.end-data.start)/5-lastTick) :
        1 + (tick-data.first)/12;
      const lower = Math.floor(index);
      const left = scale.logicalToCoordinate(lower);
      if (index === lower) return left;
      const right = scale.logicalToCoordinate(lower+1);
      return left + (right-left) * (index-lower);
    };
    const y = value => price.priceToCoordinate(value);
    const range = scale.getVisibleLogicalRange();
    if (!range) return;
    const first = data.first + (range.from - 2) * 12, last = data.first + range.to * 12;
    if ($("triangles").checked) asset.trades.forEach((t, i) => {
      if (t[0] > last || t[1] < first) return;
      const left = x(t[0]), right = x(t[1]), start = y(t[12]), end = y(t[13]);
      const color = t[8] >= 0 ? "#20d4a4" : "#ff516a";
      ctx.fillStyle = color + (selected === i ? "65" : "31");
      ctx.beginPath();
      ctx.moveTo(left,start);
      ctx.lineTo(right,start);
      ctx.lineTo(right,end);
      ctx.fill();
      ctx.strokeStyle = color + "bb";
      ctx.lineWidth = selected === i ? 1.7 : .8;
      ctx.beginPath();
      ctx.moveTo(left,start);
      ctx.lineTo(right,end);
      ctx.stroke();
    });
    if ($("calls").checked) for (const [tick,side,kind] of asset.entry_signals) {
      if (tick < first || tick > last) continue;
      const bar = asset.bars[(tick - data.first) / 12];
      const mid = x(tick), tip = y(bar[side > 0 ? 2 : 1]) + side * 4;
      ctx.fillStyle = ctx.strokeStyle = side > 0 ? "#64dec1" : "#ff858e";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(mid,tip);
      ctx.lineTo(mid-3.5,tip+side*6);
      ctx.lineTo(mid+3.5,tip+side*6);
      ctx.closePath();
      if (kind === "secondary") ctx.stroke();
      else ctx.fill();
    }
  }
  let refreshOverlay;
  const view = {renderer:() => ({draw:target => target.useMediaCoordinateSpace(({context}) => draw(context))})};
  price.attachPrimitive({
    attached:({requestUpdate}) => { refreshOverlay = requestUpdate; },
    paneViews:() => [view]
  });
  for (const id of ["triangles","calls"]) $(id).onchange = () => refreshOverlay();
  $("averages").onchange = () => {
    averages.forEach(line => line.applyOptions({visible:$("averages").checked}));
    quote(visibleBar());
  };

  // Index zero is the opening account mark. A selected month can end well
  // before the last candle in the archive, including after the cursor leaves.
  function visibleBar(range=scale.getVisibleLogicalRange()) {
    if (!isHold || !range || !asset) return latest;
    const index = Math.max(1,Math.min(asset.bars.length,Math.floor(range.to+1e-6)));
    return price.dataByIndex(index) || latest;
  }

  function quote(bar) {
    if (!bar) return;
    const index = Math.round((bar.time - at(0)) / 3600);
    const cells = [coin.value, kst(bar.time) + " KST", ...["open","high","low","close"].map(k => k[0].toUpperCase()+" "+fmt(bar[k], precision))];
    if ($("averages").checked) averages.forEach((line,i) => {
      const point = line.dataByIndex(index+1);
      if (point) cells.push('<span style="color:'+colors[i]+'">MA'+spans[i]+' '+fmt(point.value,precision)+'</span>');
    });
    cells.push("Equity at close " + fmt(data.equity[index+1]));
    if (overlay && $("risk").checked) cells.push('<span class="down">DD ' + fmt(overlay.risk[index]) + '%</span>');
    $("quote").innerHTML = cells.join(" &nbsp; ");
  }
  chart.subscribeCrosshairMove(event => quote(event.seriesData.get(price) || visibleBar()));

  function setDays(days) {
    const end = data.equity.length-1;
    scale.setVisibleLogicalRange({from:days === "all" ? 0 : Math.max(0,end-Number(days)*24),to:end});
  }
  const ranges = document.querySelectorAll("[data-days]");
  for (const button of ranges) button.onclick = () => setDays(button.dataset.days);
  scale.subscribeVisibleLogicalRangeChange(range => {
    if (isHold && range) quote(visibleBar(range));
    for (const button of ranges) {
      const end = data.equity.length-1;
      const start = button.dataset.days === "all" ? 0 : end - Number(button.dataset.days)*24;
      button.setAttribute("aria-pressed", String(!!range && Math.abs(range.from-start)<1 && Math.abs(range.to-end)<1));
    }
  });

  function showLedger(month) {
    const a = month ? marks[month.a].time : -Infinity;
    const b = month ? marks[month.b].time : Infinity;
    let count = 0;
    for (const row of $("positions").rows) {
      const [open,exit] = asset.trades[Number(row.dataset.index)];
      row.hidden = timestamp(open) >= b || timestamp(exit) < a;
      if (!row.hidden) count++;
    }
    $("title").textContent = coin.value + " · " + count + " simulated positions" +
      (month ? " active in " + month.key : "");
    $("tally").textContent = month
      ? "Rows show the full position result within this replay period. The chart measures portfolio equity changes during the selected month."
      : asset.entry_signals.length + " independent entry signals · " + asset.fills +
        " simulated fills · Net " + fmt(asset.net) + " USDT";
    document.querySelector(".ledger").scrollTop = 0;
  }

  function switchCoin() {
    updateLinks(coin.value);
    const range = scale.getVisibleLogicalRange();
    selected = -1;
    asset = data.coins[coin.value];
    precision = {DOGE:5,XRP:4,SOL:3}[coin.value] || 2;
    const bars = asset.bars.map(([open,high,low,close],i) => ({time:at(i),open,high,low,close}));
    latest = bars.at(-1);
    price.applyOptions({priceFormat:{type:"price",precision,minMove:10 ** -precision}});
    price.setData(bars);
    chart.priceScale("right").applyOptions({autoScale:true});
    const warmup = asset.warmup || [];
    const closes = warmup.concat(bars.map(bar => bar.close));
    spans.forEach((n,i) => {
      let sum = warmup.slice(1-n).reduce((s,v) => s+v,0);
      averages[i].setData(bars.map(({time,close},j) => {
        const index = j + warmup.length;
        sum += close - (j > 0 && index >= n ? closes[index-n] : 0);
        return index < n-1 ? {time} : {time,value:sum/n};
      }));
    });
    if (range && range.to > range.from) scale.setVisibleLogicalRange(range);
    quote(visibleBar());
    const body = $("positions");
    body.replaceChildren();
    asset.trades.forEach(([open,exit,dir,p,q,qty,fees,funding,net,pct,count,marked],i) => {
      const row = body.insertRow(0);
      row.dataset.index = i;
      const focus = document.createElement("button");
      focus.textContent = asset.trades[i][14] ? "Carried in · " + kst(timestamp(open)) : kst(timestamp(open));
      row.insertCell().append(focus);
      for (const text of [marked ? "Open · marked" : kst(timestamp(exit)), dir > 0 ? "Long" : "Short",
        fmt(p,precision), fmt(q,precision), count, fmt(fees,3), fmt(funding,3), fmt(net), fmt(pct)+"%"]) {
        row.insertCell().textContent = text;
      }
      row.cells[2].className = dir > 0 ? "up" : "down";
      row.cells[8].className = row.cells[9].className = net >= 0 ? "up" : "down";
      focus.onclick = () => {
        body.querySelector(".selected")?.classList.remove("selected");
        selected = i;
        row.classList.add("selected");
        scale.setVisibleLogicalRange({from:(open-data.first)/12-36, to:(exit-data.first)/12+36});
        refreshOverlay();
        $("chart").scrollIntoView({block:"center"});
      };
    });
    showLedger(overlay?.focusedMonth());
  }

  switchCoin();
  setDays("all");
  if (monthly) {
    overlay = monthly.module.mount({chart,price,marks,year,coin,query,archive:monthly.archive,showLedger});
    $("risk").addEventListener("change", () => quote(visibleBar()));
    quote(visibleBar());
  }
  coin.onchange = () => {
    switchCoin();
    if (overlay) overlay.updateLinks();
    else history.replaceState(null, "", query(year, coin.value));
  };
}

async function load() {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 30000);
  try {
    async function read(file) {
      const response = await fetch(file, {signal:controller.signal});
      if (!response.ok) throw new Error("HTTP " + response.status);
      return response.json();
    }
    const [periods,archive,monthly] = await Promise.all([
      read("burst-years.json").then(index => { showYears(index[strategy]); return index[strategy]; }),
      read(year === "2026" ? strategy+"-360.json" : "burst-"+year+".json"),
      isHold ? Promise.all([import("./hold-monthly.js?v=20261230-focus"),read("hold-monthly.json")])
        .then(([module,archive]) => ({module,archive}))
        .catch(() => {
          $("monthStatus").innerHTML = 'Monthly data unavailable. <a href="">Retry</a>';
          for (const id of ["bands","risk"]) $(id).closest("label").hidden = true;
          return null;
        }) : null
    ]);
    const data = year === "2026" ? archive : archive[strategy];
    if (year !== "2026") {
      for (const [coin,asset] of Object.entries(data.coins)) asset.bars = archive.bars[coin];
    }
    const period = periods[year];
    if (data.start !== period.start || data.end !== period.end || data.stop !== period.stop ||
        data.equity[0] !== period.initial) throw new Error("Replay period mismatch");
    document.querySelector("main").hidden = false;
    render(data, monthly);
  } catch (error) {
    document.querySelector("main").hidden = true;
    $("error").hidden = false;
    console.error(error);
  } finally {
    clearTimeout(timer);
    $("loading").hidden = true;
  }
}
load();
