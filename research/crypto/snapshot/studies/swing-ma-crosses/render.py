from pathlib import Path
import base64,subprocess,csv,json
root=Path(__file__).resolve().parent
source=(root/'view.in').read_text()
assert source.count('__DATA__')==source.count('__PAIRS__')==1
# Independent cash accounts calculated by check.py. Validate each group before embedding.
groups={}
with (root/'pairs.csv').open() as fp:
    for row in csv.DictReader(fp):
        key='/'.join(row[k] for k in ['feed','timeframe','mode','days'])
        trials=groups.setdefault(key,[])
        assert int(row['fast'])==2**(1+len(trials)) and int(row['slow'])==2*int(row['fast'])
        trials.append([float(row[k] or 0) for k in ('golden','death','long_entries','short_entries','closed','ending_USDT','max_drawdown_pct','win_pct','blocked_entries','fees_USDT','funding_USDT')])
assert len(groups)==80 and all(len(a)==7 for a in groups.values())
source=source.replace('__PAIRS__',json.dumps(groups,separators=(',',':'),allow_nan=False))
subprocess.run(['node','--check'],input=source.split('<script>')[-1].split('</script>')[0],text=True,check=True)
body=source.replace('__DATA__',base64.b64encode((root/'inputs.gz').read_bytes()).decode())
(root/'trades.html').write_text(body)
print("Replay size",len(body))
