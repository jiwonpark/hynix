from validate import *
from unittest.mock import patch
import zipfile,io,sys
h=m.h
def latest():
    raw=npz(m.root/'hold-thresholds-20261227/panel.npz')
    p={}
    with zipfile.ZipFile('market.zip') as z:
        names=z.namelist()
        def get(k):
            if k+'.npy' in names:return np.load(io.BytesIO(z.read(k+'.npy')),allow_pickle=False)
            a=raw[k]
            return np.frombuffer(z.read(k),a.dtype).reshape((-1,)+a.shape[1:])
        to=get('close_s')[-1]
        assert to==int(pd.Timestamp('2026-12-28T00:00Z').timestamp())
        delta=int((to-raw['close_s'][-1])//3600)
        assert 0<delta<36
        clock=npz('context.npz')
        assert clock['close_s'][-1]==to
        for k in raw:
            if k in clock:
                p[k]=clock[k]
                continue
            if k not in names and k+'.npy' not in names:continue
            v=get(k);count=delta*(12 if k in ('price','funding') else 1)
            np.testing.assert_allclose(raw[k][-6:],v[-count-6:-count],atol=1.e-7,rtol=1.e-6,err_msg=k)
            p[k]=np.concatenate([raw[k][count:],v[-count:]])
        assert np.all(np.diff(p['close_s'])==3600)
        bars=np.stack([np.frombuffer(z.read(sym[:-4]),dtype='d').reshape(-1,5) for sym in h.SYMBOLS],axis=1)
        np.testing.assert_array_equal(bars[:,:,0],np.repeat((to+np.arange(-len(bars),0)*300)[:,None],6,axis=1))
        np.testing.assert_allclose(bars[:,:,1],p['price'][-len(bars):],atol=1e-8)
        f=np.zeros((*p['funding'].shape,2))
        f[-len(bars):,:,0]=bars[:,:,4];f[-len(bars):,:,1]=bars[:,:,3]-bars[:,:,4]
    return p,f
def build(p,days):
    n=len(p['close_s']);t=np.arange(n)*12
    # Calculate earlier start clocks and matured release forecasts before starting flat.
    c=h.config()
    a=h.decide(p,c,days+10)
    other=h.decide(p,h.config(dict(hold_hours=72)),days+10)
    sv=signed(p,t,48)
    yes=a['keep'];long=other['keep']
    keep=(yes&long)|((yes|long)&(sv[...,None]*[1,-1]>0))
    d=dict(t=t,launch=np.sign(a['base']),keep=(keep[:,:,0]+2*keep[:,:,1]).astype('u1'),raw=a['signals'],
           weight=a['target']*.99,dur=(a['end']-t[:,None]).clip(0,12))
    d['busy']=busy(d)
    return a,d
def run_one(p,a,d,q,first,days):
    def flags(x):return np.stack([(x&1)>0,(x&2)>0],axis=-1)
    if q is None:dec=dict(a,first=first)
    else:
        mask=(d['weight']!=q['weight'])
        start=a['start'] if 'origin' not in q else np.where(mask,q['origin'],a['start'])
        dec=dict(a,target=q['weight'],signals=q['raw'],start=start,keep=flags(q['keep']),end=q['dur']+d['t'][:,None],first=first)
    with patch.object(h.gb,'chart_series',return_value={}),patch.object(h,'scanner',return_value={}):
        out=h.replay(p,dec,h.config(),days,5.)
    s=out['summary']
    closed=out['trades']
    return dict(entries=len(closed)+len(out['open_trades']),closed=len(closed),won=sum(v['net_pnl_usd']>0 for v in closed),
        win=100*sum(v['net_pnl_usd']>0 for v in closed)/len(closed),net=s['net_return_pct'],dd=s['max_drawdown_pct'],
        signals=s['entry_signals_count'],start=h.gb.fmt_kst(int(p['close_s'][first])),end=s['end_kst'],fills=s['simulated_fills_count'])
def test(w,days,names):
    if w=='later':
        p,f=latest()
        x=dict(price=p['price'],flow=f)
        first=len(p['close_s'])-1-24*days
    else:
        x,t,p,alt=m.setup(w)
        p['C1']=x['price'][t]
        x=dict(price=p['price'],flow=x['flow'][t[0]:t[-1]])
        first=0
    a,d=build(p,days)
    start=first
    if w!='later':
        # The archive can have a partial first hour. Use identical base signals.
        orig=base(w)
        d['t']=orig['t']
        np.testing.assert_array_equal(a['signals'],orig['raw'])
        np.testing.assert_array_equal(d['keep'],orig['keep'])
        x=m.sim.market(w)
    specs=tracks(d,x,0)
    d['t']=np.arange(len(p['close_s']))*12
    if w!='later':x=dict(price=p['price'],flow=x['flow'])
    for name in ['hold','vote']+names:
        if name=='hold':q=None
        elif name=='vote':q=d
        else:
            spec=specs[name]
            if w=='later':
                # Do not manufacture a signal until enough turnover history exists.
                spec[0][:first-8*24]=0
            q=form(d,x,spec)
        row=dict(window=w,rule=name,**run_one(p,a,d,q,start,days))
        print(row,flush=True)
        yield row
if __name__=='__main__':
    df=pd.read_csv('screen.csv')
    names=sorted(df[df.pass_all].rule.unique())
    if 'archive' not in sys.argv:
        pd.DataFrame(test('later',18,names)).to_csv('paper-later.csv',index=False)
    else:
        selected=sys.argv[2:]
        rows=[]
        for w in ['recent','middle','older']:
            for row in test(w,m.sim.windows[w][1],selected):
                rows.append(row)
                pd.DataFrame(rows).to_csv('paper-archive.csv',index=False)
            m.sim.market.cache_clear()
