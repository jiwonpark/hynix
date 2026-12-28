from phase2 import *
def combined(d,x,rb=0):
    f=inputs('',x,d,rb)
    q=(d['t']-rb*12).clip(min=0);px=np.log(x['price'][q])
    r=px-lag(px,1);r4=px-lag(px,4)
    z=np.sign(r);week=px-lag(px,168);day=px-lag(px,24)
    ret15=px-np.log(x['price'][(q-3).clip(min=0)])
    votes=z.sum(1,keepdims=True)-z
    universe={}
    def add(name,v,dial=.05,tp=.006,life=24,limit=3.):
        if isinstance(dial,str):
            a=float(dial)
            dial=a/np.maximum(np.count_nonzero(v,axis=1),1)
        universe[name]=(v,dial,tp,life,limit)
    qu,di,ab,lg=(f[k] for k in ('quiet','dip','absorb','laggard'))
    for name,seq in [('three',[qu,di,ab]),('pair',[qu,di]),('fade',[qu,ab]),('liquid',[ab,di])]:
        v=np.sign(sum(seq)).astype('i1')
        add(name+'_capped',v,limit=.1)
        add(name+'_hour',v,'.05')
        add(name+'_fast',v,life=12)
        add(name+'_slow',v,life=48)
        add(name+'_sparse',v*(np.count_nonzero(v,axis=1,keepdims=True)==1))
        add(name+'_balanced',v*(abs(votes)<=3))
    for num,minimum in enumerate([.0015,.003,.006]):
        for key,signal,move in [('broad',lg,r),('pull',di,r),('spread',lg,r4-r4.mean(1,keepdims=True))]:
            v=signal*(signal*move<=-minimum)
            add(key+str(num)+'_batch',v,'.10')
    for label,side in [('week',week),('day',day),('four',r4),('peer',votes),('rebound',ret15)]:
        v=np.sign(qu+di+ab).astype('i1')
        add('aligned_'+label,v*(v*side>0))
        add('opposed_'+label,v*(v*side<0))
    for name,seq in [('market',[di*(votes*di>0),lg*(votes*lg>0)]),('follow',[lg*(day*lg>0),di*(day*di>0)]),('retrace',[di*(di*ret15>0),ab*(week*ab>0),qu*(ret15*qu>0)])]:
        v=np.sign(sum(seq)).astype('i1')
        add(name+'_one',v,'.1')
        add(name+'_two',v,limit=.1)
    return universe
def form(d,x,spec):
    sig,size,tp,life,*limit=spec
    q=extras(d,x,sig,tp=tp,dial=size,life=life)
    if limit and limit[0]<3:
        aux=q['weight']-d['weight']
        aux*=np.minimum(1.,limit[0]/abs(aux).sum(1,keepdims=True).clip(min=1e-10))
        q['weight']=d['weight']+aux
    return q
def main():
    rows=[]
    for w in wins:
        x=m.sim.market(w);d=base(w)
        for name,params in combined(d,x).items():
            q=form(d,x,params)
            row,z,tr=execute_one(w,x,q)
            row=detail(name,row,d,q,z,tr,'base')
            rows.append(row)
            print(w,name,*[round(row[k],3) for k in ['entries','win','net','dd','aux_avg_pct']],flush=True)
            del z
        pd.DataFrame(rows).to_csv('phase3.csv',index=False)
        m.sim.market.cache_clear();m.sim.limits.cache_clear()
        del x
    summarize(pd.concat([pd.DataFrame(rows),pd.read_csv('phase1.csv').query("rule=='hold'")],ignore_index=True))
if __name__=='__main__':main()
