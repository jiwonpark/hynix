"""Build the ETH MA crossover study from the existing replay and checked historical candles."""
from view_day import *
import os
mc=Path(__file__).resolve().parent
windows0=[30,90,365,700]
spans0=[2,4,8,16,32,64,128,256]
pairs=list(zip(spans0,spans0[1:]))
def collect():
    template=(T5/'view.in').read_text()
    left,right=template.split('__DATA__')
    page=(T5/'trades.html').read_text()
    assert page.startswith(left) and page.endswith(right)
    old=json.loads(gzip.decompress(base64.b64decode(page[len(left):-len(right)])))
    data={k:old[k] for k in ['frames','base','carry','daily','minutes','feeRate']}
    base=old['base'];m=old['minutes']
    assert base+m==end and m==700*1440
    ts,ys=spot_ohlc()
    px1,pv1=perp('ETH',True)
    px2,pv2=perp('ETH',False)
    assert px2[0]-px1[-1]==5
    px=np.r_[px1,px2];pv=np.r_[pv1,pv2]
    for frame in data['frames']:
        n=frame['step'];a=base+frame['t0']
        p=np.frombuffer(base64.b64decode(frame['prices']),'<i4').reshape(-1,8)
        times=np.arange(a-240*n,end+1,n)
        if n==1440:
            ex,spotclose=daily_series('ETH','spot')
            ep,perpclose=daily_series('ETH','perp')
        else:ex,spotclose,ep,perpclose=ts,ys[:,3],px,pv
        known=[]
        for target,v,k in [(ex,spotclose,3),(ep,perpclose,7)]:
            ix0=target.searchsorted(times)
            np.testing.assert_array_equal(target[ix0],times)
            vals=np.rint(v[ix0]*100).astype('i8')
            np.testing.assert_allclose(v[ix0]*100,vals,rtol=0,atol=.000001)
            np.testing.assert_array_equal(vals[240:],p[:,k])
            known.append(vals[:240].tolist())
        frame['warm']=known
        print(frame['tf'],len(p),'from',kst(times[0]),'through',kst(times[-1]),flush=True)
    return data
if __name__=='__main__':collect()
