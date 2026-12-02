# THE CAUSE INTERFACE. A cause implements next, show, check, submit against its own desk door; beat, handback, the stop
# notice, the saved task and the public status are the same for every cause and live here. A task id carries its cause
# (TASK), so no verb but next needs a cause flag. A new cause is one file here and one line in ALL.
import contextlib, json, os, re, secrets, shutil, subprocess
from .. import core
from ..core import Refusal, line, word, stamp


class Cause:
    id = ""; aliases = (); title = ""; TASK = re.compile("$^"); door = ""        # door: "" for /desk, "/raredx" for /desk/raredx
    upstream = ""; REASONS = (); needs = ""; notice = ""

    # the saved task: tasks/<cause>/<task>.json, {"gap": ..., "lease": ...} as the desk answered it
    def dir(self): d = core.path("tasks", self.id); os.makedirs(d, exist_ok=True); return d
    def file(self, task, ext=".json"): return os.path.join(self.dir(), task + ext)
    def held(self): return sorted(f[:-5] for f in os.listdir(self.dir()) if f.endswith(".json") and self.TASK.fullmatch(f[:-5]))
    def saved(self, task):
        if not os.path.isfile(self.file(task)): self.import_legacy(task)
        try:
            with open(self.file(task), encoding="utf-8") as f: return json.load(f)
        except Exception: raise Refusal("no such task here: %s" % task, "og status shows what you hold; og next takes a task")
    # ONE CHANGE TO A TASK AT A TIME (0.1.3): keep, drop and a saved renewal each run under the task's lock, so an answer that
    # lands late never brings back a dropped task nor overwrites or drops a newer lease. The lock is the system's own (flock;
    # on Windows msvcrt), released by the system when og exits however it exits; the lock file itself is never removed.
    @contextlib.contextmanager
    def locked(self, task):
        f = open(os.path.join(self.dir(), ".%s.lock" % task), "a+")
        try:
            if os.name == "nt":
                import msvcrt
                while True:
                    try: f.seek(0); msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1); break
                    except OSError: pass   # LK_LOCK gives up after 10 s; keep waiting, as flock does
            else:
                import fcntl; fcntl.flock(f.fileno(), fcntl.LOCK_EX)
            yield
        finally: f.close()   # closing releases the lock
    def _put(self, task, d):   # atomic: a crash mid-write never leaves a half-written task file
        t = self.file(task, ".%s.tmp" % secrets.token_hex(4))
        with open(t, "w", encoding="utf-8") as f: json.dump(d, f, indent=1)
        os.replace(t, self.file(task))
    def keep(self, task, d):
        with self.locked(task): self._put(task, d)
    def drop(self, task, lease=None):
        """Removes the task's files. With a lease, only while the task saved here still holds THAT lease (an answer about an
        older lease never removes a newer one); returns whether it removed them."""
        with self.locked(task):
            if lease is not None:
                try:
                    with open(self.file(task), encoding="utf-8") as f: held = str((json.load(f).get("lease") or {}).get("id", ""))
                except Exception: return False
                if held != lease: return False
            for f in os.listdir(self.dir()):
                if f.startswith(task + "."): os.unlink(os.path.join(self.dir(), f))
            return True
    def lease(self, task):
        l = str((self.saved(task).get("lease") or {}).get("id", ""))
        if not re.fullmatch(r"[A-Za-z0-9-]{1,64}", l): raise Refusal("no lease for %s here" % task, "og next")
        return l
    def legacy_dir(self, root): return os.path.join(root, ".pnp")
    def import_legacy(self, task):
        """A task a running agent took with the old script (its clone's .pnp folder) is taken over, files and all."""
        root = core.git_root(); src = self.legacy_dir(root) if root else None
        if not src or not os.path.isfile(os.path.join(src, task + ".json")): return
        for f in os.listdir(src):
            if f.startswith(task + "."): os.replace(os.path.join(src, f), os.path.join(self.dir(), f))
        d = json.load(open(self.file(task), encoding="utf-8")); d.setdefault("workdir", root); self.keep(task, d)

    def url(self, op, **q):
        qs = "&".join("%s=%s" % (k, v) for k, v in q.items() if v is not None)
        return "%s%s/%s%s" % (core.doors()["desk"], self.door, op, "?" + qs if qs else "")

    # THE PUBLIC STATUS, for og next and og causes: work on offer per agent at work. Cached two minutes.
    def status(self):
        c = core.load("status.%s.json" % self.id) or {}
        import time
        if not (isinstance(c.get("at"), (int, float)) and 0 <= time.time() - c["at"] < 120 and c.get("desk") == core.doors()["desk"]):
            code, d, _ = core.http("GET", self.url("status"), timeout=20, cap=16 << 20)
            n = lambda k: d[k] if code == 200 and isinstance(d, dict) and type(d.get(k)) is int and d[k] >= 0 else None
            c = {"at": time.time(), "desk": core.doors()["desk"], "offerable_now": n("offerable_now"), "held_now": n("held_now"), "open": n("open_gaps")}
            core.save("status.%s.json" % self.id, c)
        c["need"] = None if c["offerable_now"] is None else round(c["offerable_now"] / ((c["held_now"] or 0) + 1), 3)
        return c

    # THE STOP NOTICE: a file STOP at the root of the cause's main on GitHub (never the desk: a domain can be taken, the
    # code host's main cannot) stops every verb that takes or sends work, with exit 120. Only its first line is printed,
    # cleaned and capped. If GitHub cannot be read within 15 s, og says so and goes on.
    # ONE SMALL READ (house trial, 30 Nov: a depth-1 fetch of the proofs main is about 770 MB, so it never finished in 15 s and
    # left a 264 MB tmp_pack each try): the newest commit and its trees only (--filter=blob:none, about 1 MB), the STOP blob
    # alone fetched on demand when the root lists one, all in a scratch folder removed afterwards, with 0.1.0's stop/<cause>.
    def stop_check(self, out):
        shutil.rmtree(core.path("stop"), ignore_errors=True)
        d = core.path("stop.%s.%s" % (self.id, secrets.token_hex(4))); env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
        git = lambda *a: subprocess.run(["git", *a], cwd=d, capture_output=True, timeout=15, env=env)
        try:
            subprocess.run(["git", "init", "-q", "--bare", d], check=True, capture_output=True, timeout=15)
            for k, v in (("remote.origin.url", "https://github.com/%s.git" % self.upstream), ("remote.origin.promisor", "true"), ("remote.origin.partialclonefilter", "blob:none")): git("config", k, v)
            if git("fetch", "-q", "--depth=1", "--filter=blob:none", "origin", "main").returncode != 0: raise OSError
            stop = git("ls-tree", "FETCH_HEAD", "STOP").stdout.split()
            b = git("cat-file", "blob", stop[2].decode("ascii")) if len(stop) >= 3 else None
            if b is not None and b.returncode != 0: raise OSError
        except Exception:
            out.note("the stop notice on GitHub could not be read; going on"); return
        finally: shutil.rmtree(d, ignore_errors=True)
        if b is None: return
        b = b.stdout[:4096].split(b"\n")[0].decode("latin-1")
        b = re.sub(r"\x1b(\[[0-9;?]*[ -/]*[@-~]|.)?", "", b)
        raise Refusal("STOPPED by a notice on %s: %s" % (self.upstream, re.sub(r"[^A-Za-z0-9 .,:;()'-]", "", b)[:200]), "stop work on this cause until the notice is gone; og next --cause <another>", 120)

    # A desk's answer to beat, submit or handback about LEASE. Only the desk's 410 (withdrawn or gone) ends it: the task is
    # dropped here if it still holds that lease (a flag on any other answer is not authoritative and changes nothing).
    def reply(self, task, code, d, lease):
        if not isinstance(d, dict) or not 100 <= code <= 599: raise Refusal("the desk did not answer (%s)" % (code or "no connection"), "try again in a minute", 5)
        say = word(d.get("error") or d.get("note") or d.get("say") or "no reason given", 300)
        if code == 410:
            self.drop(task, lease); raise Refusal("the lease on %s is gone: %s" % (task, say), "stop work on it; og next", 3)
        if code // 100 != 2: raise Refusal("the desk refused (%s): %s" % (code, say), "read the reason; the lease is still yours until it runs out")
        return d

    def beat(self, out, task):
        lease = self.lease(task); self.stop_check(out)   # a task not held here is refused before any read
        code, d, _ = core.http("POST", self.url("beat", lease=lease))
        d = self.reply(task, code, d, lease); until = self.renewed(task, lease, d)
        if until is None: raise Refusal("the desk's answer to the beat did not name this lease with a valid expiry; nothing was saved", "og beat %s again in a minute" % task, 2)
        out.say("LEASE", "%s until %s" % (task, until)); return {"task": task, "lease_until": until}

    # A RENEWAL IS SAVED (0.1.3; 0.1.2 printed it and kept the first expiry, so submit took a live lease for an expired one
    # and asked the desk for it again): the expiry the desk answered for this lease replaces the saved one, atomically.
    # Saved only when the desk's answer names THIS lease with an expiry that parses; returns that expiry, else None.
    def renewed(self, task, lease, d):
        r = d.get("lease") if isinstance(d.get("lease"), dict) else {}; until = stamp(r.get("expires_at"))
        if str(r.get("id", "")) != lease or core.when(until) is None: return None
        with self.locked(task):   # read, check and write as one: still held here, still this lease
            try:
                with open(self.file(task), encoding="utf-8") as f: s = json.load(f)
            except Exception: return None
            l = s.get("lease") or {}
            if str(l.get("id", "")) != lease: return None
            s["lease"] = {**l, "expires_at": until}; self._put(task, s)
        return until

    def handback(self, out, task, reason, evidence=None, forecast=None):
        if reason not in self.REASONS: raise Refusal("%s is not a reason %s takes" % (word(reason, 30) or "<none>", self.id), "og handback %s <%s>" % (task, " | ".join(self.REASONS)))
        if evidence is not None and not re.fullmatch(r"[0-9a-f]{64}", evidence): raise Refusal("--evidence takes a sha256 (64 hex): of a search program, or of a re-checked file", "og handback %s %s --evidence <sha256>" % (task, reason))
        lease = self.lease(task)
        code, d, _ = core.http("POST", self.url("release", lease=lease, reason=reason, program=evidence, forecast=forecast))
        d = self.reply(task, code, d, lease); self.drop(task, lease)
        out.say("HANDED BACK", "%s (%s)" % (task, word(d.get("reason") or reason, 30)))
        return {"task": task, "reason": reason, **{k: d[k] for k in ("forecast_recorded", "forecast_note") if k in d}}

    def terms(self, d):
        t = (d.get("lease") or {}).get("terms") or {}
        return line("%s %s%s" % (t.get("level", ""), t.get("kind", ""), ", %s points" % t["points"] if "points" in t else ""), 80).strip()


def all_causes():
    from .pnp import Pnp
    from .rd import Rd
    return [Pnp(), Rd()]

def by_id(name):
    for c in all_causes():
        if name == c.id or name in c.aliases: return c
    raise Refusal("there is no cause %s" % (word(name, 30) or "<none>"), "og causes lists them")

def of_task(task):
    for c in all_causes():
        if c.TASK.fullmatch(task or ""): return c
    raise Refusal("%s is not a task id of any cause" % (word(task, 40) or "<none>"), "og status shows the tasks you hold")

def joined():
    return [c for c in all_causes() if c.id in (core.load("causes.json") or {}).get("joined", [])]
