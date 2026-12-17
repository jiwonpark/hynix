"""Offline research handoff reader. The default check executes no archived scripts."""
import argparse
import base64
from collections import Counter, defaultdict
import csv
import gzip
import hashlib
import io
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parent
SNAP = ROOT/"snapshot"
MA = Path("studies/swing-ma-crosses")
CALENDAR = "studies/swing-monthly/"

def require(condition, msg):
    if not condition:
        raise ValueError(msg)

def sha(data):
    return hashlib.sha256(data).hexdigest()

def inventory():
    with gzip.open(SNAP/"inventory.csv.gz","rt",encoding="utf-8") as stream:
        for row in csv.DictReader(stream):
            p = Path(row["path"])
            require(not p.is_absolute() and ".." not in p.parts and "\\" not in row["path"], p)
            yield row

def embedded():
    doc=(SNAP/MA/"trades.html").read_bytes()
    payload=doc.split(b"unpack('",1)[1].split(b"',Uint8Array)",1)[0]
    return base64.b64decode(payload,validate=True)

def extract(dest, only_ma=False):
    require(not dest.exists(), f"Choose a new output directory. {dest} already exists")
    dest.mkdir(parents=True)
    archives={}
    try:
        for row in inventory():
            key=row["path"]
            name=row["location"]
            if name=="external" or (only_ma and not key.startswith(str(MA)+"/")):
                continue
            if name=="checkout":
                data=(SNAP/key).read_bytes()
            elif name=="embedded":
                data=embedded()
            else:
                require(Path(name).name==name and name.endswith(".zip"),name)
                if name not in archives:
                    archives[name]=zipfile.ZipFile(SNAP/"history"/name)
                data=archives[name].read(key)
            require(sha(data)==row["snapshot_sha256"],key)
            path=dest/key
            path.parent.mkdir(parents=True,exist_ok=True)
            with path.open("xb") as out:
                out.write(data)
    finally:
        for archive in archives.values():archive.close()
    print("Restored snapshot to",dest,flush=True)

def replay():
    require(shutil.which("node"),"Node.js is required for the syntax check")
    with tempfile.TemporaryDirectory(prefix="eth-pairs-") as work:
        stage=Path(work)/"isolated"
        extract(stage,only_ma=True)
        d=stage/MA
        for script in ["check.py","render.py"]:
            subprocess.run([sys.executable,"-Bu",script],cwd=d,check=True)
        for line in (d/"manifest.sha256").read_text().splitlines():
            h,name=line.split("  ",1)
            require(h==sha((d/name).read_bytes()),"Rebuilt file differs: "+name)
        print("Rebuilt chart, aggregate results, independent accounts and period tables match the release.")

def readcsv(data):
    return csv.DictReader(io.StringIO(data.decode("utf-8-sig")))

def crosschecks():
    def grouped(file):
        with gzip.open(SNAP/"studies/swing-cross-portfolio"/(file+".csv.gz"),"rt") as fp:
            return list(csv.DictReader(fp))
    accounts=grouped("accounts")
    periods=grouped("periods")
    summary=grouped("summary")
    require((len(accounts),len(periods),len(summary))==(135,4005,45),"Portfolio dimensions")
    keys={(q["rule"],q["case"]) for q in summary}
    require(len(keys)==45,"Duplicate run")
    for key in keys:
        pick=lambda row:(row["rule"],row["case"])==key
        many=list(filter(pick,accounts))
        top=next(filter(pick,summary))
        require({x["window"] for x in many}=={"older","middle","recent"} and len(many)==3,key)
        valid=True
        for x in many:
            require(float(x["invalid"])==0 and float(x["peakBound"])<=5.00000001,key)
            require(math.isclose(float(x["net_pct"]),float(top[x["window"]]),abs_tol=1e-8),key)
        for unit,count in [("month",43),("block",46)]:
            part=[p for p in periods if pick(p) and p["unit"]==unit]
            require(len(part)==count and len({(p["window"],p["start"]) for p in part})==count,key)
            wins=0
            for p in part:
                a,b=map(float,(p["first"],p["last"]))
                require(a>0 and math.isclose(100*(b/a-1),float(p["net"]),abs_tol=1e-7),key)
                wins+=int(b>=2*a)
            require(wins==int(top[unit+"_pass"]),key)
            valid &= wins==count
        require(str(valid)==top["pass"],key)
    print("Reconciled 135 shared accounts and 4,005 monthly and block results.")

def pairchecks():
    rows=list(readcsv((SNAP/MA/"pairs.csv").read_bytes()))
    key=lambda row: tuple(row[k] for k in ["feed","timeframe","mode","days","fast","slow"])
    by={key(r):r for r in rows}
    require(len(rows)==len(by)==560,"ETH grid")
    for k,r in by.items():
        require(int(r["slow"])==int(r["fast"])*2,k)
        pnl=float(r["long_net_USDT"])+float(r["short_net_USDT"])
        require(math.isclose(pnl+1000,float(r["ending_USDT"]),abs_tol=1e-6),k)
        require(math.isclose(pnl/10,float(r["net_pct"]),abs_tol=1e-6),k)
    table=defaultdict(list)
    baseline={}
    for r in readcsv((SNAP/MA/"pair-periods.csv").read_bytes()):
        k=key(r)
        table[k,r["period"]].append(r)
        if k[0]=="spot" and k[2:4]==("reverse","365"):
            baseline[k[1],k[4],r["period"],r["start_KST"]]=r
    require(len(table)==1120 and sum(map(len,table.values()))==11760,"ETH periods")
    for (k,unit),records in table.items():
        balance=1000.
        end=None
        for r in records:
            require(balance==float(r["opening_USDT"]) and (end is None or end==r["start_KST"]),k)
            balance=float(r["ending_USDT"])
            end=r["end_KST"]
        require(balance==float(by[k]["ending_USDT"]),k)
    stress=list(readcsv((SNAP/MA/"stress-periods.csv").read_bytes()))
    require(len(stress)==3640 and len(baseline)==910,"Stress periods")
    for r in stress:
        if r["fee_bp"]=="5" and r["delay_min"]=="1":
            ref=baseline.pop((r["timeframe"],r["fast"],r["period"],r["start_KST"]))
            require(r["end_KST"]==ref["end_KST"] and abs(float(r["net_pct"])-float(ref["net_pct"]))<1e-6,r)
    require(not baseline,"Missing control")
    print("Checked 560 ETH accounts, 11,760 periods and 910 baseline stress matches.")

def calendar():
    with zipfile.ZipFile(SNAP/"history/calendar.zip") as z:
        data=json.loads(z.read(CALENDAR+"monthly.html").split(b'application/json">',1)[1].split(b"</script>",1)[0])
    require(len(data["dates"])==49 and len(data["blocks"])==46 and len(data["rows"])==12976,"Calendar dimensions")
    require(sum(x[3] for x in data["dates"])==43,"Complete calendar months")
    require(len({x["id"] for x in data["rows"]})==12976,"Duplicate IDs")
    return data

def periods(data,row):
    for field,label,series in [("m","month","dates"),("b","block","blocks")]:
        prior=None
        require(len(data[series])==len(row[field]),row["id"])
        for (account,start,stop,full),last in zip(data[series],row[field]):
            if account!=prior:first=1000.
            change=None if first<=0 else last-first
            net=None if first<=0 else 100*(last/first-1)
            yield (label,account,start,stop,full,first,last,net,change)
            prior,first=account,last

def show(identifier):
    data=calendar()
    row=next((a for a in data["rows"] if a["id"]==identifier.upper()),None)
    if not row:raise SystemExit("Unknown setting ID. See the monthly CSV files.")
    output=csv.writer(sys.stdout,lineterminator="\n")
    output.writerow("id study algorithm rule budget scenario period window start_KST end_KST complete first last net_pct net_USDT".split())
    for period in periods(data,row):
        output.writerow([row[k] for k in ("id","f","n","r","z","c")]+list(period))

def calendar_check():
    data=calendar()
    byid={x["id"]:x for x in data["rows"]}
    with zipfile.ZipFile(SNAP/"history/calendar.zip") as z:
        for suffix,ix in [("percent",7),("USDT",8)]:
            rows=readcsv(z.read(CALENDAR+"monthly-"+suffix+".csv"))
            fields=rows.fieldnames[15:]
            require(len(fields)==49,suffix)
            seen=set()
            for row in rows:
                k=row["ID"]
                require(k in byid and k not in seen,k)
                seen.add(k)
                events=list(periods(data,byid[k]))
                for key,item in zip(fields,events):
                    x=item[ix]
                    require(row[key]=="" if x is None else math.isclose(float(row[key]),x,abs_tol=1e-8),k)
                hits=Counter(q[0] for q in events if q[4] and q[5]>0 and q[6]>=2*q[5])
                require(hits["month"]==int(row["Months >=100%"]) and hits["block"]==int(row["Blocks >=100%"]),k)
                require(hits["month"]<43 or hits["block"]<46,k)
            require(seen==set(byid),suffix)
    print("Reconciled the two monthly exports and doubling counts for 12,976 settings.")

def verify():
    for line in (ROOT/"SHA256SUMS").read_text().splitlines():
        h,name=line.split("  ",1)
        require(sha((ROOT/name).read_bytes())==h,name)
    expected=defaultdict(dict)
    count=Counter()
    seen=set()
    for r in inventory():
        key,loc=r["path"],r["location"]
        require(key not in seen,key)
        seen.add(key)
        count[loc]+=1
        if loc=="external":continue
        if loc=="checkout":
            require(sha((SNAP/key).read_bytes())==r["snapshot_sha256"],key)
        elif loc=="embedded":
            require(sha(embedded())==r["snapshot_sha256"],key)
        else:expected[loc][key]=r["snapshot_sha256"]
    for name,items in expected.items():
        with zipfile.ZipFile(SNAP/"history"/name) as z:
            require(sorted(z.namelist())==sorted(items),name)
            for key,h in items.items():require(sha(z.read(key))==h,key)
    print("Verified snapshot entries",len(seen)-count["external"],"external references",count["external"])
    calendar_check()
    pairchecks()
    crosschecks()

def check_external(kind,folder):
    """Read-only check for original files kept out of the portable snapshot."""
    from build_snapshot import filehash
    missing=changed=matched=0
    for row in inventory():
        path=Path(row["path"])
        if row["location"]!="external" or path.parts[0]!=kind:continue
        file=folder/path.relative_to(kind)
        if not file.is_file():
            missing+=1
            if missing<=5:print("missing",file)
        elif file.stat().st_size!=int(row["source_bytes"]) or filehash(file)!=row["source_sha256"]:
            changed+=1
            if changed<=5:print("different",file)
        else:matched+=1
    print(kind,"matched",matched,"missing",missing,"different",changed)
    if changed or missing or not matched:raise SystemExit(1)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    commands=parser.add_subparsers(dest="command",required=True)
    commands.add_parser("verify",help="Check hashes, calendar IDs and account arithmetic")
    commands.add_parser("replay",help="Rebuild the ETH chart in temporary storage with Python and Node")
    commands.add_parser("restore",help="Unpack available files, without running them").add_argument("destination",type=Path)
    commands.add_parser("find",help="List paths, storage and original lengths").add_argument("pattern")
    commands.add_parser("calendar",help="Write a setting's full calendar and block ledger as CSV").add_argument("identifier")
    external=commands.add_parser("external",help="Check externally retained files in an original archive")
    external.add_argument("kind",choices=["studies","workspace"])
    external.add_argument("folder",type=Path)
    a=parser.parse_args()
    if a.command=="external":return check_external(a.kind,a.folder)
    if a.command=="calendar":return show(a.identifier)
    if a.command=="restore":extract(a.destination.resolve())
    elif a.command=="verify":verify()
    elif a.command=="replay":replay()
    else:
        for r in inventory():
            if a.pattern.lower() in r["path"].lower():print(r["location"],r["source_bytes"],r["path"],sep="\t")

if __name__=="__main__":main()
