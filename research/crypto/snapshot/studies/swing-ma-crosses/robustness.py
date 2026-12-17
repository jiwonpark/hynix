"""Independent delay and commission checks for individual spot SMA reversal accounts."""
from cross_data import *
import sys
baseline=pd.read_csv(mc/'pairs.csv')
base,g=bars('late',None)
z=np.ascontiguousarray(g[:,1])
assert hashlib.sha256(z.tobytes()).hexdigest()==pd.read_csv(P/'settlements.csv').query("group=='late' and coin=='ETH'").iloc[0].sha256
del g
assert hashlib.sha256((U/'marks1.npz').read_bytes()).hexdigest()=='17c185a72a988285c71f6fd1223fa7643b81b0879a659bc8bdf8927b441070a6'
with np.load(U/'marks1.npz') as x:
    assert int(x['start'])+1==base
    orders=x['data'][:,1]
stop=len(z)-1
begin=stop-365*1440
assert stop==700*1440
minutes=np.arange(begin,stop+1,5)
paid=np.r_[0.,z[1:,4].cumsum()]
mark=z[minutes,3]-paid[minutes]
# Build funding-adjusted inventory values. At a close, that minute's opening
# funding has yet to settle. At a fill it has settled on the incoming quantity.
assert (np.flatnonzero(z[1:,4])%5==0).all()
cross=pd.read_csv(mc/'entry_signals.csv.gz').query("feed=='spot' and minute>=@begin")
assert (cross.minute%5==0).all()
stamp=kst(base+minutes)
idx=np.r_[0,np.flatnonzero((stamp.day==1)&(stamp.hour==0)&(stamp.minute==0)),len(minutes)-1]
blocks=np.r_[np.arange(0,len(minutes),8640),len(minutes)-1]
def trial(events,lag,bp):
    charge=bp/10000.
    money=1000.;h=0.;previous=0;fees=0.;enter=0;skip=0;won=0;closed=0
    account=np.empty(len(minutes))
    extra=[]
    def record(price):
        value=money+h*price
        extra.append((previous,value))
        return value
    for t,d in events:
        at=t+lag
        if at>=stop:break
        if z[at+1,5]<=0 or h*d>0:continue
        now=(at-begin)//5+1
        account[previous:now]=money+h*mark[previous:now]
        previous=now
        p=z[at+1,0];adj=p-paid[at+1]
        if h:
            fee=abs(h)*p*charge
            money+=h*adj-fee;fees+=fee;h=0.
            won+=money>pre;closed+=1
            record(adj)
        size=orders[t,1]/1000.
        fee=size*p*charge
        if orders[t,1]<orders[at+1,0] or size*p>5*(money-fee):
            skip+=1;continue
        pre=money;enter+=1;h=d*size
        money-=h*adj+fee;fees+=fee
        record(adj)
    account[previous:]=money+h*mark[previous:]
    assert np.isfinite(account).all() and np.min(account)>0
    if extra:
        before,prices=zip(*extra)
        marks=np.insert(account,before,prices)
    else:marks=account
    dd=100*(np.min(marks/np.maximum.accumulate(marks))-1)
    return account,enter,closed,won,skip,fees,dd
# Drawdown must interleave fills and closes in true order, including the pre-fill close
# when a five-minute delay coincides with another decision.
rows=[];periods=[]
for (tf,fast,slow),subset in cross.groupby(['interval','fast','slow']):
    events=list(zip(subset.minute,subset.direction))
    assert np.all(np.diff(subset.minute)>0)
    for lag,bp in [(1,5),(5,5),(1,10),(5,10)]:
        account,enter,closed,won,skip,fees,dd=trial(events,lag,bp)
        keys=dict(timeframe=tf,fast=fast,slow=slow,delay_min=lag,fee_bp=bp)
        pct=account[-1]/10-100
        hit=100.*won/closed if closed else np.nan
        if (lag,bp)==(1,5):
            ref=baseline.query("timeframe==@tf and fast==@fast and days==365 and mode=='reverse' and feed=='spot'").iloc[0]
            np.testing.assert_allclose([pct,dd,enter,closed,hit,skip,fees],[ref.net_pct,ref.max_drawdown_pct,ref.long_entries+ref.short_entries,ref.closed,ref.win_pct,ref.blocked_entries,ref.fees_USDT],rtol=0,atol=1e-6)
        rows.append(dict(**keys,signals=len(events),entries=enter,closed=closed,won=won,blocked=skip,fees_USDT=fees,net_pct=pct,win_pct=hit,max_drawdown_pct=dd))
        for fmt,cut in [('month',idx),('30d',blocks)]:
            for a,b in zip(cut[:-1],cut[1:]):
                partial=(a==0 or b==len(account)-1) if fmt=='month' else b-a!=8640
                periods.append(dict(**keys,period=fmt,start_KST=stamp[a].strftime('%Y-%m-%d %H:%M'),end_KST=stamp[b].strftime('%Y-%m-%d %H:%M'),
                    opening_USDT=account[a],ending_USDT=account[b],net_pct=(account[b]/account[a]-1)*100,partial=int(partial)))
assert len(rows)==35*4 and len(periods)==140*26
def save(file,records):
    f=mc/file
    df=pd.DataFrame(records)
    if '--check' in sys.argv:pd.testing.assert_frame_equal(pd.read_csv(f),df,check_dtype=False,rtol=1e-10,atol=1e-8)
    else:df.to_csv(f,index=False)
save('stress.csv',rows);save('stress-periods.csv',periods)
print(pd.DataFrame(rows).query("timeframe=='1h' or (timeframe=='4h' and fast==64) or (timeframe=='1D' and fast==8)").pivot(index=['timeframe','fast'],columns=['delay_min','fee_bp'],values='net_pct'))
