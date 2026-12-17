"""Check pointer, wheel, moving averages and spot MACD on both self-contained ETH replays."""
from pathlib import Path
import subprocess,tempfile
base=Path(__file__).resolve().parent
test="""
try{
 const cv=el('expCanvas'),w=cv.clientWidth,px=f=>8+(w-62)*f;
 const check=(v,msg)=>{if(!v)throw Error(msg)};
 const wheel=(f,dy,extra={})=>{
  let seen=false;
  cv.onwheel({deltaY:dy,deltaX:0,offsetX:px(f),offsetY:110,preventDefault:()=>{seen=true},...extra});
  check(seen,'scroll intercepted')
 };
 const synch=()=>check(span.left===L*5&&span.right===R*5&&panels.every(s=>s.start===ix(s,L*5)&&s.stop===ix(s,R*5)),'range sync');
 const at=f=>(span.left+f*(span.right-span.left))/5;
 check(span.oscPanel===panels[4]&&el('expOscTf').innerText.includes('1D'),'year MACD');
 const checkAverages=()=>{
  const {s,first,last,averages}=span.series.ohlc;
  check(s===span.oscPanel&&first>=59&&averages.length===3,'indicator panel warmup');
  const i=ix(s,span.times[span.readIndex]);
  for(const [j,n] of [7,24,60].entries()){
   const a=averages[j];
   check(a.path[0]===first&&a.path.at(-1)===last,'visible MA range');
   check(a.path.every((k,l)=>!l||k>a.path[l-1]),'MA time order');
   const raw=k=>{
    let value=0;
    for(let u=k-n+1;u<=k;u++)value+=s.p[8*u+3+feed];
    return value/(100*n)
   };
   for(const k of [first,last,i,Math.floor((first+last)/2)])check(a.values[k]===raw(k),'MA'+n+' on '+s.tf);
   check(avgButtons[j].firstElementChild.textContent===fixed(raw(i)),'MA readout '+n);
   check(a.lo<=a.values[i]&&a.hi>=a.values[i],'MA bounds');
   if(span.priceScale===1)check(span.py(a.lo)<span.oscTop&&span.py(a.hi)>23,'price scale includes MA')
  }
 };
 checkAverages();
 const pixels=()=>cv.getContext('2d').getImageData(0,24,cv.width,span.oscTop-25).data;
 const startPixels=pixels();
 for(const b of avgButtons){
  const [l,r]=[span.left,span.right];b.click();
  check(b.getAttribute('aria-pressed')==='false'&&pixels().some((p,k)=>p!==startPixels[k]),'toggle removes MA');
  b.click();check(l===span.left&&r===span.right&&b.getAttribute('aria-pressed')==='true','MA restored');
  checkAverages()
 }
 check(el('avgKey').scrollWidth<=el('avgKey').clientWidth+1,'MA legend overflow');
 const old=at(.27);
 wheel(.27,-120);synch();
 check(R-L<N-first&&Math.abs(at(.27)-old)<1,'wheel anchor');
 const wi=R-L;
 wheel(.4,-16,{ctrlKey:true});check(R-L<wi,'trackpad');synch();
 const length=R-L,prior=L;
 wheel(.4,0,{deltaX:14});check(L>prior&&R-L===length,'trackpad pan');synch();
 const pointer=(id,f,y=100)=>({button:0,pointerId:id,offsetX:px(f),offsetY:y,isPrimary:id===1});
 const fn=cv.setPointerCapture;cv.setPointerCapture=()=>{};
 cv.onpointerdown(pointer(1,.6));cv.onpointermove(pointer(1,.51));cv.onpointerup(pointer(1,.51));
 check(L>prior&&R-L===length,'drag pan');synch();checkAverages();
 const oldMid=at(.5);
 cv.onpointerdown(pointer(1,.25));cv.onpointerdown(pointer(2,.75));
 cv.onpointermove(pointer(1,.1));cv.onpointermove(pointer(2,.9));
 cv.onpointerup(pointer(2,.9));cv.onpointerup(pointer(1,.1));
 check(Math.abs(at(.5)-oldMid)<1&&Math.abs(R-L-length*.625)<1,'pinch location');synch();
 const before=R-L;
 cv.onpointerdown({...pointer(1,.2),shiftKey:true});cv.onpointermove(pointer(1,.7));cv.onpointerup(pointer(1,.7));
 check(Math.abs(R-L-before*.5)<1,'select zoom');synch();
 const yscale=span.py(1000)-span.py(2000),pre=L;
 cv.onpointerdown(pointer(1,1.01,60));cv.onpointermove(pointer(1,1.01,100));cv.onpointerup(pointer(1,1.01,100));
 check(yscale>span.py(1000)-span.py(2000)&&pre===L,'price scale');
 cv.ondblclick(pointer(1,1.01));check(span.priceScale===1,'price scale reset');
 cv.setPointerCapture=fn;
 const fixedAccount=span.account;
 for(const s of panels){
  el('expTf').value=s.step;el('expTf').onchange();synch();
  check(span.oscPanel===s&&span.series.ohlc.step===s.step,'candle and indicator interval');
  const head=el('oscHead');check(head.scrollWidth<=head.clientWidth+1,'readout overflow');
  const q=span.series.ohlc;
  for(const b of q.bars.slice(1,-1)){
   const idx=ix(s,b.to);
   check(b.c===s.p[8*idx+3]/100&&b.to===timeOf(s,idx),'completed candle');
   cv.onpointermove({offsetX:span.x(b.to),offsetY:span.oscTop+40});
   check(span.oscIndex===idx&&span.times[span.readIndex]===b.to,'cursor at close '+s.tf);
   const a=s.osc[2*idx],v=s.osc[2*idx+1];
   check(el('expMac').textContent===signed(a,3)&&el('expSig').textContent===signed(v,3)&&el('expHist').textContent===signed(a-v,3),'MACD readout');
   checkAverages();
   if(s.step>5){
    inspectHistory(span.x(b.to-5));check(span.oscIndex===idx-1,'no future MACD');checkAverages()
   }
  }
  checkAverages();
  el('expFeed').value='4';el('expFeed').onchange({target:el('expFeed')});
  checkAverages();
  check(span.account===fixedAccount&&span.oscPanel===s,'spot MACD with perpetual feed');
  el('expFeed').value='0';el('expFeed').onchange({target:el('expFeed')});
 }
 cv.ondblclick(pointer(1,.4));check(span.right-span.left===365*1440&&span.oscPanel===panels[4],'reset all');
 const ctx=cv.getContext('2d'),dy=cv.height/cv.clientHeight;
 const rgb=ctx.getImageData(0,Math.floor((span.oscTop+28)*dy),cv.width,Math.floor((span.band-38)*dy)).data;
 let cyan=0,orange=0,green=0,red=0;
 for(let i=0;i<rgb.length;i+=4){
  const r=rgb[i],g=rgb[i+1],b=rgb[i+2];
  if(b>180&&g>125&&r<140)cyan++;
  if(r>180&&g>120&&b<140)orange++;
  if(g>130&&g>r*1.5&&g>b*1.12)green++;
  if(r>140&&r>g*1.65&&b>90)red++
 }
 check(Math.min(cyan,orange,green,red)>5,'indicator pixels '+[cyan,orange,green,red]);
 document.title='PASS'
}catch(e){document.title='FAIL '+e}
"""
with tempfile.TemporaryDirectory(prefix='macd-motion-') as d:
 for target,w in [(base,1280),(base,390),(base.parent/'swing-macd-five',1120)]:
  path=Path(d)/'test.html'
  path.write_text((target/'trades.html').read_text().replace('/*QA*/',test))
  cmd=['/Applications/Google Chrome.app/Contents/MacOS/Google Chrome','--headless=new','--disable-gpu','--disable-extensions','--disable-background-networking','--disable-component-update','--no-first-run','--disable-sync','--host-resolver-rules=MAP * ~NOTFOUND','--user-data-dir='+str(Path(d)/str(w)),'--window-size='+str(w)+',1050','--virtual-time-budget=15000','--dump-dom',path.as_uri()]
  result=subprocess.run(cmd,check=True,capture_output=True,timeout=110)
  title=result.stdout.split(b'<title>',1)[1].split(b'</title>',1)[0]
  print(target.name,w,title[:200],flush=True)
  assert title==b'PASS'
