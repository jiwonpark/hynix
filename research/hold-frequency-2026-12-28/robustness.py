"""Remove one coin at a time only from supplemental execution. Freeze every request, including cross-coin weights."""
from freq import *
names=['retrace_one','retrace_two','quiet_half','pair_sparse','pair_fast','fade_slow']
rows=[]
archive=pd.read_csv('tested.csv').query("case=='base'").set_index(['rule','window'])
for w in wins:
    x=m.sim.market(w)
    d=base(w)
    # Remove extras from the full scheduler to check the prior price-vote control.
    zero=extras(d,x,np.zeros_like(d['raw']))
    ctrl,_,_=execute_one(w,x,zero)
    validate(w,'vote',ctrl)
    for name in names:
        item=npz('pack/'+name+'-'+w+'-0.npz')
        for j,s in enumerate(m.h.SYMBOLS):
            aux=item['aux'].copy()
            aux[:,j]=0
            adjusted=dict(d,weight=d['weight']+aux,dur=item['dur'],keep=item['keep'],raw=d['raw']+item['extra'])
            row,z,tr=execute_one(w,x,adjusted)
            out=dict(window=w,rule=name,omit=s)
            for k in ['entries','win','net','dd']:
                out[k]=row[k]
                for ref in ('hold','vote'):out[k+'_vs_'+ref]=row[k]-archive.loc[(ref,w),k]
            out['pass_all']=all(out[k+'_vs_hold']>0 for k in ['entries','win','net','dd'])
            rows.append(out)
            del z,tr
    pd.DataFrame(rows).to_csv('leave-one-out.csv',index=False)
    print('passed blank and completed',w,flush=True)
    m.sim.market.cache_clear();m.sim.limits.cache_clear()
print(pd.DataFrame(rows).groupby('rule').pass_all.sum())
