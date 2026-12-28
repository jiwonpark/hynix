import pandas as pd,numpy as np
def rank():
    a=pd.read_csv('tested.csv')
    p=a.pivot(index='rule',columns=['window','case'],values=['entries','win','net','dd'])
    b=a[a['case']!='rebuilt'].pivot(index='rule',columns=['window','case'],values=['entries','win','net','dd'])
    flags=(b-b.loc['hold']>1.e-6).T.groupby(level=[1,2]).all().T
    z=a[a['case']=='base'].groupby('rule')
    s=z.agg({'entries':'sum','closed':'sum','won':'sum','days':'sum','losses':'sum','dd':'min','signals':'sum'})
    s['win']=100*s.won/s.closed
    s['freq']=s.entries/1395
    s['pass4']=flags.sum(1)
    deltas=(p-p.loc['hold']).loc[:,pd.IndexSlice[:,:,'base']]
    s['min_net']=deltas['net'].min(1);s['min_dd']=deltas['dd'].min(1)
    s['pass_rebuild']=((p-p.loc['hold']).loc[:,pd.IndexSlice[:,:,'rebuilt']]>1.e-6).T.groupby(level=1).all().T.sum(1)
    s['pass2']=(b[['net','dd']]-b[['net','dd']].loc['hold']>1e-6).T.groupby(level=[1,2]).all().T.sum(1)
    pure=pd.read_csv('isolated.csv').pivot(index='rule',columns='window',values='net')
    s['isolated_min']=pure.min(1)
    s['isolated_total']=100*((1+pure/100).prod(1)-1)
    rel=a[a['case']=='base'].pivot(index='rule',columns='window',values='net')
    s['vs_vote_wealth']=100*(((100+rel)/(100+rel.loc['vote'])).prod(1)-1)
    s['vs_hold_wealth']=100*(((100+rel)/(100+rel.loc['hold'])).prod(1)-1)
    return s.sort_values(['pass4','vs_vote_wealth'],ascending=False)
if __name__=='__main__':
    a=rank()
    print(a[['entries','win','losses','pass4','pass2','pass_rebuild','isolated_min','isolated_total','vs_vote_wealth']].round(2).to_string())
