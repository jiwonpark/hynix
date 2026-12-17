"""Hold the app entry votes fixed. Change only the decision to flatten."""
import day_exit as original
from day_exit import *
import hourly
from verify_day import audit
new_rules={
 'fourHour':('4h direction changes','Close all lots when the completed 4h vote turns neutral or opposite.'),
 'fourLeft':('Fewer than 4 agree','Hold while at least four of the five votes support the position. Exit all lots at three or fewer.'),
 'fourAgainst':('4 votes against','Hold until at least four votes point against the position. Neutral votes do not count as opposition.'),
 'lostOne':('5/5 breaks','Close all lots at the first 5m check with fewer than five votes still supporting the position.')}
variants={**original.variants,**{k:original.variants['hour'] for k in new_rules}}

def timelines(w,g,sig,slots,src):
 base,views,choices=original.timelines(w,g,sig,slots,src)
 start,days=windows[w];rows=len(views[1])
 f=np.load(P/(src+'-'+('early' if w=='older' else 'late')+'.npz'))
 index=(start-int(f['start']))//5
 assert int(f['start'])+index*5==start
 a=vote[f['states'][index:index+rows]]
 v=np.concatenate([a,views[4][:,:,None]],axis=2)
 assert np.array_equal(v[:,:,2],views[1])
 support=(v==1).sum(-1);oppose=(v==-1).sum(-1)
 four=(support>=4).astype('i1')-(oppose>=4).astype('i1')
 last=np.maximum.accumulate(np.where(four!=0,np.arange(rows)[:,None],0),axis=0)
 views.update(fourHour=v[:,:,3].copy(order='C'),fourLeft=four,
        fourAgainst=np.take_along_axis(four,last,axis=0),
        lostOne=(support==5).astype('i1')-(oppose==5).astype('i1'),allvotes=v)
 d,j,s=choices[0,2][0].T
 for name in new_rules:np.testing.assert_array_equal(views[name][d//5,j],s)
 return base,views,choices

def simulate(paths,key,case):
 if key not in new_rules:return original.simulate(paths,key,case)
 base,views,choices=paths
 return hourly.simulate((base,{0:views[key]},{(0,0):choices[0,2]}),'fourWay',case)

def validate(w,paths,key,case,eq,t,r):
 base,views,choices=paths
 g,c,macs,off,_,slots,_=base
 v=views['allvotes'];sig=choices[0,2][0];lag=cases[case][0]
 assert r['peakEntry']<=5.000001
 if r['dead']>=0:return -1
 d,j,side=t[:,[0,2,3]].astype(int).T
 assert np.all(v[d//5,j,:]==side[:,None])
 n=len(g)-1
 expected=np.full(len(t),n,'i8')
 for coin in np.unique(j):
  for direction in (-1,1):
   sel=(j==coin)&(side==direction)
   group=v[:,coin,:]
   if key=='fourHour':broken=group[:,3]!=direction
   elif key=='fourAgainst':broken=((group==-direction).sum(axis=1)>=4)
   else:broken=(group==direction).sum(axis=1)<(4 if key=='fourLeft' else 5)
   times=np.flatnonzero(broken)*5
   expected[sel]=np.r_[times,n][times.searchsorted(d[sel],'right')]
 if key=='fourHour':assert ((off+expected[expected<n])%240==0).all()
 fill=np.minimum(expected+lag,n)
 while True:
  pending=(fill<n)&(g[np.minimum(n,fill+1),j,5]<=0)
  if not pending.any():break
  fill[pending]+=1
 np.testing.assert_array_equal(t[:,16],fill)
 np.testing.assert_array_equal(t[:,26],np.where(fill<n,expected,-1))
 assert np.all(t[:,21]==(fill<n))
 if w in eth or case=='base':
  return audit((g,c,macs,off,sig,slots,{'hist':sig[:,2]}),case,('hist',1,True,0,0,0,all_slots),eq,t,r)['error']
 return np.nan

def compare():
 rows=[];parts=[]
 for w,g,sig,slots,src in tapes():
  paths=timelines(w,g,sig,slots,src);start,days=windows[w];cal=cuts(start,days*D)
  for key in new_rules:
   for case in scenarios:
    eq,t,r=simulate(paths,key,case)
    err=validate(w,paths,key,case,eq,t,r)
    a=details(t)
    if case=='base' and w in eth:
     assert r['dead']<0
     if '--check' in sys.argv:
      f=np.load(T5/(w+'-'+key+'.npz'))
      np.testing.assert_array_equal(f['lots'],t)
      np.testing.assert_array_equal(f['equity'],eq[::60])
     else:np.savez_compressed(T5/(w+'-'+key+'.npz'),lots=t,equity=eq[::60])
    rows.append(dict(window=w,rule=key,scenario=case,signals=len(paths[2][0,2][0]),ending=eq[-1],
       net_pct=100*(eq[-1]/1000-1),**r,**a,**segments5(eq,[w,case,key],cal,parts),error=err))
    if case=='base':print(w,key,len(t),a['closed_campaigns'],round(a['campaign_hit'],2),round(100*(eq[-1]/1000-1),3),round(r['dd'],3),r['dead'],flush=True)
   del eq,t
  del paths,g;gc.collect()
 periods=pd.DataFrame(parts,columns=ids+['unit','index','a','b','initial','final','net_pct'])
 for w in eth+fixed:
  for k,col in [('from_KST','a'),('to_KST','b')]:
   sel=periods.window==w
   periods.loc[sel,k]=kst(windows[w][0]+periods.loc[sel,col].to_numpy()).strftime('%Y-%m-%d %H:%M')
 store_t(pd.DataFrame(rows),'exit_accounts.csv')
 store_t(periods,'exit_periods.csv.gz')
 print('checked',len(rows),'histories',len(periods),'periods')
def comparison_table():
 records=pd.concat([pd.read_csv(T5/name) for name in ['periods.csv.gz','exit_periods.csv.gz']])
 matrix=records[records.scenario=='base'].pivot(index=['window','unit','from_KST','to_KST'],columns='rule',values='net_pct')
 assert set(matrix.columns)==set(variants) and len(matrix)*len(variants)==sum(records.scenario=='base')
 for w in eth:
  first=np.load(T5/(w+'-day.npz'))['lots']
  for key in variants:
   other=np.load(T5/(w+'-'+key+'.npz'))['lots']
   np.testing.assert_array_equal(first[:,[0,1,2,3,4,5,27]],other[:,[0,1,2,3,4,5,27]])
 names={'day':'Daily change','hour':'Hourly change','opposite':'Opposite day','state':'Daily state change','fourHour':'4h change','fourLeft':'Below 4 of 5','fourAgainst':'4 of 5 opposite','lostOne':'Below 5 of 5'}
 for mode in ('month','block'):
  frame=matrix.xs(mode,level='unit').rename(columns={k:v+' (%)' for k,v in names.items()})
  store_t(frame.reset_index(),'exit_'+mode+'s.csv')
if __name__=='__main__':
 compare()
 comparison_table()

