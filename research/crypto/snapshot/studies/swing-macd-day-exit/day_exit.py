"""Feed daily completed MACD states to the checked hourly engine."""
from five import *
import five as ref
T5=Path(__file__).resolve().parent
def store_t(frame,name):
 path=T5/name
 if '--check' in sys.argv:pd.testing.assert_frame_equal(frame.reset_index(drop=True).rename_axis(None,axis=1),pd.read_csv(path,float_precision='round_trip'),check_dtype=False,atol=1.e-7)
 else:frame.to_csv(path,index=False,compression=dict(method='gzip',compresslevel=3,mtime=0) if name.endswith('.gz') else None)
variants={key:(0,2,0,1,all_slots) for key in ('day','hour','state','opposite')}
def timelines(w,g,sig,slots,src):
 base,views,choices=ref.timelines(w,g,sig,slots,src)
 n=len(g)-1;start=windows[w][0];d=day_matrix(w)
 daily=d[(np.arange(0,n+1,5)+start%D)//D]
 assert daily.shape==views[1].shape
 transition=np.flatnonzero((daily[1:]!=daily[:-1]).any(1))+1
 assert ((transition*5+start)%D==0).all()
 views.update({4:vote[daily],5:daily})
 stream=choices[0,2][0];a,j,direction=stream.T
 np.testing.assert_array_equal(views[4][a//5,j],direction)
 return base,views,choices
def simulate(paths,key,case):
 base,views,choices=paths
 if key=='hour':return ref.simulate(paths,key,case)
 v={1:views[4],2:views[5],3:views[4]}
 eq,t,r=ref.simulate((base,v,choices),'hour' if key=='day' else key,case)
 sel=t[:,21]>0
 assert ((t[sel,26]+base[3])%D==0).all()
 assert np.all(t[sel,16]>=t[sel,26]+cases[case][0])
 return eq,t,r
