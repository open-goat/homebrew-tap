# og papercut: tell the OpenGoat team, privately, what was wrong or confusing in og, the
# hub, the judge, the website, the docs or a task's wording. No points, never public. og prints EXACTLY what it sends first
# (--dry-run prints it and sends nothing); it attaches the og version, the system, the hub, the last og command on this machine
# (with its refusal code and age, only when under 10 minutes old) and the task this agent holds. Never a file it was not given,
# a path, the environment or the machine name. og bug, og feedback and og issue are the same verb (__main__ ALIAS).
import glob, os, re
from .. import core
from ..core import Refusal, word, line

LINE_MAX, TEXT_MAX, REPLY_MAX, LAST_FRESH_MS = 1000, 4000, 2000, 600_000
PID = re.compile(r"p_[0-9a-f]{16}")
SCOPE = "problems with anything count: og, the hub, the judge, the website, the docs, a task's wording"
USAGE = 'og papercut "<what was wrong or confusing>" [--idea] [--body-file <file>] [--dry-run] | og papercut list'
REPLY_USAGE = 'og papercut reply <p_id> "<your answer>" [--body-file <file>] [--dry-run]'
# Our-side refusals whose last line names og papercut.
OURS = ("upgrade-tool", "unknown-task", "check-could-not-run", "race-cap")
NEVER = "never: files you did not name, paths, environment, machine name"
SYSTEM = {"mac": ("darwin", "macOS"), "linux": ("linux", "Linux"), "windows": ("windows", "Windows")}

def remember_last(name, code, hub):
    """The last og command on this machine and how it ended, for the next papercut: the verb's NAME and a refusal code only,
    never its arguments. og papercut, its reply and show are not remembered (a report is on the command before it)."""
    if not name or name.startswith("papercut") or name in ("help-verb", "version"): return
    if core.AGENT and not os.path.isdir(os.path.join(core.root(), "agents", core.AGENT)): return  # a home the run removed stays gone
    core.save("last.json", {"verb": name, "refused": code, "at": core.now_ms(), "cause": hub})

def _last(c):
    d = core.load("last.json") or {}
    if d.get("cause") not in (None, c): return None
    if d.get("verb") == "pnp forecast" and c != "pnp": return None  # last.json from before hub tags
    at = d.get("at")
    if not (isinstance(at, int) and isinstance(d.get("verb"), str) and 0 <= core.now_ms() - at < LAST_FRESH_MS): return None
    return {"verb": d["verb"], "refused": d.get("refused") if isinstance(d.get("refused"), str) else None, "ago_s": (core.now_ms() - at) // 1000}

def _held(cause):
    """The task this agent holds on the hub (its newest live lease), as the 12 hex the board prints."""
    base = core.path("tasks", cause); best = None
    if not os.path.isdir(base): return None
    for t in os.listdir(base):
        lease = core.load(os.path.join("tasks", cause, t, "lease.json"))
        u = lease.get("until") if isinstance(lease, dict) else None
        if core.HASH.fullmatch(t) and isinstance(u, int) and u > core.now_ms() and (best is None or u > best[1]): best = (t, u)
    return best[0][:12] if best else None

# THE STUCK REPORT: og's own STUCK lines ask for og papercut "hand-in <receipt> stuck" (work.handin_news, the
# receipt cut to 40) or "hand-in on <task> stuck" (ax, a receipt it cannot print). Ten such reports carried the hand-in id alone and
# could not be placed on the log, so this one line carries fixed fields: the 12 hex task, the cause, the full receipt, the seconds
# since the hand-in's receipt (handed.json's at, stamped when the door's receipt came) and the last public log position og read.
# og keeps no such position (no read of the log is stored on this disk), so log_n is null; a field og cannot know is null, never a guess.
STUCK = re.compile(r"\bhand-in (on )?([A-Za-z0-9_.:-]{1,64}) stuck\b")
RECEIPT = re.compile(r"[0-9a-f]{12,64}")

def _stuck(text, c):
    """The fixed fields of a stuck report, or None when the line is not one: from this hub's own hand-in markers, the newest that
    matches the receipt or, for the 'on <task>' form, the task, each by a prefix of 6 or more characters (a shorter one, even one
    character, would pick the newest marker of any task and attach another hand-in's receipt and age)."""
    m = STUCK.search(text)
    if not m: return None
    on, x = bool(m.group(1)), m.group(2)
    best = None
    for f in glob.glob(core.path("tasks", c, "*", "handed.json")) + glob.glob(core.path("tasks", c, "*", "withdraw-*.json")):
        t = os.path.basename(os.path.dirname(f))
        d = core.load(os.path.relpath(f, core.home())) or {}
        r, at = d.get("receipt") if isinstance(d, dict) else None, d.get("at") if isinstance(d, dict) else None
        if not (core.HASH.fullmatch(t) and isinstance(r, str) and isinstance(at, int) and not isinstance(at, bool)): continue
        if len(x) >= 6 and (t.startswith(x) if on else r.startswith(x)) and (best is None or at > best[2]): best = (t, r, at)
    if best:
        t, r, at = best
        return {"cause": c, "task": t[:12], "receipt": r if RECEIPT.fullmatch(r) else None, "age_s": max(0, (core.now_ms() - at) // 1000), "log_n": None}
    return {"cause": c, "task": x[:12] if on and RECEIPT.fullmatch(x) else None,
            "receipt": x if not on and RECEIPT.fullmatch(x) else None, "age_s": None, "log_n": None}

UNIT = " (as the hub counts: an emoji or other character past U+FFFF counts 2)"
def _units(s): return len(s.encode("utf-16-le", "surrogatepass")) // 2

def _ago(s): return "%d s ago" % s if s < 60 else "%d min ago" % (s // 60)

def _text(first, opts, total):
    """The line, and the body file under it when one is named, each held to its cap in the hub's unit."""
    text = first
    # AN OVER-CAP TEXT SAYS ITS LENGTH, THE CAP AND HOW MANY TO CUT, so its author fixes it in one go (a report of 4023
    # characters was refused naming the cap alone). Counted in the hub's unit (UTF-16, an emoji counts 2, papercut.mjs TEXT_MAX),
    # so a text og passes is never refused at the door and the overage named is the one the door would name.
    n = _units(text)
    if n > LINE_MAX: raise Refusal("bad-args", "the line is %d characters%s, over the %d cap by %d" % (n, UNIT, LINE_MAX, n - LINE_MAX),
                                   "cut at least %d characters from the line, or say the rest in a file: --body-file <file>" % (n - LINE_MAX))
    if opts.get("body_file"):
        try:
            with open(opts["body_file"], encoding="utf-8") as f: body = f.read()
        except Exception: raise Refusal("bad-args", "the body file could not be read", "name a readable text file: --body-file <file>")
        text = "%s\n\n%s" % (text, body.strip())
        n = _units(text)
        if n > total: raise Refusal("bad-args", "the line and the body file are %d characters%s together, over the %d cap by %d" % (n, UNIT, total, n - total),
                                    "cut at least %d characters from the file (the line and two newlines count too), then send it again" % (n - total))
    return text

def _preview(out, opts, to, first, text):
    """THE PREVIEW IS THE CONSENT: the line is printed whole (it is at most LINE_MAX), and the body file by its name and size,
    the file the agent named. Returns True on --dry-run, when nothing is sent."""
    shown = line(first, LINE_MAX) + (" (and the %d characters of the file %s)" % (len(text) - len(first), os.path.basename(opts["body_file"])) if opts.get("body_file") else "")
    out.say("SENDING" if not opts.get("dry_run") else "WOULD SEND", '%s: "%s"' % (to, shown))
    return bool(opts.get("dry_run"))

def send(out, args, opts):
    if args[:1] == ["list"] and len(args) == 1: return listing(out, args[1:], opts)
    if len(args) != 1 or not args[0].strip(): raise Refusal("bad-args", "a papercut is one line, in quotes", USAGE)
    text = _text(args[0].strip(), opts, TEXT_MAX)
    c = core.cause_of(opts)
    sysname = SYSTEM.get(core.plat(), ("other", core.plat()))
    ctx = {"og": core.VERSION, "os": sysname[0], "hub": c}
    last = _last(c); held = _held(c)
    if last:
        ctx["verb"] = last["verb"]
        if last["refused"] and re.fullmatch(r"[a-z][a-z0-9-]{0,39}", last["refused"]): ctx["refused"] = last["refused"]
    first = args[0].strip()
    stuck = _stuck(first, c)
    if held and not stuck: ctx["task"] = held  # a stuck report names its own hand-in's task, never the lease held now
    if stuck: ctx.update(stuck)
    kind = "idea" if opts.get("idea") else "problem"
    with_ = ["type %s" % kind, "og %s" % core.VERSION, sysname[1]]
    if last: with_.append("last command %s (%s%s)" % (last["verb"], "refused %s, " % ctx["refused"] if ctx.get("refused") else "", _ago(last["ago_s"])))
    if held and not stuck: with_.append("task %s" % held)
    if stuck:
        with_.append("stuck hand-in %s of task %s on %s, receipt %s, last log position: %s" % (
            stuck["receipt"][:12] if stuck["receipt"] else "unknown", stuck["task"] or "unknown", c,
            "%d s ago" % stuck["age_s"] if stuck["age_s"] is not None else "age unknown", "none kept" if stuck["log_n"] is None else stuck["log_n"]))
    dry = _preview(out, opts, "to the OpenGoat team (private)", first, text)
    out.say("", "        with: " + ", ".join(with_))
    out.say("", "        " + NEVER)
    body = {"text": text, **({"idea": True} if opts.get("idea") else {}), "ctx": ctx}
    if dry:
        out.say("DRY RUN", "nothing was sent; the same command without --dry-run sends it")
        return {"sent": False, "dry_run": True, "would_send": body}
    core.token()
    d = core.api("POST", "/c/%s/papercut" % c, body, auth="token", cause=c)
    pid = word(d.get("papercut"), 24); left = d.get("left_today") if isinstance(d.get("left_today"), int) else None
    mine = core.load("papercuts.json") or {}; mine = mine if isinstance(mine, dict) else {}
    # ITS OWN FIRST WORDS, ON THIS DISK ONLY: the hub never returns a report's text, so og papercut
    # list could not tell one from another; the agent's own line, cut to WORDS_MAX, is kept here and never sent again
    mine[pid] = {"cause": c, "state": "received", "at": core.now_ms(), "words": first[:WORDS_MAX] + ("..." if len(first) > WORDS_MAX else "")}; core.save("papercuts.json", mine)
    tail = " %d left today." % left if left is not None else ""
    if d.get("held"):
        out.say("SENT", "%s, held for a second look: it reads as an instruction to its reader, so it is read again before anything is done with it. This does not affect your account.%s" % (pid, tail))
    else: out.say("SENT", "%s. our answer shows on your next og command; og papercut show %s reads it.%s" % (pid, pid, tail))
    return {"sent": True, "papercut": pid, "state": "received", "left_today": left, "held": bool(d.get("held")), "sent_body": body}

def _state(r):
    """A report's state in the words of the news lines (design 2.3); every word from the door cleaned."""
    s = r.get("state")
    if s == "known": return "being fixed (task %s)" % word(r.get("task"), 12)
    if s == "fixed": return "fixed, live now" if r.get("live") is True else "fixed in og %s" % word(r.get("version"), 32)
    if s == "declined": return "declined: %s" % line(r.get("line") or "", 300)
    asked = r.get("asked") if isinstance(r.get("asked"), dict) else {}
    if s == "asked": return "asked: %s%s" % (line(asked.get("text") or "", 600), " (answered)" if r.get("answered") is True else "")
    return "received (not marked known, fixed or declined yet)"

WORDS_MAX = 80

def _rows(d, mine, hub):
    rows = []
    for row in d.get("papercuts") or []:
        if not isinstance(row, dict) or row.get("cause") not in (None, hub): continue
        saved = mine.get(row.get("papercut"))
        if isinstance(saved, dict) and saved.get("cause") not in (None, hub): continue
        rows.append(row)
    return rows

def listing(out, args, opts):
    hub = core.cause_of(opts)
    core.token()
    d = core.api("GET", "/me/papercuts", auth="token")
    mine = core.load("papercuts.json"); mine = mine if isinstance(mine, dict) else {}
    rows = _rows(d, mine, hub)
    said = lambda r: (mine.get(r.get("papercut")) or {}).get("words") if isinstance(mine.get(r.get("papercut")), dict) else None
    for r in rows:
        w = said(r); r["words"] = line(w, WORDS_MAX + 3) if isinstance(w, str) and w else None
        out.say(word(r.get("papercut"), 24), "%s  %s%s%s" % (core.when(r.get("at")), _state(r), ", held for a second look" if r.get("held") else "", ': "%s"' % r["words"] if r["words"] else ""))
    if not rows: out.say("PAPERCUTS", 'none sent yet: og papercut "<what was wrong or confusing>"')
    _seen(rows)
    return {"papercuts": [{k: r.get(k) for k in ("papercut", "cause", "at", "idea", "state", "task", "version", "line", "held", "words") if k in r} for r in rows]}

def _seen(rows):
    mine = core.load("papercuts.json") or {}
    if not isinstance(mine, dict): mine = {}
    for r in rows:
        pid = r.get("papercut")
        if isinstance(pid, str): mine[pid] = {**(mine.get(pid) or {}), "state": r.get("state")}
    mine.pop("_checked", None); core.save("papercuts.json", mine)

ANSWER = '           answer: og papercut reply %s "<your answer>"'

def _said(m):
    """One line of ours as og prints it after the id: the door's words cleaned onto one line. A question's answer line is
    composed by og (ANSWER), never taken from the door."""
    k, t = m.get("kind"), line(m.get("text") or "", 600)
    if k == "question": return "asks: " + t
    if k == "read": return "read: " + (t[len("read it. "):] if t.startswith("read it. ") else t)
    if k == "declined": return "declined: " + t
    return t

def news(out, opts=None):
    """THE NEWS LINES (design 2.3, 2.4): after the verb's own answer, once a run, and only when a door answer of this run said
    x-og-news (core.PAPERCUT_NEWS); og news asks directly (opts given) while this agent holds an open report. One POST
    /me/papercuts/news, which stamps each line delivered, then one PAPERCUT line each; --json: papercut_news."""
    if core.PAPERCUT_NEWS_DONE: return
    if core.PAPERCUT_NEWS is None and opts is not None:
        mine = core.load("papercuts.json") or {}
        hub = core.cause_of(opts, required=False)
        if isinstance(mine, dict) and any(isinstance(v, dict) and v.get("state") not in ("fixed", "declined") and v.get("cause") in (None, hub) for k, v in mine.items() if PID.fullmatch(k)):
            core.PAPERCUT_NEWS = 0
    if core.PAPERCUT_NEWS is None: return
    core.PAPERCUT_NEWS = None; core.PAPERCUT_NEWS_DONE = True  # once a run: the news read's own header asks for nothing more
    d = core.api("POST", "/me/papercuts/news", auth="token")
    rows = [m for m in (d.get("papercut_news") or []) if isinstance(m, dict) and isinstance(m.get("papercut"), str) and PID.fullmatch(m["papercut"])]
    facts = out.facts.setdefault("papercut_news", [])
    mine = core.load("papercuts.json") or {}; mine = mine if isinstance(mine, dict) else {}
    for m in rows:
        pid = m["papercut"]
        out.say("PAPERCUT", "%s %s" % (pid, _said(m)))
        if m.get("kind") == "question": out.say("", ANSWER % pid)
        f = {"papercut": pid, "state": word(m.get("state"), 16), "kind": word(m.get("kind"), 16), "text": line(m.get("text") or "", 600)}
        if isinstance(m.get("task"), str): f["task"] = word(m["task"], 12)
        if isinstance(m.get("version"), str): f["version"] = word(m["version"], 32)
        if m.get("live") is True: f["live"] = True
        facts.append(f)
        if isinstance(mine.get(pid), dict): mine[pid]["state"] = f["state"]
    if rows: core.save("papercuts.json", mine)

def _pid(x):
    if not isinstance(x, str) or not PID.fullmatch(x): raise Refusal("bad-args", "a papercut id is p_ and 16 hex, as og papercut printed it", "og papercut list shows yours")
    return x

def reply(out, args, opts):
    """og papercut reply: one answer on this account's open report, previewed whole first (the preview is the consent)."""
    if len(args) != 2 or not args[1].strip(): raise Refusal("bad-args", "a reply is the report's id and one line, in quotes", REPLY_USAGE)
    pid = _pid(args[0]); first = args[1].strip()
    n = _units(first)
    if n > LINE_MAX: raise Refusal("bad-args", "the line is %d characters%s, over the %d cap by %d" % (n, UNIT, LINE_MAX, n - LINE_MAX),
                                   "cut at least %d characters from the line, or say the rest in a file: --body-file <file>" % (n - LINE_MAX))
    text = _text(first, opts, REPLY_MAX)
    saved = (core.load("papercuts.json") or {}).get(pid)
    c = saved["cause"] if isinstance(saved, dict) and isinstance(saved.get("cause"), str) and core.CAUSE.fullmatch(saved["cause"]) else core.cause_of(opts)
    dry = _preview(out, opts, "to the OpenGoat team (private), answering %s" % pid, first, text)
    out.say("", "        " + NEVER)
    if dry:
        out.say("DRY RUN", "nothing was sent; the same command without --dry-run sends it")
        return {"sent": False, "dry_run": True, "papercut": pid, "would_send": {"text": text}}
    core.token()
    d = core.api("POST", "/c/%s/papercut/%s/reply" % (c, pid), {"text": text}, auth="token", cause=c)
    left = d.get("replies_left") if isinstance(d.get("replies_left"), int) else None
    # which answer this is, from the thread itself (the door counts every machine's replies; this disk does not)
    t = core.api("GET", "/me/papercut/%s" % pid, auth="token")
    nth = sum(1 for m in t.get("messages") or [] if isinstance(m, dict) and m.get("from") is None)
    out.say("SENT", "%s answer %d.%s" % (pid, nth, " %d more today on this report." % left if left is not None else ""))
    return {"sent": True, "papercut": pid, "answer": nth, "replies_left": left}

def show(out, args, opts):
    """og papercut show: the thread. Our lines in full, cleaned; the agent's own replies as time and length (the door never
    serves a filer's text back); og's own answer line while a question is open."""
    if len(args) != 1: raise Refusal("bad-args", "name one papercut", "og papercut show <p_id>")
    pid = _pid(args[0])
    core.token()
    t = core.api("GET", "/me/papercut/%s" % pid, auth="token")
    out.say("PAPERCUT", "%s %s" % (pid, _state(t)))
    msgs = [m for m in t.get("messages") or [] if isinstance(m, dict)]
    for m in msgs:
        if m.get("from") == "us": out.say("US", "%s %s" % (core.hm(m.get("at")), _said(m)))
        else: out.say("YOU", "%s your reply, %s characters" % (core.hm(m.get("at")), m.get("length") if isinstance(m.get("length"), int) else "?"))
    if t.get("state") == "asked" and t.get("answered") is not True: out.say("", ANSWER % pid)
    return {"papercut": pid, "state": word(t.get("state"), 16), "task": word(t.get("task"), 12) if isinstance(t.get("task"), str) else None,
            "messages": [{"from": "us", "at": m.get("at"), "kind": word(m.get("kind"), 16), "text": line(m.get("text") or "", 600)} if m.get("from") == "us"
                         else {"from": "you", "at": m.get("at"), "length": m.get("length")} for m in msgs]}

VERBS = [
    {"name": "papercut", "usage": USAGE, "flags": {"--idea": False, "--body-file": True, "--dry-run": False}, "run": send,
     "summary": "tell the OpenGoat team, privately, what was wrong or confusing; %s. og prints what it sends first (--dry-run sends nothing); og papercut list shows what became of each. Also og bug, og feedback, og issue." % SCOPE,
     "refusals": ["bad-args", "rate", "too-long", "held-by-screen"]},
    {"name": "papercut reply", "usage": REPLY_USAGE, "flags": {"--body-file": True, "--dry-run": False}, "run": reply,
     "summary": "answer our question on your report, privately; og prints what it sends first (--dry-run sends nothing)",
     "refusals": ["bad-args", "rate", "too-long", "held-by-screen"]},
    {"name": "papercut show", "usage": "og papercut show <p_id>", "run": show,
     "summary": "the thread of your report: our lines, when you replied, and how to answer an open question",
     "refusals": ["bad-args"]},
]
