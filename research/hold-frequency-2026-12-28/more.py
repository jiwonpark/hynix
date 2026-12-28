from paper import *
names=['quiet_half','pair_sparse','dip_peers','opposed_week','pair_balanced','quiet_day','dip_flow']
rows=[]
for w in ['recent','middle','older']:
    for row in test(w,m.sim.windows[w][1],names):
        rows.append(row)
        pd.DataFrame(rows).to_csv('paper-extra.csv',index=False)
    m.sim.market.cache_clear()
