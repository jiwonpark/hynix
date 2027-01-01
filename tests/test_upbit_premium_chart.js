const assert = require("node:assert/strict");
const fs = require("node:fs");
const { prepare, line, miniature, fmt, PremiumChart } = require("../upbit-premium-chart.js");
const times = Array.from({length:10}, (_,i)=>i*20000);
const rows = times.map((t,i)=>[t,i-3,i,"BINANCE_FUT_BOOK",i===5]);
const points = prepare(rows);
assert.equal(points[5][5], null);
assert.equal(points[6][5], 0);
assert.equal(points[7][5], 1);
assert.equal(points[5][4], true);
assert.equal(fmt(null),"—");
assert.equal(fmt(0),"0.000%");
const gap = rows.map(p=>[...p]);
gap[3][1] = null;
assert.equal(prepare(gap)[9][5],null);
gap[3][1] = 0;
gap[6][3] = "LIGHTER_SPOT_PROXY";
assert.equal(prepare(gap)[9][5],null);
assert.equal(prepare([...rows,[300000,1,1,"BINANCE_FUT_BOOK",false]]).at(-1)[5],null);
assert.match(line([[0,0],[80000,1]],1,x=>x,x=>x,"blue",1), /M0.00,0.00M80000.00,1.00/);
assert.match(miniature({preview:[null,0],carry:0},times.slice(0,2)), /circle/);
assert.doesNotMatch(miniature({preview:[0,0],carry:0},times.slice(0,2)), /NaN|Infinity/);
const nodes = {};
const chart=Object.create(PremiumChart.prototype);
Object.assign(chart,{
  points, symbol:"ETH", data:{spike_pct:0.5},
  q:s=>nodes[s]??=( {} ),
  plot:{clientWidth:800,clientHeight:300,getBoundingClientRect:()=>({left:0})},
});
chart.draw();
for(const n of [1,2,5]) assert.ok(chart.plot.innerHTML.includes('data-series="'+n+'"'));
assert.ok(chart.plot.innerHTML.includes('data-spike="100000"'));
chart.inspect(chart.geometry.x(100000));
assert.match(nodes[".kp-read"].innerHTML,/Spike start/);
assert.match(nodes[".kp-read"].innerHTML,/Hedge \+2.000%/);
chart.points=prepare(rows,rows.map((p,i)=>i<5?[null,null]:[p[1]+.2,p[2]+.1]));
chart.draw();
for(const n of [6,7]) assert.ok(chart.plot.innerHTML.includes('data-series="'+n+'"'));
chart.inspect(chart.geometry.x(100000));
assert.match(nodes[".kp-read"].innerHTML,/Buy · Hedge \+2.200%/);
assert.match(nodes[".kp-read"].innerHTML,/Buy · Spot \+5.100%/);
chart.inspect(chart.geometry.x(80000));
assert.match(nodes[".kp-read"].innerHTML,/Buy · Hedge —/);
chart.range(50000,65000);
assert.equal(chart.geometry.span,65000);
chart.reset();
assert.equal(chart.geometry.span,180000);
chart.points=prepare([[0,null,-0.01,"SPOT_ONLY",false]]);
chart.draw();
assert.doesNotMatch(chart.plot.innerHTML,/NaN|data-series="1"/);
assert.match(chart.plot.innerHTML,/data-series="2"/);
assert.match(chart.plot.innerHTML,/circle/);
chart.points=[];
chart.draw();
assert.match(chart.plot.innerHTML,/No verified quotes/);
assert.ok(!chart.geometry);
const html=fs.readFileSync("index.html","utf8");
assert.ok(html.includes("upbit-premium-chart.js") && html.indexOf("upbit-premium-chart.js")<html.indexOf("upbit-arb-tab.js"));
// Simulate the actual pointer handlers. Do not let the X mapper overwrite the drag origin.
global.ResizeObserver=class { observe() {} };
const host={
  querySelector:s=>nodes[s]??={addEventListener(){}},
  querySelectorAll:()=>[], addEventListener(){},
};
const interactive=new PremiumChart(host);
Object.assign(interactive.plot,chart.plot,{setPointerCapture(){}});
Object.assign(interactive,{
  points, symbol:"ETH", loadedMinutes:60,
  data:{spike_pct:0.5,symbol:"ETH",preview_ms:times,markets:[
    {symbol:"MIRA",preview:rows.map(r=>r[1]),carry:6,spot:9}
  ]},
});
interactive.range(50000,100000);
interactive.plot.onpointerdown({clientX:300,button:0,pointerId:1});
interactive.plot.onpointermove({clientX:200});
assert.ok(interactive.geometry.from>50000);
assert.equal(interactive.geometry.span,100000);
assert.doesNotMatch(interactive.plot.innerHTML,/NaN|Infinity/);
interactive.plot.onpointerup();
interactive.input.value="";
interactive.load=()=>{};
interactive.choose("MIRA");
assert.ok(interactive.preview);
assert.match(interactive.plot.innerHTML,/data-series="1"/);
assert.doesNotMatch(interactive.plot.innerHTML,/data-spike|data-series="5"/);
assert.match(nodes[".kp-stat"].textContent,/Recent scans only/);
assert.equal(nodes["[data-kp=count]"].textContent,"1 coin");
delete global.ResizeObserver;
console.log("Per-coin premium chart tests passed");
