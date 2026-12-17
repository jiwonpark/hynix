"""Build the searchable study map from the portable snapshot, without importing any strategy."""
from handoff import *
import re

WORK="workspace/transitions/pivots/capture/predictors/research/"
archives={}
def read(row):
    name=row["location"]
    if name=="checkout":return (SNAP/row["path"]).read_bytes()
    if name not in archives:archives[name]=zipfile.ZipFile(SNAP/"history"/name)
    return archives[name].read(row["path"])

def collect():
    groups=defaultdict(list)
    for row in inventory():
        if row["location"]=="external":continue
        path=row["path"]
        if path.startswith(WORK):
            p=path[len(WORK):].split("/")
            group="workspace / research",p[0] if len(p)>1 else "."
        elif path.startswith("workspace/"):
            folders=path.split("/")[1:-1]
            group="workspace / earlier","/".join(folders) or "."
        elif path.startswith("legacy/"):
            group="legacy",path.split("/")[1]
        else:
            group="studies",path.split("/")[1] if path.count("/")>1 else "."
        groups[group].append(row)
    return groups

def index():
    groups=collect()
    lines=["# Study and source index","",
        "Each row groups files from the corresponding directory in the [handoff](README.md). Use `python3 handoff.py find NAME` to see individual paths and storage locations. Use `python3 handoff.py restore /path/to/new-folder` to unpack them. The archived reports sometimes refer to larger supporting files kept externally.","",
        "Counts refer to files in the snapshot. A trial may appear in several tables. A shared strategy implementation can produce many trials. Historical copies and repeated controls do not count as independent evidence.",""]
    sections={"studies":"Later studies and visualizations","workspace / research":"Earlier research and data preparation","workspace / earlier":"Initial experiments","legacy":"Earlier archived variants"}
    for kind,heading in sections.items():
        lines.extend(["## "+heading,""])
        if kind=="workspace / research":lines.extend(["Paths are relative to `"+WORK+"`.",""])
        if kind=="workspace / earlier":lines.extend(["Paths are relative to `workspace/`.",""])
        if kind=="legacy":lines.extend(["These 42 groups preserve pre-cleanup code and notes from the original source archive. Some are alternate versions of the same study.",""])
        lines.extend(["| Directory | Code | Notes | Tables | Starting point |","|---|---:|---:|---:|---|"])
        for (k,group),rows in sorted(groups.items()):
            if k!=kind:continue
            memo=[r for r in rows if r["path"].endswith(".md")]
            scripts=[r for r in rows if Path(r["path"]).suffix in (".sh",".py",".in",".css",".template",".cpp",".js")]
            data=[r for r in rows if r["path"].endswith((".csv",".csv.gz"))]
            def rank(x):
                name=Path(x["path"]).name
                return (x["path"].count("/"),name.lower() not in {"readme.md","study.md","report.md","run.sh","summary.csv","summary.csv.gz"},name)
            choice=min(memo or scripts or data or rows,key=rank)
            name=Path(choice["path"]).name
            desc="`"+name+"`"
            if memo:
                text=read(choice).decode("utf-8",errors="replace")
                match=re.search(r"^# +(.+)",text,re.M)
                if match:desc=match[1].strip().replace("|","/").replace("[","").replace("]","")
            if choice["location"]=="checkout":
                desc="["+desc+"](snapshot/"+choice["path"]+")"
            lines.append(f"| `{group}` | {len(scripts)} | {len(memo)} | {len(data)} | {desc} |")
        lines.append("")
    for f in archives.values():f.close()
    (ROOT/"CATALOG.md").write_text("\n".join(lines))
    print(len(groups),"study and source directories indexed")

if __name__=="__main__":index()
