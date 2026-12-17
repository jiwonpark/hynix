"""Recover signed inventory and cash directly from both standalone chart inputs.
Check every five-minute point against a fresh replay for every displayed mode.
"""
from day_exit import *
import view_five,view_day,base64,gzip
m=0.;n=0
cache=[]
for u,home in [(view_five,R),(view_day,T5)]:
 chart=json.loads(gzip.decompress(base64.b64decode((home/'trades.html').read_text().split("unpack('",1)[1].split("'",1)[0])))
 frame=chart['frames'][0];v=np.frombuffer(base64.b64decode(frame['prices']),'<i4').reshape(-1,8)[:,7]/100
 cache.append((u,chart,v[-frame['t0']//5:]))
for w,g,s,slots,src in tapes():
 if w not in eth:break
 for u,chart,v in cache:
  paths=u.timelines(w,g,s,slots,src)
  first=windows[w][0]-chart['base']
  close=v[first//5:]
  np.testing.assert_allclose(close,g[::5,1,3],rtol=0,atol=1e-8)
  fund=np.zeros(len(g)-1)
  for i,x in chart['carry']:
   if i>=first:fund[i-first]=x
  np.testing.assert_array_equal(fund,g[1:,1,4])
  for k,info in chart['runs'][w[4:]].items():
   eq,raw,stats=u.simulate(paths,k,'base')
   a=np.frombuffer(base64.b64decode(info['lots']),'<f8').reshape(-1,23)
   pos=np.zeros(len(g));flow=np.zeros_like(pos)
   for loc in [0,12]:
    at=a[:,loc].astype(int)-first
    qty=a[:,3]*a[:,1]*(1 if loc==0 else -1)
    px=a[:,2 if loc==0 else 13]
    ok=at<len(g)-1
    assert (at[ok]>=0).all()
    np.add.at(pos,at[ok]+1,qty[ok]);np.add.at(flow,at[ok]+1,(qty*px+np.abs(qty)*px*.0005)[ok])
   pos=np.cumsum(pos)
   flow[1:]+=fund*pos[:-1]
   out=1000-np.cumsum(flow)[::5]+pos[::5]*close
   m=max(m,np.max(abs(eq[::5]-out)));n+=len(out)
   assert m<1.e-6
 print(w,n,m,flush=True)
assert n==sum((int(days)*288+1)*len(runs) for _,chart,_ in cache for days,runs in chart['runs'].items())
print('All 5m account marks verified',n,m)
