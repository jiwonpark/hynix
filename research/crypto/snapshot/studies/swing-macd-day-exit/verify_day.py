"""Independent lot trigger, order size, fee, funding and mark checks."""
from day_exit import *
def audit(data,case,conf,eq,t,stats,all_lots=False):
 g,c,macs,offset,sig,slots,exp=data
 n=len(g)-1;lag,lev,fee,slip=cases[case];macro,u,keep,target,hard,opp,lim=conf
 assert stats['dead']<0
 a,j,s=t[:,[1,2,3]].T.astype(int);p=t[:,4];q=t[:,5]
 np.testing.assert_array_equal(t[:,0]+lag,a)
 np.testing.assert_allclose(g[a+1,j,0]*(1+s*slip),p)
 assert (q>=t[:,27]).all()
 assert np.all(q>0)
 chosen=exp[macro];lookup={(d,k):v for (d,k,_),v in zip(sig,chosen)}
 assert all(lookup[(d-lag,k)]==side for d,k,side in zip(a,j,s))
 assert (np.diff(a*6+j)>0).all()
 changes=np.zeros((n,6));expenses=np.zeros(n);fund=np.zeros(len(t));net=np.zeros(len(t))
 np.add.at(changes,(a,j),s*q)
 np.add.at(expenses,a,q*(p*fee+g[a+1,j,0]*slip))
 for k in [12,16]:
  at=t[:,k].astype(int);good=t[:,k+2]>0;tx=t[:,k+1];qty=t[:,k+2]
  live=good&(at<n)
  assert (at[good]>a[good]).all() and np.all(g[at[live]+1,j[live],5]>0)
  np.testing.assert_allclose(tx[live],g[at[live]+1,j[live],0]*(1-s[live]*slip))
  np.testing.assert_allclose(tx[good&~live],g[-1,j[good&~live],3])
  np.add.at(changes,(at[live],j[live]),(-s*qty)[live])
  np.add.at(expenses,at[live],(qty*(fee*tx+slip*g[np.minimum(n,at+1),j,0]))[live])
  charges=-s*qty*(c[np.minimum(n,at+1),j]-c[a+1,j])
  pnl=qty*(s*(tx-p)-fee*(p+tx*live))+charges
  np.testing.assert_allclose(t[:,k+3],pnl,atol=1e-8)
  net+=pnl;fund+=charges
 np.testing.assert_allclose(net,t[:,11],atol=1e-8)
 np.testing.assert_allclose(fund,t[:,9],atol=1e-8)
 inventory=np.cumsum(changes,axis=0)
 peak=1000.;worst=0.;err=0.;levmax=0.
 for b in range(0,n,30000):
  e=min(n,b+30000);z=g[b+1:e+1]
  h=inventory[b:e];old=inventory[b-1:e-1] if b else np.vstack([np.zeros(6),h[:-1]])
  before=eq[b:e]+(old*(z[:,:,0]-g[b:e,:,3]-z[:,:,4])).sum(1)
  post=before-expenses[b:e]
  preAdd=post.copy()
  sel=(a>=b)&(a<e)
  np.add.at(preAdd,a[sel]-b,(q*(p*fee+g[a+1,j,0]*slip))[sel])
  np.testing.assert_allclose(preAdd[a[sel]-b],t[sel,6],atol=1.e-6,rtol=1.e-6)
  gross=(abs(h)*z[:,:,0]).sum(1)
  if sel.any():levmax=max(levmax,np.max((gross/post)[a[sel]-b]))
  bad=post+(h*(np.where(h>0,z[:,:,2],z[:,:,1])-z[:,:,0])).sum(1)
  close=post+(h*(z[:,:,3]-z[:,:,0])).sum(1)
  err=max(err,np.max(abs(close-eq[b+1:e+1])))
  values=np.column_stack([before,preAdd,post,bad,close]).ravel()
  peaks=np.maximum(peak,np.maximum.accumulate(values));peak=peaks[-1];worst=min(worst,(values/peaks-1).min())
 assert err<1e-6 and levmax<=5.000001
 np.testing.assert_allclose(worst*100,stats['dd'],atol=1e-4)
 return dict(error=err,peak_fill_lev=levmax,loss=worst*100)
def independent_checks(w,key,case,paths,eq,t,stats):
 fresh,gate,tp,extra,limit=variants[key]
 base,aligned,choices=paths
 g,c,macs,offset,_,slots,_=base
 sig,spec=choices[fresh,gate];lag,lev,fee,slip=cases[case]
 # Confirm all filled entries were in the position-independent stream.
 other=(g,c,macs,offset,sig,slots,{'hist':sig[:,2]})
 point=audit(other,case,('hist',1,True,tp,0,0,limit),eq,t,stats)
 n=len(g)-1;start=windows[w][0]
 archive=np.load(U/('marks0.npz' if w=='older' else 'marks1.npz'))
 m=archive['data'];origin=start-int(archive['start'])
 # Check every lot against a prefix sum of the same-direction size increments.
 a,j,d=t[:,[0,2,3]].astype(int).T
 unit=m[origin+a-1,j,1].astype('int64')
 step=np.array([float(z[0]) for z in steps])[j]
 min_at=m[origin+a+lag,j,0]
 np.testing.assert_allclose(t[:,27],unit*step,atol=1e-12)
 trend=macs['hist'][(offset+a)//D,j]
 for coin in range(6):
  for side in [-1,1]:
   use=(j==coin)&(d==side)
   if not use.any():continue
   subtotal=np.cumsum(unit[use]*extra*(trend[use]==side))
   issued=np.rint(t[use,5]/step[use]).astype(int)
   np.testing.assert_array_equal(issued-unit[use],np.diff(np.r_[0,subtotal//100]))
   np.testing.assert_array_equal(subtotal%100,t[use,29])
   np.testing.assert_array_equal(np.r_[0,subtotal%100][:-1],t[use,28])
   assert np.all(issued>=min_at[use])
 if tp==0:
  assert not stats['blocked']
  assert not (t[:,12]>=0).any()
  # Search the completed daily boundaries separately from the simulator
  # in the independent, unfiltered app state array. No entry-event filtering.
  raw=np.load(P/(('spot' if w in eth else 'perp')+'-'+('early' if w=='older' else 'late')+'.npz'))
  frames=raw['states'][:,:,2]
  boundaries=np.arange((-start)%60,n,60)
  grid=frames[(start+boundaries-int(raw['start']))//5]
  signs=np.array([0,0,1,1,0,-1,1,-1,-1])
  index=(a+start-int(raw['start']))//5
  state=frames[index,j]
  lower=raw['states'][index,j,:]
  np.testing.assert_array_equal(signs[lower],np.repeat(d[:,None],4,1))
  if gate==2:
   df=pd.read_csv(R/'daily.csv.gz')
   source='spot' if w in eth else 'perp'
   lookup={(v.minute,v.coin):int(v.state) for v in df[df.source==source].itertuples()}
   last=np.array([lookup[(int(dec//D*D),coin)] for dec,coin in zip(a+start,j)])
   np.testing.assert_array_equal(signs[last],d)
   assert (trend==d).all()
  if key!='hour':
   state=last
   boundaries=np.arange((-start)%D,n,D)
   grid=np.array([[lookup.get((int(x+start),c),0) for c in range(6)] for x in boundaries])
  np.testing.assert_array_equal(signs[state],d)
  end=np.full(len(t),n,dtype=int)
  for coin in np.unique(j):
   for vote in np.unique(state):
    rows=(j==coin)&(state==vote)
    if not rows.any():continue
    current=grid[:,coin]
    rejected=(current!=vote if key=='state' else
      signs[current]==-signs[vote] if key=='opposite' else signs[current]!=signs[vote])
    candidates=np.r_[boundaries[rejected],n]
    end[rows]=candidates[np.searchsorted(candidates,a[rows],side='right')]
  assert np.all(end>a)
  assert np.all((end[end<n]+start)%(60 if key=="hour" else D)==0)
  # Fills cannot occur before the first executable minute after a break.
  ex=np.minimum(n,end+lag)
  while True:
   deferred=(ex<n)&(g[np.minimum(n,ex+1),j,5]<=0)
   if not deferred.any():break
   ex[deferred]+=1
  np.testing.assert_array_equal(ex,t[:,16])
  np.testing.assert_array_equal(ex<n,t[:,21])
  np.testing.assert_array_equal(np.where(ex<n,end,-1),t[:,26])
  np.testing.assert_allclose(t[:,18],t[:,5],atol=1e-12)
  split=np.r_[False,t[1:,22]==t[:-1,22]]
  for coin in range(6):
   use=j==coin;idx=np.flatnonzero(use)
   if len(idx)<2:continue
   together=t[idx[:-1],22]==t[idx[1:],22]
   assert (t[idx[:-1][together],16]==t[idx[1:][together],16]).all()
  point['checked_breaks']=len(t)
 else:point['checked_breaks']=0
 return point
def verify():
 a=pd.read_csv(T5/'accounts.csv');p=pd.read_csv(T5/'periods.csv.gz')
 assert len(a)==len(variants)*7*5 and len(p)==len(variants)*5*163
 assert not a.duplicated(ids).any() and not p.duplicated(ids+['unit','index']).any()
 assert (np.isfinite(p.net_pct)==(p.initial>0)).all()
 assert (p.loc[p.initial==0,'final']==0).all()
 np.testing.assert_allclose((p.final/p.initial-1)*100,p.net_pct,atol=1e-6)
 assert a.peakEntry.max()<=5.000001
 assert (a.processed==a.entries+a.invalid+a.cap+a.blocked+a.full+a.missing).all()
 assert (a.signals>=a.processed).all()
 assert (a.paidFees>=0).all()
 survived=a[a.dead<0]
 np.testing.assert_allclose(survived.ending,1000+survived.movement+survived.paidFunding-survived.paidFees-survived.slip,atol=1.e-5)
 exhausted=a[a.dead>=0]
 assert (exhausted.ending==0).all() and (exhausted.dd==-100).all()
 np.testing.assert_allclose(exhausted.closed_usd+exhausted.open_net+exhausted.deficit,-1000,atol=1.e-5)
 o=pd.read_csv(R/'accounts.csv');old=o[o.rule=='hour'].sort_values(['window','scenario'])
 new=a[a.rule=='hour'].sort_values(['window','scenario'])
 for key in ['entries','ending','closed','paidFunding','paidFees','dd','lot_hit','tp_count','campaigns']:
  np.testing.assert_allclose(old[key],new[key],atol=1.e-7)
 results=[]
 for w,g,sig,slots,src in tapes():
  first,days=windows[w];cal=cuts(first,days*D)
  paths=timelines(w,g,sig,slots,src)
  q=a[a.window==w].sort_values(['rule','scenario'])
  for u in ['month','block']:
   z=p[(p.window==w)&(p.unit==u)].sort_values(['rule','scenario','index'])
   assert len(z)==(len(cal[u])-1)*len(q)
   if len(z):
    np.testing.assert_array_equal(z.a,cal[u][z['index']])
    np.testing.assert_array_equal(z.b,cal[u][z['index']+1])
    left=z.initial.to_numpy().reshape(len(q),-1);right=z.final.to_numpy().reshape(len(q),-1)
    np.testing.assert_allclose(left[:,1:],right[:,:-1])
    np.testing.assert_array_equal(((left>0)&(right>=left*2)).sum(1),q[u+'_pass'])
    np.testing.assert_array_equal((right<left).sum(1),q[u+'_loss'])
  cases0=[('day',k) for k in scenarios]+[('opposite','base'),('state','base'),('hour','base')]
  for key,case in cases0:
   eq,t,s=simulate(paths,key,case)
   row=q[(q.rule==key)&(q.scenario==case)].iloc[0]
   np.testing.assert_allclose([eq[-1],s['dd']],[row.ending,row.dd],atol=1.e-7)
   cut=p[(p.window==w)&(p.rule==key)&(p.scenario==case)]
   np.testing.assert_allclose(eq[cut.a],cut.initial,atol=1.e-7)
   np.testing.assert_allclose(eq[cut.b],cut.final,atol=1.e-7)
   if case=='base' and (w in eth or key=='day'):
    old=np.load(T5/(w+'-'+key+'.npz'))
    np.testing.assert_allclose(old['lots'],t)
    np.testing.assert_allclose(old['equity'],eq[::60])
   point=independent_checks(w,key,case,paths,eq,t,s)
   base,aligned,choices=paths
   g0,c0,mm,off,_,k0,_=base;split=len(g)//2+673
   smaller=(g0[:split+1],c0[:split+1],{k:v[:1+(split+off)//1440] for k,v in mm.items()},off,None,k0,None)
   flt=variants[key][:2]
   ss,m=choices[flt];ok=ss[:,0]<split
   ep,tp,sp=simulate((smaller,{k:v[:1+split//5] for k,v in aligned.items()},{flt:(ss[ok],{k:v[ok] for k,v in m.items()})}),key,case)
   np.testing.assert_array_equal(ep,eq[:split+1])
   results.append(dict(window=w,rule=key,scenario=case,prefix=split,**point))
  print(w,len(results),flush=True)
  del paths,base,g0,c0,g,smaller;gc.collect()
 store_t(pd.DataFrame(results),'audit.csv')
 print(len(a),'accounts',len(p),'periods',sum(x['checked_breaks'] for x in results),'breaks')
if __name__=='__main__':verify()
