from pathlib import Path
import subprocess,tempfile,sys
base=Path(__file__).resolve().parent
script="""
function check(x,msg){if(!x)throw Error(msg)}
try{
 const count=q=>document.querySelectorAll(q).length;
 check(count('#period option')===4&&count('#preset option')===8,'selectors');
 check(el('method').innerText.includes('No RL or neural network'),'model');
 check(count('.price')===5&&count('.macd')===5&&panels[4].tf==='1D','timeframes');
 for(let days of [30,90,365,700]){
  for(let [k] of db.presets){
   el('preset').value=k;select(days);
   check(fills.length===count('#trade option')&&fills.length===run.n,'fills');
   check(Math.abs(hourly.at(-1)-run.ending)<.0001,'equity');
   check(Math.abs(fills.reduce((v,f)=>v+f.net,1000)-run.ending)<.0001,'net');
   check(document.documentElement.scrollWidth<=innerWidth+1,'overflow');
   for(const scope of ['group','lot']){
    for(const unit of ['usdt','pct']){
     for(const metric of ['net','count']){
      el('distUnit').value=unit;el('distMetric').value=metric;el('distScope').value=scope;
      el('distMetric').onchange();
      let d=distribution,expected=scope==='group'?run.done:run.closed;
      check(d.rows.length===expected&&d.bins.flatMap(b=>b.rows).length===expected,'closed counts');
      check(Math.abs(d.bins.reduce((s,b)=>s+b.sum,1000+run.openNet)-run.ending)<.00001,'distribution net');
      check(Math.abs(100*d.rows.filter(r=>r.net>0).length/expected-(scope==='group'?run.runHit:run.hit))<.000001,'winner share');
      check(document.documentElement.scrollWidth<=innerWidth+1,'dist width');
      check(d.bins.every(b=>b.rows.every(r=>(r.x<0)===(b.i<9)&&r.bin===b)),'sign and bucket');
      const busy=d.bins.reduce((b,y)=>b.rows.length>=y.rows.length?b:y);
      check(busy.button.firstChild.getBoundingClientRect().height>0,'visible histogram');
      busy.button.onpointerenter();check(el('distRead').innerText.includes(busy.label),'range hover');
      busy.button.click();check(index===busy.rows[0].first&&busy.button.classList.contains('active'),'first in bucket');
      if(busy.rows.length>1){
       el('distNext').click();check(index===busy.rows[1].first,'next in bucket');
       el('distPrev').click();check(index===busy.rows[0].first,'prev in bucket')
      }
      if(scope==='group'&&days===365&&k==='hour'){
       check(d.rows.length===222&&d.rows.filter(r=>r.net>0).length===31,'365 groups');
       check(Math.abs(d.all.get(35).net-32.41320384673706)<1e-7,'position net');
       if(unit==='usdt'){
        d.bins[17].button.click();check(index===247,'tail click');
        check(el('distSummary').innerText.includes('−0.248')||el('distSummary').innerText.includes('-0.248'),'position median')
       }
      }
     }
    }
   }
   check(span.days===days&&span.start===N*5-days*1440&&span.end===N*5,'entire period');
   check(span.byLot.length===fills.length&&span.events.length===fills.length+span.byExit.size,'scale events');
   check(span.byExit.size===new Set(fills.filter(f=>f.closed).map(f=>f.group)).size,'one exit per closed position');
   const expectedLots=fills.filter(x=>!x.closed);
   check(Math.abs(span.events.at(-1).after-expectedLots.reduce((n,x)=>n+x.q*x.dir,0))<1e-9,'final exposure');
   let nHeld=0,netHeld=0;
   for(let ev of span.events){
    if(ev.add){let f=fills[ev.id];nHeld+=f.dir;netHeld+=f.q*f.dir;check(f.at===ev.minute,'fill time')}
    else{check(ev.n===Math.abs(nHeld)&&fills[ev.id].ext===ev.minute,'full exit');nHeld=0;netHeld=0}
    check(ev.lots===nHeld&&Math.abs(ev.after-netHeld)<1e-9,'steps')
   }
   check(span.times.length===days*288+1+span.events.length,'all times');
   check(span.times[0]===span.start&&span.times.at(-1)===span.end,'first and final mark');
   check(Math.abs(span.account.at(-1)-run.ending)<1.e-7,'end equity');
   const testPanel=panels.find(s=>s.step===5);
   let checkIndex=0,ledger=1000;
   for(let j=0;j<span.times.length;j++){
    const m=span.times[j];
    if(j)check(m>=span.times[j-1],'time order');
    if(m%5===0){
     check(span.price[j]===testPanel.p[ix(testPanel,m)*8+7]/100,'ETH perp close');
     if((m-span.start)%60===0)check(Math.abs(span.account[j]-hourly[checkIndex++])<1e-6,'hourly equity');
    }
   }
   check(checkIndex===hourly.length,'matched all hours');
   for(const ev of span.events){
    const f=fills[ev.id],v=span.account[ev.index];
    check(span.times[ev.index]===ev.minute&&span.price[ev.index]===(ev.add?f.p:f.z),'event price');
    if(ev.add)check(Math.abs(v-f.pre+.0005*f.p*f.q)<1e-6,'fee on addition');
    else{
     ledger+=fills.filter(l=>l.group===ev.group).reduce((n,l)=>n+l.net,0);
     check(Math.abs(v-ledger)<1e-6,'exit agrees with cumulative closed P&L')
    }
   }
   const cv=el('expCanvas');
   cv.onpointermove({offsetX:span.x(span.end),offsetY:10});
   check(feed===0&&el('expFeed').value==='0'&&el('mode').value==='0','spot by default');
   check(el('pxLive').innerText.includes(fixed(testPanel.p[ix(testPanel,span.end)*8+3]/100)),'latest spot');
   check(span.series.ohlc.bars.length>15,'candles');
   const lastOHLC=span.series.ohlc.bars.at(-1);
   check(lastOHLC.c===span.spot.at(-1)&&lastOHLC.to===span.end,'last spot candle');
   const stateBefore=span.account,actualBefore=run.ending;
   el('expFeed').value='4';el('expFeed').dispatchEvent(new Event('change'));
   check(el('mode').value==='4'&&feed===4&&span.account===stateBefore&&run.ending===actualBefore,'feed preserves replay');
   cv.onpointermove({offsetX:span.x(span.end),offsetY:10});
   check(el('pxLive').innerText.includes('1,450.51')&&el('eqLive').innerText.includes(fixed(run.ending)),'last price and equity');
   check(el('expRead').innerText.includes(stamp(span.end)),'inspect end');
   cv.onpointermove({offsetX:span.x(span.start),offsetY:span.positionTop-10});
   check(el('eqLive').innerText.includes('1,000.00')&&el('expSize').innerText==='Flat','inspect start');
   cv.onpointerleave();
   check(el('eqDot').style.left===el('pxDot').style.left&&el('eqDot').style.left===el('expPoint').style.left,'same cursor');
   check(span.py(span.price[0])<span.ey(span.account[0])&&span.ey(span.account[0])<span.y(0),'stacked charts');
   check(span.series.px.path.includes(span.price.indexOf(span.series.px.hi))||span.series.px.path.some(j=>span.price[j]===span.series.px.hi),'visible peak');
   check(span.series.eq.path.some(j=>span.account[j]===span.series.eq.lo),'visible trough');
   el('mode').value='0';el('mode').dispatchEvent(new Event('change'));
   check(el('expFeed').value==='0'&&span.series.px.a===span.spot,'mirror price controls');
   if(days===365&&(k==='hour'||k==='day')){
    check(el('expLong').innerText.includes(k==='hour'?'0.333':'0.707')&&el('expShort').innerText.includes(k==='hour'?'0.388':'1.067'),'year extremes');
    check(el('expEnd').innerText.includes(k==='hour'?'0.000':'0.241'),'ending amount');
    check(span.events.length===(k==='hour'?1515:1351),'annual actions');
    const peak=span.events.reduce((a,b)=>a.after<b.after?a:b);
    cv.onpointermove({offsetX:span.x(peak.minute)});
    check(el('expRead').innerText.includes(stamp(peak.minute)),'hover event');
    cv.onpointerleave();
    el('expShort').click();check(index===peak.id&&t.group===peak.group,'peak click');
    const close=span.byExit.get(peak.group);
    if(close){
     dragSpan=span.x(close.minute);cv.onpointerup({offsetX:dragSpan,isPrimary:true});
     check(span.selected.minute===close.minute&&el('expRead').innerText.includes('Close'),'jump to close');
    }
    el('expPrev').click();let old=span.selected.k;el('expNext').click();check(span.selected.k===old+1,'step both ways');
    cv.onkeydown({key:'Home',preventDefault:()=>{}});check(index===0,'first');
    cv.onkeydown({key:'End',preventDefault:()=>{}});check(span.selected===span.events.at(-1),'last');
    el('expAll').click();check(L===first&&R===N&&el('expAll').getAttribute('aria-pressed')==='true','all candles');
    dragSpan=span.x(span.start+35*1440);cv.onpointerup({offsetX:span.x(span.start+49*1440),isPrimary:true});
    check(Math.abs(L-first-35*288)<=1&&R-L===14*288,'drag range');
    check(span.linked&&span.right===5*R&&span.left===5*L,'linked view');
    const w0=R-L,start0=L,ordered=span.events.length;
    function scroll(canvas,x,y,shift=false,mode=0){
     const evt=new WheelEvent('wheel',{deltaX:x,deltaY:y,deltaMode:mode,shiftKey:shift,bubbles:true,cancelable:true});
     canvas.dispatchEvent(evt);
     check(evt.defaultPrevented,'horizontal motion captured')
    }
    for(let p of panels){
     const at=L;
     scroll(p.price,27,1);
     check(L>at&&R-L===w0&&span.left===L*5&&span.right===R*5,'price pan');
     const after=L;scroll(p.macd,0,-1,true,1);
     check(L<after&&R-L===w0,'shift pan');
     for(const frame of panels)check(frame.start===ix(frame,5*L)&&frame.stop===ix(frame,5*R),'pan synced');
    }
    const backup=L;scroll(cv,40,0);check(L>backup&&R-L===w0,'overview scroll');
    const ov=el('overviewScroll').querySelector('input');
    ov.value=ov.max;ov.dispatchEvent(new Event('input'));
    check(R===N&&span.right===span.end,'end clamp');
    scroll(cv,40,0);check(R===N,'right boundary');
    el('candleScroll').querySelector('.back').click();check(R<N,'earlier arrow');
    ov.value=ov.min;ov.dispatchEvent(new Event('input'));
    check(L===first&&span.left===span.start,'start clamp');
    scroll(panels[0].price,-15,0);
    check(L===first&&R-L===w0&&span.events.length===ordered,'left edge and unchanged lots');
    el('expInZoom').click();check(R-L===w0/2&&span.right-span.left===w0*2.5,'zoom overview');
    el('expOutZoom').click();check(R-L===w0,'zoom back');
    el('expShape').value='line';el('expShape').onchange();check(el('pxLabel').textContent==='ETH spot','line');
    el('expShape').value='candles';el('expShape').onchange();
    check(el('pxLabel').textContent.includes('·'),'resolution');
    el('expFit').click();
    check(visible(span.selected.minute),'fit position');
    el('expUnit').value='lots';el('expUnit').onchange();
    check(span.max===(k==='hour'?36:107),'lot peak');
    el('expUnit').value='eth';el('expUnit').onchange();
    check(document.documentElement.scrollWidth<=innerWidth+1,'overview width');
   }
   let decisions=new Map(source);
   check(source.length===decisions.size,'unique signal');
   for(let m=first*5;m<N*5;m+=5){
    let sign=sideOf(panels[4].states[ix(panels[4],m)]);
    let match=sign&&panels.every(s=>sideOf(s.states[ix(s,m)])===sign);
    check((decisions.get(m)||0)===(match?sign:0),'signal alignment')
   }
   el('weeks').click();check((R-L)===14*288,'two weeks');el('fit').click();
   for(let f of fills){
    check(decisions.get(f.at-1)===f.dir&&(!run.gate||dayAt(f.at-1)[4]===f.dir),'daily');
    check(panels.every(s=>sideOf(s.states[ix(s,f.at-1)])===f.dir),'5/5');
    check(Math.abs(f.net-f.tpNet-f.endNet)<.00001,'pieces');
    check(f.tp<0&&Math.abs(f.endQ-f.q)<1e-9,'no TP');
    if(f.closed&&f.why===7){
     const countVotes=(m,dir)=>panels.filter(s=>sideOf(s.states[ix(s,m)])===dir).length;
     const end=m=>k==='fourHour'?sideOf(panels[3].states[ix(panels[3],m)])!==f.dir:
       k==='fourAgainst'?countVotes(m,-f.dir)>=4:countVotes(m,f.dir)<(k==='fourLeft'?4:5);
     check(end(f.mark)&&!end(f.mark-5)&&reason[7]!==''&&f.mark+1<=f.ext,'alternative vote exit');
     if(k==='fourHour')check((db.base+f.mark)%240===0,'4h boundary')
    }else if(f.closed){
     const hour=panels.find(s=>s.tf===(k==='hour'?'1h':'1D')),prev=hour.states[ix(hour,f.mark-5)],curr=hour.states[ix(hour,f.mark)],vote=sideOf(curr);
     check((db.base+f.mark)%hour.step===0,'completed interval');
     if(k==='hour'||k==='day')check(vote!==f.dir&&sideOf(prev)===f.dir,'hourly turn');
     if(k==='state')check(curr!==prev,'state change');
     if(k==='opposite')check(vote===-f.dir,'opposite');
     if(k==='day')check(f.why===8,'daily reason');
    }
    if(k!=='ideal')check(Math.abs(f.q*1000-Math.round(f.q*1000))<1e-8,'step');
    if(f.tp>=0)check(Math.abs(f.unit-f.tpQ)<1e-8,'one out');
    if(run.extras)check(Math.abs(f.prior+(dayAt(f.at-1)[4]===f.dir?f.unit*1000:0)-f.after-(f.q-f.unit)*1e5)<1e-7,'credit')
   }
   let before=R-L;el('in').click();check(R-L<before,'zoom');el('fit').click();
   for(let s of panels){
    s.macd.onpointermove({offsetX:80});
    check(focus>=L&&focus<=R,'pointer');
    check(el('macro').innerText.includes('1D MACD')&&el('holding').innerText.includes('ETH'),'stock');
    check(s.sel('ticks').innerText.includes('MA60')&&s.sel('osc').innerText.includes('Hist'),'MA and MACD');
    s.macd.onpointerleave();
   }
   el('best').click();el('worst').click();el('latest').click();check(el('next').disabled,'last')
  }
 }
 el('distScope').value='group';el('distUnit').value='usdt';el('distMetric').value='count';
 el('preset').value='hour';select(365);
 check(el('take').hidden&&t.tp<0&&t.endQ===t.q&&fills.length===1293&&source.length===1301,'signal exit');
 el('exit').click();check(el('ticker').innerText.includes('1h turn'),'hourly exit');
 el('entry').click();check(el('ticker').innerText.includes('Entry signal')&&el('ticker').innerText.includes('5/5'),'entry');
 check(el('stats').innerText.includes('+2.61%'),'365 days');
 show(247);check(t.group===35&&el('detail').innerText.includes('Lot 1 of 36')&&el('macro').innerText.includes('SELL'),'best group');
 show(25);
 check(el('detail').innerText.includes('Lot 1 of')&&el('unit').innerText.includes('Hourly S'),'detail');
 el('preset').value='day';select(365);
 check(distribution.rows.length===58&&distribution.rows.filter(r=>r.net>0).length===9,'daily positions');
 check(el('stats').innerText.includes('-14.02%')&&el('distSummary').innerText.includes('-7.83'),'mark');
 el('latest').click();check(!t.closed&&!distribution.selected.bin&&el('distRead').innerText.includes('Open position'),'open');
 el('distScope').value='lot';el('distScope').onchange();
 check(distribution.rows.length===1276&&!distribution.selected.bin,'closed lots only');
 el('distScope').value='group';el('distScope').onchange();select(365);
 el('exit').click();check(el('ticker').innerText.includes('1D turn')&&el('ticker').innerText.includes('09:00'),'daily exit');
 el('entry').click();check(el('ticker').innerText.includes('5/5'),'daily entry');
 parent.postMessage('PASS','*')
}catch(e){parent.postMessage('FAIL '+e.stack,'*')}
"""
with tempfile.TemporaryDirectory(prefix='swing-policy-ui-') as temp:
 path=Path(temp)/'try.html'
 local=Path(temp)/'study.html'
 subprocess.run(['cp','-c',str(base/'trades.html'),str(local)],check=True)
 with local.open('r+b') as f:
  f.seek(-4096,2);tail=f.read()
  assert b'/*QA*/' in tail
  f.seek(-4096,2);f.write(tail.replace(b'/*QA*/',script.replace('const count=q=>','check(innerWidth===Number(location.hash.slice(1)),"viewport");const count=q=>').encode()))
 for w,h in [(1120,1330),(390,1710)]:
  if len(sys.argv)>1 and str(w) not in sys.argv:continue
  page='<!doctype html><html><head><title>WAIT</title></head><body style="margin:0;overflow:hidden"><script>onmessage=e=>{if(e.source===frames[0]){document.title=e.data;if(e.data!=="PASS")document.body.textContent=e.data}}</script><iframe style="border:0;width:'+str(w)+'px;height:4610px" src="study.html#'+str(w)+'"></iframe></body></html>'
  path.write_text(page)
  cmd=['/Applications/Google Chrome.app/Contents/MacOS/Google Chrome','--headless=new','--disable-gpu','--disk-cache-size=1048576','--disable-extensions','--no-default-browser-check','--disable-background-networking','--disable-component-update','--no-first-run','--disable-sync','--host-resolver-rules=MAP * ~NOTFOUND','--user-data-dir='+str(Path(temp)/('profile'+str(w))),'--window-size='+str(w)+','+str(h),'--virtual-time-budget=90000','--screenshot='+str(base/('view'+str(w)+'.png')),'--dump-dom',path.as_uri()]
  p=subprocess.run(cmd,capture_output=True,timeout=260,check=True)
  s=p.stdout.decode()
  print(w,'PASS' if '<title>PASS</title>' in s else s[-450:],flush=True)
  assert '<title>PASS</title>' in s
  assert (base/('view'+str(w)+'.png')).stat().st_size>10000
