const assert=require('node:assert/strict');
const math=require('../multi-span-tab.js');
const tab=require('../historical-matches-tab.js');
const {FRAMES}=tab;
function bars(sec,count){
  return Array.from({length:count},(_,i)=>{
    const time=i*sec, open=1000+20*Math.sin(time/40000)+8*Math.cos(time/7000);
    const close=open+2*Math.sin(time/3000);
    return {time,open,high:Math.max(open,close)+3,low:Math.min(open,close)-3,close};
  });
}
// Match scoring sees only candles completed at the evaluated timestamp, even with future data loaded.
const data=Object.fromEntries(FRAMES.map(f=>[f.id,bars(f.sec,Math.ceil(40*86400/f.sec))]));
const series=Object.fromEntries(FRAMES.map(f=>[f.id,tab.points(data[f.id],f,math)]));
const frames=FRAMES.slice(0,4), t=30*86400+1500;
const before=tab.snapshot(series,frames,t);
assert(before);
const mutated=Object.fromEntries(FRAMES.map(f=>{
  const changed=data[f.id].map(b=>b.time+f.sec>t?{...b,open:b.open*5,high:b.high*5,low:b.low*5,close:b.close*5}:b);
  return [f.id,tab.points(changed,f,math)];
}));
assert.deepEqual(tab.snapshot(mutated,frames,t),before);
frames.forEach((f,i)=>{
  assert(before[i].closeTime<=t);
  assert(before[i].closeTime>t-f.sec);
  const prefix=data[f.id].filter(b=>b.time+f.sec<=t);
  assert.deepEqual(tab.points(prefix,f,math).at(-1),before[i]);
});
assert.equal(tab.snapshot({'5m':[]},[FRAMES[0]],t),null);
assert.equal(tab.snapshot({'5m':[{closeTime:t-300}]},[FRAMES[0]],t),null);
assert.notDeepEqual(tab.points(data['5m'],FRAMES[0],math,[6,19,4]),series['5m']);

// All eight labels agree with the mobile state definition, including zero.
[[-1,-1,1,1],[-1,1,1,2],[1,1,1,3],[1,1,-1,4],[1,-1,-1,5],[1,-1,1,6],[-1,-1,-1,7],[-1,1,-1,8],[0,0,0,3]].forEach(([s,h,d,w])=>assert.equal(tab.classify(s,h,d),w));
const metric=tab.compare(before,before);assert.deepEqual(metric,{depth:4,distance:0});
const mismatch=before.map((v,i)=>({...v,state:i===1?9:v.state}));
assert.equal(tab.compare(before,mismatch).depth,1);

// Next-open fills, not signal closes; long/short signs, explicit round-trip cost, and no future excursions.
const price=bars(300,400).map((b,i)=>({...b,open:100+i,high:102+i,low:99+i,close:101+i}));
price[0].close=10000;
const long=tab.outcomes(price,0,1,10,120000)[0];
const short=tab.outcomes(price,0,-1,10,120000)[0];
assert(Math.abs(long.net-((104/101-1)*100-0.1))<1e-10);
assert(Math.abs(short.net-(-(104/101-1)*100-0.1))<1e-10);
assert(Math.abs(long.favorable-(105/101-1)*100)<1e-10);
assert.equal(tab.outcomes(price,0,1,10,100)[0],null);

// Rank using states/shape, exclude the current neighborhood, and separate analogs before attaching outcomes.
const settings={days:7,mode:'similar',separation:60,side:1,cost:10};
const found=tab.search(data['5m'],series,frames,settings);
assert(found.rows.length>0&&found.rows.length<=50);
found.rows.forEach((row,i)=>{
  assert(row.time+86700<=found.asof);
  assert(row.time>=found.asof-7*86400);
  assert(row.outcomes.every(Boolean));
  found.rows.slice(i+1).forEach(other=>assert(Math.abs(row.time-other.time)>=3600));
});
const shortFound=tab.search(data['5m'],series,frames,{...settings,side:-1,cost:30});
assert.deepEqual(shortFound.rows.map(r=>r.time),found.rows.map(r=>r.time));
const exact=tab.search(data['5m'],series,frames,{...settings,mode:'exact'});
assert(exact.rows.every(r=>r.depth===frames.length));
const raw=price.slice(1,4).map(b=>[b.time*1000,b.open,b.high,b.low,b.close]);
assert.equal(tab.parse(raw,300,900).length,2);
assert.throws(()=>tab.parse([raw[0],raw[2]],300,2000),/gap/);
assert.throws(()=>tab.parse([[300000,10,1,2,10]],300,900),/Invalid/);
console.log('Historical analogs: causal completed snapshots, state depth, next-open outcomes, costs, spacing, and data validation passed');

(async()=>{
  const engine=new tab.constructor();
  engine.settings=()=>({...settings,symbol:'BTCUSDT',market:'futures',frames,periods:[12,26,9]});
  engine.clearResult=()=>{};
  engine.status=(text,error=false)=>{engine.error=error?text:'';};
  engine.recompute=()=>{engine.computed=true;};
  let active=0,peak=0,requests=0;
  engine.fetchPage=async(s,f,end)=>{
    active++;peak=Math.max(peak,active);requests++;
    await new Promise(resolve=>setImmediate(resolve));
    const last=Math.floor(end/1000/f.sec)*f.sec;
    const rows=Array.from({length:1500},(_,i)=>[(last-(1499-i)*f.sec)*1000,100,102,99,101]);
    active--;return rows;
  };
  await engine.load();
  assert.equal(engine.error,'');assert(engine.loaded&&engine.computed&&!engine.loading);
  assert(peak>1&&peak<=3,'History requests must use a bounded shared pool');
  assert(requests>=FRAMES.length);
  FRAMES.forEach(f=>{
    const result=engine.data[f.id];
    assert(result[0].time<=Math.floor(Date.now()/300000)*300-settings.days*86400-200*f.sec);
    assert(result.every((b,i)=>!i||b.time-result[i-1].time===f.sec));
  });
  // A stale first page must surface as failure, rather than a fresh empty account/chart.
  const fetchPage=engine.fetchPage;
  engine.computed=false;
  engine.fetchPage=async(s,f,end,signal)=>fetchPage(s,f,end-f.sec*1000,signal);
  await engine.load();
  assert.match(engine.error,/incomplete or stale/);assert(!engine.computed&&!engine.loading);
  console.log('Historical loading: bounded concurrency, contiguous pagination, coverage, and stale-data rejection passed');
})().catch(e=>{console.error(e);process.exitCode=1;});

// Different actual dates and coarse-candle phases must share exactly one elapsed grid.
const a=tab.relativeSeries(data['15m'],t,t+86400,900);
const anchor2=t-3900;
const b=tab.relativeSeries(data['15m'],anchor2,t,900);
assert.deepEqual(a.map(p=>p.time),b.map(p=>p.time));
assert.deepEqual(a.map(p=>p.time),tab.RELATIVE_GRID);
for(const p of a.filter(p=>p.close!==undefined)){
  const actual=t+p.time-tab.RELATIVE_ZERO;
  assert.equal(actual%900,0);
  assert.equal(p.close,data['15m'].find(b=>b.time===actual).close);
}
const now=tab.relativeSeries(data['5m'],t,t,300);
assert(now.filter(p=>p.time>=tab.RELATIVE_ZERO).every(p=>p.close===undefined));
assert(now.filter(p=>p.time<tab.RELATIVE_ZERO).some(p=>p.close!==undefined));
assert.equal(tab.relativeLabel(tab.RELATIVE_ZERO),'0 · setup');
assert.equal(tab.relativeLabel(tab.RELATIVE_ZERO+4500),'+1h15m');
assert.equal(tab.relativeLabel(tab.RELATIVE_ZERO-300),'−5m');
console.log('Historical gallery: elapsed alignment, coarse candle phases, and future whitespace passed');

(async()=>{
  const engine=new tab.constructor(),nativeFetch=global.fetch,seen=[],rows=[[300000,100,102,99,101]];
  global.fetch=async(url,options)=>{
    seen.push({url:String(url),options});
    if(String(url).startsWith('https:'))throw Error('Direct feed unavailable');
    return {ok:true,json:async()=>rows};
  };
  try{
    const controller=new AbortController();
    assert.deepEqual(await engine.fetchPage({symbol:'BTCUSDT',market:'spot'},FRAMES[0],599999,controller.signal),rows);
    assert(seen[0].url.startsWith('https://api.binance.com/api/v3/klines?'));
    assert(seen[0].url.includes('limit=1000'));
    const direct=new URL(seen[0].url),proxy=new URL(seen[1].url,'https://example.com/');
    for(const key of ['symbol','interval','limit','endTime'])assert.equal(direct.searchParams.get(key),proxy.searchParams.get(key));
    assert.equal(proxy.searchParams.get('market'),'spot');
    assert(seen.every(r=>r.options.credentials==='omit'));
    seen.length=0;controller.abort();
    global.fetch=async(url,options)=>{seen.push(url);assert(options.signal.aborted);throw Error('Aborted');};
    await assert.rejects(engine.fetchPage({symbol:'BTCUSDT',market:'futures'},FRAMES[0],599999,controller.signal),/Aborted/);
    assert.equal(seen.length,1,'Canceled reads must not launch fallback requests');
    assert(String(seen[0]).startsWith('https://fapi.binance.com/fapi/v1/klines?'));
    console.log('Historical feed: venue-preserving fallback, omitted credentials, and cancellation passed');
  }finally{global.fetch=nativeFetch;}
})().catch(e=>{console.error(e);process.exitCode=1;});
