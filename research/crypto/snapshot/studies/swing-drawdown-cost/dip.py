"""Inventory data and exact certificate. Only the optional search uses numerical optimization."""
from pathlib import Path
import csv,json,sys,hashlib
import necessity as n
from turns import extreme
base=Path(__file__).resolve().parent
B,C,D=9*1440-540,n.block,n.block+10*1440-540
assert C==43200
Q=n.Q
G=1_000<<21
need=G*Q**3
den=10**9
coins=list(n.coins)
assert coins==['BTC','ETH','SOL','XRP','BNB','DOGE']
assert [n.kstamp(n.begin+C+v) for v in (0,B,C,D)]==['2024-09-22 09:00','2024-10-01 00:00','2024-10-22 09:00','2024-11-01 00:00']
filters=json.loads((base.parent/'swing-macd-minimum'/'filters.json').read_bytes())['symbols']
def market(data,coin,fee):
    limit=n.price(next(r['maxQty'] for r in filters[coin+'USDT'] if r['filterType']=='MARKET_LOT_SIZE'))
    records,close,interest=data
    capped=lambda a:min(n.ceiling(a,4),limit)
    flow=0
    tape=[];m=[close[C]*Q]
    for j,(o,r,v,u,vs,us) in enumerate(records[C:C+D]):
        flow+=r
        l=n.ceiling(vs*Q*Q*(10000-fee),10000*v) if v else o*Q
        h=us*Q*Q*(10000+fee)//(10000*u) if u else o*Q
        tape.append((l-flow,h-flow,capped(v),capped(u)))
        m.append(close[C+j+1]*Q-flow)
    cap=interest[C:C+D+1]
    assert len(tape)==D and len(m)==len(cap)==D+1 and min(cap)>0
    return m,tape,cap
def coefficients(dip,october,multipliers):
    # Scale by den * 10000 to preserve integer arithmetic.
    assert 0<=dip<=10000 and 0<=october<=den//2
    if dip==10000:assert not multipliers
    weights=[0]*(D+1)
    weights[C]=(den-october)*10000
    weights[B]=-20000*october
    weights[D]=10000*october
    for i,j,x in multipliers:
        assert 0<=i<j<=D and x>0 and all(type(k)==int for k in [i,j,x])
        weights[i]-=(10000-dip)*x
        weights[j]+=x*10000
        weights[C]+=x*dip
    return weights
def transform(data,coeff):
    marks,tape,cap=data
    assert len(coeff)==len(marks)
    w=r=0
    adjusted=[]
    for i in range(len(tape)-1,-1,-1):
        w+=coeff[i+1];r+=coeff[i+1]*marks[i+1]
        assert w>=0
        l,h,v,u=tape[i]
        adjusted.append((w*l-r,w*h-r,v,u))
    return w*marks[0]-r,0,adjusted[::-1],cap
def evaluate(data,coef):
    return extreme(*transform(data,coef),True)[0]
def write_csv(file,items):
    import io
    text=io.StringIO()
    w=csv.DictWriter(text,list(items[0]),lineterminator='\n')
    w.writeheader();w.writerows(items)
    if '--check' in sys.argv:assert (base/file).read_text()==text.getvalue(),file
    else:(base/file).write_text(text.getvalue())
def run():
    docs=[json.loads(path.read_bytes()) for path in sorted(base.glob('fee-*.json'))]
    assert len(docs)==2 and set(d['fee'] for d in docs)=={5,10}
    trials={}
    for doc in docs:
        for item in doc['tests']:
            key=doc['fee'],item['bp']
            assert key not in trials
            coeff=coefficients(item['bp'],item['october'],item['dd'])
            trials[key]=dict(coin_values={},coeff=coeff,october=item['october'],constraints=len(item['dd']))
    for c in coins:
        raw=n.load_tape(c)
        for fee in [5,10]:
            data=market(raw,c,fee)
            for (a,d),job in trials.items():
                if a==fee:job['coin_values'][c]=evaluate(data,job['coeff'])
        print(c,'all prices checked',flush=True)
        del raw
    rows=[]
    for (fee,bp),job in sorted(trials.items()):
        values=job['coin_values']
        total=sum(values.values())
        required=need*den*10000
        assert all(v>=0 for v in values.values())
        v=dict(fee=fee,bp=bp,october=job['october'],inequalities=job['constraints'],
           required=required,upper=total,initial_upper=n.ceiling(total*100000,required)/100,excluded=int(total<required),**values)
        print(fee,bp,v['initial_upper'],v['excluded'],flush=True)
        rows.append(v)
    write_csv('results.csv',rows)
if __name__=='__main__':run()
