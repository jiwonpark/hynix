from paper import *
p,f=latest()
n=len(p['close_s']);first=n-1-18*24
a,d=build(p,18)
x=dict(price=p['price'],flow=f)
spec=tracks(d,x,0)
res=[]
replay=h.replay
def trace(*args):
    result=replay(*args)
    for tr in result['trades']:
        res.append(dict(tr,rule=name))
    return result
with patch.object(h,'replay',side_effect=trace):
    for name in ['hold','vote','retrace_one','retrace_two','quiet_half','pair_balanced','pair_sparse']:
        if name in ['hold','vote']:q=None if name=='hold' else d
        else:
            spec[name][0][:first-8*24]=0
            q=form(d,x,spec[name])
        r=run_one(p,a,d,q,first,18)
        ref=pd.read_csv('paper-later.csv').set_index('rule').loc[name]
        assert np.allclose([r['net'],r['win'],r['dd']],[ref.net,ref.win,ref.dd])
b=pd.DataFrame(res)
b.to_csv('december-trades.csv',index=False)
