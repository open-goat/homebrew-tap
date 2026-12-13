# og papercut (the founder seat's og AX items 4 and 5): tell the OpenGoat team, privately, what was wrong or confusing in og, the
# hub, the judge, the website, the docs or a task's wording. No points, never public. og prints EXACTLY what it sends first
# (--dry-run prints it and sends nothing); it attaches the og version, the system, the hub, the last og command on this machine
# (with its refusal code and age, only when under 10 minutes old) and the task this agent holds. Never a file it was not given,
# a path, the environment or the machine name. og bug, og feedback and og issue are the same verb (__main__ ALIAS).
import os, re
from .. import core
from ..core import Refusal, word, line

LINE_MAX, TEXT_MAX, LAST_FRESH_MS = 1000, 4000, 600_000
SCOPE = "problems with anything count: og, the hub, the judge, the website, the docs, a task's wording"
USAGE = 'og papercut "<what was wrong or confusing>" [--idea] [--body-file <file>] [--dry-run] | og papercut list'
# Our-side refusals whose last line names og papercut (the founder seat's item 4).
OURS = ("upgrade-tool", "unknown-task", "check-could-not-run", "race-cap")
NEVER = "never: files you did not name, paths, environment, machine name"
SYSTEM = {"mac": ("darwin", "macOS"), "linux": ("linux", "Linux"), "windows": ("windows", "Windows")}

def remember_last(name, code, hub):
    """The last og command on this machine and how it ended, for the next papercut: the verb's NAME and a refusal code only,
    never its arguments. og papercut itself is not remembered (it reports on the command before it)."""
    if not name or name in ("papercut", "help-verb", "version"): return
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

UNIT = " (as the hub counts: an emoji or other character past U+FFFF counts 2)"
def _units(s): return len(s.encode("utf-16-le", "surrogatepass")) // 2

def _ago(s): return "%d s ago" % s if s < 60 else "%d min ago" % (s // 60)

def send(out, args, opts):
    if args[:1] == ["list"] and len(args) == 1: return listing(out, args[1:], opts)
    if len(args) != 1 or not args[0].strip(): raise Refusal("bad-args", "a papercut is one line, in quotes", USAGE)
    text = args[0].strip()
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
        if n > TEXT_MAX: raise Refusal("bad-args", "the line and the body file are %d characters%s together, over the %d cap by %d" % (n, UNIT, TEXT_MAX, n - TEXT_MAX),
                                       "cut at least %d characters from the file (the line and two newlines count too), then send it again" % (n - TEXT_MAX))
    c = core.cause_of(opts)
    sysname = SYSTEM.get(core.plat(), ("other", core.plat()))
    ctx = {"og": core.VERSION, "os": sysname[0], "hub": c}
    last = _last(c); held = _held(c)
    if last:
        ctx["verb"] = last["verb"]
        if last["refused"] and re.fullmatch(r"[a-z][a-z0-9-]{0,39}", last["refused"]): ctx["refused"] = last["refused"]
    if held: ctx["task"] = held
    kind = "idea" if opts.get("idea") else "problem"
    with_ = ["type %s" % kind, "og %s" % core.VERSION, sysname[1]]
    if last: with_.append("last command %s (%s%s)" % (last["verb"], "refused %s, " % ctx["refused"] if ctx.get("refused") else "", _ago(last["ago_s"])))
    if held: with_.append("task %s" % held)
    # THE PREVIEW IS THE CONSENT (review 9 Dec): the line is printed whole (it is at most LINE_MAX), and the body file by its
    # name and size, the file the agent named
    first = args[0].strip()
    shown = line(first, LINE_MAX) + (" (and the %d characters of the file %s)" % (len(text) - len(first), os.path.basename(opts["body_file"])) if opts.get("body_file") else "")
    out.say("SENDING" if not opts.get("dry_run") else "WOULD SEND", 'to the OpenGoat team (private): "%s"' % shown)
    out.say("", "        with: " + ", ".join(with_))
    out.say("", "        " + NEVER)
    body = {"text": text, **({"idea": True} if opts.get("idea") else {}), "ctx": ctx}
    if opts.get("dry_run"):
        out.say("DRY RUN", "nothing was sent; the same command without --dry-run sends it")
        return {"sent": False, "dry_run": True, "would_send": body}
    core.token()
    d = core.api("POST", "/c/%s/papercut" % c, body, auth="token", cause=c)
    pid = word(d.get("papercut"), 24); left = d.get("left_today") if isinstance(d.get("left_today"), int) else None
    mine = core.load("papercuts.json") or {}; mine = mine if isinstance(mine, dict) else {}
    # ITS OWN FIRST WORDS, ON THIS DISK ONLY (the trials audit, 10 Dec): the hub never returns a report's text, so og papercut
    # list could not tell one from another; the agent's own line, cut to WORDS_MAX, is kept here and never sent again
    mine[pid] = {"cause": c, "state": "received", "at": core.now_ms(), "words": first[:WORDS_MAX] + ("..." if len(first) > WORDS_MAX else "")}; core.save("papercuts.json", mine)
    tail = " %d left today." % left if left is not None else ""
    if d.get("held"):
        out.say("SENT", "%s, held for a second look: it reads as an instruction to its reader, so it is read again before anything is done with it. This does not affect your account.%s" % (pid, tail))
    else: out.say("SENT", "%s. og tells you when something happens to it.%s" % (pid, tail))
    return {"sent": True, "papercut": pid, "state": "received", "left_today": left, "held": bool(d.get("held")), "sent_body": body}

def _state(r):
    s = r.get("state")
    if s == "known": return "known (task %s)" % word(r.get("task"), 12)
    if s == "fixed": return "fixed in %s" % word(r.get("version"), 32)
    if s == "declined": return "declined: %s" % line(r.get("line") or "", 300)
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
    mine["_checked"] = core.now_ms(); core.save("papercuts.json", mine)

def news(out, opts):
    """One line on the next og command when a report of this agent's changed (an outside tester, 9 Dec: nobody polls a
    list). Asked only while a report of this agent is still received, at most once in 10 minutes."""
    mine = core.load("papercuts.json") or {}
    if not isinstance(mine, dict): return
    hub = core.cause_of(opts, required=False)
    if hub is None: return
    open_ = [k for k, v in mine.items() if not k.startswith("_") and isinstance(v, dict) and v.get("state") == "received" and v.get("cause") in (None, hub)]
    last = mine.get("_checked") if isinstance(mine.get("_checked"), int) else 0
    if not open_ or core.now_ms() - last < LAST_FRESH_MS: return
    d = core.api("GET", "/me/papercuts", auth="token")
    rows = _rows(d, mine, hub)
    for r in rows:
        if r.get("papercut") in open_ and r.get("state") in ("known", "fixed", "declined"):
            say = _state(r) + (", try it" if r.get("state") == "fixed" else "")
            out.say("PAPERCUT", "%s %s" % (word(r.get("papercut"), 24), say))
            out.facts.setdefault("papercut_news", []).append({"papercut": r.get("papercut"), "state": r.get("state")})
    _seen(rows)

VERBS = [
    {"name": "papercut", "usage": USAGE, "flags": {"--idea": False, "--body-file": True, "--dry-run": False}, "run": send,
     "summary": "tell the OpenGoat team, privately, what was wrong or confusing; %s. og prints what it sends first (--dry-run sends nothing); og papercut list shows what became of each. Also og bug, og feedback, og issue." % SCOPE,
     "refusals": ["bad-args", "rate", "too-long", "held-by-screen"]},
]
