"""Serve the annual comparison and the original archive on loopback only."""
import argparse
import base64
import gzip
import hashlib
import importlib.util
import json
import math
import os
import re
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from build import HERE, load_viewer


def checked_replace(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"Unexpected replay template near {old[:48]}")
    return text.replace(old, new)


def archive_data(root):
    # The original viewer also keeps the read-only paper view on /replay.
    os.chdir(HERE.parents[1])
    spec = importlib.util.spec_from_file_location("burst_archive", root / "burst-view.py")
    original = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(original)
    page = original.archive.decode()
    rows = json.loads(re.search(r"^const SUM = (.+);$", page, re.M)[1])
    compressed = re.search(r'^const B64 = "([^"]+)"', page, re.M)[1]
    strategies = json.loads(gzip.decompress(base64.b64decode(compressed)))["strats"]
    if len(rows) != 12 or {r["rule"] for r in rows} != set(strategies):
        raise ValueError("Original archive and strategy list disagree")
    for row in rows:
        row["label"] = strategies[row["rule"]]["label"].split(" · ")[0]
    page = checked_replace(page, "<main>", '<main><a style="color:#6fcffe" href="/archive#tblSum">← All strategies · Year-by-year growth</a>')
    page = checked_replace(page, "renderSum(); setZoom(30); updateAll();", """renderSum(); setZoom(30); updateAll();
  const query = new URLSearchParams(location.search);
  const rule = query.get('rule'), year = query.get('year');
  if (SUM.some(r => r.rule === rule) && Object.hasOwn(YR_MAP, year)) {
    selectStrat(rule, year);
    updateAll();
  }""")
    original.archive = page.encode()
    return original, rows


def verify_marks(work, catalog, marks):
    if marks["catalog"] != hashlib.sha256((work / "combined.json").read_bytes()).hexdigest():
        raise ValueError("Rebuild the year-end marks for this catalog")
    cases = catalog["cases"]
    if marks["cases"] != cases or len(marks["marks"]) != len(catalog["items"]):
        raise ValueError("Strategy or scenario count changed")
    for item in catalog["items"]:
        values = marks["marks"][item["rule"]]
        if len(values) != len(cases) or not all(math.isfinite(x) and x > 0 for x in values):
            raise ValueError(f"Missing equity for {item['rule']}")


def annual_assets(work):
    # Extend the checked, read-only chart without altering any sealed study files.
    manifest = (work / "manifest.sha256").read_text().splitlines()
    for name in ("replay.html", "replay.js"):
        if hashlib.sha256((work / name).read_bytes()).hexdigest() + "  " + name not in manifest:
            raise ValueError(f"Replay asset differs from its manifest: {name}")
    page = (work / "replay.html").read_text()
    script = (work / "replay.js").read_text()
    page = checked_replace(page, "Burst · Strategy comparison", "Burst · Year-by-year growth")
    page = checked_replace(page, "</style>", (HERE / "annual.css").read_text() + "</style>")
    page = page[:page.index("<header>")] + (HERE / "table.html").read_text() + page[page.index('<div id="alert"'):]
    page = checked_replace(page, '<div id="comparison"', '<div id="periodReturn" aria-live="polite"></div><div id="comparison"')
    page = checked_replace(page, 'src="/replay.js"', 'src="/annual.js"')
    # Use the existing score, trade chart, replay controls and all their handlers.
    script = script[:script.index("function table(reset=")] + (HERE / "annual.js").read_text() + script[script.index("const setRow="):]
    script = script[:script.index(" $('rank').onclick=")] + " initAnnual(params);\n" + script[script.index(" $('ddMode').onchange="):]
    script = checked_replace(script, "id=option('s',254,", "id=option('s',245,")
    script = checked_replace(script, "$('ddMode').onchange=$('eligible').onchange=", "$('eligible').onchange=()=>table(true);\n $('ddMode').onchange=")
    script = checked_replace(script, "async function load(keep=false){", """async function load(keep=false){
 syncYear();""")
    script = checked_replace(script, "'&risk='+metric()", "'&risk='+metric()+'&year='+activeYear")
    script = checked_replace(script, "ledger();hist(closed);", "verifyYear();\n ledger();hist(closed);")
    script = checked_replace(script, "else zoom(zoomDays<0?90:zoomDays);", "else showYear();")
    script = checked_replace(script, "win=$('window').selectedIndex;periodPick", "win=$('window').selectedIndex;activeYear=firstYear(win);periodPick")
    script = checked_replace(script, "html('perf','');console.error(error)", "html('perf','');html('periodReturn','');console.error(error)")
    script = checked_replace(script, "function gotoPeriod(){", """function gotoPeriod(){
 if (win === 0) chooseOlderYear();""")
    return page.encode(), script.encode()


def make_handler(root, replay):
    original, cv = archive_data(root)
    marks = json.loads((HERE / "marks.json").read_text())
    verify_marks(replay.here, replay.catalog, marks)
    data = dict(replay.catalog, firstYearEquity=marks["marks"], cv=cv)
    html, script = annual_assets(replay.here)
    windows = (replay.here / "replay.html").read_text()
    windows = checked_replace(windows, 'http://127.0.0.1:60191/archive#tblSum">Five-year archive ↗',
                              '/archive#tblSum">Year-by-year growth ↗')
    resources = {"/archive": ("text/html", html), "/annual.js": ("application/javascript", script),
                 "/windows": ("text/html", windows.encode()),
                 "/catalog": ("application/json", replay.server.encode(data))}

    class Annual(original.Viewer):
        def do_HEAD(self):
            self.do_GET(False)

        def do_GET(self, send=True):
            if self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}":
                return self.send_error(403)
            path = urlsplit(self.path).path
            if path == "/cv":
                self.path = "/archive"
            elif path in resources:
                kind, body = resources[path]
                self.send_response(200)
                self.send_header("Content-Type", kind + "; charset=utf-8")
                if path == "/catalog":
                    self.send_header("Content-Encoding", "gzip")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Cross-Origin-Resource-Policy", "same-origin")
                self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
                self.end_headers()
                if send:
                    try:
                        self.wfile.write(body)
                    except (BrokenPipeError, ConnectionResetError):
                        pass
                return
            elif send and (path == "/replay.js" or path.startswith(("/play/", "/trials/"))):
                return replay.server.Handler.do_GET(self)
            return super().do_GET(send)

    return Annual


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("studies", type=Path)
    parser.add_argument("--port", type=int, default=60191)
    args = parser.parse_args()
    root = args.studies.resolve()
    replay = load_viewer(root)
    handler = make_handler(root, replay)
    with ThreadingHTTPServer(("127.0.0.1", args.port), handler) as http:
        print(f"http://127.0.0.1:{args.port}/archive#tblSum", flush=True)
        http.serve_forever()


if __name__ == "__main__":
    main()
