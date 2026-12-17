"""Collect all adjacent crosses independently of orders or balances, including the final close."""
from cross_data import *
import csv
def crosses(frame,k):
    past=frame['warm'][k]
    bars=np.frombuffer(base64.b64decode(frame['prices']),'<i4').reshape(-1,8)
    prices=np.r_[np.array(past,'i8'),bars[:,k*4+3]]
    sums=np.r_[0,prices.cumsum()]
    ts=np.arange(len(bars))*frame['step']+frame['t0']
    up=np.zeros(len(bars),'u1');dn=up.copy();sets=[]
    for j,(a,b) in enumerate(pairs):
        # The fast SMA minus the slow SMA has the same sign as
        # the difference in sums between the last two fast windows.
        diff=sums[b:]-2*sums[a:-a]+sums[:-b]
        nonzero=np.flatnonzero(diff)
        turns=nonzero[1:][np.diff(np.sign(diff[nonzero]))!=0]
        loc=turns+b-1-len(past)
        take=loc>=0
        loc=loc[take];side=np.sign(diff[turns[take]])
        up[loc[side>0]]|=1<<j;dn[loc[side<0]]|=1<<j
        keep=ts[loc]>=0
        ticks=ts[loc[keep]]
        assert np.all(np.diff(ticks)>0) and np.all(np.diff(side[keep])!=0)
        sets.append((ticks,side[keep]))
        assert (len(past)+np.flatnonzero(ts>=0)[0])>b
        # Direct arithmetic on selected crossing observations.
        for i,d in zip(loc[::151],side[::151]):
            r=len(past)+i+1
            assert d*(2*prices[r-a:r].sum()-prices[r-b:r].sum())>0
            r-=1
            while r>=b and 2*prices[r-a:r].sum()==prices[r-b:r].sum():r-=1
            assert d*(2*prices[r-a:r].sum()-prices[r-b:r].sum())<0
    assert not np.any(up&dn)
    return np.c_[up,dn],sets
def tape(data):
    base,g=bars('late',None)
    assert base==data['base'] and len(g)==data['minutes']+1
    row=pd.read_csv(P/'settlements.csv').query("group=='late' and coin=='ETH'").iloc[0]
    assert hashlib.sha256(g[:,1].tobytes()).hexdigest()==row.sha256
    z=g[:,1]
    frame=data['frames'][0]
    i=-frame['t0']//5
    np.testing.assert_allclose(np.frombuffer(base64.b64decode(frame['prices']),'<i4').reshape(-1,8)[i:,7]/100,z[::5,3],atol=1.e-9)
    f=np.zeros(len(z)-1)
    for i,v in data['carry']:f[i]=v
    np.testing.assert_allclose(f,z[1:,4],rtol=1.e-11,atol=1.e-9)
    x=np.load(U/'marks1.npz');assert base==int(x['start'])+1
    order=x['data'][:,1];i=np.arange(0,len(z)-1,5)
    # Last completed mark at the decision, checked against the delayed open.
    minimum=order[i,1];required=order[i+2,0]
    ok=z[i+2,5]>0
    assert min(minimum.min(),required.min())>0 and max(minimum.max(),required.max())<255
    fill=z[i+2,0]*100
    np.testing.assert_allclose(np.round(fill),fill,rtol=0,atol=1.e-6)
    data.update(order=b64(np.where(ok,np.rint(fill),0),'<i4'),sizes=b64(np.c_[minimum,required],'u1'))
    print('missing delayed opens',np.count_nonzero(~ok),flush=True)
def build():
    data=collect()
    data['slots']=spans0
    counts=[];records=[]
    for frame in data['frames']:
        frame['entry_signals']=[]
        for k,name in enumerate(['spot','perp']):
            bits,events=crosses(frame,k)
            frame['entry_signals'].append(b64(bits,'u1'))
            for j,(a,b) in enumerate(pairs):
                tm,side=events[j]
                records.append(pd.DataFrame(dict(feed=name,interval=frame['tf'],fast=a,slow=b,minute=tm,direction=side)))
                for days in windows0:
                    use=tm>=data['minutes']-days*D
                    counts.append(dict(feed=name,interval=frame['tf'],days=days,fast=a,slow=b,
                        golden=int(np.sum(side[use]>0)),death=int(np.sum(side[use]<0))))
    full=pd.concat(records,ignore_index=True)
    full['close_KST']=kst(full.minute+data['base']).strftime('%Y-%m-%d %H:%M')
    full['cross']=np.where(full.direction>0,'golden','death')
    q=pd.DataFrame(counts)
    print(q.query("feed=='spot' and days==365").groupby('interval')[['golden','death']].sum())
    tape(data)
    raw=json.dumps(data,separators=(',',':'),allow_nan=False).encode()
    docs={'entry_signals.csv.gz':gzip.compress(full.to_csv(index=False).encode(),compresslevel=5,mtime=0),
          'counts.csv':q.to_csv(index=False).encode(),
          'inputs.gz':gzip.compress(raw,compresslevel=4,mtime=0)}
    for file,blob in docs.items():
        path=mc/file
        if '--check' in sys.argv:
            assert (path.read_bytes()==blob or (file.endswith('gz') and gzip.decompress(path.read_bytes())==gzip.decompress(blob)))
        else:path.write_bytes(blob)
    print('rows',len(full),'inputs',len(docs['inputs.gz']),flush=True)
if __name__=='__main__':build()
