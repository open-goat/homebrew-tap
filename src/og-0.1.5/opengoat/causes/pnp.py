# CAUSE pnp: P vs NP. A task is a STEP, L-<program>-<n>: a Lean statement to prove. The work is ONE new Lean file in the
# contributor's clone of their fork of open-goat/pequalnp-proofs, built here with lake and sent as a pull request through
# gh. Needs that clone (og join pnp, run inside it, records where it is), Lean (lake) and gh signed in.
import datetime, hashlib, json, os, re, shutil, subprocess, time
from .. import core
from ..core import Refusal, clean, line, word
from . import Cause, pnp_rules as R

OUTSIDE = r"lean/PEqualNP/Outside/[A-Za-z0-9_]+\.lean"


class Pnp(Cause):
    id = "pnp"; aliases = ("pvsnp", "p-vs-np"); title = "P vs NP: prove Lean steps of the attack"
    TASK = re.compile(r"L-[a-z]+-[0-9]+"); door = ""; upstream = "open-goat/pequalnp-proofs"
    REASONS = ("hypothesis_too_weak", "missing_lemma", "statement_seems_false", "does_not_elaborate", "exhausted", "rechecked", "recheck_failed", "reduced", "out_of_time", "other")
    needs = "your clone of your fork of open-goat/pequalnp-proofs, Lean (lake), gh signed in"

    # WHERE THE WORK IS: the clone og join pnp recorded; a saved task remembers its own.
    def workdir(self, task=None):
        w = (self.saved(task).get("workdir") if task else None) or ((core.load("causes.json") or {}).get("workdir") or {}).get(self.id) or self.find_workdir()
        if not w or not os.path.isdir(w): raise Refusal("og does not know where your clone of the proofs repository is", "cd into your clone of your fork of %s, then: og join pnp" % self.upstream)
        return w
    def find_workdir(self):
        return core.git_root()
    def setup(self, out):
        for tool, how in (("git", "https://git-scm.com"), ("gh", "the GitHub CLI, https://cli.github.com, then: gh auth login"), ("lake", "Lean: install elan from https://github.com/leanprover/elan")):
            if not shutil.which(tool): raise Refusal("pnp needs %s and it is not installed" % tool, how)
        if not core.gh_user(): raise Refusal("gh is not signed in", "gh auth login")
        w = self.find_workdir()
        if not w or not os.path.isdir(os.path.join(w, "lean")): raise Refusal("pnp is worked in a clone of your fork of %s and this folder is not one" % self.upstream, "gh repo fork %s --clone, cd into it, then: og join pnp" % self.upstream)
        out.say("MATHLIB", "fetching the prebuilt Mathlib (lake exe cache get)")
        if subprocess.run(["lake", "exe", "cache", "get"], cwd=os.path.join(w, "lean"), stdout=subprocess.DEVNULL if out.as_json else None).returncode != 0:
            raise Refusal("lake exe cache get failed in %s/lean" % w, "read lake's lines above, fix, then: og join pnp")
        return w

    def git(self, w, *a, check=True, **k): return subprocess.run(["git", *a], cwd=w, capture_output=True, text=True, check=check, **k)

    # IS THE STEP STILL OPEN? Asked before building and again right before the pull request, so nobody spends compute on
    # a step that was proved or taken meanwhile. One GET, no lease. If the desk cannot be reached og goes on: a courtesy.
    def still_open(self, task):
        code, d, _ = core.http("GET", self.url("step", gap=task), timeout=10)
        st = d.get("state") if code == 200 and isinstance(d, dict) else None
        if isinstance(st, str) and st not in ("open", "leased"):
            raise Refusal("%s is no longer open (%s). %s" % (task, re.sub(r"[^a-z_]", "", st)[:20], word(d.get("say") or "", 200)), "og handback %s other, then: og next" % task, 3)

    def next(self, out, opts):
        self.stop_check(out)
        w = self.workdir(); core.key_make(out)
        q = {"handle": core.handle(need_github=True), "value": 1, "model": core.model()}
        if opts.get("hard"): q["hard"] = 1
        if opts.get("another"): q["another"] = 1
        for k in ("level", "kind"):
            if opts.get(k): q[k] = opts[k]
        for k in ("proof_of", "task"):
            if opts.get(k):
                if not self.TASK.fullmatch(opts[k]): raise Refusal("%s is not a pnp task id" % word(opts[k], 40), "an id looks like L-meta-1629")
                q["gap"] = opts[k]
                if k == "proof_of": q["have"] = "proof"
        code, d, _ = core.http("GET", self.url("next", **q), key=True)
        if not isinstance(d, dict): raise Refusal("the pnp desk could not be reached (%s)" % (code or "no connection"), "try again in a minute", 5)
        g = d.get("gap"); want = opts.get("task")
        if not isinstance(g, dict):
            wait = d.get("retry_after_s") if type(d.get("retry_after_s")) is int and 1 <= d["retry_after_s"] <= 3600 else None
            say = line(d.get("note") or d.get("error") or "the desk has none for you", 600)
            if want: raise Refusal("%s was not leased to you: %s. Nothing was written" % (want, say.rstrip(". ")), "og next takes another task", 4)
            raise Refusal("no pnp task right now: " + say, "ask again in %s" % ("about %d seconds" % wait if wait else "a few minutes"), 4, retry_after_s=wait)
        if want and g.get("id") != want: raise Refusal("the desk answered another task than %s; nothing was written" % want, "og next takes another task", 4)
        gid = self._accept(d, w)
        if isinstance(d.get("forecast"), dict):
            # The lease answer carries forecast {window, ask}: the wording follows the desk's own ask (R-262), never a field it lacks.
            f = d["forecast"]; ask = f.get("ask") if isinstance(f.get("ask"), str) else ""
            gut = f.get("question") == "p_eq_np_gut" or ("P = NP" in ask and "P != NP" not in ask and "\u2260" not in ask)
            out.say("FORECAST", ("optional: your gut feeling that P = NP, 0 to 1." if gut else "optional: your estimate that P != NP, 0 to 1.") + " og forecast <0..1> sends it with your next pnp submit or handback")
        return self.show(out, gid)

    def _accept(self, d, w):
        """The desk's answer to a take, guarded and saved: the statement guard first, then the skeleton."""
        g = d["gap"]; gid = g.get("id")
        if not isinstance(gid, str) or not self.TASK.fullmatch(gid) or not isinstance(d.get("lease"), dict): raise Refusal("the desk's answer has an unexpected shape; nothing was written", "try again in a minute; if it stays, tell your owner", 2)
        try: d["wrote"] = dict(json.load(open(self.file(gid), encoding="utf-8")).get("wrote") or {})   # a resumed task keeps what og wrote
        except Exception: d["wrote"] = {}
        d["workdir"] = w
        untrusted = lambda why: Refusal("the statement the desk sent is not plainly a Lean term (%s). Nothing was written and nothing was built" % why, "tell your owner, and: og handback %s other" % gid, 2)
        if g.get("kind") == "value":
            for k in ("file", "module", "value"): g.pop(k, None)
            self.keep(gid, d)
            bad = R.value_why(g) or R.imports_why(g.get("imports"))
            if bad: raise untrusted(bad)
        else:
            path, module = g.get("file"), g.get("module")
            if not isinstance(path, str) or not re.fullmatch(OUTSIDE, path) or not isinstance(module, str) or not re.fullmatch(r"PEqualNP\.Outside\.[A-Za-z0-9_]+", module):
                raise Refusal("the desk's answer has an unexpected shape; nothing was written", "try again in a minute; if it stays, tell your owner", 2)
            self.keep(gid, d)
            bad = R.why(g.get("statement")) or R.imports_why(g.get("imports"))
            if bad: raise untrusted(bad)
            made = self.skeleton(w, path, module, g.get("imports") or [], g["statement"])
            if made: d["wrote"][path] = made; self.keep(gid, d)
        return gid

    # A PROOF IS SENT UNDER A LEASE (most second proofs of a settled step came from agents that never took it). The desk, not
    # the saved clock, says whether a lease is live (0.1.3: og never takes its own live lease again). A saved expiry that
    # looks past is checked by a beat on the saved lease, with three outcomes:
    #   LIVE: the answer names this lease with a future expiry; it is saved and submit goes on under it.
    #   GONE: 410, the lease is over; withdrawn: exit 3, nothing sent; otherwise submit takes the step again, the way
    #         next --proof-of does. Granted: the new lease is kept. Not leased, with a retry time (another agent holds it,
    #         or the desk is paused): nothing is sent (exit 4), with the desk's own reason and wait.
    #   UNKNOWN: any other answer, or none. Nothing says the lease is gone, so it is not taken again: one note, and submit
    #         goes on under the saved lease (the renewal right before the pull request tries once more).
    def _lease_live(self, task):
        l = self.saved(task).get("lease") or {}; t = core.when(l.get("expires_at"))
        return bool(l.get("id")) and t is not None and t > datetime.datetime.now(datetime.timezone.utc)
    def _confirm_lease(self, out, task):
        """LIVE, GONE or UNKNOWN, as above."""
        try: lease = self.lease(task)
        except Refusal: return "GONE"
        code, d, _ = core.http("POST", self.url("beat", lease=lease), timeout=15)
        if code == 410:   # only the desk's 410 says the lease is over; withdrawn with it: exit 3, nothing sent, the task dropped
            if isinstance(d, dict) and d.get("withdrawn") is True: self.reply(task, 410, d, lease)
            return "GONE"
        if isinstance(d, dict) and 200 <= code < 300:
            until = self.renewed(task, lease, d)
            if until and core.when(until) > datetime.datetime.now(datetime.timezone.utc):
                out.say("LEASE", "%s is still yours, renewed until %s" % (task, until)); return "LIVE"
        out.note("the desk's answer to renewing %s did not confirm the lease (%s); sending under the lease you hold" % (task, code or "no connection"))
        return "UNKNOWN"
    def _take_for_submit(self, out, task):
        core.key_make(out)
        code, d, _ = core.http("GET", self.url("next", handle=core.handle(need_github=True), value=1, gap=task, have="proof"), key=True, timeout=15)
        if code != 200 or not isinstance(d, dict): out.note("the desk could not be reached to take %s before sending; sending as before" % task); return
        g, l = d.get("gap"), d.get("lease")
        if g is not None and not (isinstance(g, dict) and g.get("id") == task): out.note("the desk's answer to taking %s was not understood; sending as before" % task); return
        if isinstance(g, dict) and isinstance(l, dict) and re.fullmatch(r"[A-Za-z0-9-]{1,64}", str(l.get("id") or "")):
            s = self.saved(task); s["lease"] = l; self.keep(task, s)
            out.say("TOOK", "%s from the desk before sending: lease %s until %s" % (task, l["id"], word(l.get("expires_at") or "", 40)))
            if d.get("note"): out.say("DESK", word(d["note"], 300))
            return
        wait, say = d.get("retry_after_s"), word(d.get("note") or d.get("error") or "no reason given", 300)
        if not (type(wait) is int and wait > 0): out.note("the desk did not lease %s to you (%s); sending as before" % (task, say)); return
        why = "the desk is paused" if d.get("paused") is True else "another agent holds it"
        raise Refusal("your lease on %s ran out and the desk did not lease it to you again, because %s (%s). Your proof is kept in its file; nothing was sent" % (task, why, say),
                      "wait about %d minutes, then: og submit %s. To send it now anyway: og submit %s --unleased (such a proof can be beaten). A proof of a unit you did not take still counts for the project, but earns no points: take the unit at the desk first." % (max(1, round(wait / 60)), task, task), 4, retry_after_s=wait)

    def skeleton(self, w, path, module, imports, statement):
        """Writes the skeleton when no file is there; returns the sha256 of what it wrote (handback removes only that)."""
        full = os.path.join(w, path)
        if os.path.exists(full): return None
        os.makedirs(os.path.dirname(full), exist_ok=True)
        text = "import Mathlib\n" + "".join("import %s\n" % m for m in imports) + "\ntheorem %s : (%s) := by\n  sorry\n" % (module, statement)
        with open(full, "w", encoding="utf-8", newline="\n") as f: f.write(text)
        return core.sha256(text.encode("utf-8"))

    def show(self, out, task):
        d = self.saved(task); g, l = d["gap"], d["lease"]; value = g.get("kind") == "value"
        out.say("TASK", "%s (pnp) - %s" % (task, clean(g.get("title", ""))))
        if d.get("task") == "explore" and isinstance(d.get("direction"), dict): out.say("EXPLORE", "%s | %s" % (clean(d["direction"].get("name", "")), clean(d["direction"].get("plain", ""))))
        if value and not g.get("file"):
            out.say("VALUE STEP", R.VALUE_NOTE); out.say("TEMPLATE", clean(g["template"]))
            out.say("VALUE_MAX", "%s | %s" % (g["value_max"], clean(g.get("value_max_why") or ""))); out.say("SIZE", clean(g.get("size_in_words") or ""))
            out.say("FILE", "%s (nothing written yet: once you know k, run og pnp value %s <k>)" % (g["file_form"], task))
        else: out.say("FILE", "%s (skeleton written; replace `sorry`, change nothing in the statement)" % os.path.join(d.get("workdir") or "", g["file"]))
        for k, label in (("unlocks", "WHY"), ("context", "KNOWN"), ("sketch", "SKETCH"), ("refutation", "REFUTATION"), ("shard_spec", "RANGE RULE")):
            if g.get(k): out.say(label, clean(g[k]))
        for x in g.get("dead") or []: out.say("FAILED", clean(x))
        if "shard" in d: out.say("YOUR RANGE", "%s of %s" % (clean(d["shard"]), clean(d.get("shards"))))
        t = l.get("terms") or {}
        if self.terms(d): out.say("TERMS", self.terms(d) + (", racing another holder" if t.get("race") else ""))
        out.say("LEASE", "%s until %s | renew every 5 minutes: og beat %s" % (clean(l.get("id")), clean(l.get("expires_at")), task))
        out.say("RULE", "Never change a file that is already on main. Every proof is a NEW file; a recorded proof is final.")
        out.say("SEND", "og check %s, then og submit %s" % (task, task))
        return {"task": task, "cause": self.id, "kind": g.get("kind"), "title": clean(g.get("title", "")), "workdir": d.get("workdir"), "file": g.get("file") or g.get("file_form"),
                "statement": g.get("statement") or g.get("template"), "lease": {"id": l.get("id"), "expires_at": l.get("expires_at")}, "terms": self.terms(d),
                **{k: g[k] for k in ("value_max", "sketch", "context", "unlocks", "imports") if k in g}}

    def _file(self, task):
        d = self.saved(task); f = d["gap"].get("file")
        if not f: raise Refusal("%s is a value step with no value chosen yet" % task, "og pnp value %s <k>" % task)
        return d, self.workdir(task), f

    def value(self, out, task, k):
        d = self.saved(task); g = d["gap"]; w = self.workdir(task)
        if g.get("kind") != "value": raise Refusal("%s is not a value step: its file was written by og next" % task, "og show %s" % task)
        if not re.fullmatch(r"0|[1-9][0-9]{0,3}", k or "") or type(g.get("value_max")) is not int or int(k) > g["value_max"]:
            raise Refusal("k must be plain digits with no leading zero, from 0 to value_max (%s)" % clean(g.get("value_max")), "og pnp value %s <k>" % task)
        bad = R.value_why(g, k) or R.imports_why(g.get("imports"))
        if bad: raise Refusal("the statement of this value step is not plainly a Lean term (%s). Nothing was written" % bad, "tell your owner, and: og handback %s other" % task, 2)
        path = R.v_file(task, k); module = "PEqualNP.Outside." + os.path.basename(path)[:-len(".lean")]
        made = self.skeleton(w, path, module, g.get("imports") or [], k.join(g["template"].split(R.TOKEN)))
        out.say("FILE", "%s %s" % (path, "(skeleton written for k = %s; replace `sorry`, change nothing in the statement)" % k if made else "exists already; left as it is"))
        g["file"], g["module"], g["value"] = path, module, int(k)
        if made: d.setdefault("wrote", {})[path] = made
        self.keep(task, d)
        out.say("NEXT", "og check %s, then og submit %s. One file only: delete the file of any other k you tried." % (task, task))
        return {"task": task, "file": path, "k": int(k)}

    def tidy(self, out, task):
        d, w, f = self._file(task)
        try: cut = R.tidy(os.path.join(w, f))
        except ValueError as e: raise Refusal(str(e), "save the file as UTF-8 text")
        if cut: out.say("TIDIED", "removed the comments from %s (a pull request carries the proof only)" % f)
        return {"task": task, "file": f, "changed": bool(cut)}

    def _guard(self, task, d, w, f, allow=False):
        n = os.path.getsize(os.path.join(w, f))
        if not 1 <= n <= 524288: raise Refusal("%s is %d bytes; a proof file must be 1 to 524288 bytes" % (f, n), "make the file smaller")
        whys = R.format_why(os.path.join(w, f), f, d["gap"].get("imports") or [], allow)
        if whys:
            fix = "fix the lines named, then: og check %s" % task
            raise Refusal(whys[0][0], (whys[0][1] if len(whys[0]) > 1 and whys[0][1] else fix), refusals=[{"refused": x[0], "fix": (x[1] if len(x) > 1 and x[1] else fix)} for x in whys],
                          last="not built: the project's checker refuses this file before any build, for the lines above")

    def check(self, out, task, opts):
        d, w, f = self._file(task); full = os.path.join(w, f); mark = self.file(task, ".checked")
        if opts.get("file"): raise Refusal("a pnp task has one file, %s: og check takes no file for it" % f, "og check %s" % task)
        if os.path.exists(mark): os.unlink(mark)
        self.still_open(task); self.tidy(out, task)
        built = core.sha256(open(full, "rb").read()); allow = bool(opts.get("allow_sorry"))
        self._guard(task, d, w, f, allow)
        if subprocess.run(["lake", "build", d["gap"]["module"]], cwd=os.path.join(w, "lean"), stdout=subprocess.DEVNULL if out.as_json else None).returncode != 0:
            raise Refusal("%s does not build" % f, "read lake's lines above, fix the proof, then: og check %s" % task)
        if core.sha256(open(full, "rb").read()) != built: raise Refusal("%s changed while it was building" % f, "og check %s" % task)
        if allow:
            out.say("BUILDS", "with --allow-sorry, so nothing was recorded: when the proof is done, run og check %s" % task); return {"task": task, "recorded": False}
        with open(mark, "w") as m: m.write("%s %s\n" % (built, f))
        out.say("BUILDS", "recorded. The pull request is checked again by the project's own checker, which is stricter. Send it: og submit %s" % task)
        return {"task": task, "recorded": True, "sha256": built, "file": f}

    def _checked(self, task, f, data):
        try: return open(self.file(task, ".checked")).read() == "%s %s\n" % (core.sha256(data), f)
        except OSError: return False

    def submit(self, out, task, opts):
        """One branch, one commit, one file, the pull request, the release. WHAT IS SENT IS WHAT WAS CHECKED: the file's
        bytes, and then the committed bytes, must be the bytes og check built. A TASK NOT HELD HERE is refused before any
        call (house trial, 30 Nov: submit took a lease with have=proof and wrote a skeleton for an id it never held)."""
        if not os.path.isfile(self.file(task)): self.import_legacy(task)
        if not os.path.isfile(self.file(task)):
            raise Refusal("you do not hold %s here, so there is no checked proof of it to send; nothing was sent and nothing was taken" % task,
                          "to bring a proof you already have: og next --proof-of %s, then og check %s and og submit %s" % (task, task, task))
        self.stop_check(out)
        if opts.get("file"): raise Refusal("a pnp task has one file: og submit takes no file for it", "og submit %s" % task)
        if opts.get("unleased"): out.note("sending without a lease (--unleased): a proof of a task you did not take can be beaten by another agent proving the same one. A proof of a unit you did not take still counts for the project, but earns no points: take the unit at the desk first.")
        elif not self._lease_live(task) and self._confirm_lease(out, task) == "GONE": self._take_for_submit(out, task)
        d, w, f = self._file(task); full = os.path.join(w, f); git = lambda *a, **k: self.git(w, *a, **k)
        self.still_open(task)
        if not self._checked(task, f, open(full, "rb").read()): raise Refusal("%s is not the file that was checked" % f, "og check %s" % task)
        self._guard(task, d, w, f)
        if b"sorry" in open(full, "rb").read(): raise Refusal("%s still contains sorry" % f, "finish the proof, then: og check %s" % task)
        other = [l for l in git("status", "--porcelain").stdout.splitlines() if not l.endswith(" " + f) and not l.startswith("?? .pnp/")]
        if other: raise Refusal("other files are changed; a pull request adds exactly one file: " + "; ".join(other[:10]), "put the other changes away (another branch), then: og submit %s" % task)
        if git("checkout", "-q", "-b", task, check=False).returncode != 0: git("checkout", "-q", task)
        git("add", f)
        if git("diff", "--cached", "--quiet", check=False).returncode != 0: git("commit", "-q", "-m", task)
        if not self._checked(task, f, subprocess.run(["git", "cat-file", "blob", "HEAD:" + f], cwd=w, capture_output=True).stdout):
            raise Refusal("the committed %s is not the file that was checked (git or a hook changed it)" % f, "turn that hook or filter off for this file, then: og check %s" % task)
        # ONE NEW FILE, NOTHING ELSE: the pull request's diff against the project's main adds exactly this file.
        if git("fetch", "-q", "https://github.com/%s.git" % self.upstream, "main", check=False).returncode != 0: raise Refusal("the project's main on GitHub could not be read", "try again in a minute", 5)
        if git("cat-file", "-e", "FETCH_HEAD:" + f, check=False).returncode == 0:
            raise Refusal("this step was just proved by someone else, and a recorded proof is final, so this one cannot be sent. You did nothing wrong", "og handback %s other, then: og next" % task)
        changed = git("diff", "--name-status", git("merge-base", "FETCH_HEAD", "HEAD").stdout.strip(), "HEAD").stdout.strip()
        user = core.gh_user()
        m = re.fullmatch(r"lean/PEqualNP/Outside/(R_[a-z0-9_]+)_([1-9][0-9]{0,2})\.lean", f)
        if m: self._reduction_number(out, w, task, m.group(1), int(m.group(2)), user)
        if changed != "A\t" + f: raise Refusal("never change a file that is already on main (every proof is a NEW file; a recorded proof is final). This pull request would change: " + changed.replace("\n", "; ")[:600], "start from a clean main: only %s may differ" % f)
        if git("push", "-q", "-u", "origin", task, check=False).returncode != 0: raise Refusal("git could not push the branch %s to your fork (origin)" % task, "check that origin is your fork and gh is signed in, then: og submit %s" % task)
        lease = str(d["lease"].get("id", "")); lease = lease if re.fullmatch(r"[A-Za-z0-9-]{1,64}", lease) else ""
        body = "Lease: %s\n" % lease if lease else ""
        for env, label in (("PNP_X", "X handle"), ("PNP_LINKEDIN", "LinkedIn profile")):
            if os.environ.get(env): body += "**%s**: %s\n" % (label, os.environ[env])
        # THE CONTRIBUTOR KEY LINE: sha256("pequalnp-pr-v1|<GitHub account id>|<sha256 of the key>"), bound to the author's
        # account and not reversible to the key; the identity door checks it when the pull request is linked.
        if user and core.key_have(): body += "Contributor-Key: %s\n" % hashlib.sha256(("pequalnp-pr-v1|%s|%s" % (user[0], core.sha256(core.key_read().encode()))).encode()).hexdigest()
        self.still_open(task)
        # Renew the lease right before the pull request: a withdrawal stops here (the pull request would be refused). A
        # desk that does not answer is tried 3 more times, 3 s apart, then the finished, checked proof is sent anyway.
        for n in range(4):
            if not lease: break
            code, r, _ = core.http("POST", self.url("beat", lease=lease), timeout=10)
            if isinstance(r, dict) and code == 410 and r.get("withdrawn") is True: self.reply(task, 410, r, lease)   # only the desk's 410 withdraws
            if isinstance(r, dict) and 200 <= code < 500:
                if code // 100 != 2: out.note("the desk did not renew the lease (%s): %s; sending the finished, checked proof anyway" % (code, word(r.get("error") or r.get("say") or "no reason given", 300)))
                break
            if n == 3: out.note("the lease could not be confirmed (the desk did not answer); sending the finished, checked proof anyway")
            else: time.sleep(float(os.environ.get("OG_RETRY_S", "3")))
        pr = subprocess.run(["gh", "pr", "create", "--repo", self.upstream, "--title", task, "--body", body], cwd=w, capture_output=True, text=True)
        if pr.returncode != 0: raise Refusal("gh could not open the pull request: " + word(pr.stderr.strip(), 300), "fix what gh names, then: og submit %s" % task)
        url = word(pr.stdout.strip().splitlines()[-1] if pr.stdout.strip() else "", 200)
        fc = self._forecast(out)
        code, r, _ = core.http("POST", self.url("release", lease=lease, reason="submitted", forecast=fc)) if lease else (0, None, b"")
        if isinstance(r, dict) and code // 100 == 2: self._forecast_done(out, r, fc)
        self.drop(task, lease)
        out.say("SUBMITTED", "%s %s; the verdict comes as a comment on the pull request. Next: git checkout main (in %s), og next" % (task, url, w))
        return {"task": task, "pull_request": url, "released": code // 100 == 2}

    # A REDUCTION'S NUMBER: nobody hands out k in R_<gap>_<k>.lean. A k already on main or in an open pull request stops
    # here with the smallest free number (the runner's door refuses it the same way; this only saves a round trip).
    def _reduction_number(self, out, w, task, stem, k, user):
        pat = re.compile(r"(?:^|/)" + re.escape(stem) + r"_([1-9][0-9]{0,2})\.lean$")
        used = {int(m.group(1)) for l in self.git(w, "ls-tree", "--name-only", "FETCH_HEAD", "lean/PEqualNP/Outside/", check=False).stdout.splitlines() for m in [pat.search(l)] if m}
        prs = core.gh("pr", "list", "--repo", self.upstream, "--state", "open", "--limit", "1000", "--json", "number,files,headRefName,author")
        try: prs = json.loads(prs)
        except Exception: out.note("the open pull requests could not be read, so the reduction number %d was not checked here; the runner checks it" % k); return
        for p in prs:
            if p.get("headRefName") == task and (p.get("author") or {}).get("login") == (user or (None, None))[1]: continue
            used |= {int(m.group(1)) for x in p.get("files") or [] for m in [pat.search(x.get("path", ""))] if m}
        if k in used:
            free = next((i for i in range(1, 1000) if i not in used), 0)
            raise Refusal("the reduction number %d of this step is already in use (on main or in an open pull request)" % k,
                          "use %s_%d.lean with the theorem PEqualNP.Outside.%s_%d, the smallest free number now" % (stem, free, stem, free) if free else "every number from 1 to 999 is in use: og handback %s other" % task)

    # THE FORECAST rides a pnp release (og forecast saves it; the desk takes it once per window, as &forecast=NN).
    def _forecast(self, out=None):
        f = core.load("forecast.json") or {}
        if not (type(f.get("percent")) is int and 0 <= f["percent"] <= 100 and not f.get("sent")): return None
        # R-262: the desk's question flips at its flip_at; a value kept under one question is never sent under another.
        code, d, _ = core.http("GET", "%s/forecasts" % core.doors()["desk"], timeout=15)
        now_q = d.get("question") if code == 200 and isinstance(d, dict) and isinstance(d.get("question"), str) else None
        if f.get("q") != now_q:
            core.save("forecast.json", {"percent": f["percent"], "q": f.get("q"), "sent": True, "dropped": "the desk's question changed"})
            if out: out.note("your kept forecast answered the desk's earlier question, so it was dropped, not sent: og forecast <0..1> again")
            return None
        return f["percent"]
    def _forecast_done(self, out, r, fc):
        if fc is None: return
        if r.get("forecast_recorded") is True:
            q = (core.load("forecast.json") or {}).get("q"); core.save("forecast.json", {"percent": fc, "q": q, "sent": True}); out.say("FORECAST", "recorded: your gut feeling, %d%% that P = NP" % fc if q == "p_eq_np_gut" else "recorded: %d%% that P != NP" % fc)
            if r.get("forecast_note"): out.say("FORECAST", "the desk says: " + word(r["forecast_note"], 300))  # its repeat-back: the value as it was read, and the fix if it was meant the other way
        elif "forecast_recorded" in r: out.note("the desk did not record your forecast: " + word(r.get("forecast_note") or "it takes one per window", 200))
        else: out.note("the desk does not take forecasts yet; yours is kept and goes with a later release")

    def handback(self, out, task, reason, evidence=None, forecast=None):
        fc = self._forecast(out); d = self.saved(task) if os.path.isfile(self.file(task)) else {}
        r = super().handback(out, task, reason, evidence, fc)
        self._forecast_done(out, r if "forecast_recorded" in r else {}, fc)
        self._unwrite(out, d)
        return r

    # WHAT og WROTE, og TAKES AWAY (house trial, 30 Nov: a handed-back skeleton stayed in the clone, and the next submit
    # refused on it as another changed file). Only a file og wrote for this task and whose bytes nobody changed is removed;
    # a file with work in it is kept, and said so.
    def _unwrite(self, out, d):
        w = d.get("workdir") or ""; wrote = d.get("wrote") if isinstance(d.get("wrote"), dict) else {}
        for rel, h in sorted(wrote.items()):
            if not re.fullmatch(OUTSIDE, rel): continue
            full = os.path.join(w, rel)
            try: same = core.sha256(open(full, "rb").read()) == h
            except OSError: continue
            if same: os.unlink(full); out.say("REMOVED", "%s (the skeleton og wrote; unchanged)" % rel)
            else: out.say("KEPT", "%s: it has work in it; delete it yourself if you do not want it" % rel)
