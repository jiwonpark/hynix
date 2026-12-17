"""Validate price-pane trade overlays against simulated fills on both local replays."""
from pathlib import Path
import subprocess,tempfile
base=Path(__file__).resolve().parent
test="""
try{
 const check=(v,msg)=>{if(!v)throw Error(msg)};
 check(innerWidth===Number(location.hash.slice(1)),'viewport');
 const cv=el('expCanvas'),layer=el('tradeLayer'),pick=el('expTrades');
 const setMode=v=>{pick.value=v;pick.onchange()};
 const inspectVisible=()=>{
  const expected=span.events.filter(e=>e.minute>=span.left&&e.minute<=span.right&&shownTrade(e));
  check(expected.length===span.markers.length,'missing fills '+expected.length+' '+span.markers.length);
  for(let i=0;i<expected.length;i++){
   const m=span.markers[i],e=expected[i],f=fills[e.id];
   check(m.e===e&&m.price===(e.add?f.p:f.z)&&m.x===span.x(e.minute)&&m.y===span.py(m.price),'fill projection');
   check(m.side===(e.add?f.dir:-f.dir),'order side');
   if(!e.add)check(f.closed&&f.ext===e.minute&&e.n===fills.filter(q=>q.group===e.group).length,'group close');
   else if(!f.closed)check(!span.byExit.has(f.group),'mark is not an exit')
  }
 };
 const checkRange=()=>{
  const {x,y}=span.markers.find(p=>p.e.add);
  const pre=span.account;
  const p=span.markers.find(p=>p.e.add&&p.x===x&&p.y===y);
  hoverSpan(x,y);
  check(!el('tradeTip').hidden&&el('tradeTip').innerText.includes('Perp'),'tooltip');
  check(span.highlight&&span.highlight.minute===span.times[span.readIndex],'synced cursor');
  const [a,b]=[L,R];
  dragSpan=x;cv.onpointerup({offsetX:x,offsetY:y,button:0,pointerId:1});
  check(L===a&&R===b&&span.account===pre&&span.selected===span.highlight,'stable selection');
  check(el('tradeTip').getBoundingClientRect().right<=el('expFrame').getBoundingClientRect().right+1,'tip overflow')
 };
 check(pick.value==='all','default');
 for(const [name] of db.presets){
  el('preset').value=name;select(365);
  inspectVisible();
  const closedPositions=new Set(fills.filter(v=>v.closed).map(v=>v.group)).size;
  check(span.markers.length===run.n+closedPositions,'lots plus closes');
  setMode('positions');check(span.markers.length===run.runs+closedPositions,'only position opens and closes');
  setMode('off');check(!span.markers.length&&!span.highlight&&!span.triangles.length,'hide');
  setMode('all')
 }
 const k=db.presets.some(row=>row[0]==='fourHour')?'fourHour':'hour';
 el('preset').value=k;select(365);
 const chosen=fills.reduce((a,b,i)=>b.closed&&b.net>fills[a].net?i:a,0);
 show(chosen);el('expFit').click();inspectVisible();checkRange();
 const find=e=>span.markers.find(p=>p.e===e);
 const f=fills[chosen],entry=span.byLot[chosen],exit=span.byExit.get(f.group);
 readEvent(entry);
 check(span.triangles.length===1&&span.triangles[0].color===tone(f.net),'one realized triangle');
 check(span.triangles[0].path[0][0]===span.x(f.at)&&span.triangles[0].path[2][1]===span.py(f.z),'endpoints');
 const rgba=layer.getContext('2d').getImageData(0,0,layer.width,layer.height).data;
 check(rgba.some((v,i)=>i%4===3&&v>15&&v<100),'translucent overlay');
 const close=find(exit);
 hoverSpan(close.x+2,close.y);
 check(span.highlight===exit&&span.triangles.length===exit.n,'one triangle per closed lot');
 const net=fills.filter(v=>v.group===exit.group).reduce((a,v)=>a+v.net,0);
 check(el('tradeTip').innerText.includes(signed(net,3))&&el('tradeTip').innerText.includes('Position net'),'close profit');
 const oldY=find(entry).y;
 span.priceScale=1.5;paintSpan();inspectVisible();
 check(find(entry).y!==oldY,'vertical scaling');
 for(const feed0 of ['4','0']){
  el('expFeed').value=feed0;el('expFeed').onchange({target:el('expFeed')});
  el('expShape').value=feed0==='0'?'candles':'line';el('expShape').onchange();inspectVisible()
 }
 span.priceScale=1;paintSpan();inspectVisible();
 check(document.documentElement.scrollWidth<=innerWidth+1,'layout');
 const m=find(entry);
 hoverSpan(m.x,m.y);
 document.querySelector('main').style.transform='translateY('+(-el('exposure').offsetTop+8)+'px)';
 document.body.getBoundingClientRect();
 parent.postMessage('PASS','*')
}catch(e){parent.postMessage('FAIL '+e+' '+e.stack,'*')}
"""
with tempfile.TemporaryDirectory(prefix='macd-trades-') as d:
 for target,w in [(base,1280),(base,390),(base.parent/'swing-macd-five',1120)]:
  path=Path(d)/'test.html'
  path.write_text((target/'trades.html').read_text().replace('/*QA*/',test))
  frame=Path(d)/'frame.html'
  frame.write_text('<!doctype html><html><head><title>WAIT</title></head><body style="margin:0;overflow:hidden"><script>onmessage=e=>{if(e.source===frames[0])document.title=e.data}</script><iframe style="border:0;width:'+str(w)+'px;height:1020px" src="test.html#'+str(w)+'"></iframe></body></html>')
  cmd=['/Applications/Google Chrome.app/Contents/MacOS/Google Chrome','--headless=new','--disable-gpu','--disable-extensions','--disable-background-networking','--disable-component-update','--no-first-run','--disable-sync','--host-resolver-rules=MAP * ~NOTFOUND','--user-data-dir='+str(Path(d)/str(w)),'--window-size='+str(w)+',1050','--virtual-time-budget=15000','--run-all-compositor-stages-before-draw','--screenshot='+str(target/('trades-'+str(w)+'.png')),'--dump-dom',frame.as_uri()]
  result=subprocess.run(cmd,check=True,capture_output=True,timeout=110)
  title=result.stdout.split(b'<title>',1)[1].split(b'</title>',1)[0]
  print(target.name,w,title[:200],flush=True)
  assert title==b'PASS'
