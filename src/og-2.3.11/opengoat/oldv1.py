# og cleanup --old: what og v1 (0.1.x) left on this machine, and the one-time notice. The one truth of what v1 left
# and what may go is UPGRADE-FACTS.md; this looks ONLY at those known paths, never anything else.
# NEVER touched: <root>/key (v2's own key, the bridge to old credit), causes.json, account.json, agents/, any v2 file.
# A path is acted on only when it is no link and its real path lies inside its expected parent; a link is listed as
# skipped, never followed or removed. Nothing here reads the network, and the old keys are never read, only stat'ed.
import os, re, shutil, subprocess, sys, time
from . import core
from .core import Refusal

TASK_FILE = re.compile(r"[^/]+\.(json|checked|passage\.txt)")  # v1 task files: <task>.json, .checked, .passage.txt, .answer.json, .pins.json
PYZ = re.compile(r"og-[0-9]+\.[0-9]+\.[0-9]+\.pyz")
STOP = re.compile(r"stop(\.[a-z][a-z0-9]{1,15}\.[0-9a-f]+)?")
STATUS = re.compile(r"status\.[a-z][a-z0-9]{1,15}\.json")
PART = re.compile(r"\.og-.+\.part")
WORKDIRS, MARKER = "v1-workdirs.json", "v1-notice-shown"
SIZE_S = 3  # a big tree (.lake, .elan) is summed for at most this long, then said as "at least"


def _at(*p): return os.path.join(core.root(), *p)
def workdirs():
    """The v1 clones: causes.json `workdir` (v1 shape), remembered in v1-workdirs.json the first time it is seen, since
    v2 rewrites causes.json without it."""
    known = core.json_at(_at(WORKDIRS)); w = core.json_at(_at("causes.json")).get("workdir")
    new = {k: v for k, v in (w.items() if isinstance(w, dict) else []) if isinstance(v, str) and os.path.isabs(v) and known.get(k) != v}
    if new:
        known.update(new)
        with core.acting(None): core.save(WORKDIRS, known)
    return sorted({v for v in known.values() if isinstance(v, str) and os.path.isabs(v)})

def size(p, cap=None):
    """(bytes, files, whole): files walked by lstat, links never followed; cap seconds bounds a big tree."""
    st = os.lstat(p)
    if not os.path.isdir(p) or os.path.islink(p): return st.st_size, 1, True
    total, files, t0 = 0, 0, time.monotonic()
    for d, _, fs in os.walk(p, followlinks=False):
        for f in fs:
            try: total += os.lstat(os.path.join(d, f)).st_size; files += 1
            except OSError: pass
        if cap and time.monotonic() - t0 > cap: return total, files, False
    return total, files, True

def _item(p, parent, what, action, fix=None, cap=None):
    """One leftover, or None when absent. A link, or a path whose real path leaves its parent, is skipped."""
    if not os.path.lexists(p): return None
    real, top = os.path.realpath(p), os.path.realpath(parent)
    if os.path.islink(p) or not real.startswith(top + os.sep):
        return {"path": os.path.abspath(p), "what": "skipped: points outside %s (og never follows a link)" % top, "bytes": 0, "about": False,
                "action": "skipped", "fix": "nothing: og leaves it; remove the link yourself if it is yours"}
    b, files, whole = size(real, cap)
    return {"path": real, "what": what, "bytes": b, "files": files, "about": not whole, "action": action, **({"fix": fix} if fix else {})}

def _ls(d):
    try: return sorted(os.listdir(d)) if os.path.isdir(d) and not os.path.islink(d) else []
    except OSError: return []

def leftovers(full=True):
    """The v1 leftovers: [{path, what, bytes, files, about, action: remove | keep-listed | skipped, fix?}].
    full=False (the notice): only the remove items, cheap stats, no big tree, no brew."""
    r = core.root(); items = []
    add = lambda i: i and items.append(i)
    for name, what in (("handle", "v1's desk handle"), ("identity.json", "v1's identity state"), ("forecast.json", "v1's queued gut feeling")):
        add(_item(_at(name), r, what, "remove"))
    for name in _ls(r):
        if STATUS.fullmatch(name): add(_item(_at(name), r, "v1's desk status cache", "remove"))
        elif STOP.fullmatch(name): add(_item(_at(name), r, "a partial clone v1 made to read the stop notice", "remove"))
    for c in _ls(_at("tasks")):
        if not core.CAUSE.fullmatch(c): continue
        for f in _ls(_at("tasks", c)):
            p = _at("tasks", c, f)
            if TASK_FILE.fullmatch(f) and (os.path.islink(p) or os.path.isfile(p)): add(_item(p, r, "a v1 task file", "remove"))
    share = os.path.join(os.environ.get("OG_PREFIX") or os.path.join(os.path.expanduser("~"), ".local"), "share", "opengoat")
    for f in _ls(share):
        if PART.fullmatch(f): add(_item(os.path.join(share, f), share, "a download a crash of v1's install left", "remove"))
    for w in workdirs():
        pnp = os.path.join(w, ".pnp"); other = False
        for f in _ls(pnp):
            if PYZ.fullmatch(f): add(_item(os.path.join(pnp, f), pnp, "the og copy a v1 shim cached", "remove"))
            else: other = True
        if not full: continue
        # Its key may be the only claim to old points (user data): kept, with how to claim it, never a removal command.
        if other: add(_item(pnp, w, "v1's per-hub key and task files in your clone: the key may be the only claim to old points", "keep-listed",
                            "keep it; to claim its points: copy %s as <a new folder>/key (mode 600), then OG_HOME=<that folder> og auth login" % os.path.join(pnp, "key")))
        add(_item(os.path.join(w, "lean", ".lake"), w, "the Lean library's cache and builds (og v2 checks in its sandbox)", "keep-listed", "rm -rf %s" % os.path.join(w, "lean", ".lake"), cap=SIZE_S))
        for s in ("pnp.sh", "rare.sh"):
            add(_item(os.path.join(w, "tools", s), w, "the old shim, a file of the public repository", "keep-listed", "git -C %s pull (the repository replaces it)" % w))
    # NEVER removed: a v1 key there may be the only claim to old points that no GitHub account carries (user data).
    keys = _item(_at("keys"), r, "v1's extra adopted keys: each may be the only claim to old points, so og never removes them", "keep-listed")
    if keys: keys["fix"] = "keep it; to claim one key's points: copy it as <a new folder>/key (mode 600), then OG_HOME=<that folder> og auth login"; add(keys)
    if not full: return [i for i in items if i["action"] == "remove"]
    elan = os.path.join(os.path.expanduser("~"), ".elan")
    add(_item(elan, os.path.dirname(elan), "the Lean toolchain manager v1 needed (og v2 does not)", "keep-listed", "elan self uninstall (only if nothing else here uses Lean)", cap=SIZE_S))
    add(_brew())
    return items

def _brew():
    """Homebrew's old opengoat kegs: one fast call, only when brew is on PATH."""
    b = shutil.which("brew")
    if not b: return None
    try: v = subprocess.run([b, "list", "--versions", "opengoat"], capture_output=True, text=True, timeout=20, env={**os.environ, "HOMEBREW_NO_AUTO_UPDATE": "1", "HOMEBREW_NO_ANALYTICS": "1"}).stdout.split()
    except Exception: return None
    if len(v) < 3: return None
    cellar = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(b))), "Cellar", "opengoat")
    return {"path": cellar, "what": "Homebrew's old opengoat kegs (%s)" % ", ".join(core.word(x, 20) for x in v[1:-1]), "bytes": 0, "files": 0, "about": True,
            "action": "keep-listed", "fix": "brew cleanup opengoat"}


def human(b, about=False):
    for u in ("B", "KB", "MB", "GB"):
        if b < 1024 or u == "GB": return "%s%s %s" % ("at least " if about else "", ("%d" % b) if u == "B" else "%.1f" % b, u)
        b /= 1024

def notice(out, verb):
    """Once a home: v1 left files og no longer uses. stderr in text mode, the field notice with --json. Never fails a run."""
    try:
        if verb == "cleanup": workdirs(); return
        if os.path.exists(_at(MARKER)):
            workdirs(); return
        rm = [i for i in leftovers(full=False) if i["action"] == "remove"]
        if not rm: return
        n, b = sum(i["files"] for i in rm), sum(i["bytes"] for i in rm)
        out.facts["notice"] = "og v1 left %d files (%s) og no longer uses: og cleanup --old lists them; og cleanup --old --yes removes them" % (n, human(b))
        if not out.as_json: print("%-10s %s" % ("NOTE", out.facts["notice"]), file=sys.stderr)
        with open(_at(MARKER), "w") as f: f.write("shown\n")
    except Exception: pass


def cleanup(out, args, opts):
    if not opts.get("old"): raise Refusal("bad-args", "og cleanup cleans only what og v1 left, and says so with --old", "og cleanup --old")
    yes = bool(opts.get("yes"))
    items = leftovers()
    go = [i for i in items if i["action"] == "remove"]
    kept = [i for i in items if i not in go]
    removed = []
    if yes:
        for i in go:
            p = i["path"]
            try:
                if os.path.islink(p) or os.path.realpath(p) != p: raise OSError("changed under og")
                shutil.rmtree(p) if os.path.isdir(p) else os.unlink(p)
                removed.append(i)
            except OSError as e:
                i.update(action="skipped", what="%s (could not remove: %s)" % (i["what"], core.word(type(e).__name__, 40)), fix="rm -rf %s" % p); kept.append(i)
        with open(_at(MARKER), "w") as f: f.write("shown\n")
    row = lambda i: {k: i[k] for k in ("path", "what", "bytes")}
    for i in (removed if yes else go): out.say("REMOVED" if yes else "WOULD-RM", "%s: %s, %s" % (i["path"], i["what"], human(i["bytes"], i["about"])))
    for i in kept: out.say("KEPT", "%s: %s, %s\n           fix: %s" % (i["path"], i["what"], human(i["bytes"], i["about"]), i.get("fix") or "nothing"))
    freed = sum(i["bytes"] for i in removed)
    if yes: out.say("FREED", "%d items, %s" % (len(removed), human(freed)))
    else: out.say("DRY-RUN", "nothing removed; og cleanup --old --yes removes the %d above" % len(go))
    res = {"removed": [row(i) for i in removed], "kept": [{**row(i), "fix": i.get("fix") or "nothing", "about": i["about"]} for i in kept], "freed_bytes": freed, "dry_run": not yes}
    if not yes: res["would_remove"] = [row(i) for i in go]
    return res


VERBS = [
    {"name": "cleanup", "usage": "og cleanup --old [--yes]", "flags": {"--old": False, "--yes": False}, "run": cleanup,
     "summary": "list what og v1 left on this machine (old task files, caches, the shim's og copy) and, with --yes, remove it. Never touches your key or v1's keys/ (old credit), your clone's Lean files or anything of v2; reads no network",
     "refusals": ["bad-args"]},
]
