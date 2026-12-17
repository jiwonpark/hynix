"""Verify cross sequences, target policy, accounts and every original calendar."""
from replay_cross import *
dual=capacity.dual
rules=list(stored('older')[1])
def cross_history():
    events=read('crosses')
    counts=read('counts').set_index(['window','coin','step','fast'])
    assert len(counts)==630 and len(events)==counts.golden.sum()+counts.death.sum()
    panels={w:(np.load(base/(w+'_panel.npz'))['votes'],stored(w)[0]) for w in s.fixed}
    for (w,c,t,n),event in events.groupby(['window','coin','step','fast'],sort=False):
        idx=event.decision.values;sign=event.side.values
        row=counts.loc[w,c,t,n];v,marks=panels[w];first,days=s.windows[w]
        assert (sign>0).sum()==row.golden and (sign<0).sum()==row.death
        assert (np.diff(idx)>0).all() and (np.diff(sign)!=0).all() and (np.abs(sign)==1).all()
        assert idx[0]>=0 and idx[-1]<days*1440 and ((idx+first)%t==0).all()
        # Rebuild each side from already recorded crossings for audit only.
        at=idx.searchsorted(marks,'right')
        np.testing.assert_array_equal(np.r_[-sign[0],sign][at],v[:,s.A.index(c),tf.index(t),fast.index(n)])
    for w,(vote,t) in panels.items():
        _,targets=stored(w)
        pieces=np.stack([vote[:,:,elapsed==k].mean(-1) for k in groups],axis=-1)
        S=pieces[:,:,groups>=1440].mean(-1).round(9)
        F=pieces[:,:,groups<1440].mean(-1).round(9)
        for key,threshold in [('pullback',S*F<0),('alignment',S*F>0),('rebound',(S*F>0)&(S*np.vstack((F[:1],F[:-1]))<=0)),('slow',abs(S)>0)]:
            # A new signed run begins after a flat or opposite slow vote.
            hits=(abs(S)>=.5)&threshold
            active=np.zeros_like(S)
            for j in range(6):
                for group in np.split(np.arange(len(t)),np.flatnonzero(np.diff(np.sign(S[:,j])))+1):
                    use=group[hits[group,j]]
                    if len(use):
                        a=use[0];b=group[-1]+1
                        active[a:b,j]=S[a:b,j]
            ref=2*active/np.maximum(1,abs(active).sum(axis=1,keepdims=True)/2)
            np.testing.assert_allclose(targets[key],ref,atol=1e-8)
    print('native crosses',len(events),flush=True)
def verify():
    cross_history()
    obs,p,summary,signals=map(read,('accounts','periods','summary','entry_signals'))
    assert (len(obs),len(p),len(summary))==(135,4005,45)
    assert set(obs.rule)==set(rules) and set(obs.case)==set(s.costs)
    assert len(signals)==8370 and not obs.duplicated(['window','rule','case']).any()
    assert not summary.duplicated(['rule','case']).any()
    same=lambda a,b:np.testing.assert_allclose(a,b,rtol=1.e-9,atol=1.e-7)
    assert (p.step==240).all() and (p.hours==4).all()
    for w in s.fixed:
        first,days=s.windows[w]
        t,v=stored(w)
        sig=signals[signals.window==w]
        np.testing.assert_array_equal(sig.decision,t)
        for k,h in v.items():
            np.testing.assert_array_equal(sig[[k+'_'+c for c in s.A]].values,np.sign(h))
            assert (obs[(obs.window==w)&(obs.rule==k)].signals==np.count_nonzero(h)).all()
            assert abs(h).max()<=2 and np.sum(abs(h),axis=1).max()<=4.00000001
        date=pd.Timestamp(first*60,unit='s',tz='UTC').tz_convert('Asia/Seoul')
        until=date+pd.Timedelta(days=days)
        for unit,dates in [('month',pd.date_range(date.ceil('D'),until.floor('D'),freq='MS')),
                           ('block',pd.date_range(date,until,freq='30D'))]:
            sample=p[(p.window==w)&(p.unit==unit)]
            assert len(sample)==45*(len(dates)-1)
            for key,c in sample.groupby(['case','rule']):
                assert list(c.start)==list(dates[:-1].strftime('%Y-%m-%d %H:%M'))
                assert list(c.end)==list(dates[1:].strftime('%Y-%m-%d %H:%M'))
                same(c['last'].values[:-1],c['first'].values[1:])
                if unit=='block':assert c['first'].iloc[0]==1000
    assert np.array_equal(p.net.isna(),p['first'].eq(0))
    same(100*(p['last']/p['first']-1),p.net)
    for row in summary.itertuples():
        sub=obs[(obs.rule==row.rule)&(obs.case==row.case)]
        assert len(sub)==3
        valid=(sub.invalid==0).all() and (sub.peakBound<=5.00000001).all() and (sub.dead<0).all()
        for w in s.fixed:same(getattr(row,w),sub[sub.window==w].net_pct.iloc[0])
        same(row.worst_dd,sub.stressDD.min())
        for key,n in [('month',43),('block',46)]:
            segment=p[(p.rule==row.rule)&(p.case==row.case)&(p.unit==key)]
            assert len(segment)==n
            win=((segment['first']>0)&(segment['last']>=2*segment['first'])).sum()
            assert win==getattr(row,key+'_pass')
            assert (segment['last']<segment['first']).sum()==getattr(row,key+'_loss')
            valid &= win==n
        assert bool(valid)==bool(summary.loc[row.Index,'pass'])
    audit=read('audit');legs=read('legs')
    assert len(audit)==54 and len(legs)==len(audit)*6
    assert (audit.largest_fraction<=.25000001).all() and audit.error.max()<1.e-6
    hist=obs[(obs.dead<0)&obs.case.isin(['base','joint'])].copy()
    hist['id']=hist.rule+'/'+hist.case
    both=hist.set_index(['window','id']).sort_index()
    same(1000+legs.groupby(['window','id']).net.sum(),both.ending)
    table=audit.set_index(['window','id']).sort_index()
    for k,z in [('peak','peakBound'),('opened','increases'),('stressDD','stressDD'),('fills','fills'),('invalid','invalid')]:same(table[k],both[z])
    assert (obs.dead<0).all() and (obs.invalid==0).all()
    e=read('episodes');d=read('daily')
    for (w,k),q0 in e.groupby(['window','rule']):
        hh=obs[(obs.window==w)&(obs.rule==k)&(obs.case=='base')].iloc[0]
        days=d[(d.window==w)&(d.rule==k)]
        same(days.opening.values[1:],days.ending.values[:-1])
        same(days[s.A].sum(axis=1).values,days.ending-days.opening)
        same(days.ending.iloc[-1],hh.ending)
        same(q0.net,q0.price+q0.funding-q0.fees)
        same(hh.ending-1000,q0.net.sum())
        assert q0.orders.sum()==hh.fills and days.minutes.sum()==s.windows[w][1]*1440
    q=read('permissions');u=read('bounds')
    for k,h in directions().items():
        v=q[q.rule==k].set_index('coin').loc[s.A];row=u[u.rule==k].iloc[0]
        same(v.long,(h==1).sum(0));same(v.short,(h==2).sum(0));same(v.both,(h==3).sum(0))
        value=sum(min(int(a),int(b)) for a,b in zip(v.free,v.unclipped))
        assert value==int(row.value) and int(row.required)==dual.need
        assert row.excluded==(value<dual.need)
        same(dual.n.ceiling(100000*value,dual.need)/100,row.limit)
    print('verified',len(obs),'accounts',len(p),'periods',len(summary),'comparisons',summary['pass'].sum(),'passed',
          int(audit.minutes.sum()),'audited minutes',int(audit.fills.sum()),'fills')
if __name__=='__main__':verify()
