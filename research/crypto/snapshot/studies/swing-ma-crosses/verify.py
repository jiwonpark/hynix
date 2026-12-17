"""Checks against the self-contained ETH replay. Run from the study directory."""
from pathlib import Path
import subprocess,tempfile,json,html,csv
base=Path(__file__).resolve().parent
test=r"""
try{
 const check=(v,msg)=>{if(!v)throw Error(msg)};
 const set=(id,v)=>{const a=el(id);a.value=String(v);check(a.value===String(v),'option '+id);a.onchange({target:a})};
 const snapshots=[];
 function snapshot(){
  check(Number.isFinite(span.account.at(-1))&&Math.abs(span.account.at(-1)-run.ending)<1e-6,'net equity');
  check(!/NaN|undefined/.test(document.body.innerText),'invalid text '+document.body.innerText.slice(0,140));
  check(span.series.ohlc.averages.length===8&&span.series.ohlc.bars.length,'missing prices or averages');
  check(span.series.ohlc.averages.every(a=>Number.isFinite(a.hi)&&Number.isFinite(a.lo)),'invalid average');
  check(!shown.length||span.crosses.length||shown.at(-1).m<span.left,'markers missing');
  const longs=fills.filter(f=>f.dir>0).length;
  const n=entry_signals.filter(e=>e.d===1).length;
  check(entry_signals.every(e=>e.m>=first*5&&e.m<=N*5&&Number.isFinite(e.level)&&e.when<=e.m&&e.when>=e.m-frame.step),'bad crossing');
  check(fills.every(f=>f.signal.m+1===f.at&&f.dir===f.signal.d&&f.pre>0&&(!f.closed||f.ext>f.at)),'causality');
  snapshots.push([frame.tf,feed,activePair,span.days,el('preset').value,n,entry_signals.length-n,longs,fills.length-longs,run.closed,run.ending,run.dd,run.hit,run.blocked]);
 }
 check(activePair===0&&frame.tf==='1h'&&span.days===365&&run.closed===2526,'initial hourly 2/4');
 snapshot();
 el('pairGrid').children[7].click();snapshot();
 check(activePair===6&&run.closed===35&&Math.abs(run.ending-1014.502396)<1e-6,'1h 128/256');
 set('pair',0);set('expTf',1440);el('expAll').click();
 check(activePair===0&&frame.tf==='1D'&&span.days===365&&run.closed===100,'daily 2/4');
 const choices=()=>[...el('pairGrid').querySelectorAll('button')];
 check(choices().length===7&&el('compare').open,'comparison');
 for(let j=0;j<7;j++){
  choices()[j].click();
  check(activePair===j&&choices()[j].getAttribute('aria-pressed')==='true','active pair');
  check(fills.every(f=>f.j===j)&&entry_signals.every(s=>s.j===j),'standalone');
  check(choices()[j].querySelector('strong').textContent===pct(run.ending/10-100),'return');
  check(choices()[j].scrollWidth<=choices()[j].clientWidth+1,'pair width '+j);
  snapshot()
 }
 set('pair',-1);
 snapshot();
 check(innerWidth===Number(location.hash.slice(1)),'frame width');
 check(entry_signals.length===199&&span.crosses.length>=160,'daily events '+entry_signals.length+' '+span.crosses.length);
 check(document.documentElement.scrollWidth<=innerWidth+1,'width '+document.documentElement.scrollWidth);
 const e=shown.at(-3);
 selectCross(e);
 check(visible(e.m)&&selectedCross===e,'focus');
 const p=span.crosses.find(c=>c.e===e);check(p&&pickCross(p.x,p.y),'pick cross');
 hoverSpan(p.x,p.y);check(el('crossRead').textContent.includes(pairName(e.j)),'read cross');
 el('olderCross').click();check(selectedCross===shown.at(-4),'prior');
 el('newerCross').click();check(selectedCross===e,'next');
 el('crossList').open=true;el('olderPage').click();el('crossRows').querySelector('button').click();
 check(selectedCross===shown.at(-13),'paging');
 el('newerPage').click();el('crossList').open=false;
 const old=run.ending;
 const z=R-L;
 avgButtons[7].click();check(!showAverage(7),'turn MA off');avgButtons[7].click();check(showAverage(7),'turn MA on');
 set('expShape','line');set('expShape','candles');
 set('expUnit','lots');set('expUnit','eth');
 check(run.ending===old&&R-L===z,'display toggles must preserve replay and zoom');
 set('crossFilter',-1);check(shown.every(e=>e.d<0)&&run.ending===old,'display filter');
 set('crossFilter',1);check(shown.every(e=>e.d>0)&&run.ending===old,'display filter');
 set('crossFilter',0);set('pair',0);snapshot();check(avgButtons.filter((b,j)=>showAverage(j)).length===2,'pair MA');
 set('preset','signals');snapshot();check(!fills.length&&el('tradeDetails').hidden&&el('compare').hidden,'signals');
 hoverSpan(100,span.positionTop+40);el('lastCross').click();
 set('period',30);set('pair',6);snapshot();hoverSpan(150,120);
 set('preset','reverse');snapshot();el('expAll').click();hoverSpan(150,span.positionTop+40);
 set('pair',-1);set('period',365);set('preset','scale');snapshot();
 set('preset','reverse');set('expFeed',4);snapshot();
 set('expFeed',0);
 for(const step of [240,60,15,5]){set('expTf',step);snapshot();check(frame.step===step,'interval');el('lastCross').click()}
 if(innerWidth>700){
  set('period',700);snapshot();
  el('expAll').click();check(R-L===700*288&&frame.step===5,'full range');
  el('expInZoom').click();check(R-L===350*288,'zoom');
  const oldLeft=L;panTime(-144,true);check(L<oldLeft,'pan');
  set('period',365);set('expTf',1440);el('expAll').click()
 }else{set('expTf',1440);el('lastCross').click()}
 const mark=span.markers.find(p=>p.e.add&&fills[p.e.id].closed);
 check(mark,'no visible entry');selectMarker(mark.e);check(span.triangles.length,'triangle');
 const n=R-L;el('expInZoom').click();el('expOutZoom').click();check(Math.abs(n-R+L)<2,'zoom restore');
 set('expTrades','off');check(!span.markers.length&&span.crosses.length,'hide trades');
 set('expTrades','all');el('lastCross').click();
 if(innerWidth>700)range((N+first)/2,N-first);
 if(innerWidth===1280){
   let checks=0;
   for(const [group,rows] of Object.entries(pairTrials)){
    const [source,tf,mode,num]=group.split('/');
    const days=Number(num);first=N-days*288;
    feed=source==='spot'?0:4;frame=panels.find(f=>f.tf===tf);
    el('preset').value=mode;
    for(const [j,row] of rows.entries()){
     activePair=j;entry_signals=signalsFor(frame,first*5);run=simulate();makeSpan(days);
     const g=entry_signals.filter(e=>e.d===1).length,l=fills.filter(f=>f.dir>0).length;
     const sums=k=>fills.reduce((v,f)=>v+f[k],0);
     const a=[g,entry_signals.length-g,l,fills.length-l,run.closed,run.ending,run.dd,run.hit,run.blocked,sums('fees'),sums('fund')];
     check(row.every((x,i)=>Math.abs(x-a[i])<1e-6),'pair mismatch '+group+' '+j+' '+a+' '+row);
     checks++
    }
   }
   check(checks===560,'independent test coverage');
   feed=0;el('preset').value='reverse';el('pair').value='2';select(365)
 }
 if(innerWidth===390){set('pair',5);set('expTf',60)}
 if(innerWidth===1120){
   set('pair',6);set('expTf',60);el('lastCross').click();el('crossList').open=true;
   check(span.crosses.length&&span.crosses.every(p=>p.e.j===6),'pair focus')
 }
 if(innerWidth===1024){
   set('pair',-1);set('expTf',60);el('lastCross').click();
   el('layout').click();el('layout').click()
 }
 check(document.documentElement.scrollWidth<=innerWidth+1,'final width '+document.documentElement.scrollWidth);
 document.querySelector('main').style.transform='translateY('+(innerWidth===1120||innerWidth===390?0:innerWidth===1024?-el('stage').offsetTop+8:-el('exposure').offsetTop+8)+'px)';
 document.body.getBoundingClientRect();
 parent.postMessage('PASS '+JSON.stringify(snapshots),'*')
}catch(e){parent.postMessage('FAIL '+e+' '+e.stack,'*')}
"""
with tempfile.TemporaryDirectory(prefix='macd-trades-') as d:
 for target,w in [(base,1280),(base,390),(base,1120),(base,1024)]:
  path=Path(d)/'test.html'
  path.write_text((target/'trades.html').read_text().replace('/*QA*/',test))
  frame=Path(d)/'frame.html'
  frame.write_text('<!doctype html><html><head><title>WAIT</title></head><body style="margin:0;overflow:hidden"><script>onmessage=e=>{if(e.source===frames[0])document.title=e.data}</script><iframe style="border:0;width:'+str(w)+'px;height:1020px" src="test.html#'+str(w)+'"></iframe></body></html>')
  cmd=['/Applications/Google Chrome.app/Contents/MacOS/Google Chrome','--headless=new','--disable-gpu','--disable-extensions','--disable-background-networking','--disable-component-update','--no-first-run','--disable-sync','--host-resolver-rules=MAP * ~NOTFOUND','--user-data-dir='+str(Path(d)/str(w)),'--window-size='+str(w)+',1050','--virtual-time-budget=15000','--run-all-compositor-stages-before-draw','--screenshot='+str(target/('trades-'+str(w)+'.png')),'--dump-dom',frame.as_uri()]
  result=subprocess.run(cmd,check=True,capture_output=True,timeout=180)
  title=result.stdout.split(b'<title>',1)[1].split(b'</title>',1)[0]
  print(target.name,w,title[:475],flush=True)
  assert title.startswith(b'PASS ')
  rows=json.loads(html.unescape(title.decode()[5:]))
  if w==1280:
   with (base/'browser.csv').open('w') as log:
    writer=csv.writer(log);writer.writerow('interval,feed,pairIndex,days,mode,golden,death,long,short,closed,ending,dd,win,blocked'.split(','))
    writer.writerows(rows)
