"""Attach 33 four-criterion research rows to the read-only Hold replay."""
import sys,os,json
from pathlib import Path
from types import SimpleNamespace
from functools import lru_cache
import numpy as np
here=Path(__file__).resolve().parent
sys.path.insert(0,str(here.parent/'hold-clock-20261228'))
import view as old
viewer=old.view
replay=old.replay
entries=json.loads((here/'entries.json').read_text())
for v in entries:
    item=v['item']
    assert item['id']==len(old.catalog['items'])
    old.catalog['items'].append(item)
    old.marks[item['rule']]=v['marks']
old.catalog['tried']+=119
assert len(replay.server.catalog['items'])==290
@lru_cache(2)
def path(r,k,i):
    row=entries[r-257]
    name=row['item']['design']['name']
    w=replay.windows[i]
    rb=int(k==5)
    x=viewer.market(w)
    d=old.inputs(i,rb).copy()
    with np.load(here/'pack'/f'{name}-{w}-{rb}.npz') as f:
        d.update(extra=f['extra'],weight=d['weight']+f['aux'],dur=f['dur'],keep=f['keep'])
    case=replay.cases[k]
    params=viewer.acct.cases['base' if rb else case]
    z,v,b=old.execute(replay.native,viewer.acct.spec,x,d,params)
    ledger=SimpleNamespace(**row['ledgers'][case+w])
    eq=z[:,18]
    np.testing.assert_allclose(eq[-1]/10-100,ledger.net,atol=1.e-7)
    assert np.count_nonzero(z[:,12:18])==ledger.fills
    assert np.count_nonzero(d['raw'])+np.count_nonzero(d['extra'])==ledger.signals
    idx=viewer.periods(*viewer.windows[w])
    ret=np.concatenate([100*np.diff(eq[idx[g]])/eq[idx[g][:-1]] for g in ['month','block']])
    np.testing.assert_allclose(ret,ledger.ret,atol=1.e-7)
    if i==0:np.testing.assert_allclose(eq[365*288],row['marks'][k])
    return (x,z,d['t'],d['raw'],ledger),v,b,params[0],d
def account(r,k,i):
    return old.account(r,k,i) if r<257 else path(r,k,i)[0]
viewer.compute=account
viewer.core.__globals__['compute']=account
def render(r,k,i,j):
    if r<257:return old.render(r,k,i,j)
    value=viewer.render(r,k,i,j)
    (_,z,t,raw,row),v,b,lag,d=path(r,k,i)
    pos=z[:-1,12+j];prior=pos.cumsum()-pos
    rights=np.zeros_like(prior,dtype='u1');rights[lag:]=b[:-lag,j]
    hold=((prior>0)&(rights&1!=0))|((prior<0)&(rights&2!=0))
    kept=np.where(hold,np.sign(prior),0).astype('i1')
    begin=np.flatnonzero(hold&(kept!=np.r_[0,kept[:-1]]))
    extra=d['extra'][:,j]
    value.update(secondary=np.c_[t,extra][extra!=0].tolist(),votes=d['launch'][:,j].tolist(),
        allvotes=row.signals,targets=v[t,j].tolist(),t0=int(t[0]),wait=b[t,j].tolist(),
        priceVote=d['vote'][:,j].tolist(),shortTerm=d['base'][:,j].tolist(),longTerm=d['longer'][:,j].tolist(),
        held=np.column_stack([begin,kept[begin]]).tolist(),duration=int(5*hold.sum()))
    assert value['signals']==np.c_[t[raw[:,j]!=0],raw[raw[:,j]!=0,j]].tolist()
    return value
replay.server.render=render
def patch(js):
    rep=old.serve.checked_replace
    js=rep(js,"const title=a=>","const title=a=>a.id>=257?a.design.label:")
    js=rep(js,"const uses=a=>","const uses=a=>a.id>=257?'Fixed rules + supervised trees, NN and ridge · No RL':")
    js=rep(js,'function description(a){',"""function description(a){if(a.id>=257)return '<strong class="blue">'+uses(a)+'</strong> · Hold at 99% size with 24/72h exits. '+a.design.signal+' '+a.design.terms+' Historical research.';""")
    js=rep(js,'function recoveryInfo(a){',"""function recoveryInfo(a){if(a.id>=257)return '<p>'+a.design.signal+' Sum the signed calls. Opposites cancel. Volatility is the RMS of 168 hourly log returns ending four hours ago, with a 0.1% floor. Normal hourly volume is the prior week’s mean. Skip the first 172 hours. An original breakout takes precedence. Mark all qualifying calls, including ones blocked from execution.</p><p>'+a.design.terms+' Recalculate size hourly. No clock resets on a repeated call. Use completed data with a delayed fill. These percentages apply to the signal price. Exposure, fees and actual fills change realized returns.</p><p>Original 4h breakout above 2 volatility units and 2× volume with 30-day directional filter. Size using prior trained trees and a neural net except on XRP. A favorable 8% close or 48h ends the primary request. For existing positions keep a supportive channel or a majority vote of 24h and 72h weekly ridge estimates plus the direction with more squared movement over 48 five-minute bars. Primary requests take precedence. Compare row 182, Hold · All idle hours. Historical search across 119 variants on reused dates. The gold reference is the older five-coin proxy.</p>';""")
    js=rep(js,'if(id===256){','if(id>=256){')
    js=rep(js,'if(item.id===256){','if(item.id>=256){')
    js=rep(js,"id>=215?' · Idle '","id>=257?' · Supplemental ':id>=215?' · Idle '")
    js=rep(js,"html('setup',title(item)+' · '+portfolio(item));","""html('setup',title(item)+' · '+portfolio(item));
    if(item.id>=257){
       const target=$('setup'),summary=document.createElement('div'),b=data.items[182].tests[scenario];
       summary.style.cssText='font-size:13px;line-height:1.65;margin:7px 0;color:var(--fg);font-weight:500';
       const days=[700,335,360][win],rate=n=>fmt(n/days,2),hit=x=>fmt(x,2)+'%';
       const count=item.tests.slice(0,5).reduce((n,t,k)=>n+t.net.filter((v,i)=>v>data.items[182].tests[k].net[i]&&t[metric()][i]>data.items[182].tests[k][metric()][i]&&t.entries[i]>t.holdEntries[i]&&t.win[i]>t.holdWin[i]).length,0);
       summary.textContent='All coins · Hold → selected  /  Openings '+a.holdEntries[win]+' → '+a.entries[win]+'  /  Per day '+rate(a.holdEntries[win])+' → '+rate(a.entries[win])+'  /  Win '+hit(a.holdWin[win])+' → '+hit(a.win[win])+'  /  Net '+hit(b.net[win])+' → '+hit(a.net[win])+'  /  DD '+hit(b[metric()][win])+' → '+hit(a[metric()][win])+'  /  All four improved in '+count+'/15 tests';
       target.appendChild(summary);
    }""")
    return js.encode()
for key in ['/annual.js','/replay.js']:old.assets[key]=patch(old.assets[key].decode())
old.assets['/catalog']=replay.server.encode(dict(old.catalog,firstYearEquity=old.marks,cv=old.cv))
if __name__=='__main__':
    port=int(os.environ.get('PORT','60192'))
    with old.ThreadingHTTPServer(('127.0.0.1',port),old.Extended) as http:
        print(f'http://127.0.0.1:{port}/archive?s=257&e=0&w=2&c=1&risk=dd&year=2026#chart',flush=True)
        http.serve_forever()
