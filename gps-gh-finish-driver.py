#!/usr/bin/env python3
"""Driver: finish GPS GH run split builds from release gps-gh zips.
Usage: gps-gh-finish-driver.py
Zips: ~/workspace/gh-builds/gps-gh-artifacts/btc-split-result-<N>.zip (up to 100 of 120
accounts — the fetch workflow only ever lists the FIRST 100 artifacts of a
run; the missing accounts are skipped here and picked up by the VM queue later
since they have 0 live GPS entries).
Runs split-finish-gps.py per account (VM-side bundle/check/submit), then
verifies each submission live via API. Resumable: accounts already
finished+verified in the results file are skipped.
Memory guard (BTC GH78 lesson): wait for MemAvailable >= 1.0 GB before each
finish, up to 20 min, so the driver is not OOM-killed while the VM queue
builds concurrently.
Writes gps-gh-finish-results.jsonl in gh-builds."""
import glob, json, os, subprocess, sys, time, urllib.request

SLUG = "u-crisp-walrus-32-the-gps-has-no-idea-where-you-are-e52e6b52"
GH = "/home/hatch/workspace/gh-builds"
SESS = f"{GH}/gps-gh-artifacts"
OUT = f"{GH}/gps-gh-finish-results.jsonl"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
ACCOUNTS_FILE = os.environ.get("GPS_GH_ACCOUNTS_FILE",
    "/home/hatch/workspace/makefun/gps-gh-dispatch-frozen.json")
# FROZEN dispatch list verified against run #84 artifacts (120 accounts).
# Do NOT read gps-slices.json here: it is regrown by grow-gps-targets.py and
# drifted in the Chaos lane (21 accounts missed). The frozen file is the
# source of truth; its "accounts" key holds the verified list.
ACCOUNTS = json.load(open(ACCOUNTS_FILE))["accounts"]

def mem_available_gb():
    try:
        for ln in open("/proc/meminfo"):
            if ln.startswith("MemAvailable:"):
                return int(ln.split()[1]) / 1048576.0
    except Exception:
        return 99.0
    return 0.0

def wait_quiet():
    waited = 0
    while mem_available_gb() < 1.0 and waited < 1200:
        if waited == 0:
            print("memory low (<1.0G avail), waiting for a quiet machine...", flush=True)
        time.sleep(60)
        waited += 60
    return mem_available_gb()

def zip_for(n):
    g = sorted(glob.glob(f"{SESS}/btc-split-result-{n}.zip"))
    return g[-1] if g else None

def run_finish(n, z):
    p = subprocess.run(["python3", "split-finish-gps.py", str(n), "--artifact-zip", z],
                       cwd=GH, capture_output=True, text=True, timeout=1500)
    out = p.stdout or ""
    res = None
    # The finish output starts with timestamped log lines like "[21:43:52] acct851: ..."
    # so the FIRST "[" is a timestamp, not the results array. The results array
    # is the LAST bracket block, printed at the very end of the output.
    try:
        idx = out.rfind("\n[")
        arr = json.loads(out[idx + 1:])
        if isinstance(arr, list) and arr: res = arr[0]
    except Exception:
        try:
            arr = json.loads(out[out.find("["):])
            if isinstance(arr, list) and arr: res = arr[0]
        except Exception: pass
    if res is None:
        res = {"n": n, "ok": False, "error": f"unparseable finish output rc={p.returncode}: {(out + (p.stderr or ''))[-400:]}"}
    return res

def api_check(n, sid):
    creds = json.load(open(f"/home/hatch/.makefun/credentials-{n}"))
    key = creds["keys"]["https://make.fun"]["key"]
    req = urllib.request.Request(f"https://make.fun/api/submissions/{sid}",
                                 headers={"Authorization": f"Bearer {key}", "Accept": "application/json", "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)

def verify(n, sid, tries=6, gap=10):
    last = None
    for t in range(tries):
        try:
            body = api_check(n, sid)
            last = (body.get("status"), body.get("visibility"))
            if last == ("finished", "public"):
                return True, last
        except Exception:
            pass
        if t < tries - 1: time.sleep(gap)
    return False, last

recs = {}
if os.path.exists(OUT):
    for ln in open(OUT):
        try: r = json.loads(ln)
        except Exception: continue
        recs[r["n"]] = r

for n in ACCOUNTS:
    if recs.get(n, {}).get("verified"):
        print(f"{n}: already verified, skip", flush=True); continue
    z = zip_for(n)
    if not z:
        print(f"{n}: NO ZIP in release, skipping (VM queue will pick it up later)", flush=True); continue
    wait_quiet()
    r = run_finish(n, z)
    rec = {"n": n, "ok": bool(r.get("ok")), "submission": r.get("submission"), "claim": r.get("claim"),
           "commit": r.get("commit"), "error": r.get("error")}
    if r.get("ok") and r.get("submission"):
        v, last = verify(n, r["submission"])
        rec["verified"] = v; rec["server"] = last
    else:
        rec["verified"] = False
    recs[n] = rec
    with open(OUT, "w") as f:
        for k in ACCOUNTS:
            if k in recs: f.write(json.dumps(recs[k]) + "\n")
    print(f"{n}: ok={rec['ok']} verified={rec['verified']} sub={rec.get('submission')} err={rec.get('error')}", flush=True)
print("GPS GH FINISH DRIVER DONE", flush=True)
