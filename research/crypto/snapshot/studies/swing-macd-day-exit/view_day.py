from compare_exits import *
import gzip,base64
from panels import roll,b64,spot_ohlc,pack
import spacing as ext
presets=[
 ('day','1D direction changes','Exit the entire position when the daily vote turns neutral or opposite at 09:00 KST. Shorter timeframes can pause additions. They cannot close the position.'),
 ('hour','1h direction changes','Exit all lots when the completed 1h vote leaves the held direction. Neutral counts. Keep holding through a mixed 5m, 15m, 4h or 1D signal.'),
 *[(key,*pair) for key,pair in new_rules.items()],
 ('state','1D state changes','Exit all lots whenever the 1D state number changes, even if the new state votes the same way. An aligned candle may enter again.'),
 ('opposite','1D opposite vote','Hold through neutral days. Exit all lots when the completed 1D vote is opposite the position.'),
]
def daily_panel(base,t,v,osc,states):
 origin=base//D*D-65*D
 ts,ys=spot_ohlc()
 st,spotdays=pack(ts,ys,D,base)
 ts0=np.searchsorted(st,origin);st=st[ts0:];spotdays=spotdays[ts0:]
 assert st[0]==origin and st[-1]==end//D*D
 # Include 65 warmup days. Reconcile spot and perpetual closes independently.
 oldbars=np.load('ETH-archive.npy',mmap_mode='r')
 cutoff=old-570240+len(oldbars)
 warm=oldbars[origin-D-(old-570240):,:4]
 b=ARCH/'previous'/'ETHUSDT-1m-2024-12.zip'
 g=pd.read_csv(io.BytesIO(md5check(b)),compression='zip',usecols=['open_time','open','high','low','close'])
 assert g.open_time.iat[0]//60000==cutoff and np.all(np.diff(g.open_time)==60000)
 bridge=g.loc[g.open_time//60000<start,['open','high','low','close']].to_numpy()
 assert cutoff+len(bridge)==start
 bars=np.load(ARCH/'transitions'/'ETH.npz')['perp'][:st[-1]-start,:4]
 u=np.vstack([warm,bridge,bars]).reshape(-1,D,4)
 p=np.c_[u[:,0,0],u[:,:,1].max(1),u[:,:,2].min(1),u[:,-1,3]]
 x=np.searchsorted(t,st)
 assert x.min()>=248
 np.testing.assert_array_equal(t[x],st)
 np.testing.assert_array_equal(v[x],spotdays[:,3])
 pt,pv=daily_series('ETH','perp')
 np.testing.assert_allclose(pv[np.searchsorted(pt,st)],p[:,3],atol=1e-8)
 prices=np.c_[spotdays,p]*100
 np.testing.assert_allclose(prices,np.rint(prices),atol=1e-6,rtol=0)
 print('daily',len(st),kst(st[0]),kst(st[-1]),states[x[-1]-248])
 return dict(tf='1D',step=D,t0=int(origin-base),prices=b64(np.rint(prices),'<i4'),lines=b64(osc[x-248],'<f8'),states=b64(states[x-248],'u1'))
def render():
 original=json.loads((P/'trades.html').read_text().split('const db=',1)[1].split(',el=id=>',1)[0])
 base=original['base']
 t,v=daily_series('ETH','spot')
 osc,states=roll(v,1440)
 d=t[248:]-base;direction=compute(v)[248:,0]
 api={k:original[k] for k in ['frames','minutes','base']}
 api['daily']=np.column_stack([d,osc,osc[:,0]-osc[:,1],direction]).tolist()
 api['frames'].append(daily_panel(base,t,v,osc,states))
 api['presets']=presets;api['runs']={}
 for w,g,s,slots,src in tapes():
  if w not in eth:break
  paths=timelines(w,g,s,slots,src);off=windows[w][0]-base
  if w=='last700':
   assert off==0 and A[1]=='ETH' and cases['base']==(1,5,.0005,0)
   frame=api['frames'][0]
   assert frame['step']==5 and frame['t0']%5==0
   p=np.frombuffer(base64.b64decode(frame['prices']),'<i4').reshape(-1,8)
   np.testing.assert_allclose(p[-frame['t0']//5:,7]/100,g[::5,1,3],atol=1e-8,rtol=0)
   api['feeRate']=cases['base'][2]
   f=g[1:,1,4]
   api['carry']=[[int(j),float(f[j])] for j in np.flatnonzero(f)]
  panels_by_id={}
  for k,name,desc in presets:
   fresh,gate,tp,extra,limit=variants[k]
   stored=np.load(T5/(w+'-'+k+'.npz'))
   lots=stored['lots'];eq=stored['equity']
   row=pd.read_csv(T5/('exit_accounts.csv' if k in new_rules else 'accounts.csv')).query("window==@w and rule==@k and scenario=='base'").iloc[0]
   assert row.dead<0
   meta=row
   keep=lots[:,[1,3,4,5,6,7,9,11,12,13,14,15,16,17,18,19,20,21,22,27,28,29]].copy()
   marks=lots[:,26].copy();marks[marks>=0]+=off
   keep=np.column_stack([keep,marks])
   for j in [0,8,12]:keep[keep[:,j]>=0,j]+=off
   info=details(lots)
   stream=paths[2][fresh,gate][0]
   signal=np.c_[stream[:,0]+off,stream[:,2]].tolist()
   assert all(vote[states[np.searchsorted(d,a,'right')-1]]==b for a,b in signal)
   panels_by_id[k]=dict(target=int(tp),gate=gate,fresh=fresh,extras=extra,lots=b64(keep,'<f8'),n=len(lots),equity=b64(eq,'<f8'),dd=meta['dd'],ending=eq[-1],
     hit=info['lot_hit'],runs=info['campaigns'],done=info['closed_campaigns'],openNet=info['open_net'],runHit=info['campaign_hit'],closed=info['closed'],signals=signal)
  api['runs'][w[4:]]=panels_by_id
  print(w,len(panels_by_id),flush=True)
 template=(T5/'view.in').read_text()
 payload=gzip.compress(json.dumps(api,separators=(',',':'),allow_nan=False).encode(),compresslevel=4,mtime=0)
 html=template.replace('__DATA__',base64.b64encode(payload).decode())
 print('Size',len(html))
 staged=T5/'pending.html'
 with staged.open('w') as output:
  for i in range(0,len(html),262144):output.write(html[i:i+262144])
 assert staged.read_text()==html
 staged.replace(T5/'trades.html')
if __name__=='__main__':render()
