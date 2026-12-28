from catalogue import *
score=rank()
names=['hold','vote']+order
raw=pd.read_csv('tested.csv')
main=raw[raw['case']=='base']
month=pd.read_csv('calendar.csv').pivot(index='month',columns='rule',values='net')[names]
month.to_csv('all-months.csv',float_format='%.6f')
def stats():
    rng=np.random.default_rng(1395)
    samples=[];groups=[]
    with np.load('daily.npz') as src:
        for w in windows:
            e=np.stack([src[w+'_'+s] for s in names],axis=1)
            assert np.isfinite(e).all() and e.min()>0
            d=np.diff(np.log(e),axis=0)
            cut=np.arange(0,len(d),7)
            vals=np.add.reduceat(10000*(d-d[:,[0]]),cut,axis=0)
            counts=np.diff(np.r_[cut,len(d)])
            draw=rng.integers(0,len(cut),(5000,len(cut)))
            groups.append(vals);samples.append((vals[draw].sum(1),counts[draw].sum(1)))
    sims=sum(x for x,y in samples)/sum(y for x,y in samples)[:,None]
    gap=np.vstack(groups).sum(0)/1395
    lo,hi=np.percentile(sims,[2.5,97.5],axis=0)
    return pd.DataFrame(dict(log_bp_day=gap,lo=lo,hi=hi),index=names)
z=score.loc[names].join(stats())
z['months_ahead']=(month.sub(month.hold,axis=0)>0).sum()
z['min_month']=month.min()
z['median_month']=month.median()
def pass4(t):
    c=t[['entries','win','net','dd']]
    return (c-c.loc['hold']>1e-6).all(1)
paper=pd.concat([pd.read_csv('paper-archive.csv'),pd.read_csv('paper-extra.csv')]).drop_duplicates()
assert not paper.duplicated(['rule','window']).any()
paper.to_csv('paper-history.csv',index=False)
z['paper_wins']=pd.concat([pass4(paper[paper.window==w].set_index('rule')) for w in windows],axis=1).sum(axis=1)
later=pd.read_csv('paper-later.csv').set_index('rule')
z['dec_pass']=pass4(later)
z=z.join(later[['entries','win','net','dd']].add_prefix('dec_'))
z['id']=[182,256]+list(range(257,290))
z['name']=['Hold · All idle hours','Price vote · 99%']+[about(n)[0] for n in order]
z.to_csv('results.csv',float_format='%.7f')
print(z[['entries','closed','won','win','freq','days','dd','losses','pass4','paper_wins','dec_pass','months_ahead','log_bp_day','lo','hi']].round(3).head(9).to_string())
print('isolated passes',sum(z.isolated_min>0))
print('all',z[z.dec_pass & (z.paper_wins==3)].index.tolist())
print('best',z.idxmax(numeric_only=True)[['entries','win']])
np.testing.assert_allclose(z.loc[order,'pass4'].max(),15)
with open('index.md','w') as g:
    print('# Six-coin Hold tests by strategy\n\nAll 33 additions are fixed rules on supervised boosted trees and neural network sizing with weekly ridge forecasts. No RL. [Entry, exit, funding and training details](README.md) · [All 43 months](all-months.csv) · [Every scenario](tested.csv) · [Isolated extras](isolated.csv)\n\nEntries are new openings. Win rate excludes open trades. Returns and drawdowns use three fresh portfolios. Tests count improvements on all four criteria versus original Hold in three histories under five execution assumptions.\n',file=g)
    print('| Replay | Openings/day | Win | Net 700d | Net 335d | Net 360d | Worst DD | Tests | Dec 18d paper net |\n|---|---:|---:|---:|---:|---:|---:|---:|---:|',file=g)
    for n,m in z.iterrows():
        net=' | '.join(f"{a.loc[(n,'base',w),'net']:+,.2f}%" for w in windows)
        print(f"| [{m['name']}](http://127.0.0.1:60192/archive?s={m.id}&e=0&w=2&c=1&risk=dd&year=2026#chart) | {m.freq:.3f} | {m.win:.2f}% | {net} | {m.dd:.2f}% | {m.pass4}/15 | {m.dec_net:+.3f}% |",file=g)
    for n in order:
        t,rule,size=about(n)
        print(f'\n**{t}** · `{n}`\n\n{rule} {size}',file=g)
