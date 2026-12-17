from day_exit import *
a=pd.read_csv(T5/'accounts.csv');base=a[a.scenario=='base']
periods=pd.read_csv(T5/'periods.csv.gz')
b=base.set_index(['window','rule'])
for kind in ['month','block']:
 v=periods[(periods.scenario=='base')&(periods.unit==kind)].pivot(index=['window','from_KST','to_KST'],columns='rule',values='net_pct')
 assert v.shape[1]==len(variants)
 store_t(v.reset_index(),kind+'s.csv')
common=a[a.window.isin(fixed)].groupby(['rule','scenario'])
s=common.agg(months=('months','sum'),month_losses=('month_loss','sum'),month_dead=('month_dead','sum'),blocks=('blocks','sum'),block_losses=('block_loss','sum'),block_dead=('block_dead','sum'),passed_months=('month_pass','sum'),passed_blocks=('block_pass','sum'),worst_dd=('dd','min'))
assert (s.months==43).all() and (s.blocks==46).all()
store_t(a.pivot(index=['rule','scenario'],columns='window',values='net_pct')[eth+fixed].join(s).reset_index(),'comparison.csv')
assert (s.passed_months<43).all() and (s.passed_blocks<46).all()
def stamp(v):
 u,m=np.unique(np.asarray(v,int),return_inverse=True)
 times=np.char.replace(np.datetime_as_string((u+540).astype('datetime64[m]'),unit='m'),'T',' ')
 ix=np.arange(0,len(u),413)
 np.testing.assert_array_equal(times[ix],np.asarray(kst(u[ix]).strftime('%Y-%m-%d %H:%M')))
 return times[m].astype(object)
exports=[];groups=[];by_side=[];summ=[];paired=[]
for w in eth+fixed:
 start,days=windows[w]
 z=pd.DataFrame(np.load(T5/(w+'-day.npz'))['lots'],columns=columns)
 r=b.loc[w,'day']
 src='spot' if w in eth else 'perp'
 store=np.load(P/(src+'-'+('early' if w=='older' else 'late')+'.npz'))
 frame=store['states'];first=int(store['start'])
 z['asset']=np.asarray(A)[z.coin.astype(int)]
 z['window']=w;z['lot']=z.index+1;z['group']=z.group.astype(int)
 z['direction']=np.where(z.side>0,'long','short')
 z['ordinal']=z.groupby('group').cumcount()+1
 z['held_minutes']=z.end_time-z['at'];z['notional']=z.p*z.q
 z['extra']=(z.q-z.unit).round(8)
 z['decision_KST']=stamp(z.dec+start)
 z['fill_KST']=stamp(z['at']+start)
 z['end_KST']=stamp(z.end_time+start)
 z['break_KST']=np.where(z.closed>0,stamp(z.end_dec+start),np.nan)
 z['status']=np.where(z.closed>0,'1D changed','open at mark')
 directions=np.array([0,0,1,1,0,-1,1,-1,-1])
 states=frame[(start+z.dec.astype(int)-first)//5,z.coin.astype(int)]
 last=frame[(start+np.maximum(0,z.end_dec.astype(int))-first)//5,z.coin.astype(int)]
 daily=day_matrix(w)
 j=z.coin.astype(int)
 states=np.column_stack([states,daily[(start%D+z.dec.astype(int))//D,j]])
 last=np.column_stack([last,daily[(start%D+np.maximum(0,z.end_dec.astype(int)))//D,j]])
 assert (directions[states]==z.side.values[:,None]).all()
 lost=directions[last]!=z.side.values[:,None]
 assert lost[z.closed>0,4].all()
 valid=z.closed>0
 previous=daily[(start%D+z.loc[valid,'end_dec'].astype(int))//D-1,z.loc[valid,'coin'].astype(int)]
 assert (directions[previous]==z.side[valid].values).all()
 assert ((start+z.end_dec[valid])%D==0).all()
 z['daily_change']=np.where(valid,np.where(directions[last[:,4]]==0,'neutral','opposite'),'open')
 z['lost']=np.where(z.closed>0,[' '.join(s for s,yes in zip(['5m','15m','1h','4h','1d'],rr) if yes) for rr in lost],'open')
 for idx,tf in enumerate(['5m','15m','1h','4h','1d']):
  z['entry_'+tf]=states[:,idx];z['exit_'+tf]=np.where(z.closed>0,last[:,idx],np.nan)
 assert np.all(z.take_time<0) and np.all(z.take_qty==0)
 v=z.groupby('group')
 assert (v[['direction','coin','end_time','closed']].nunique()==1).all().all()
 columns0='window lot group ordinal asset direction decision_KST fill_KST p unit extra q notional break_KST daily_change lost end_KST status end_p held_minutes pnl fees funding net entry_5m entry_15m entry_1h entry_4h entry_1d exit_5m exit_15m exit_1h exit_4h exit_1d'.split()
 exports.append(z[columns0].rename(columns={'p':'entry_price','q':'quantity','end_p':'exit_or_mark_price'}))
 g=v.agg(**{k:(k,'first') for k in ['window','asset','direction','fill_KST','break_KST','daily_change','lost','end_KST','status','end_p']},
    entries=('lot','size'),first_lot=('lot','min'),last_lot=('lot','max'),**{k:(k,'sum') for k in ['q','notional','pnl','fees','funding','net']}).reset_index()
 assert len(g)==r.campaigns and len(z)==r.entries
 np.testing.assert_allclose(1000+g.net.sum(),r.ending,atol=1e-5)
 g.loc[g.status=='open at mark','break_KST']=np.nan
 groups.append(g)
 if w in eth:
  old=pd.DataFrame(np.load(T5/(w+'-hour.npz'))['lots'],columns=columns)
  fields=['dec','at','coin','side','p','q']
  np.testing.assert_array_equal(z[fields],old[fields])
  compare=g[['window','group','direction','fill_KST','end_KST','daily_change','entries','net']].copy()
  compare['hour_net']=old.net.groupby(z.group).sum().reindex(g.group).values
  compare['delta_USDT']=compare.net-compare.hour_net
  compare['longer']=(z.end_time>old.end_time).groupby(z.group).sum().reindex(g.group).values
  compare['shorter']=(z.end_time<old.end_time).groupby(z.group).sum().reindex(g.group).values
  compare['prev_groups']=old.group.groupby(z.group).nunique().reindex(g.group).values
  np.testing.assert_allclose(compare.delta_USDT.sum(),r.ending-b.loc[(w,'hour'),'ending'],atol=1e-6)
  paired.append(compare)
 for tag,q in z.groupby(['asset','direction']):
  by_side.append(dict(window=w,symbol=tag[0],side=tag[1],entries=len(q),price=q.pnl.sum(),fees=q.fees.sum(),funding=q.funding.sum(),net=q.net.sum()))
 for name,sel in [('first',z.ordinal==1),('additional',z.ordinal>1),('entire',np.ones(len(z),bool))]:
  q=z[sel]
  summ.append(dict(window=w,entry=name,count=len(q),marked=int((q.closed==0).sum()),before_fees=q.pnl.sum(),fees=q.fees.sum(),
      funding=q.funding.sum(),net=q.net.sum(),break_even_commission_bp=(q.pnl.sum()+q.funding.sum())/q.turnover.sum()*1e4,
      positive_closed=int(((q.net>0)&(q.closed==1)).sum()),median_minutes=q.held_minutes.median()))
store_t(pd.concat(paired,ignore_index=True),'matched.csv')
store_t(pd.concat(exports[:4],ignore_index=True),'eth_lots.csv')
store_t(pd.concat(exports[4:],ignore_index=True),'portfolio_lots.csv.gz')
store_t(pd.concat(groups,ignore_index=True),'positions.csv.gz')
store_t(pd.DataFrame(summ),'effect.csv')
store_t(pd.DataFrame(by_side),'by_asset.csv')
print(pd.DataFrame(summ).query("window=='last365'").to_string(index=False))
print(groups[2].groupby('daily_change').net.agg(['size','sum']))
print('base',s.loc[('day','base')].to_dict())
print(len(a),'accounts,',len(periods),'periods,',sum(map(len,exports)),'lots')
