"""Reuse the same order model and independent ledger with the new signal and artifact sources."""
from span_votes import *
from types import FunctionType
import joint_test as simulator
import feasible_joint as capacity
def adapt(fn,**kwargs):
    return FunctionType(fn.__code__,dict(fn.__globals__,base=base,get=stored,record=record,**kwargs))
def read(k):return pd.read_csv(base/(k+'.csv.gz'),float_precision='round_trip')
def directions():
    d=adapt(capacity.directions)()
    assert np.array_equal(d['pullback'],d['half'])
    return d
if __name__=='__main__':
    if '--bounds' in sys.argv:
        adapt(capacity.capacity,directions=directions)()
    else:adapt(simulator.simulate)()
