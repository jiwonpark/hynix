from pathlib import Path
import json
import numpy as np, pandas as pd
from rank import rank
here=Path(__file__).resolve().parent
cat=json.loads((here.parent/'swing-launch-concentration/combined.json').read_text())
cases=cat['cases']
windows=cat['windows']
assert cases==['base','late','fee','joint','impact','rebuilt'] and windows==['older','middle','recent']
a=pd.read_csv('tested.csv').set_index(['rule','case','window'])
scores=rank()
order=['retrace_one','pair_fast','fade_slow','retrace_two','quiet_half','pair_sparse','pair_balanced']
order+=sorted(set(scores.index)-set(order)-{'hold','vote'})
assert len(order)==33
labels={'quiet':'Quiet reversal','dip':'Basket pullback','pullback4':'Trend pullback','absorb':'Volume reversal',
    'aligned':'Three setups','opposed':'Three setups','liquid':'Volume + pullback','pair':'Quiet + pullback',
    'fade':'Two reversals','retrace':'Confirmed turns','three':'Three setups','pull2':'Deep pullback','broad0':'Lagging coin'}
mods={'one':'shared','two':'capped','balanced':'mixed market','sparse':'one signal','fast':'12h','slow':'48h','half':'5% size',
    '100half':'1% target','week':'weekly','day':'daily','four':'4h','rebound':'15m turn','peers':'breadth','still':'4h','peer':'breadth',
    'shared':'shared','batch':'shared','flow':'taker flow'}
q='Fade a one-hour move larger than twice hourly volatility on volume below 1.5× normal.'
p='Follow the prior hour’s net breakout direction of at least two other coins after this coin moves against it for an hour.'
v='Fade a four-hour move larger than twice hourly volatility when the last hour reverses it on volume above 2× normal.'
def about(name):
    key,mod=name.split('_')
    title=labels[key]+' · '+('against week' if key=='opposed' else mods[mod])
    combo={'quiet':q,'dip':p,'absorb':v,'liquid':v+' '+p,'pair':q+' '+p,'fade':q+' '+v,'three':q+' '+p+' '+v,
        'pullback4':'Follow matching daily and weekly directions after a four-hour move against them exceeding three times hourly volatility.',
        'retrace':q+' '+p+' Both need the last 15 minutes to confirm the trade. '+v+' This third rule must agree with the weekly direction.',
        'pull2':p+' Require at least 0.60% hourly retracement in log price.',
        'broad0':'Follow a net breakout by at least two other coins this hour. Require relative four-hour underperformance in that direction and a one-hour pullback of at least 0.15% in log price.'}
    extra=combo.get(key,combo['three'])
    if key=='opposed':extra+=' Trade against the weekly direction.'
    elif mod in ['week','day','four','still','peer','peers','flow','rebound']:
        extra+=' Require confirmation from '+dict(week='the seven-day return',day='the daily return',four='the four-hour return',still='the four-hour return',peer='the net hourly direction of the other coins',peers='the net hourly direction of the other coins',flow='the one-hour taker flow',rebound='the 15-minute return')[mod]+'.'
    elif mod=='balanced':extra+=' Skip when the net hourly direction count of the five other coins exceeds three in magnitude.'
    elif mod=='sparse':extra+=' Require exactly one coin with a supplemental signal that hour.'
    size='5% of equity per coin'
    if mod in ('one','shared','batch'):size='10% of equity per coin divided by that hour’s number of new signals, with a divisor of at least one'
    elif mod=='two':size+=' and 10% total for these extra requests'
    elif mod in ['week','day','rebound','flow','peers','still'] and key in ['dip','absorb','quiet']:size='10% of equity per coin'
    life={'slow':48,'fast':12}.get(mod,24)
    tp='1%' if mod=='100half' else '0.6%'
    return title, extra, 'Target '+size+', subject to spare capacity. End the extra request at '+tp+' favorable or 3% adverse from the signal mark on a completed 5m close, after '+str(life)+'h or on primary takeover.'
def build():
    archive=[]
    series=np.load('periods.npz')
    for i,name in enumerate(order,257):
        title,extra,terms=about(name)
        output={};tests=[];marks=[]
        for k,c in enumerate(cases):
            metrics={key:[] for key in ['net','dd','close','entries','win','holdEntries','holdWin']}
            for j,w in enumerate(windows):
                r=a.loc[(name,c,w)];h=a.loc[('hold',c,w)]
                for key in ['net','dd','dd_close']:
                    target='close' if key=='dd_close' else key
                    metrics[target].append(float(r[key]))
                    np.testing.assert_allclose(cat['items'][182]['tests'][k][target][j],h[key],atol=1.e-5)
                metrics['entries'].append(int(r.entries));metrics['win'].append(float(r.win))
                metrics['holdEntries'].append(int(h.entries));metrics['holdWin'].append(float(h.win))
                if w=='older':marks.append(float(r.boundary))
                output[c+w]=dict(net=r.net,dd=r.dd,close=r.dd_close,fee=r.fee,fund=r.fund,fills=int(r.fills),
                        entries=int(r.entries),ret=series[name+c+w].tolist(),signals=int(r.signals))
            old=cat['items'][0]['tests'][k]
            keep=[metrics['net'][j]>old['net'][j] and metrics['dd'][j]>old['dd'][j] for j in range(3)]
            it={w:iter(output[c+w]['ret']) for w in windows}
            ret=[next(it[w]) for start,end,w,period in cat['axis']]
            assert all(not list(z) for z in it.values())
            tests.append(dict(**metrics,ok=True,ret=ret,**{'pass':keep}))
        item=dict(id=i,rule='hold_frequency_'+name,six=True,tests=tests,wins=sum(sum(t['pass']) for t in tests[:5]),
              design=dict(name=name,flags=4,label=title,signal=extra,terms=terms,passes=int(scores.loc[name,'pass4'])))
        archive.append(dict(item=item,marks=marks,ledgers=output))
    Path('entries.json').write_text(json.dumps(archive,allow_nan=False,separators=(',',':')))
if __name__=='__main__':build()
