"use strict";

const $ = id => document.getElementById(id);
const fmt = (n, digits = 2) => n.toLocaleString("en-US", {minimumFractionDigits:digits, maximumFractionDigits:digits});
const kst = seconds => new Date((seconds + 9 * 3600) * 1000).toISOString().slice(0,16).replace("T"," ");
const colors = ["#f2bd54", "#92a8ff", "#d38cef"];
const spans = [7, 24, 60];
const otherReplay = isHold ? "confirmed-turns-replay.html" : "hold-replay.html";
$("compare").href = otherReplay;

function render(data) {
  const trades = Object.values(data.coins).flatMap(c => c.trades);
  const closed = trades.filter(t => !t[11]);
  $("net").textContent = fmt(data.stop / 10 - 100) + "%";
  $("balance").textContent = fmt(data.stop);
  $("signals").textContent = fmt(data.allvotes, 0);
  $("fills").textContent = fmt(data.count, 0);
  $("positions").textContent = fmt(trades.length, 0);
  $("win").textContent = fmt(100 * closed.filter(t => t[8] > 0).length / closed.length) + "%";

  const coin = $("coin");
  for (const name of Object.keys(data.coins)) coin.add(new Option(name, name));
  const requested = new URLSearchParams(location.search).get("coin");
  coin.value = Object.hasOwn(data.coins, requested) ? requested : "ETH";
  const chart = LightweightCharts.createChart($("chart"), {
    autoSize:true,
    layout:{background:{color:"#0b1521"}, textColor:"#9fb4c9"},
    grid:{vertLines:{color:"#192738"}, horzLines:{color:"#192738"}},
    localization:{timeFormatter:kst},
    timeScale:{timeVisible:true, secondsVisible:false, minBarSpacing:.05, fixLeftEdge:true, fixRightEdge:true,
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
  // The archive includes both exact portfolio endpoints outside the complete hourly bars.
  equity.setData(data.equity.map((value,i) => ({
    time:i === 0 ? timestamp(0) : i === data.equity.length-1 ? data.end * 60 : at(i-1), value
  })));

  let asset, precision, selected, latest;
  // Draw in series coordinates, including fractional hours for the simulated fills.
  // The chart repaints primitives on both horizontal and vertical scale changes.
  function draw(ctx) {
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
    if (!range || !asset) return;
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
    quote(latest);
  };

  function quote(bar) {
    const index = Math.round((bar.time - at(0)) / 3600);
    const cells = [coin.value, kst(bar.time) + " KST", ...["open","high","low","close"].map(k => k[0].toUpperCase()+" "+fmt(bar[k], precision))];
    if ($("averages").checked) averages.forEach((line,i) => {
      const point = line.dataByIndex(index+1);
      if (point) cells.push('<span style="color:'+colors[i]+'">MA'+spans[i]+' '+fmt(point.value,precision)+'</span>');
    });
    cells.push("Equity at close " + fmt(data.equity[index+1]));
    $("quote").innerHTML = cells.join(" &nbsp; ");
  }
  chart.subscribeCrosshairMove(event => quote(event.seriesData.get(price) || latest));

  function setDays(days) {
    const end = data.equity.length-1;
    scale.setVisibleLogicalRange({from:Math.max(0,end-days*24),to:end});
  }
  for (const button of document.querySelectorAll("[data-days]")) button.onclick = () => setDays(Number(button.dataset.days));

  function switchCoin() {
    $("compare").href = otherReplay + "?coin=" + coin.value;
    const range = scale.getVisibleLogicalRange();
    selected = -1;
    asset = data.coins[coin.value];
    precision = {DOGE:5,XRP:4,SOL:3}[coin.value] || 2;
    const bars = asset.bars.map(([open,high,low,close],i) => ({time:at(i),open,high,low,close}));
    latest = bars.at(-1);
    price.applyOptions({priceFormat:{type:"price",precision,minMove:10 ** -precision}});
    price.setData(bars);
    chart.priceScale("right").applyOptions({autoScale:true});
    spans.forEach((n,i) => {
      let sum = 0;
      averages[i].setData(bars.map(({time,close},j) => {
        sum += close - (j >= n ? bars[j-n].close : 0);
        return j < n-1 ? {time} : {time,value:sum/n};
      }));
    });
    if (range && range.to > range.from) scale.setVisibleLogicalRange(range);
    quote(latest);
    $("title").textContent = coin.value + " · " + asset.trades.length + " simulated positions";
    $("tally").textContent = asset.entry_signals.length + " independent entry signals · " + asset.fills +
      " simulated fills · Net " + fmt(asset.net) + " USDT";
    const body = document.querySelector("tbody");
    body.replaceChildren();
    asset.trades.forEach(([open,exit,dir,p,q,qty,fees,funding,net,pct,count,marked],i) => {
      const row = body.insertRow(0);
      const focus = document.createElement("button");
      focus.textContent = kst(timestamp(open));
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
    document.querySelector(".ledger").scrollTop = 0;
  }

  switchCoin();
  setDays(30);
  coin.onchange = () => {
    switchCoin();
    history.replaceState(null, "", "?coin=" + coin.value);
  };
}

async function load() {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 30000);
  try {
    const response = await fetch(isHold ? "hold-360.json" : "confirmed-turns-360.json", {signal:controller.signal});
    if (!response.ok) throw new Error("HTTP " + response.status);
    const data = await response.json();
    document.querySelector("main").hidden = false;
    render(data);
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
