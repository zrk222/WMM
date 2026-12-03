"""wmm_workspace_audit.py — one-shot integrity sweep across every system we built.

Checks:
 A. Inventory: every module exists + imports (stdlib-only shim per file)
 B. MCP full: tools list vs dispatch coverage (every tool has a branch)
 C. Data stores: all tables present & nonzero-or-explained
 D. Servers: MC(8765) curves(9317) mcp_small(8899) wmm_full(8890) alive?
 E. Schedulers: Task Scheduler nightly registered? dashboard pid? mcp pid?
 F. Git: both repos clean-ish? untracked strays? secrets leakage?
 G. Stale artifacts: pid files pointing at dead processes, leftover probes
"""
import json
import os
import pathlib
import subprocess
import sys
import urllib.request
from datetime import datetime

ROOT = pathlib.Path(r"C:\Users\rkatz\WMM\store_intel")
RESULTS = []


def check(section, name, ok, detail=""):
    RESULTS.append((section, name, bool(ok), detail))


def section_header(title):
    RESULTS.append(("HEADER", title, True, ""))


# ---------- A. inventory ----------
section_header("A. MODULE INVENTORY")
MODULES = ["engine", "revenue", "audit", "ops_enhance", "pierce", "play_deep",
           "alpha_viral", "alpha_social", "alpha_demand", "signals",
           "niche_grid", "arbitrage", "nightly", "dashboard", "mcp_server",
           "wmm_full", "refcorpus_corpus", "library_breaches", "wmm"]
sys.path.insert(0, str(ROOT))
os.chdir(ROOT)
for m in MODULES:
    try:
        __import__(m)
        check("A", f"import {m}", True)
    except Exception as e:
        check("A", f"import {m}", False, str(e)[:70])

# ---------- B. tool coverage ----------
section_header("B. MCP TOOL DISPATCH COVERAGE")
import wmm_full  # noqa: E402
import inspect  # noqa: E402
src = inspect.getsource(wmm_full.call_tool)
for t in wmm_full.TOOLS:
    dispatched = (f'"{t["name"]}"' in src) or (f"'{t['name']}'" in src)
    check("B", f"dispatch:{t['name']}", dispatched)
dup = len(wmm_full.TOOLS) - len({t["name"] for t in wmm_full.TOOLS})
check("B", "no duplicate tool names", dup == 0, f"dups={dup}")

# ---------- C. data stores ----------
section_header("C. DATA STORES")
import sqlite3  # noqa: E402
EXPECTED = {
    "snapshots": ">0 rows (feeds movers)",
    "viral_posts": "spytok corpus",
    "refcorpus_screens": "179 expected",
    "refcorpus_apps": "398 expected",
    "refcorpus_images": "857 expected",
    "web_pierce": "rocket-money pierce",
    "play_history": "spotify/myfitnesspal",
    "iap_history": "promo baselines",
    "reddit_baseline": "empty ok (Reddit blocked)",
}
con = sqlite3.connect(str(ROOT / "intel.db"))
tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
for t, note in EXPECTED.items():
    ok = t in tables
    n = con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] if ok else -1
    check("C", f"table {t}", ok and (n > 0 or "empty ok" in note), f"{n} rows ({note})")
others = tables - set(EXPECTED) - {"serp", "keywords"}
# serp lives in keywords.db; check it exists too
KW = ROOT / "keywords.db"
kw_ok = KW.exists()
kw_n = 0
if kw_ok:
    kc = sqlite3.connect(str(KW))
    try:
        kw_n = kc.execute("SELECT COUNT(*) FROM serp").fetchone()[0]
    except Exception:
        pass
check("C", "keywords.db serp history", kw_ok and kw_n > 0, f"{kw_n} tracks")

# ---------- D. servers ----------
section_header("D. RUNNING SERVERS")
def probe(port, label, path="/"):
    try:
        r = urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=6)
        check("D", f"{label} :{port}", True, f"HTTP {r.status}")
    except urllib.error.HTTPError as e:
        check("D", f"{label} :{port}", e.code in (200, 405, 401), f"HTTP {e.code} (expected shape)")
    except Exception as e:
        check("D", f"{label} :{port}", False, "DOWN")

probe(8890, "wmm_full MCP", "/api/mcp")          # GET -> 405+contract
probe(9317, "curves dashboard")                   # GET -> 200
probe(8765, "mission control")                    # GET -> 200
probe(8899, "small mcp (legacy)", "/api/mcp")     # may be 405/404; both sane

# ---------- E. schedulers ----------
section_header("E. SCHEDULER & PID HYGIENE")
try:
    out = subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         "(Get-ScheduledTask -TaskName 'WMM store-intel nightly').State"],
        capture_output=True, text=True, timeout=30)
    check("E", "Task Scheduler: WMM nightly", "Ready" in out.stdout, out.stdout.strip()[:40])
except Exception as e:
    check("E", "Task Scheduler: WMM nightly", False, str(e)[:60])

for pidfile, label in [("wmm_full.pid", "wmm_full"), ("mc.pid", "mission_control"),
                       ("dash.pid", "dashboard"), ("mcp.pid", "mcp_small")]:
    pf = ROOT / pidfile
    if not pf.exists():
        check("E", f"pid {pidfile}", True, "absent (fine if server started manually)")
        continue
    pid = pf.read_text().strip()
    alive = False
    try:
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}"], capture_output=True,
                             text=True, timeout=15).stdout
        alive = pid in out
    except Exception:
        pass
    check("E", f"pid {pidfile} alive", alive, f"pid={pid}")

# ---------- F. git ----------
section_header("F. GIT STATE")
for repo in [r"C:\Users\rkatz\WMM", r"C:\Users\rkatz\mob-ui-priv",
             r"C:\Users\rkatz\code-factory", r"C:\Users\rkatz\agent-team"]:
    try:
        r1 = subprocess.run(["git", "-C", repo, "status", "--porcelain"],
                            capture_output=True, text=True, timeout=30)
        lines = [l for l in r1.stdout.splitlines() if l.strip()]
        check("F", f"git {pathlib.Path(repo).name}", len(lines) == 0,
              f"{len(lines)} dirty: {lines[:2]}")
    except Exception as e:
        check("F", f"git {pathlib.Path(repo).name}", False, str(e)[:50])

# secrets never tracked
SECRETS = [".wmm_full.key", "mcp_full_keys.json", ".tok.txt", "tokens.json"]
for repo in [r"C:\Users\rkatz\WMM", r"C:\Users\rkatz\mob-ui-priv"]:
    for s in SECRETS:
        r = subprocess.run(["git", "-C", repo, "ls-files", f"*/{s}", s],
                           capture_output=True, text=True, timeout=20)
        check("F", f"{pathlib.Path(repo).name} not tracking {s}",
              not r.stdout.strip(), r.stdout.strip()[:40])

# ---------- G. strays ----------
section_header("G. STRAY ARTIFACTS")
strays = [p.name for p in ROOT.glob("_*.py")] + [p.name for p in ROOT.glob("probe*.py")]
check("G", "probe leftovers in store_intel", not strays, str(strays[:4]))
db_old = ROOT / "intel.db"
check("G", "intel.db size sane (<50MB)", db_old.stat().st_size < 50e6,
      f"{db_old.stat().st_size/1e6:.1f}MB")

# ---------- report ----------
print("=" * 72)
fails = 0
cur = ""
for sec, name, ok, detail in RESULTS:
    if sec == "HEADER":
        cur = name
        print(f"\n== {name} ==")
        continue
    mark = "PASS" if ok else "FAIL"
    if not ok:
        fails += 1
    line = f"  [{mark}] {name}"
    if detail:
        line += f"  -- {detail}"
    print(line)
print("=" * 72)
print(f"RESULT: {'ALL CLEAN' if fails == 0 else str(fails) + ' ISSUE(S)'} — "
      f"{sum(1 for r in RESULTS if r[0] not in ('HEADER',))} checks")
