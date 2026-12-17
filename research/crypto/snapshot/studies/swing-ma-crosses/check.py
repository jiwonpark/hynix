"""Independent integer-close crossover check and perpetual accounting by cash flow."""
from pathlib import Path
from collections import Counter,defaultdict
import array,base64,csv,datetime as dt,gzip,json,math,sys
base=Path(__file__).resolve().parent
db=json.load(gzip.open(base/'inputs.gz'))
def unpack(code,kind='i'):
    a=array.array(kind)
    a.frombytes(base64.b64decode(code))
    if sys.byteorder=='big':a.byteswap()
    return a
def kst(m):
    return dt.datetime.utcfromtimestamp((db['base']+m+540)*60)
end=db['minutes']
slots=db['slots']
assert slots==[2**i for i in range(1,9)] and db['feeRate']==.0005
expected={(r['feed'],r['interval'],int(r['days']),int(r['fast'])):(int(r['golden']),int(r['death'])) for r in csv.DictReader((base/'counts.csv').open())}
keys=set()
with gzip.open(base/'entry_signals.csv.gz','rt') as f:
    for r in csv.DictReader(f):
        key=(r['feed'],r['interval'],int(r['fast']),int(r['minute']),int(r['direction']))
        assert int(r['slow'])==2*key[2] and key not in keys
        assert r['close_KST']==kst(key[-2]).strftime('%Y-%m-%d %H:%M')
        keys.add(key)
print('Checking',len(keys),'crosses',flush=True)
events={}
for f in db['frames']:
    prices=unpack(f['prices'])
    for j,name in enumerate(['spot','perp']):
        bits=unpack(f['entry_signals'][j],'B')
        closes=f['warm'][j]+prices[3+4*j::8].tolist()
        origin=f['t0']-len(f['warm'][j])*f['step']
        assert origin+(len(closes)-1)*f['step']<=end<origin+len(closes)*f['step']
        stream=[]
        for p,n in enumerate(slots[:-1]):
            fast=sum(closes[n:2*n]);slow=sum(closes[:2*n]);prev=0
            c=Counter()
            for i in range(2*n-1,len(closes)):
                if i>=2*n:
                    fast+=closes[i]-closes[i-n]
                    slow+=closes[i]-closes[i-2*n]
                sign=(2*fast>slow)-(2*fast<slow)
                m=origin+i*f['step']
                if m>=0:
                    ix=2*(i-len(f['warm'][j]))
                    encoded=(bool(bits[ix]&(1<<p))-bool(bits[ix+1]&(1<<p)))
                    assert encoded==(sign if prev*sign<0 else 0)
                    if encoded:
                        keys.remove((name,f['tf'],n,m,sign))
                        stream.append((m,p,sign))
                        for days in [30,90,365,700]:
                            if m>=end-1440*days:c[days,sign]+=1
                if sign:prev=sign
            for days in [30,90,365,700]:
                assert (c[days,1],c[days,-1])==expected[name,f['tf'],days,n]
        events[j*4,f['tf']]=sorted(stream)
assert not keys
bars=db['frames'][0]
perp=unpack(bars['prices'])[7::8]
opens=unpack(db['order']);sizes=unpack(db['sizes'],'B')
def simulate(tf,feed=0,pair=-1,days=365,mode='reverse',months=None,detail=None):
    # Separate sleeves hold signed integer thousandths of ETH. Mark on every 5m close.
    start=end-days*1440
    tape=defaultdict(list);gc=dc=0
    for m,p,d in events[feed,tf]:
        if m<start or (pair!=-1 and pair!=p):continue
        if d>0:gc+=1
        else:dc+=1
        if mode!='signals' and m<end:tape[m].append((p,d))
    funding={m:r for m,r in db['carry'] if start<=m<end}
    assert all(m%5==0 for m in funding)
    cash=high=1000.;dd=paid=fees=0.;held=gross=0
    book={};nl=ns=nc=win=blocked=0
    def mark(price):
        nonlocal high,dd
        equity=cash+held*price/1000
        high=max(high,equity)
        dd=min(dd,100*(equity/high-1))
        return equity
    last_cash=1000;last_month=kst(start).strftime('%Y-%m')
    month_start=block_start=start;block_cash=1000;fund=0.;won=[0,0];closed=[0,0];net=[0.,0.]
    def period(kind,t0,t1,e0,e1,partial):
        if detail is not None:detail['periods'].append([kind,str(kst(t0))[:16],str(kst(t1))[:16],round(e0,8),round(e1,8),round((e1/e0-1)*100,8),int(partial)])
    for m in range(start,end+1,5):
        equity=mark(perp[(m-bars['t0'])//5]/100)
        if m>start and (m-block_start==43200 or m==end):
            period('30d',block_start,m,block_cash,equity,m-block_start!=43200)
            block_cash=equity;block_start=m
        if (months is not None or detail is not None) and m>start and (m==end or (db['base']+m+540)%1440==0):
            now=kst(m)
            if m==end or now.day==1:
                partial=month_start==start or m==end  # this archive starts and ends at 21:25 KST
                period('month',month_start,m,last_cash,equity,partial)
                month_start=m
                if months is not None:months.append([tf,mode,last_month,round(last_cash,6),round(equity,6),round((equity/last_cash-1)*100,6),int(partial)])
                last_cash=equity;last_month=now.strftime('%Y-%m')
        if m in funding:
            paid+=funding[m];cash-=held*funding[m]/1000;fund-=held*funding[m]/1000
        if m not in tape or opens[m//5]==0:continue
        price=opens[m//5]/100;batch=tape[m]
        if mode=='scale':
            delta=sum(d for p,d in batch)
            batch=[(p,d) for p,d in batch if delta*d>0][:abs(delta)]
        adds=[]
        for p,d in batch:
            pos=p if mode=='reverse' else next(reversed(book),None)
            if pos in book:
                h,entry,cost=book[pos]
                if h*d<0:
                    del book[pos];nc+=1
                    pnl=h*(price-entry-paid+cost)/1000-abs(h)*(price+entry)*.0005/1000
                    win+=pnl>0
                    closed[int(h<0)]+=1;won[int(h<0)]+=int(pnl>0);net[int(h<0)]+=pnl
                    held-=h;gross-=abs(h)
                    fee=abs(h)*price*.0005/1000
                    cash+=h*price/1000-fee;fees+=fee;mark(price)
                    if mode=='scale':continue
                elif mode=='reverse':continue
            adds.append((p,d))
        for p,d in adds:
            size=sizes[2*(m//5)];fee=size*price*.0005/1000
            if size<sizes[2*(m//5)+1] or (gross+size)*price/1000>5*(cash+held*price/1000-fee):
                blocked+=1;continue
            nl+=d>0;ns+=d<0
            h=size*d;book[p if mode=='reverse' else nl+ns]=(h,price,paid)
            cash-=h*price/1000+fee;fees+=fee;gross+=size;held+=h;mark(price)
    if detail is not None:
        for h,entry,cost in book.values():
            net[int(h<0)]+=h*(perp[-1]/100-entry-paid+cost)/1000-abs(h)*entry*.0005/1000
        assert abs(sum(net)+1000-equity)<1e-6 and sum(closed)==nc and sum(won)==win
        assert len(detail['periods'])==sum(1 for row in detail['periods'] if row[0]=='month')+math.ceil(days/30)
        detail.update(fund=fund,won=won,closed=closed,net=net)
    return (gc,dc,nl,ns,nc,equity,dd,win*100/max(nc,1),blocked,fees)
for row in csv.DictReader((base/'browser.csv').open()):
    got=simulate(row['interval'],int(row['feed']),int(row['pairIndex']),int(row['days']),row['mode'])
    for k,v in zip('golden death long short closed ending dd win blocked'.split(),got):
        assert abs(float(row[k])-v)<1e-6,(row,k,v)
print('Browser results matched independent ledger',flush=True)
summary=[];months=[]
for tf in ['1D','4h','1h','15m','5m']:
    for mode in ['reverse','scale']:
        for days in [30,90,365,700]:
            g,d,l,s,c,v,dd,hit,b,fee=simulate(tf,days=days,mode=mode,months=months if days==365 else None)
            summary.append([tf,mode,days,g,d,l,s,c,round(v,6),round(v/10-100,6),round(dd,6),round(hit,6) if c else '',b,round(fee,6)])
            if days==365:print(summary[-1],flush=True)
for file,header,data in [('results.csv','timeframe,mode,days,golden,death,long_entries,short_entries,closed,ending_USDT,net_pct,max_drawdown_pct,win_pct,blocked_entries,fees_USDT',summary),('months.csv','timeframe,mode,month_KST,opening_USDT,ending_USDT,net_pct,partial',months)]:
    with (base/file).open('w') as fp:
        w=csv.writer(fp);w.writerow(header.split(','));w.writerows(data)
# One fresh account per pair. No cross-pair netting, shared buying power or allocation.
meta=['feed','timeframe','mode','days','fast','slow']
with (base/'pairs.csv').open('w') as af, (base/'pair-periods.csv').open('w') as pf:
    aw=csv.writer(af);pw=csv.writer(pf)
    aw.writerow(meta+'golden death long_entries short_entries closed ending_USDT net_pct max_drawdown_pct win_pct blocked_entries fees_USDT funding_USDT long_closed short_closed long_wins short_wins long_net_USDT short_net_USDT'.split())
    pw.writerow(meta+'period start_KST end_KST opening_USDT ending_USDT net_pct partial'.split())
    for j,name in enumerate(['spot','perp']):
        for tf in ['1D','4h','1h','15m','5m']:
            for mode in ['reverse','scale']:
                for days in [30,90,365,700]:
                    for p,n in enumerate(slots[:-1]):
                        rec={'periods':[]}
                        g,d,l,s,c,v,dd,hit,b,fee=simulate(tf,j*4,p,days,mode,detail=rec)
                        assert (g,d)==expected[name,tf,days,n]
                        if mode=='reverse':assert 0<=l+s-c<=1
                        key=[name,tf,mode,days,n,n*2]
                        aw.writerow(key+[g,d,l,s,c,round(v,8),round(v/10-100,8),round(dd,8),round(hit,8) if c else '',b,round(fee,8),round(rec['fund'],8),*rec['closed'],*rec['won'],*[round(x,8) for x in rec['net']]])
                        for kind in ['month','30d']:
                            rows=[x for x in rec['periods'] if x[0]==kind]
                            assert rows[0][3]==1000 and rows[-1][4]==round(v,8)
                            assert all(x[2]==y[1] and x[4]==y[3] for x,y in zip(rows,rows[1:]))
                            assert sum(r[-1]==0 for r in rows)==(days//30 if kind=='30d' else len(rows)-2)
                            pw.writerows(key+r for r in rows)
            print('Separate accounts',name,tf,flush=True)
