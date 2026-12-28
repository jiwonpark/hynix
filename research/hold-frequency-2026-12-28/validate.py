from phase3 import *
import json
cases=['base','late','fee','joint','impact','rebuilt']
axes=['net','dd','entries','win']
outdir=Path(__file__).resolve().parent
def selection():
    a=pd.concat([pd.read_csv('phase'+str(i)+'.csv').assign(phase=i) for i in range(1,4)],ignore_index=True)
    assert a.groupby('rule').size().eq(3).all()
    b=a.pivot(index='rule',columns='window',values=axes)
    comp=(b-b.loc['hold']>1e-6)
    a['pass_all']=a.rule.map(comp.all(axis=1))
    a['checks']=a.rule.map(comp.sum(axis=1))
    a.to_csv('screen.csv',index=False,float_format='%.9f')
    return a,sorted(a[a.pass_all].rule.unique())
def tracks(d,x,rb):
    result=rules(d,x,rb)
    result.update(combined(d,x,rb))
    return result
def serialize(w,d,q,rb,name):
    extra=q['extra']
    aux=q['weight']-d['weight']
    assert not ((aux!=0)&d['busy']).any()
    assert not ((extra!=0)&(d['raw']!=0)).any()
    assert not np.any((aux!=0)&(q['dur']==0))
    np.savez_compressed('pack/'+name+'-'+w+'-'+str(rb)+'.npz',aux=aux,extra=extra,dur=q['dur'],keep=q['keep'])
def precheck(w,x,d,q,rb,name):
    # Ensure a signal did not disappear just because a new or retained primary request was active.
    assert np.array_equal(d['raw']+q['extra'],q['raw'])
    assert np.isfinite(q['weight']).all()
    assert (q['dur']>=0).all() and (q['dur']<=12).all()
def main():
    s,names=selection()
    print('selected',len(names),names,flush=True)
    Path('pack').mkdir(exist_ok=True)
    T=[];month=[];values={};logs={};added=[];daily={}
    for w in wins:
        x=m.sim.market(w)
        first,days=m.sim.windows[w]
        ix=m.sim.periods(first,days)
        for rb in [0,1]:
            d=base(w,rb)
            spec=tracks(d,x,rb)
            for name in ['hold','vote']+names:
                q=base(w,rb,'hold') if name=='hold' else d
                if name in names:
                    q=form(d,x,spec[name]);precheck(w,x,d,q,rb,name)
                    serialize(w,d,q,rb,name)
                for c in (cases[:5] if not rb else ['rebuilt']):
                    case='base' if rb else c
                    row,z,tr=execute_one(w,x,q,case,True)
                    if name in names:row=detail(name,row,d,q,z,tr,case)
                    row.update(case=c,rule=name)
                    if c=='base':
                        gold=s[(s.rule==name)&(s.window==w)].iloc[0]
                        np.testing.assert_allclose([row[k] for k in axes],[gold[k] for k in axes],atol=1.e-6)
                    eq=z[:,18]
                    tests=np.concatenate([100*np.diff(eq[ix[k]])/eq[ix[k][:-1]] for k in ['month','block']])
                    row['boundary']=eq[365*288] if w=='older' else 0.
                    T.append(row);values[name+c+w]=tests
                    if c=='base':
                        daily[w+'_'+name]=eq[::288].copy()
                        for i,j in zip(ix['month'][:-1],ix['month'][1:]):
                            month.append(dict(window=w,month=m.sim.acct.stamp(first+5*i)[:7],rule=name,net=100*(eq[j]/eq[i]-1)))
                        # Isolate the supplemental signal's cashflows by replaying its exact
                        # timed targets with no inherited inventory in a separate account.
                        if name in names:
                            isolated=dict(q,raw=q['extra'],weight=q['weight']-d['weight'],keep=np.zeros_like(q['keep']))
                            stats,path,ts=execute_one(w,x,isolated,'base',True)
                            added.append(dict(stats,rule=name))
                            del path,ts
                    del z,tr
                print(w,rb,name,'ok',flush=True)
            pd.DataFrame(T).to_csv('tested.csv',index=False)
            pd.DataFrame(month).to_csv('calendar.csv',index=False)
            pd.DataFrame(added).to_csv('isolated.csv',index=False)
            np.savez_compressed('daily.npz',**daily)
            np.savez_compressed('periods.npz',**values)
        m.sim.market.cache_clear();m.sim.limits.cache_clear();del x
if __name__=='__main__':main()
