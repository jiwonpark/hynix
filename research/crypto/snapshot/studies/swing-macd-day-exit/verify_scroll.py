from pathlib import Path
import subprocess,tempfile
base=Path(__file__).resolve().parent
with tempfile.TemporaryDirectory(prefix='macd-exits-') as d:
 for name,anchor in [('exit-4h','fourHour'),('exit-votes','fourLeft')]:
  js="""
  try{
   if(el('preset').value!==location.hash.slice(1)||feed!==0)throw Error('preset');
   const order=fills.findIndex(a=>a.at>span.start+200*1440);
   show(order);range(t.at/5,120);
   let begin=L;
   panels[0].price.dispatchEvent(new WheelEvent('wheel',{deltaX:40,deltaY:0,bubbles:true,cancelable:true}));
   if(L<=begin || R-L!==120 || !panels.every(s=>s.start===ix(s,L*5)))throw Error('pan');
   if(!el('exit').textContent.trim()||panels.some(s=>!s.sel('ticks').innerText.includes('MA60')))throw Error('missing labels');
   const target=location.hash==='#fourHour'?el('stage'):el('exposure');
   if(target===el('exposure'))el('expFit').click();
   for(const panel of panels){
    const ctx=panel.price.getContext('2d'),data=ctx.getImageData(0,0,ctx.canvas.width,ctx.canvas.height).data;
    if(!data.some((v,i)=>i%4===0&&v>180))throw Error('empty candle panel')
   }
   const main=document.querySelector('main');
   main.style.transform='translateY('+(-target.offsetTop+8)+'px)';
   document.body.style.overflow='hidden';
   document.body.getBoundingClientRect();
   document.title='PASS'
  }catch(e){document.title='FAIL '+e}
  """
  path=Path(d)/'verify.html'
  path.write_text((base/'trades.html').read_text().replace('/*QA*/',js))
  cmd=['/Applications/Google Chrome.app/Contents/MacOS/Google Chrome','--headless=new','--disable-gpu','--run-all-compositor-stages-before-draw','--disable-threaded-animation','--disk-cache-size=1048576','--disable-extensions','--no-default-browser-check','--disable-background-networking','--disable-component-update','--no-first-run','--disable-sync','--host-resolver-rules=MAP * ~NOTFOUND','--user-data-dir='+str(Path(d)/name),'--window-size=1280,1080','--virtual-time-budget=15000','--screenshot='+str(base/(name+'.png')),'--dump-dom',path.as_uri()+'#'+anchor]
  r=subprocess.run(cmd,capture_output=True,timeout=80,check=True)
  print(name,r.stdout[:240])
  assert b'<title>PASS</title>' in r.stdout
  assert (base/(name+'.png')).stat().st_size>40000
