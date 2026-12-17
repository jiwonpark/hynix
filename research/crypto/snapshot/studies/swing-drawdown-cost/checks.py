"""Small full-state tests and independent verification of discounted gain accounting."""
from search_loss import *
import random,itertools
def enumerate_paths(m,tape,caps,rewards):
    # Forward maximization over original cash flow, using no transformed prices.
    # Only the current contracts are needed. Earlier cash enters additively.
    total=sum(rewards[1:])
    frontier={q:-total*q*m[0] for q in range(-caps[0],caps[0]+1)}
    for i,(l,h,s,b) in enumerate(tape):
        c=caps[i+1]
        nxt={}
        for q0,x in frontier.items():
            for sell,buy in itertools.product(range(s+1),range(b+1)):
                q=q0+buy-sell
                if abs(q)>c:continue
                y=x+total*(sell*l-buy*h)+rewards[i+1]*q*m[i+1]
                nxt[q]=max(nxt.get(q,y),y)
        frontier=nxt
        total-=rewards[i+1]
    return max(frontier.values())
def random_check():
    gen=random.Random(34289)
    for j in range(2000):
        rnd=gen.randint
        length=rnd(1,10)
        m=[rnd(1,23) for _ in range(length+1)]
        tape=[(rnd(-5,20),rnd(-5,20),rnd(0,4),rnd(0,4)) for _ in range(length)]
        limit=[rnd(1,6) for _ in m]
        # Include crossed prices, zero weights and arbitrary signed in-between marks.
        levels=[rnd(0,80) for _ in m[:-1]]+[0]
        rewards=[0]+[x-y for x,y in zip(levels,levels[1:])]
        value=enumerate_paths(m,tape,limit,rewards)
        assert evaluate((m,tape,limit),rewards)==value
        panel=Panel(([x*Q**2 for x in m],[(l*Q**2,h*Q**2,s,b) for l,h,s,b in tape],limit))
        trace=panel.path(np.array(rewards,dtype=float))
        assert abs(trace@rewards*float(Q*G)-value)<1e-6
    print('2000 enumerations matched',flush=True)
def contents():
    docs={}
    for fee in [5,10]:
        data=json.loads((base/('fee-%d.json'%fee)).read_bytes())
        assert data['fee']==fee
        for item in data['tests']:
            bp=item['bp']
            assert (fee,bp) not in docs
            gamma=item['october']
            assert type(gamma)==int and 0<=gamma<=den//2
            assert type(bp)==int and 0<=bp<=10000
            if bp==10000:assert not item['dd']
            docs[fee,bp]=item
            coef=coefficients(bp,gamma,item['dd'])
            np.testing.assert_allclose(np.asarray(coef,dtype='d')/(den*10000),
                weights(bp,gamma/den,[(i,j,x/den) for i,j,x in item['dd']]),atol=1.e-13)
            assert min(itertools.accumulate(coef[:0:-1]))>=0
            for t in [0,1,2]:
                # Direct algebra for an arbitrary marked gain history on all selected cuts.
                x={i:(i*i+27*i-47*t)%2341-1011 for i in range(D+1) if coef[i]}
                x[0]=0
                at=lambda i:x.get(i,0)
                v=(den-gamma)*at(C)+gamma*(at(D)-2*at(B))
                w=sum(f*(10000*(at(j)-at(i))+bp*(at(i)+at(C))) for i,j,f in item['dd'])
                assert v*10000+w==sum(coef[i]*at(i) for i in x)
    for fee in [5,10]:
        assert all((fee,bp) in docs for bp in [100,200,300,500,10000])
    with (base/'results.csv').open() as fp:rows=list(csv.DictReader(fp))
    assert len(rows)==len(docs)
    for row in rows:
        key=int(row['fee']),int(row['bp'])
        src=docs.pop(key)
        assert int(row['october'])==src['october'] and int(row['inequalities'])==len(src['dd'])
        total=sum(int(row[c]) for c in coins)
        target=int(row['required'])
        assert target==10**(8*3+9+4)*1000*2**21
        assert int(row['upper'])==total and int(row['excluded'])==int(total<target)
        assert float(row['initial_upper'])==((total*100000+target-1)//target)/100.
    assert not docs
    print('checked',len(rows),'certificates and comparisons',flush=True)
if __name__=='__main__':
    random_check()
    if '--tiny' not in sys.argv:contents()
