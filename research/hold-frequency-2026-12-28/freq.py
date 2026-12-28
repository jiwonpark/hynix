"""Hourly rule search using the frozen six-coin Hold backtester."""
from pathlib import Path
from functools import lru_cache
import numpy as np,pandas as pd
from playback import execute
import compare_hold as m
from experiment import signed
prev=Path(__file__).resolve().parent.parent/'hold-clock-20261228'
follow=pd.read_csv(prev/'followup.csv').set_index(['window','rule','case'])
wins=list(m.sim.windows)
def lag(a,k):
    return np.r_[np.repeat(a[:1],k,axis=0),a[:-k]]
def avg(a,k):
    z=np.vstack([np.zeros_like(a[:1]),np.cumsum(a,0)])
    i=np.arange(1,len(z));return (z[i]-z[(i-k).clip(min=0)])/np.minimum(i,k)[:,None]
def npz(p):
    with np.load(p) as d:return dict(d)
def busy(d):
    # Prior strategy requests, never a fill, balance or live position.
    active=d['launch']!=0
    h=np.arange(len(active))[:,None];j=np.arange(6)
    last=np.maximum.accumulate(np.where(active,h,-1),axis=0)
    side=np.sign(d['weight'][last.clip(min=0),j])
    keep=((d['keep']&1>0)&(side>0))|((d['keep']&2>0)&(side<0))
    off=np.maximum.accumulate(np.where(~keep&~active,h,-1),axis=0)
    return last>off
def base(w,rb=0,parent='vote'):
    d=npz(prev/f'vote-{w}-{rb}.npz')
    if parent=='hold':
        a=m.display[w+str(rb)+'_weights'].copy()
        s=m.display[w+str(rb)+'_slow']
        a+=-np.sign(avg(s.astype(float),96))*(a!=0)*m.h.BASE*.1
        a[abs(a)<1e-12]=0.
        np.testing.assert_allclose(d['weight'],.99*a,atol=1e-12)
        d.update(weight=a,keep=d['base'])
    d['busy']=busy(d)
    return d
def inputs(w,x,d,rb=0):
    t=d['t'];q=(t-rb*12).clip(min=0)
    px=np.log(x['price'][q]); r=px-lag(px,1)
    vol=np.sqrt(lag(avg(r*r,168),4)).clip(min=.001)
    day=px-lag(px,24);week=px-lag(px,168)
    r4=px-lag(px,4)
    z=r/vol;z4=r4/(vol*2)
    rel=r4-r4.mean(1,keepdims=True)
    rel4=rel/(2*np.sqrt(lag(avg((r-r.mean(1,keepdims=True))**2,168),4)).clip(min=.001))
    tape=x['flow'].sum(2)
    cum=np.r_[np.zeros((1,6)),np.cumsum(tape,axis=0)]
    v=cum[q]-cum[(q-12).clip(min=0)]
    rv=v/lag(avg(v,168),1).clip(min=1)
    breadth=d['raw'].sum(1,keepdims=True)-d['raw']
    follow=np.sign(breadth)
    big=abs(breadth)>=2
    small=np.sign(d['raw'][:,[0]]+d['raw'][:,[1]])
    trend=np.sign(week)
    ret15=px-np.log(x['price'][(q-3).clip(min=0)])
    after=np.sign(lag(breadth,1))
    f={}
    def add(name,side,cond):
        sig=np.where(cond,side,0).astype('i1')
        sig[:172+rb]=0
        # Strategy precedence on simultaneous raw signals. No account checks.
        f[name]=np.where(d['raw']==0,sig,0).astype('i1')
    add('broad',follow,big)
    add('laggard',follow,big&(rel*follow<0))
    add('opposite',follow,big&(r4*follow<0))
    add('majors',small,(small!=0)&(rel*small<0))
    add('dip',after,(abs(lag(breadth,1))>=2)&(r*after<0))
    add('fade1',-np.sign(r),abs(z)>2)
    add('fade4',-np.sign(r4),abs(z4)>2)
    add('quiet',-np.sign(r),(abs(z)>2)&(rv<1.5))
    add('climax',-np.sign(r),(abs(z)>2)&(rv>2))
    add('turn',-np.sign(r4),(abs(z4)>2)&(ret15*r4<0))
    add('relative',-np.sign(rel4),abs(rel4)>2)
    add('reltrend',trend,(rel4*trend<-1.5)&(day*trend>0))
    add('pullback',trend,(z*trend<-1.5)&(day*trend>0))
    add('pullback4',trend,(z4*trend<-1.5)&(day*trend>0))
    add('follow4',np.sign(r4),(abs(z4)>2)&(rv>1.5))
    add('absorb',-np.sign(r4),(rv>2)&(abs(z4)>1)&(r*r4<0))
    return f
def extras(d,x,sig,tp=.006,sl=.03,life=24,dial=.10,rb=0):
    t=d['t'];w=d['weight'];main=d['busy'];price=x['price']
    weight=np.zeros_like(w)
    duration=np.zeros_like(d['dur'])
    origin=np.full_like(weight,-1,dtype='i8')
    finish=np.zeros(6,int)
    cap=(3-np.abs(w).sum(1)).clip(min=0)
    # Clock runs from the first auxiliary call, independent of actual orders.
    for i,j in zip(*np.nonzero((sig!=0)&(~main))):
        if i<finish[j]:continue
        k=t[i];side=sig[i,j]
        stop=min(len(price)-1,k+12*life)
        end=min(i+life,len(t))
        cut=np.flatnonzero(main[i:end,j])
        if len(cut):
            end=i+int(cut[0])
            stop=min(stop,t[end])
        # Sampled exit prices through each completed bar. The delayed entry case
        # still uses then-observable five-minute closes for live exit management.
        path=(price[k+1:stop+1,j]/price[k,j]-1)*side
        done=np.flatnonzero((path>=tp)|(path<=-sl))
        if len(done):
            stop=k+1+done[0]
            end=min(end,i+(stop-k+11)//12)
        finish[j]=end
        weight[i:end,j]=side
        origin[i:end,j]=i
        duration[i:end,j]=np.minimum(12,stop-t[i:end])
    assert not (main&(weight!=0)).any()
    weight*=np.minimum(dial,cap/np.maximum(abs(weight).sum(1),1))[:,None]
    signals=np.where(d['raw']==0,sig,d['raw'])
    return dict(d,weight=w+weight,dur=np.where(main,d['dur'],duration),keep=np.where(main,d['keep'],0).astype('u1'),
                raw=signals,extra=sig,origin=origin)
def execute_one(w,x,d,case='base',audit=False):
    z,_,_=execute(m.trade,m.sim.spec,x,d,m.sim.acct.cases[case])
    eq=z[:,18]
    ex,stress=m.sim.risk.verdict(w,x,z,case,m.sim.limits(w))
    assert not any(ex[k] for k in ['uncovered_entries','realized_after_fail','extreme_fail','depleted'])
    tr=[(j,a) for j in range(6) for a in m.legs(x,z,j,case)[0]]
    closed=[v for j,v in tr if not v[11]]
    ent=np.array([int(v[0]) for j,v in tr])
    total=sum(a[8] for j,a in tr)
    assert abs(total-eq[-1]+1000)<1.e-5
    size=len(closed);won=sum(v[8]>0 for v in closed)
    first,days=m.sim.windows[w]
    ix=m.sim.periods(first,days)
    row=dict(window=w,case=case,entries=len(ent),per_day=len(ent)/days,closed=size,won=won,win=100*won/size,
             days=int(len(np.unique(ent//288))),signals=int(np.count_nonzero(d['raw'])),fills=int(np.count_nonzero(z[:,12:18])),
             net=eq[-1]/10-100,dd=ex['stress_dd'],dd_close=100*(eq/np.maximum.accumulate(eq)-1).min(),
             peak=ex['peak_after'],losses=int((np.diff(eq[ix['month']])<0).sum()))
    if audit:
        r=m.sim.acct.trades(x,z,case)
        assert row['entries']==r['entries'] and r['fills']==row['fills']
        row.update(fee=r['fee'],fund=r['fund'],turnover=r['turnover'])
    return row,z,tr
def validate(w,name,row):
    gold=follow.loc[w,'hold' if name=='hold' else 'confirm_99',row['case']]
    np.testing.assert_allclose([row[k] for k in ['entries','closed','win','net','dd','signals','fills']],
        [gold[k] for k in ['entries','closed','win_pct','net_pct','max_dd','signals','fills']],rtol=1e-9,atol=1e-6)
def summarize(d):
    a=d.pivot(index='rule',columns='window',values=['net','dd','entries','win'])
    b=a-a.loc['hold']
    print(pd.concat([(b>1e-6).sum(1).rename('pass'),b.T.groupby(level=0).min().T,a['entries'].sum(1).rename('n')],axis=1).sort_values(['pass','net'],ascending=False).round(2).to_string())
def run():
    rec=[]
    for w in wins:
        x=m.sim.market(w)
        d=base(w)
        def check(name,q):
            row=execute_one(w,x,q)[0];row['rule']=name
            if name in ('hold','vote'):validate(w,name,row)
            rec.append(row)
            print(name,w,*[round(row[k],3) for k in ['entries','win','net','dd']],flush=True)
        check('hold',base(w,0,'hold'));check('vote',d)
        for key,sig in inputs(w,x,d).items():
            for tp in [.006,.01]:check(key+'_'+str(round(tp*1.e4)),extras(d,x,sig,tp=tp))
        pd.DataFrame(rec).to_csv('phase1.csv',index=False)
        m.sim.market.cache_clear();m.sim.limits.cache_clear()
        del x
    summarize(pd.DataFrame(rec))
if __name__=='__main__':run()
