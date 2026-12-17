"""Scale- and account-independent votes from completed native perpetual closes."""
import os,sys,csv,gzip,gc,hashlib
from pathlib import Path
import numpy as np,pandas as pd
import safety as s, four_state as raw
base=Path(__file__).resolve().parent
tf=[5,15,60,240,1440]
fast=[2,4,8,16,32,64,128]
elapsed=np.outer(tf,fast)
groups=np.unique(elapsed)
assert len(groups)==25 and (groups<1440).sum()==13
def record(k,tab):
    file=base/(k+'.csv.gz')
    if '--check' in sys.argv:
        pd.testing.assert_frame_equal(tab.reset_index(drop=True).rename_axis(columns=None),pd.read_csv(file,float_precision='round_trip'),atol=1.e-8,rtol=1.e-10,check_dtype=False)
    else:tab.to_csv(file,index=False,compression={'method':'gzip','mtime':0,'compresslevel':5})
def repository(coin):
    a,x=raw.perp(coin,True)
    b,y=raw.perp(coin,False)
    assert a[-1]+5==b[0]
    times=np.r_[a,b];v=np.r_[x,y]
    assert np.all(np.diff(times)==5) and times[0]%5==0 and times[-1]==raw.end
    cells=v*1.e8;marks=np.rint(cells).astype('i8')
    assert np.max(abs(cells-marks))<.005 and min(marks)>0
    assert sum(map(int,marks))<2**63
    daily=times%1440==0
    ref=pd.read_csv(base.parent/'swing-macd-slices/sources.csv')
    digest=ref[(ref.source=='perp')&(ref.coin==coin)].digest.item()
    assert hashlib.sha256(times[daily].tobytes()+v[daily].tobytes()).hexdigest()==digest
    return times,marks
def native(values):
    sums=np.r_[np.int64(0),values.cumsum()]
    votes=np.zeros((len(values),len(fast)),'i1')
    for j,n in enumerate(fast):
        last=sums[n:]-sums[:-n]
        gap=last[n:]-last[:-n]
        signs=np.sign(gap).astype('i1')
        loc=np.maximum.accumulate(np.where(signs!=0,np.arange(len(signs)),-1))
        votes[2*n-1:,j]=np.where(loc<0,0,signs[loc])
    return votes
def individual(q,side,at):
    # Independent direct sums at sampled endpoints, walking back through any ties.
    for a in at:
        for j,n in enumerate(fast):
            k=a+1;sign=0
            while k>=2*n and sign==0:
                left=sum(map(int,q[k-2*n:k-n]));right=sum(map(int,q[k-n:k]))
                sign=int(right>left)-int(right<left);k-=1
            assert side[a,j]==sign
def score(x):
    assert x.shape[1:]==(6,5,7) and (np.abs(x)==1).all()
    # All denominators divide six, so neutral and threshold checks are exact.
    g=[]
    for span in groups:
        mask=elapsed==span;assert 6%mask.sum()==0
        g.append(x[:,:,mask].sum(axis=-1)*(6//mask.sum()))
    z=np.stack(g,axis=2)
    slow=z[:,:,13:].sum(2);quick=z[:,:,:13].sum(2)
    sign=np.sign(slow)
    def held(init):
        state=np.zeros_like(slow)
        for i in range(len(state)):
            prior=state[i-1] if i else 0
            enter=init[i]&(abs(slow[i])>=36)
            state[i]=np.where(enter,sign[i],np.where(prior*sign[i]>0,prior,0))
        return state*abs(slow)/72
    prior=np.vstack((quick[:1],quick[:-1]))
    scores={'pullback':held(sign*quick<0),'rebound':held((sign*quick>0)&(sign*prior<=0)),
        'alignment':held(sign*quick>0),'slow':held(np.ones_like(quick,bool)),
        'continuous':slow/72,'spans':z.sum(2)/150,'pairs':x.sum((2,3))/35,'daily':x[:,:,-1].sum(2)/7}
    out={}
    for key,v in scores.items():
        h=2*v
        out[key]=np.ascontiguousarray(h/np.maximum(1.,abs(h).sum(1,keepdims=True)/4))
    out['half']=out['pullback']/2
    return out
def stored(w):
    file=base/(w+'_panel.npz')
    with np.load(file) as a:
        return a['decision'],score(a['votes'])
def cross_check(vote,ts):
    keep=ts>=raw.end-700*1440
    changes=(np.diff(vote,axis=0,prepend=vote[:1])//2)[keep]
    return ts[keep],changes
def prepare():
    history={};data={};counts=[];summary=[];entries=[];crosses=[]
    times={}
    for w in s.fixed:
        first,days=s.windows[w]
        ts=np.arange((-first)%240,days*1440-5,240)+5
        assert np.all((first+ts)%240==5)
        data[w]=np.empty((len(ts),6,5,7),'i1');times[w]=ts+first
    for j,c in enumerate(s.A):
        u,p=repository(c)
        for f,step in enumerate(tf):
            mask=u%step==0
            ts=u[mask];q=p[mask]
            vote=native(q)
            delta=np.diff(vote,axis=0,prepend=vote[:1])
            for w in s.fixed:
                first,days=s.windows[w]
                ix=ts.searchsorted(times[w],'right')-1
                assert ix.min()>=255 and ((times[w]-ts[ix]>=0)&(times[w]-ts[ix]<step)).all()
                data[w][:,j,f,:]=vote[ix]
                middle=ix[len(ix)//2]
                np.testing.assert_array_equal(native(q[:middle+1]),vote[:middle+1])
                individual(q,vote,ix[::149])
                cuts=(ts>=first)&(ts<first+days*1440)
                for a,n in enumerate(fast):
                    y=delta[cuts,a]
                    assert (abs(y)%2==0).all()
                    counts.append((w,c,step,n,n*2,(y>0).sum(),(y<0).sum()))
                at,slot=np.nonzero(delta[cuts])
                crosses.append(pd.DataFrame(dict(window=w,coin=c,step=step,fast=np.array(fast)[slot],
                    decision=ts[cuts][at]-first,side=delta[cuts][at,slot]//2)))
            if c=='ETH':
                tx,d=cross_check(vote,ts)
                i,k=np.nonzero(d)
                history[step]={(int(tx[l]-raw.end+700*1440),fast[r],int(d[l,r])) for l,r in zip(i,k)}
        print(c,'crosses checked',flush=True)
    intervals=dict(zip(['5m','15m','1h','4h','1D'],tf))
    with gzip.open(base.parent/'swing-ma-crosses/entry_signals.csv.gz','rt') as fp:
        for row in csv.DictReader(fp):
            if row['feed']=='perp':
                history[intervals[row['interval']]].remove((int(row['minute']),int(row['fast']),int(row['direction'])))
    assert not any(history.values())
    for w,x in data.items():
        t=times[w]-s.windows[w][0]
        v=score(x);cut=len(t)//2
        for key,a in score(x[:cut]).items():np.testing.assert_array_equal(a,v[key][:cut])
        path=base/(w+'_panel.npz')
        if '--check' in sys.argv:
            with np.load(path) as a:
                np.testing.assert_array_equal(a['decision'],t);np.testing.assert_array_equal(a['votes'],x)
        else:np.savez_compressed(path,decision=t,votes=x)
        signals=dict(window=w,decision=t)
        for key,h in v.items():
            assert (abs(h).sum(1)<=4.00000001).all() and abs(h).max()<=2.
            for j,c in enumerate(s.A):signals[key+'_'+c]=np.sign(h[:,j]).astype('i1')
            summary.append(dict(window=w,rule=key,decisions=len(t),longs=(h>0).sum(),shorts=(h<0).sum(),
                active=h.any(1).sum(),gross=abs(h).sum(1).mean(),peak=abs(h).max(),
                turnover_day=abs(np.diff(h,axis=0,prepend=np.zeros((1,6)))).sum()*6/len(t)))
        entries.append(pd.DataFrame(signals))
    events=pd.concat(crosses,ignore_index=True)
    record('entry_signals',pd.concat(entries,ignore_index=True))
    count=pd.DataFrame(counts,columns='window coin step fast slow golden death'.split())
    assert len(events)==count.golden.sum()+count.death.sum()
    record('activity',pd.DataFrame(summary));record('counts',count);record('crosses',events)
    print('events',len(events),'panels',sum(len(a) for a in data.values()),flush=True)
if __name__=='__main__':prepare()
