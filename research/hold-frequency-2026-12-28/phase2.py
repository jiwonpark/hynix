from freq import *
def rules(d,x,rb=0):
    calls=inputs('',x,d,rb)
    true=d['raw']==0
    q=(d['t']-rb*12).clip(min=0)
    px=np.log(x['price'][q])
    price15=px-np.log(x['price'][(q-3).clip(min=0)])
    day=px-lag(px,24);week=px-lag(px,168)
    r=px-lag(px,1);r4=px-lag(px,4)
    tape=x['flow'][:,:,0]-x['flow'][:,:,1]
    agg=np.vstack([np.zeros(6),np.cumsum(tape,axis=0)])
    ofi=np.sign(agg[q]-agg[(q-12).clip(min=0)])
    other=np.sign(r).sum(1,keepdims=True)-np.sign(r)
    f={}
    def add(name,v,size=.1,tp=.006,life=24):
        assert not ((~true)&(v!=0)).any()
        f[name]=(v,size,tp,life)
    for key in ('quiet','dip','laggard','absorb','pullback4','fade4'):
        v=calls[key]
        add(key+'_half',v,.05)
        add(key+'_shared',v,.1/np.maximum(np.count_nonzero(v,axis=1),1))
        if key in ('absorb','fade4'): add(key+'_100half',v,.05,.01)
    for key in ('quiet','dip','absorb'):
        v=calls[key]
        for label,dir in [('rebound',price15),('day',day),('week',week),('flow',ofi),('peers',other),('still',r4)]:
            add(key+'_'+label,v*(dir*v>0))
    for name,keys in [('quiet_dip',['quiet','dip']),('turns',['quiet','absorb']),('three',['quiet','dip','absorb'])]:
        v=np.sign(sum(calls[k] for k in keys)).astype('i1')
        add(name+'_half',v,.05)
        add(name+'_shared',v,.1/np.maximum(np.count_nonzero(v,axis=1),1))
    return f
def test_one(w,x,d,name,params,case='base'):
    v,size,tp,life=params
    q=extras(d,x,v,tp=tp,dial=size,life=life)
    row,z,tr=execute_one(w,x,q,case)
    return detail(name,row,d,q,z,tr,case)
def detail(name,row,d,q,z,tr,case):
    aux=np.isin(d['busy'],[False])&(q['weight']!=0)
    # These are trade episodes grouped by origin. A later main signal may inherit units.
    lag=m.sim.acct.cases[case][0]
    ent=[v for j,v in tr if aux[(v[0]-lag-d['t'][0])//12,j] and not v[11]]
    closed=np.array([v[9] for v in ent])
    row.update(rule=name,aux_count=len(closed),aux_win=100*np.mean(closed>0) if len(ent) else 0.,
          aux_net=sum(v[8] for v in ent),aux_avg_pct=np.mean(closed) if len(ent) else 0.,aux_closed_days=len(set(v[0]//288 for v in ent)))
    return row
def drive(make=rules,file='phase2'):
    rows=[]
    for w in wins:
        x=m.sim.market(w);d=base(w)
        for name,params in make(d,x).items():
            row=test_one(w,x,d,name,params)
            rows.append(row)
            print(w,name,*[round(row[k],3) for k in ['entries','win','net','dd','aux_avg_pct']],flush=True)
        pd.DataFrame(rows).to_csv(file+'.csv',index=False)
        m.sim.market.cache_clear();m.sim.limits.cache_clear()
        del x
    summarize(pd.concat([pd.DataFrame(rows),pd.read_csv('phase1.csv').query("rule=='hold'")],ignore_index=True))
if __name__=='__main__':drive()
