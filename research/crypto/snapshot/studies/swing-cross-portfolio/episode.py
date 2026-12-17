"""Trace per-market runs from the first fill to zero. No account feedback into signal creation."""
from replay_cross import *
def decompose(first,z,trace,book,equity):
    step=s.bounds[:,0]
    episodes=[];calendar_prof=np.zeros((len(trace),6))
    for j,c in enumerate(s.A):
        pos=trace[:,j]*step[j]
        old=np.r_[0.,pos[:-1]]
        assert (old*pos>=0).all()
        delta=pos-old
        fill=np.where(delta>0,book[:,j,3],book[:,j,1])
        fee=abs(delta)*fill*.0005
        funding=-old*z[1:,j,4]
        pnl=old*(z[1:,j,3]-z[:-1,j,3])+delta*(z[1:,j,3]-fill)
        net=pnl+funding-fee
        calendar_prof[:,j]=net
        active=pos!=0
        edges=np.flatnonzero(np.diff(np.r_[False,active,False].astype('i1')))
        for i,end in edges.reshape(-1,2):
            closed=end<len(active)
            k=min(end+1,len(active))
            s1=slice(i,k)
            check=(-delta[s1]*fill[s1]+funding[s1]-fee[s1]).sum()+pos[k-1]*z[k,j,3]
            np.testing.assert_allclose(check,net[s1].sum(),atol=1.e-7,rtol=1.e-9)
            amount=(abs(delta[s1])*fill[s1]*(delta[s1]*pos[s1]>0)).sum()
            assert amount>0
            walk=np.cumsum(net[s1])
            episodes.append(dict(coin=c,side=int(np.sign(pos[i])),entry=str(s.kst(first+i)),end=str(s.kst(first+k-1+int(not closed))),
                 closed=closed,added=amount,turnover=fee[s1].sum()*2000,fees=fee[s1].sum(),funding=funding[s1].sum(),
                 price=pnl[s1].sum(),net=walk[-1],lowest=min(0.,walk.min()),highest=max(0.,walk.max()),
                 minutes=end-i,orders=np.count_nonzero(delta[s1])))
    np.testing.assert_allclose(equity,1000+np.r_[0.,calendar_prof.sum(1).cumsum()],rtol=1e-7,atol=1e-6)
    return pd.DataFrame(episodes),calendar_prof
def run():
    history=[];day=[];audit=[]
    for w,first,z in s.accounts():
        t,v=stored(w)
        b=s.tape(w,z);mark=s.prices(w,len(z)-1)
        for key in ['pullback','half','rebound','daily']:
            h=v[key];eq,stats,tr=s.execute(z,t,h,mark,b,25,'base',True)
            assert stats['dead']<0
            episodes,pnl=decompose(first,z,tr,b,eq)
            episodes['window']=w;episodes['rule']=key
            np.testing.assert_allclose(episodes.net.sum(),eq[-1]-1000,atol=1e-6)
            assert episodes.orders.sum()==stats['fills']
            history.append(episodes)
            closed=episodes[episodes.closed]
            sums=closed.groupby('side').net
            for side,a in sums:
                audit.append(dict(window=w,rule=key,direction=side,n=len(a),hit=100*(a>0).mean(),gains=a[a>0].sum(),losses=a[a<0].sum(),
                  winners=(a>0).sum(),worst=a.min(),best=a.max(),total=a.sum()))
            cuts=np.r_[0,np.arange((-first-540)%1440,len(eq)-1,1440),len(eq)-1]
            assert (np.diff(cuts)>0).all()
            by_day=np.add.reduceat(pnl,cuts[:-1],axis=0)
            np.testing.assert_allclose(by_day.sum(1),np.diff(eq[cuts]),atol=1e-7)
            q=pd.DataFrame(by_day,columns=s.A)
            q['window']=w;q['rule']=key;q['day']=s.kst(first+cuts[:-1]).strftime('%Y-%m-%d')
            q['minutes']=np.diff(cuts);q['opening']=eq[cuts[:-1]];q['ending']=eq[cuts[1:]]
            q['net_pct']=(q.ending/q.opening-1)*100
            day.append(q)
            print(w,key,len(closed),round((closed.net>0).mean()*100,1),round(q.net_pct.min(),2),flush=True)
            del tr,pnl
        del b,z,mark;gc.collect()
    record('episodes',pd.concat(history,ignore_index=True))
    record('closed',pd.DataFrame(audit))
    record('daily',pd.concat(day,ignore_index=True))
if __name__=='__main__':run()
