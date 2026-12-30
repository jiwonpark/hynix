// Binance hourly replays. All calendar boundaries are midnight in Korea.
const $ = id => document.getElementById(id);
const names = ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];
const colors = ["#70c1ff","#fbd36d","#bca8ff","#fb828f","#67e0bc","#ed9fff",
                "#fbab6d","#1ed5d5","#8998fa","#c4da70","#ed9ead","#b4cde4"];
const pct = value => (value > 0 ? "+" : "") + value.toFixed(2) + "%";
const money = value => value.toLocaleString("en-US", {maximumFractionDigits:2,minimumFractionDigits:2});
const label = key => names[Number(key.slice(5))-1] + " " + key.slice(0,4);
const keyAt = time => new Date((time+32400)*1000).toISOString().slice(0,7);
const midnight = key => Date.parse(key+"-01T00:00:00+09:00")/1000;

// A research year can start or end inside a calendar month. Do not splice
// independent accounts or allocate the entire P&L of a trade to its exit month.
export function segments(marks) {
  const result = [];
  const end = marks.length-1;
  let a = 0;
  for (let b=1; b<=end; b++) {
    const key = keyAt(marks[a].time);
    if (b !== end && keyAt(marks[b].time) === key) continue;
    const partial = marks[a].time !== midnight(key) || keyAt(marks[b].time) === key;
    result.push({a,b,key,partial,net:100*(marks[b].value/marks[a].value-1)});
    a = b;
  }
  return result;
}

function calendar(months, year, select, name) {
  const rows = [];
  for (const y of new Set(Object.keys(months).map(k => k.slice(0,4)))) {
    const cells = names.map((_,i) => {
      const key = y+"-"+String(i+1).padStart(2,"0");
      if (!months[key]) return '<td class="empty">—</td>';
      const {net,benchmark} = months[key];
      const tint = net >= 0 ? "44,199,160" : "244,92,120";
      const opacity = Math.min(.33,.06+Math.abs(net)/200);
      return '<td class="'+(net >= 0 ? "up" : "down")+'"><a data-key="'+key+'" style="background:rgba('+tint+','+opacity+')" '+
        'aria-label="'+label(key)+' · '+name+' '+pct(net)+'">'+pct(net)+'<small>'+pct(benchmark)+'</small></a></td>';
    });
    rows.push('<tr><th scope="row">'+y+'</th>'+cells.join("")+'</tr>');
  }
  $("calendar").innerHTML = '<table aria-label="Complete KST monthly returns"><thead><tr><th>KST</th>'+
    names.map(n => "<th>"+n+"</th>").join("")+'</tr></thead><tbody>'+rows.join("")+'</tbody></table>';
  const all = Object.values(months);
  const wins = all.filter(m => m.net>0).length;
  const ahead = all.filter(m => m.net>m.benchmark).length;
  $("calendarSummary").textContent = all.length+" complete months · "+wins+" positive · "+all.filter(m => m.net<0).length+
    " negative · "+name+" beat the benchmark in "+ahead+" months. Select a month to inspect its trades.";
  $("benchmark").onchange = () => {
    for (const el of $("calendar").querySelectorAll("small")) el.hidden = !$("benchmark").checked;
    $("benchmarkNote").hidden = !$("benchmark").checked;
  };
  $("benchmark").onchange();
  $("calendar").onclick = e => {
    const link = e.target.closest("a[data-key]");
    if (!link || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || !link.dataset.key.startsWith(year)) return;
    e.preventDefault();
    select(link.dataset.key);
  };
}

// Compare cumulative returns on the same day of each month. Shorter months
// terminate on their actual last day, with no extrapolation to day 31.
function curves(months,year,select) {
  const lines = Object.entries(months).filter(([key]) => key.startsWith(year))
    .map(([key,{daily,net}]) => ({
      key,net,color:colors[Number(key.slice(5))-1],values:daily.map(v=>100*(v/daily[0]-1))
    }));
  const values = lines.flatMap(line=>line.values);
  const min = Math.min(...values), max = Math.max(...values);
  const step = [1,2,5,10,20,25,50,100].find(n=>(max-min)/n<=6) || 200;
  const low = Math.floor(min/step)*step, high = Math.ceil(max/step)*step;
  const svg = $("curves");
  $("curveYear").textContent = year;
  const wins = lines.filter(line=>line.net>0).length;
  $("monthSummary").textContent = wins+" of "+lines.length+" complete KST months positive · Daily portfolio return from each month’s opening equity. Hover for daily results or select a month to zoom.";
  const legend = $("curveLegend");
  legend.innerHTML = lines.map(line=>'<button style="--trace:'+line.color+'" data-key="'+line.key+
    '"><span>'+names[Number(line.key.slice(5))-1]+'</span><strong></strong></button>').join("");
  const buttons = Array.from(legend.children);
  let active="",hover="",width;
  const x = day => 47+(width-60)*day/31;

  function highlight(key,day) {
    for (const [i,line] of lines.entries()) {
      const strong = buttons[i].querySelector("strong");
      const value = day == null ? line.net : line.values[day];
      strong.textContent = value == null ? "—" : pct(value);
      strong.className = value == null ? "" : value >= 0 ? "up" : "down";
      buttons[i].setAttribute("aria-pressed",String(line.key===active));
      const trace = svg.querySelector('[data-key="'+line.key+'"]');
      if (trace) {
        trace.setAttribute("opacity",!key || key === line.key ? 1 : .24);
        trace.setAttribute("stroke-width",key === line.key ? 2.8 : 1.45);
      }
    }
  }
  function draw() {
    width = svg.clientWidth;
    const height = svg.clientHeight;
    if (width < 80 || height < 80) return;
    const y = v=>12+(height-45)*(high-v)/(high-low);
    const grid = [];
    for (let v=low; v<=high; v+=step) {
      grid.push('<path d="M47 '+y(v)+'H'+(width-13)+'" stroke="'+(v===0?"#6488a3":"#263c50")+'"/>'+
        '<text x="39" y="'+(y(v)+4)+'" text-anchor="end">'+v+'%</text>');
    }
    for (const day of [0,5,10,15,20,25,31]) grid.push('<text text-anchor="middle" x="'+x(day)+'" y="'+(height-10)+'">'+(day || "Start")+'</text>');
    svg.innerHTML = grid.join("")+lines.map(line =>
      '<polyline data-key="'+line.key+'" stroke="'+line.color+'" fill="none" stroke-linejoin="round" points="'+
      line.values.map((v,d)=>x(d)+","+y(v)).join(" ")+'"/>').join("")+
      '<g id="cursorDay" pointer-events="none" visibility="hidden"><path stroke="#c5dee9" stroke-dasharray="3 3" d="M0 7V'+(height-30)+'"/>'+
      '<text text-anchor="middle" y="12" stroke="#101f2e" stroke-width="4" paint-order="stroke"></text></g>';
    highlight(active);
  }
  const observer = new ResizeObserver(draw);
  observer.observe(svg);
  draw();
  svg.onpointermove = e => {
    const day = Math.max(0,Math.min(31,Math.round((e.clientX-svg.getBoundingClientRect().left-47)*31/(width-60))));
    const cursor = $("cursorDay");
    cursor.setAttribute("visibility","visible");
    cursor.setAttribute("transform","translate("+x(day)+" 0)");
    const text = cursor.querySelector("text");
    text.setAttribute("x",day>=29 ? -11 : 0);
    text.textContent = day ? "Day "+day : "Start";
    highlight(e.target.dataset.key || active, day);
  };
  svg.onpointerleave = () => { $("cursorDay").setAttribute("visibility","hidden"); highlight(active); };
  for (const button of buttons) {
    button.onclick = () => select(button.dataset.key);
    button.onfocus = button.onpointerenter = () => { hover=button.dataset.key; highlight(hover); };
    button.onblur = button.onpointerleave = () => { hover=""; highlight(active); };
  }
  return {highlight:key=>{ active=key; highlight(hover || active); },destroy:()=>observer.disconnect()};
}

export function mount({chart,price,marks,year,coin,query,archive,showLedger,name,onFocus}) {
  const scale = chart.timeScale();
  const months = segments(marks);
  const risk = archive.riskBps[year].map(n=>n/100);
  if (risk.length !== marks.length-1 || !months.every(m=>m.partial ||
      Math.abs(archive.months[m.key].net-m.net)<.0001)) throw Error("Monthly archive mismatch");

  const dd = chart.addHistogramSeries({priceScaleId:"adverse",color:"#e76077af",
    priceLineVisible:false,lastValueVisible:false,base:0,priceFormat:{type:"percent"}});
  dd.setData(risk.map((value,i)=>({time:marks[i+1].time,value})));
  dd.priceScale().applyOptions({scaleMargins:{top:.9,bottom:.01}});
  $("risk").disabled = false;
  function layout() {
    const show = $("risk").checked;
    dd.applyOptions({visible:show});
    chart.priceScale("right").applyOptions({scaleMargins:{top:$("bands").checked ? .15 : .07,bottom:show ? .36 : .32}});
    chart.priceScale("left").applyOptions({scaleMargins:{top:show ? .70 : .78,bottom:show ? .13 : .04}});
  }
  layout();

  let repaint,focused = "";
  const view = {zOrder:()=>"bottom",renderer:()=>({draw:target=>target.useMediaCoordinateSpace(({context:ctx,mediaSize})=>{
    if (!$("bands").checked) return;
    ctx.save();
    ctx.textAlign="center";
    for (const m of months) {
      const left = scale.logicalToCoordinate(m.a), right = scale.logicalToCoordinate(m.b);
      if (left == null || right == null || left>mediaSize.width || right<0) continue;
      const color = m.net>=0 ? "#49d9ae" : "#ff7689";
      ctx.fillStyle=color+(focused===m.key?"16":"09");
      ctx.fillRect(left,0,right-left,mediaSize.height);
      ctx.fillStyle=color+"30";
      ctx.fillRect(left,0,1,mediaSize.height);
      const start=Math.max(0,left), stop=Math.min(mediaSize.width,right), width=stop-start;
      if (width<31) continue;
      const center=(start+stop)/2;
      ctx.fillStyle=color+"17";
      ctx.fillRect(start+1,0,width-2,36);
      ctx.fillStyle="#bbcedc";
      ctx.font="11px -apple-system,BlinkMacSystemFont,sans-serif";
      ctx.fillText((width>90 ? label(m.key) : label(m.key).slice(0,3))+(m.partial?"*":""),center,13);
      ctx.fillStyle=color;
      ctx.font="600 12px -apple-system,BlinkMacSystemFont,sans-serif";
      const text=pct(m.net);
      if (ctx.measureText(text).width<width-2) ctx.fillText(text,center,29);
    }
    ctx.restore();
  })})};
  price.attachPrimitive({attached:({requestUpdate})=>{repaint=requestUpdate;},paneViews:()=>[view]});
  chart.subscribeClick(e=>{
    if (!$("bands").checked || !e.point || e.point.y>36 || e.logical==null) return;
    const m=months.find(m=>e.logical>=m.a && e.logical<m.b);
    if (m) select(m.key);
  });
  function select(key) {
    const m=months.find(m=>m.key===key);
    if (!m) return;
    scale.setVisibleLogicalRange({from:m.a,to:m.b});
    $("chart").scrollIntoView({block:"center"});
  }
  $("monthStatus").hidden=true;
  $("analysis").hidden=false;
  calendar(archive.months,year,select,name);
  const paths=curves(archive.months,year,select);
  function updateLinks() {
    for (const link of $("calendar").querySelectorAll("a[data-key]")) {
      const key=link.dataset.key;
      link.href=query(key.slice(0,4),coin.value)+"&month="+key;
      if (key===focused && key.startsWith(year)) link.setAttribute("aria-current","date");
      else link.removeAttribute("aria-current");
    }
    onFocus(coin.value,focused);
  }
  const focusedMonth=()=>months.find(m=>m.key===focused);
  function note() {
    const m=focusedMonth();
    if (!m) {
      $("monthNote").textContent=($("bands").checked ? "Select a month on the chart to zoom · * Partial KST month · " : "")+
        ($("risk").checked ? "Red bars show adverse drawdown · " : "")+"Compare daily paths below ↓";
      return;
    }
    const a=marks[m.a].value,b=marks[m.b].value;
    const boundary = m.key==="2024-01" && year==="2024" ? " · Chart starts 1 Jan 09:00 KST. The table includes the first nine hours." : "";
    $("monthNote").innerHTML=label(m.key)+(m.partial?" · Partial":"")+
      ' · Portfolio <b class="'+(b>=a?"up":"down")+'">'+pct(m.net)+'</b> · '+money(a)+' → '+money(b)+
      ' USDT · Worst drawdown '+pct(Math.min(...risk.slice(m.a,m.b)))+boundary+' · <a href="#title">View trades ↓</a>';
  }
  $("bands").onchange=()=>{layout();note();repaint();};
  $("risk").onchange=()=>{layout();note();};
  scale.subscribeVisibleLogicalRangeChange(range=>{
    if (!range) return;
    const key=months.find(m=>Math.abs(m.a-range.from)<1 && Math.abs(m.b-range.to)<1)?.key || "";
    if (focused===key) return;
    focused=key;
    showLedger(focusedMonth());
    paths.highlight(key);
    note();
    updateLinks();
    repaint();
  });
  const initial=new URLSearchParams(location.search).get("month");
  note();
  updateLinks();
  // Let the price scales reserve their widths before fitting a deep link.
  // Otherwise the first resize can move the right boundary of January.
  let frame;
  if (initial) frame=requestAnimationFrame(()=>{frame=requestAnimationFrame(()=>select(initial));});
  else if (location.hash==="#monthly") $("monthly").scrollIntoView();
  return {risk,updateLinks,focusedMonth,destroy(){
    cancelAnimationFrame(frame);
    paths.destroy();
  }};
}
