#!/usr/bin/env python3
"""Space-game GitHub-lane payload prepare driver (mirrors btc-gh-prepare.py).
Prepares payloads for the GH tail slice (from ~/workspace/makefun/
spacegame-parallel-slices.json -> github_slice) with --no-push, then batched
commit+push (<=4 payloads/push). Resumable via spacegame-gh-prepare-results.jsonl.
Usage: python3 btc-gh-prepare.py
"""
import concurrent.futures, json, os, subprocess, threading, time

GH = "/home/hatch/workspace/gh-builds"
SLUG = "best-space-exploration-game-20261204-1200"
_slices = json.load(open("/home/hatch/workspace/makefun/spacegame-parallel-slices.json"))
ACCOUNTS = _slices["github_slice"]
RES = f"{GH}/spacegame-gh-prepare-results.jsonl"
done = set()
if os.path.exists(RES):
    for ln in open(RES):
        r = json.loads(ln)
        if r.get("ok"):
            done.add(r["n"])
todo = [n for n in ACCOUNTS if n not in done]
print(f"spacegame gh-prepare: {len(todo)} todo (of {len(ACCOUNTS)})", flush=True)
lock = threading.Lock()

def prep(n):
    t0 = time.time()
    p = subprocess.run(["python3", "split-prepare-spacegame.py", str(n), "--slim-kit",
                        "--expect", "main.ts,game/index.html", "--no-push"],
                       cwd=GH, capture_output=True, text=True, timeout=1200)
    res = None
    for ln in reversed((p.stdout or "").strip().splitlines()):
        try:
            res = json.loads(ln); break
        except Exception:
            continue
    if res is None:
        res = {"n": n, "ok": False, "error": f"unparseable rc={p.returncode}: {(p.stdout + p.stderr)[-300:]}"}
    res["sec"] = round(time.time() - t0, 1); res["nopush"] = True
    with lock:
        with open(RES, "a") as f:
            f.write(json.dumps(res) + "\n")
    print(f"{n}: ok={res.get('ok')} {res.get('error','')} ({res['sec']}s)", flush=True)
    return res

with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
    results = list(ex.map(prep, todo))
ok_ns = [r["n"] for r in results if r.get("ok")]
print(f"prepares done: {len(ok_ns)} ok of {len(todo)}", flush=True)

env = dict(os.environ)
env["GIT_SSH_COMMAND"] = (f"ssh -p 443 -i {os.path.expanduser('~/.ssh/id_ed25519')} -o IdentitiesOnly=yes "
                          f"-o ProxyCommand='python3 {GH}/connect-proxy.py %h %p'")

def run(cmd, **kw):
    return subprocess.run(cmd, cwd=GH, env=env, capture_output=True, text=True, timeout=900, **kw)

push_list = [n for n in ACCOUNTS
             if os.path.exists(f"{GH}/payloads/{SLUG}/acct-{n}.enc")
             and (n in ok_ns or n in done)]
pushed = []
for i in range(0, len(push_list), 4):
    grp = push_list[i:i+4]
    rels = [f"payloads/{SLUG}/acct-{n}.enc" for n in grp]
    run(["git", "add", *rels])
    r = run(["git", "commit", "-q", "-m", f"split payloads {SLUG} accts {grp[0]}-{grp[-1]} (spacegame gh lane)"])
    r = run(["git", "push", "origin", "HEAD:main"])
    if r.returncode == 0:
        pushed.extend(grp)
        print(f"pushed {grp}", flush=True)
    else:
        print(f"PUSH FAILED for {grp}: {(r.stdout + r.stderr)[-300:]}", flush=True)
        break

# verify: every pushed payload tracked in git + HEAD == origin/main
r = run(["git", "ls-files", f"payloads/{SLUG}"])
tracked = set(r.stdout.split())
missing = [n for n in pushed if f"payloads/{SLUG}/acct-{n}.enc" not in tracked]
head = run(["git", "rev-parse", "HEAD"]).stdout.strip()
r = run(["git", "ls-remote", "origin", "HEAD"])
remote_head = r.stdout.split()[0] if r.stdout.split() else ""
print(f"verify: pushed={len(pushed)} missing_from_git={missing} head==remote: {head == remote_head}", flush=True)
print(json.dumps({"ok": len(missing) == 0 and head == remote_head, "pushed_count": len(pushed),
                  "pushed": pushed, "missing": missing, "head": head, "remote_head": remote_head}), flush=True)
