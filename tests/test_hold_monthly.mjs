import assert from "node:assert/strict";
import fs from "node:fs";
import {segments} from "../hourly-monthly.js";

const read = name => fs.readFileSync(new URL("../"+name,import.meta.url),"utf8");
const json = name => JSON.parse(read(name+".json"));
const all = json("burst-years");
const monthly = Object.fromEntries(Object.keys(all).map(key=>[key,json(key+"-monthly")]));
const published = read("research/hold-frequency-2026-12-28/all-months.csv").trim().split(/\r?\n/).slice(1);
assert.equal(published.length,43);
for(const [key,results] of Object.entries(all)) {
  const {months,riskBps} = monthly[key];
  assert.equal(Object.keys(months).length,published.length);
  if (key==="hold") assert.equal(Object.values(months).filter(m => m.net<0).length,8);
  const equity = new Map();
  const approx = (x,y,tol=.0001) => assert.ok(Math.abs(x-y)<tol, x+" vs "+y);
  for (const [year,summary] of Object.entries(results)) {
    const data = key==="histgb" ? json("histgb-"+year) :
      year==="2026" ? json(key+"-360") : json("burst-"+year)[key];
    const marks = data.equity.map((value,i,values) => ({
      value, time:i===0 ? data.start*60 : i===values.length-1 ? data.end*60 :
        data.start*60+(data.first+(i-1)*12)*300
    }));
    for (const m of marks) equity.set(m.time,m.value);
    const risk = riskBps[year];
    assert.equal(marks.length-1,risk.length);
    approx(Math.min(...risk)/100,summary.drawdown,.0051);
    const bands=segments(marks);
    assert.equal(bands[0].a,0);
    assert.equal(bands.at(-1).b,marks.length-1);
    assert.deepEqual(bands.filter(m=>m.partial).map(m=>m.key),{
      2023:["2023-01","2024-01"],2024:["2024-01","2024-12"],
      2025:["2025-01","2025-12"],2026:["2025-12","2026-12"]
    }[year]);
    for (const [i,m] of bands.entries()) {
      if (i>0) assert.equal(m.a,bands[i-1].b);
      if (!m.partial) approx(m.net,months[m.key].net);
    }
    const product=bands.reduce((eq,m)=>eq*(1+m.net/100),summary.initial);
    approx(product,summary.stop);
  }
  // Verify the unsplit January rollover, all day lengths including leap
  // February, and absence of a combined December across independent resets.
  for (const line of published) {
    const [month,hold,,turns]=line.split(",");
    const {daily,net,benchmark}=months[month];
    const [y,m] = month.split("-").map(Number);
    const start=Date.parse(month+"-01T00:00:00+09:00")/1000;
    assert.equal(daily.length,1+new Date(Date.UTC(y,m,0)).getUTCDate());
    daily.forEach((value,i)=>approx(value,equity.get(start+i*86400)));
    if (key!=="histgb") approx(net,Number(key==="hold"?hold:turns),.000001);
    approx(benchmark,monthly[key==="histgb"?"hold":"histgb"].months[month].net,.000001);
    approx(100*(daily.at(-1)/daily[0]-1),net);
    assert.ok(Number.isFinite(benchmark));
  }
  assert.ok(months["2024-01"] && !months["2025-12"]);
}
console.log("All three hourly strategies reconcile across 43 complete months and four periods");
