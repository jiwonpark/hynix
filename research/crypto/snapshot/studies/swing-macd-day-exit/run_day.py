from day_exit import *
def run():
 rows=[];periods=[];old=pd.read_csv(R/'accounts.csv')
 for w,g,sig,slots,src in tapes():
  paths=timelines(w,g,sig,slots,src);first,days=windows[w];cal=cuts(first,days*D)
  def one(job):
   key,case=job
   eq,t,r=simulate(paths,key,case)
   fresh,match,tp,how,limit=variants[key]
   count=len(paths[2][fresh,match][0])
   if key=='hour':
    row=old[(old.rule=='hour')&(old.window==w)&(old.scenario==case)].iloc[0]
    np.testing.assert_allclose([eq[-1],len(t),r['turnover'],r['dd'],r['invalid']],[row.ending,row.entries,row.turnover,row.dd,row.invalid],atol=1.e-7)
   pieces=[];closed=t[:,21]>0
   if case=='base' and (w in eth or key=='day'):
    np.savez_compressed(T5/(w+'-'+key+'.npz'),lots=t,equity=eq[::60])
   row=dict(window=w,rule=key,scenario=case,signals=count,ending=eq[-1],net_pct=(eq[-1]/1000-1)*100,
      **r,**details(t),**segments5(eq,[w,case,key],cal,pieces),
      per_day=len(t)/days,extra=int((t[:,5]>t[:,27]).sum()),median_usd=np.median(t[:,5]*t[:,4]),
      closed_wins=int(((t[:,11]>0)&closed).sum()),median_minutes=np.median(t[closed,16]-t[closed,1]),
      closed_usd=t[closed,11].sum(),profit_usd=t[closed&(t[:,11]>0),11].sum(),loss_usd=t[closed&(t[:,11]<=0),11].sum())
   return row,pieces
  with ThreadPoolExecutor(max_workers=3) as pool:
   for a,p in pool.map(one,[(k,c) for c in scenarios for k in variants]):
    rows.append(a);periods.extend(p)
    if a['scenario']=='base' and a['rule'] in variants:
     print(w,a['rule'],a['entries'],round(a['net_pct'],3),round(a['dd'],2),a['cap'],a['invalid'],flush=True)
  del g,paths;gc.collect()
  store_t(pd.DataFrame(rows),'accounts.csv')
 dates=pd.DataFrame(periods,columns=ids+['unit','index','a','b','initial','final','net_pct'])
 for w in eth+fixed:
  active=dates.window==w
  for k,col in [('from_KST','a'),('to_KST','b')]:
   mins=dates.loc[active,col];unique=mins.unique()
   dates.loc[active,k]=mins.map(dict(zip(unique,kst(windows[w][0]+unique).strftime('%Y-%m-%d %H:%M'))))
 store_t(dates,'periods.csv.gz')
if __name__=='__main__':run()
