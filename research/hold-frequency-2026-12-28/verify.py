import urllib.request as u,json,gzip,os,subprocess,csv,time
from pathlib import Path
port=int(os.environ.get("PORT","60192"))
def get(path):
    with u.urlopen('http://127.0.0.1:'+str(port)+path,timeout=75) as f:
        stream=f.read()
        return gzip.decompress(stream) if f.headers.get('Content-Encoding')=='gzip' else stream
for path in ('/archive','/windows'):
    assert b'<html' in get(path)
for path in ('/annual.js','/replay.js'):
    js=get(path)
    assert b'24/72h price vote' in js
    subprocess.run(['node','--check'],input=js,check=True)
info=json.loads(get('/catalog'))
assert len(info['items'])==290 and info['items'][256]['rule']=='hold_price_vote_99' and len(info['cv'])==12
print('Catalog and both views passed',flush=True)
ledgers=json.load(open('entries.json'))
with open('panel-checks.csv','w') as f:
    out=csv.writer(f);out.writerow(['rule','scenario','history','coin','candles','signals','trades','fills','end','elapsed_s'])
    for r in [182,256,*range(257,290)]:
        for w in ([2] if r!=257 else [2,0,1]):
            for k in ([0] if r!=257 else range(6)):
                for j in (range(6) if k==0 and r==257 else [1]):
                    now=time.monotonic()
                    p=json.loads(get(f'/play/{r}/{k}/{w}/{j}'))
                    assert (p['id'],p['scenario'],p['w'])==(r,k,w)
                    ref=info['items'][r]['tests'][k]
                    assert len(p['bars'])>8000 and len(p['fills']) and len(p['trades']) and len(p['signals'])
                    assert abs(p['stop']/10-100-ref['net'][w])<1.e-5
                    assert abs(min(p['rangeDD'])-ref['dd'][w])<1.e-4
                    if r>=257:assert len(p["secondary"]) and p["allvotes"]==ledgers[r-257]["ledgers"][info["cases"][k]+info["windows"][w]]["signals"]
                    if r>=256:assert len(p['priceVote'])==len(p['wait'])==len(p['longTerm'])==len(p['shortTerm'])
                    out.writerow([r,k,w,p['symbol'],*[len(p[s]) for s in ['bars','signals','trades','fills']],p['stop'],round(time.monotonic()-now,3)])
                    f.flush()
                print('passed',r,w,k,flush=True)
