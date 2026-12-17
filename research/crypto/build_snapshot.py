"""Make a new, inspectable snapshot from the original local research trees.

Invoke only on the known research directories. A new export needs a privacy review.
No download, repository mutation, credential lookup or execution of archived code.
"""
import argparse
import csv
import gzip
import hashlib
import io
from pathlib import Path
import re
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

HERE = Path(__file__).resolve().parent
RESEARCH = Path("transitions/pivots/capture/predictors/research")
SOURCE = set(".py .cpp .js .sh .in .template .css .md .txt .sha256 .digests".split())
VISIBLE = {"swing-cross-portfolio", "swing-ma-crosses", "swing-macd-day-exit", "swing-drawdown-cost"}
TITLES = re.compile(r"(^|[-_])(all|results?|accounts?|summary|comparisons?|metrics|cases|strategies|settings|windows|outcomes|screen|three|scores|leaders|balances|runs|performance|trials|rankings|pooled|scores|selected|shortlist|gates|leaderboard|diagnostics?|parameters|traces|models|variants|controls|evaluation|sensitivity)([-_]|$)")
SKIP = re.compile(r"(^|[-_])(periods?|days?|episodes?|observations?|forecasts?|assignments|events|signals|fills|ledger|positions?|lots?|trades|order|predictions|examples|matched|paths|probes|legs|attribution|tape|timestamps)([-_]|$)")

def digest(data):
    return hashlib.sha256(data).hexdigest()

def filehash(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()

def pick(bucket, name, size):
    """Map files into areas of the package. File paths within each area are preserved."""
    parts = name.parts
    study = parts[0]
    if bucket == "studies":
        if study in VISIBLE:
            if study == "swing-ma-crosses" and name.name == "inputs.gz":
                return "embedded"
            if study != "swing-macd-day-exit" or name.suffix not in (".npz", ".png"):
                return "checkout"
        if study == "swing-monthly":
            return "calendar.zip"
        if study in ("swing-joint-scenarios", "swing-balanced-execution", "swing-signal-capacity"):
            if name.suffix != ".npz" or study == "swing-joint-scenarios":
                return "recent.zip"
        if name.suffix == ".json":
            return "studies.zip"
    code = name.suffix in SOURCE or name.name == "SHA256SUMS"
    if code or (name.suffix==".html" and size <= 1_100_000):
        return {"studies":"studies.zip", "workspace":"workspace.zip", "legacy":"legacy.zip"}[bucket]
    if name.name.endswith((".csv",".csv.gz",".tsv")):
        tag = name.name.split(".csv")[0].lower()
        if size <= 40_000 or (TITLES.search(tag) and not SKIP.search(tag) and size < 7_000_000):
            if bucket=="workspace":
                return "earlier-results.zip"
            return "results-a.zip" if str(name)<"swing-o" else "results-b.zip"
        if tag in {"ending","ranking","retry-ranking","liquidation-tests","aggregate","period-comparison","comparison_periods"}:
            return "rankings.zip"
    return "external"

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for k in ("workspace", "studies", "destination"):
        parser.add_argument("--"+k, required=True, type=Path)
    args = parser.parse_args()
    stage = args.destination.resolve()
    src, studies = args.workspace.resolve(), args.studies.resolve()
    assert (src/RESEARCH/"MONTHLY_RESEARCH.md").is_file()
    assert (studies/"swing-ma-crosses/trades.html").is_file()
    for root in (src, studies):
        if root == stage or root in stage.parents:
            raise ValueError("Export outside the source folders")
    stage.mkdir(parents=True, exist_ok=False)
    (stage/"history").mkdir()
    outputs = {}
    records = []
    def put(kind, key, size, read, gethash):
        if key.is_absolute() or ".." in key.parts or "\\" in str(key):
            raise ValueError(key)
        full = str(Path(kind)/key)
        location = pick(kind,key,size)
        if location=="external":
            records.append((full,size,gethash(),location,""))
            return
        original = read()
        data = original
        if key.suffix in SOURCE or key.suffix==".html":
            if kind != "studies":
                data = data.replace(str(studies).encode(), b"./study-outputs")
                data = data.replace(str(src).encode(), b"./workspace")
        if location=="checkout":
            target=stage/full
            target.parent.mkdir(parents=True,exist_ok=True)
            with target.open("xb") as f:f.write(data)
        elif location!="embedded":
            if location not in outputs:
                outputs[location]=ZipFile(stage/"history"/location,"x",ZIP_DEFLATED)
            info=ZipInfo(full)
            info.external_attr=0o100644 << 16
            outputs[location].writestr(info,data,compress_type=ZIP_DEFLATED,compresslevel=6)
        records.append((full,size,digest(original),location,digest(data)))
    try:
        for kind, root in [("studies",studies),("workspace",src)]:
            for path in sorted(root.rglob("*")):
                key=path.relative_to(root)
                if not path.is_file() or path.is_symlink() or any(p.startswith(".") or p=="__pycache__" for p in key.parts):
                    continue
                if path.suffix in (".pem",".key",".env",".jks",".p12") or "credential" in path.name.lower():
                    raise ValueError(key)
                put(kind,key,path.stat().st_size,path.read_bytes,lambda:filehash(path))
            print(kind,len(records),flush=True)
        with ZipFile(studies/"research-sources.zip") as old:
            for info in sorted(old.infolist(),key=lambda i:i.filename):
                if not info.is_dir() and not info.filename.endswith(".zip"):
                    put("legacy",Path(info.filename),info.file_size,lambda:old.read(info),lambda:digest(old.read(info)))
    finally:
        for name,f in outputs.items():
            f.close()
            print(name,(stage/"history"/name).stat().st_size,flush=True)
    assert len(records)==len(set(row[0] for row in records))
    fp=io.StringIO()
    w=csv.writer(fp,lineterminator="\n")
    w.writerow(["path","source_bytes","source_sha256","location","snapshot_sha256"])
    w.writerows(records)
    (stage/"inventory.csv.gz").write_bytes(gzip.compress(fp.getvalue().encode(),mtime=0))
    (stage/"chronicle.md").write_bytes((src/RESEARCH/"MONTHLY_RESEARCH.md").read_bytes()
        .replace(str(studies).encode(),b"studies").replace(str(src).encode(),b"workspace"))
    print("indexed",len(records),flush=True)

if __name__=="__main__":
    main()
