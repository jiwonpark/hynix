"""Bundle of portfolio value trajectories. Numerical guesses are checked in dip.py."""
from dip import *
import numpy as np
from functools import lru_cache
from concurrent.futures import ThreadPoolExecutor
from scipy.optimize import linprog
import ctypes as ct
import subprocess,tempfile
@lru_cache(None)
def shared():
    work=tempfile.TemporaryDirectory(prefix='ordinal-path-')
    dst=Path(work.name)/'price.so'
    subprocess.run(['clang++','-ftrapv','-std=c++17','-O3','-fPIC','-shared',str(base/'pricing.cpp'),'-o',str(dst)],check=True)
    f=ct.CDLL(str(dst)).price_path
    f.argtypes=[ct.c_int,ct.c_double]+[ct.c_void_p]*4
    f.restype=None
    return f,work
class Panel:
    def __init__(self,source):
        m,tape,cap=source
        self.q=np.array([x[2:] for x in tape],dtype='i8')
        self.p=np.array([x[:2] for x in tape],dtype='d')/Q**2
        self.m=np.array(m,dtype='d')/Q**2
        self.c=np.array(cap,dtype='i8')
        assert 2*int(self.c.max())+4*int(self.q.max())<2**63
    def path(self,a):
        # Weights of future marks and future cash.
        weight=np.cumsum(a[::-1])[:-1][::-1]
        value=np.cumsum((a*self.m)[::-1])[:-1][::-1]
        assert weight.min()>=-1e-9
        incoming=weight[0]*self.m[0]-value[0]
        table=np.ascontiguousarray(weight[:,None]*self.p-value[:,None])
        out=np.empty(2*len(table)+1,'i8')
        shared()[0](len(table),incoming,*(s.ctypes.data for s in [table,self.c,self.q,out]))
        sold,bought=out[1:].reshape(-1,2).T
        assert (out[1:]>=0).all() and (out[1:]<=self.q.ravel()).all()
        pos=np.r_[out[0],(bought-sold)].cumsum()
        assert (abs(pos)<=self.c).all()
        # Price all prefixes using original funding-adjusted bid/ask and marks.
        cash=np.r_[-out[0]*self.m[0],sold*self.p[:,0]-bought*self.p[:,1]].cumsum()
        gain=(cash+pos*self.m)/float(Q*G)
        obj=(-out[0]*incoming+(sold*table[:,0]-bought*table[:,1]).sum())/float(Q*G)
        assert abs(gain@a-obj)<1.e-8 and abs(gain[0])<1.e-11 and obj>=-1.e-9
        return gain
def curve(source):
    return lambda a:np.vstack(list(pool.map(lambda p:p.path(a),source)))
def weights(bp,october,alpha):
    v=np.zeros(D+1);v[C]=1-october;v[B]=-2*october;v[D]=october
    for i,j,f in alpha:
        v[i]-=(1-bp/10000)*f
        v[j]+=f
        v[C]+=f*bp/10000
    return v
def potential(x,bp):
    # Deepest cuts first, suppress adjacent duplicates in one suggestion.
    peak=np.maximum.accumulate(x)
    at=np.maximum.accumulate(np.where(peak==x,np.arange(len(x)),0))
    dx=x-peak+(x[C]+peak)*(bp/10000)
    for k in range(5):
        t=int(dx.argmin())
        if dx[t]>=-1.e-7:break
        i=int(at[t]);dx[max(0,t-300):t+301]=0.
        if i<t:yield (i,t)
def master(history,pivots,bp):
    k=len(history)
    view=np.array([g[:,[B,C,D]] for g in history])
    c=view[:,:,1].reshape(-1)
    col=(view[:,:,2]-2*view[:,:,0]-view[:,:,1]).reshape(-1,1)
    pairs=sorted(pivots)
    if pairs:
        i,j=map(list,zip(*pairs))
        cuts=np.concatenate([g[:,j]-(1-bp/10000)*g[:,i]+bp/10000*g[:,C,None] for g in history])
        col=np.c_[col,cuts]
    matrix=np.c_[col,-np.tile(np.eye(6),(k,1))]
    A=np.vstack([matrix,np.r_[0.,np.ones(len(pairs)),np.zeros(6)]])
    r=linprog(np.r_[np.zeros(col.shape[1]),np.ones(6)],A,np.r_[-c,12.],
        bounds=[(0,.5)]+[(0,2)]*len(pairs)+[(0,None)]*6,method='highs',
        options={'dual_feasibility_tolerance':1e-8,'primal_feasibility_tolerance':1e-8})
    assert r.success,r.message
    # Another set of candidate cuts follows the convex combination suggested by the master.
    counts=-r.ineqlin.marginals[:-1].reshape(k,6)
    combined=np.zeros(D+1)
    for g,w in zip(history,counts):
        for row,f in zip(g,w):
            if f>0:combined+=row*f
    alpha=[(i,j,x) for (i,j),x in zip(pairs,r.x[1:]) if x>1.e-9]
    return r.fun,r.x[0],alpha,combined
def solve(oracle,fee,bp,first,rounds):
    history=[first]
    best=(first[:,C].sum(),0,[])
    pivots=set()
    for step in range(rounds):
        if bp<10000:pivots.update(potential(history[-1].sum(0),bp))
        lb,october,alpha,mix=master(history,pivots,bp)
        if bp<10000:
            extras=set(potential(mix,bp))-pivots
            if extras:
                pivots.update(extras)
                lb,october,alpha,mix=master(history,pivots,bp)
        a=weights(bp,october,alpha)
        paths=oracle(a);obj=paths.sum(0)@a
        assert lb<=obj+2.e-6
        if obj<best[0]:best=(obj,october,alpha)
        if not step%10 or step+1==rounds:print(fee,bp,step,len(pivots),*(round(x,7) for x in (lb,obj,best[0],october)),flush=True)
        if best[0]<.9997 or (obj-lb<1e-6 and not (set(potential(mix,bp))-pivots)):break
        if bp<10000:pivots.update(potential(mix,bp))
        history.append(paths)
    value,g,rows=best
    print('chosen',fee,bp,step,len(rows),round(value,8),flush=True)
    return dict(bp=bp,october=round(g*den),dd=[[i,j,round(f*den)] for i,j,f in rows if round(f*den)>0])
if __name__=='__main__':
    shared()
    fee=int(sys.argv[1])
    path=base/('fee-%d.json'%fee)
    tests=json.loads(path.read_bytes())['tests'] if path.exists() else []
    panels=[]
    for coin in coins:
        panels.append(Panel(market(n.load_tape(coin),coin,fee)))
        print('read',coin,flush=True)
    with ThreadPoolExecutor(max_workers=3) as pool:
        f=curve(panels)
        start=f(weights(0,0.,[]))
        print('unrestricted',start[:,C].sum(),flush=True)
        for code in sys.argv[2:]:
            bp,r=map(int,code.split('/'))
            fix=solve(f,fee,bp,start,r)
            if any(item['bp']==bp for item in tests):raise ValueError('already priced')
            tests.append(fix)
            path.write_text(json.dumps(dict(fee=fee,tests=tests),indent=1)+'\n')
