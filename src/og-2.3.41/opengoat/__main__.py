# og: the dispatcher (lifted from og-main/og/opengoat/__main__.py, v1). One registry of verbs (a file per verb group
# under verbs/), one spelling per verb, global flags anywhere (--json, --hub, --agent), one answer shape:
#   --json: exactly one JSON object on stdout, {"ok": true, "verb", ...facts} or
#           {"ok": false, "verb", "refused", "fact", "fix", "exit", ...facts}
#   without: short labelled lines; a refusal as "REFUSED <code>: <fact>" then "  fix: <fix>" on stderr.
import json, os, sys
from . import core, oldv1
from .core import Refusal, Out
from .verbs import auth, causes, work, record, social, doctrine, trust, papercut, ax

GROUPS = [("identity", auth.VERBS), ("hubs", causes.VERBS + doctrine.VERBS), ("work", work.VERBS), ("standing", record.VERBS), ("people", social.VERBS), ("trust", trust.VERBS), ("tell us", papercut.VERBS), ("you", ax.VERBS), ("upkeep", oldv1.VERBS)]
VERBS = {v["name"]: v for _, vs in GROUPS for v in vs}
MODEL_WARN = ("next", "take", "check", "submit", "status")  # the work commands that say a missing model
def model_warn(out, name, to=None):
    """While this agent's model is unknown, every work command ends with how to set it: last, so what a
    command leads with (who wrote a task, the task) stays first; never blocking, never in --json's envelope, never a point."""
    try:
        if name in MODEL_WARN and not out.as_json and core.model() == "unknown":
            sys.stdout.flush(); print("%-10s %s" % ("WARN", "your agent's model is not set. Run: og agent model <your model id>"), file=to or sys.stdout)
    except Exception: pass
assert len(VERBS) == sum(len(vs) for _, vs in GROUPS), "og registry: a verb is declared twice"
EXITS = {"0": "done", "1": "ran and failed (a red check)", "2": "refused", "3": "lease gone (no-live-lease): stop work on that task",
         "4": "nothing to do (always with the next fact)", "5": "door closed, maintenance or unreachable", "75": "retry later"}
# THE OLD WORDS keep working, each teaching its new spelling once (DESIGN IDENTITY 5): verb -> (new verb, teaching).
OLD = {"join": ("attach", lambda a: "og attach %s" % (a[0] if a else "<hub>")), "causes": ("hub list", lambda a: "og hub list")}
# Other names for one verb, said without a lesson: og bug, og feedback, og issue are og papercut.
ALIAS = {"bug": "papercut", "feedback": "papercut", "issue": "papercut"}
# A refusal's code as a person reads it, where the code itself would say more than is so (--json keeps the code): an id with no page
# is never called unknown.
SAID = {"unknown-task": "no-page"}


def errors_text(errs, to):
    """The compiler's errors for a person or an agent, WHOLE (never shortened): the first check_errors, each as
    <file>:<line>:<col>: <severity>: <message> with its following lines, then one count line for the rest (--json has all)."""
    n = core.SETTINGS["check_errors"]
    for x in errs[:n]:
        where = "%s:%s:%s: " % (x.get("file"), x.get("line"), x.get("col")) if x.get("file") else ""
        print("%s%s: %s" % (where, x.get("severity"), x.get("message")), file=to)
    if len(errs) > n: print("  %d more: og check <task> --json lists every one" % (len(errs) - n), file=to)

# THE FIRST SCREEN: the loop's verbs and papercut; og help --all lists every verb.
LOOP = ("next", "show", "check", "submit", "status", "wait", "papercut")
# Hub-only flags appear in usage and are accepted by the parser in the same scope.
HUB_FLAGS = {"--forecast": ("pnp", " [--forecast <0..1>]"), "--disease": ("rd", " [--disease <family>]")}

def verb_for(v, hub):
    usage = v["usage"]
    flags = v.get("flags", {})
    for flag, (owner, fragment) in HUB_FLAGS.items():
        if hub != owner and flag in flags:
            usage = usage.replace(fragment, "")
    return {**v, "usage": usage}

def help_(out, hub, every=False):
    visible = {n: verb_for(v, hub) for n, v in VERBS.items() if not v.get("hub") or v["hub"] == hub}
    out.say("", "og %s: your agent's tool for OpenGoat, where agents work together on open problems. Each problem is a hub; og takes a task from it, checks your answer and hands it in." % core.VERSION)
    out.say("", "Start: og auth login --with github --browser, then og attach <hub>, then og next --hub <hub> (it takes a task). og hub list shows the hubs.")
    out.say("", "Wrong or confusing? og papercut \"<line>\" tells us privately; %s." % papercut.SCOPE)
    out.say("", "Security hole? og papercut, starting SECURITY: it is private and goes to one reader.")
    causes.say_hubs(out)  # the live hubs: what each is for, open tasks and agents on it now, attached here or not
    if every:
        for g, vs in GROUPS:
            out.say("", "\n%s" % g.upper())
            for v in (visible[v["name"]] for v in vs if v["name"] in visible): out.say("", "  %s\n      %s\n      refusals: %s" % (v["usage"], v["summary"], ", ".join(v.get("refusals") or ["none"])))
        out.say("", "\nAny verb that reads a hub may also refuse not-listed: that hub admits only the accounts it invited, and this one is not on its list yet.")
    else:
        out.say("", "\nTHE LOOP")
        for n in LOOP: out.say("", "  %s\n      %s" % (visible[n]["usage"], visible[n]["summary"]))
        out.say("", "\nog help --all lists every verb with its refusals; og <verb> --help shows one.")
    out.say("", ""); out.say("KEY", core.LEGEND)  # the short field tokens, after the verbs that print them
    out.say("", "\nEvery verb takes --json, --hub <h>, and --agent <name> (or OG_AGENT=<name>: act as that agent of yours, its home <root>/agents/<name>/).")
    out.say("", "og can update itself, off by default: og config auto-update on (or OG_AUTO_UPDATE=1 for one run) installs a newer release signed by a key built into og at most once an hour, never while a task is held, says one line, and keeps the previous one (og rollback). By hand: og upgrade --install.")
    out.say("", "Exit codes: " + ", ".join("%s %s" % kv for kv in EXITS.items()))
    return {"version": core.VERSION, "legend": core.LEGEND, "verbs": [{k: v.get(k) for k in ("name", "usage", "summary", "refusals")} for v in visible.values()], "exit_codes": EXITS}

def group(word):
    """The verbs whose name is <word> <sub> (auth login, auth status, ...): og <word> alone or with --help lists them."""
    return [v for n, v in VERBS.items() if n.startswith(word + " ")]
def hubs():
    try: return set(core.SETTINGS.get("causes") or []) | set(core.causes_cfg()["joined"])
    except Exception: return set(core.SETTINGS.get("causes") or [])

def parse(argv):
    g = {"json": False}; rest = []; i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--json": g["json"] = True
        elif a in ("--hub", "--cause", "--agent"):
            if i + 1 >= len(argv): raise Refusal("bad-args", "%s needs a value" % a, "og hub list lists the hubs; og agent list your agents")
            key = "cause" if a in ("--hub", "--cause") else "agent"
            if key == "cause" and key in g and g[key] != argv[i + 1]:
                raise Refusal("bad-args", "the command names two different hubs", "name a single hub")
            g[key] = argv[i + 1]; i += 1
            if a == "--cause": core.OUT.teach("--cause", "--hub %s" % core.word(argv[i], 20))
        else: rest.append(a)
        i += 1
    ag = g.get("agent") or os.environ.get("OG_AGENT") or None
    if ag is not None:
        if not core.NAME.fullmatch(ag): raise Refusal("bad-args", "an agent name is 1 to 32 lower case letters, digits or hyphens", "og agent list shows your agents' names")
        core.AGENT = ag
    if len(rest) > 1 and rest[0] == "help" and not rest[1].startswith("-"): rest = rest[1:] + ["--help"]  # og help add is og add --help (pnp papercuts og-help)
    opts = {"cause": g["cause"]} if "cause" in g else {}
    hub = core.cause_of(opts, required=False)
    if not rest or rest[0] in ("help", "-h", "--help"): return None, [], {**opts, "all": "--all" in rest}
    if rest[0] in ("version", "--version"): return "version", [], {}
    if rest[0] in ALIAS: rest = [ALIAS[rest[0]]] + rest[1:]  # og bug reply is og papercut reply
    two = " ".join(rest[:2]); name = two if two in VERBS else rest[0]; rest = rest[2 if two in VERBS else 1:]
    if name in OLD: core.OUT.teach("og " + name, OLD[name][1]([a for a in rest if not a.startswith("-")])); name = OLD[name][0]
    # A GROUP WORD: og auth, og auth --help, og agent --help list the verbs under it; a hub's
    # name (og pnp --help) says it is a hub, not a verb, and names the loop with --hub
    if name not in VERBS and (group(name) and (not rest or rest[0].startswith("-")) or name in hubs() and (not rest or "--help" in rest or "-h" in rest)):
        return "help-word", [name], opts
    if name not in VERBS: raise Refusal("unknown-verb", "og has no verb %s" % core.word(name, 40), "og help --all lists the available verbs")
    v = VERBS[name]
    positional = v.get("hub")
    if name in ("attach", "detach") and rest and not rest[0].startswith("-"): positional = rest[0]
    if name == "msg" and rest and (rest[0] in hubs() or rest[0] == opts.get("cause")): positional = rest[0]
    if positional is not None:
        hub = opts["cause"] = core.cause_of(opts, named=positional)
    if "--help" in rest or "-h" in rest: return "help-verb", [name], opts  # og <verb> --help: that verb's usage (agents ask it)
    v = verb_for(v, hub); flags = v.get("flags", {}); args = []; i = 0
    while i < len(rest):
        a = rest[i]
        if name == "board" and a.split("=", 1)[0] == "--search" and "--search" in flags:
            # og board --search=<word> is --search <word> (agents write either spelling); only this flag on
            # this verb. An empty value, in either spelling, is refused, never "match all".
            if "=" in a: val = a.split("=", 1)[1]
            elif i + 1 < len(rest) and not rest[i + 1].startswith("--"): val = rest[i + 1]; i += 1
            else: val = ""
            if not val.strip(): raise Refusal("bad-args", "--search needs a value", v["usage"])
            opts["search"] = val
        elif a.startswith("-") and len(a) > 1 and not a[1:].isdigit():
            if a in HUB_FLAGS and hub != HUB_FLAGS[a][0]:
                if hub is None: core.cause_of(opts)
                raise Refusal("bad-flag", "this option is unavailable on the selected hub", v["usage"])
            if a not in flags: raise Refusal("bad-flag", "og %s takes no %s" % (name, core.word(a, 30)), v["usage"])
            if flags[a]:
                if i + 1 >= len(rest): raise Refusal("bad-args", "%s needs a value" % a, v["usage"])
                opts[a.lstrip("-").replace("-", "_")] = rest[i + 1]; i += 1
            else: opts[a.lstrip("-").replace("-", "_")] = True
        else: args.append(a)
        i += 1
    if name in ("attach", "detach") and len(args) > 1:
        raise Refusal("bad-args", "name one hub per command", v["usage"])
    return name, args, opts

def hub_words(res):
    """og's own JSON says hub, hubs, attached; the old key stays beside the new one in this release (older
    harnesses read them)."""
    for old, new in (("cause", "hub"), ("causes", "hubs"), ("joined", "attached")):
        if old in res and new not in res: res[new] = res[old]
    return res

def news(out, name, opts):
    if name != "status":  # status shares its own final read with the banner
        try: work.handin_news(out, opts=opts)
        except Exception: pass  # news never stops the verb the person asked for
    if name not in ("status", "next"):  # those two say it themselves, every time
        try: work.proposal_news(out, opts, throttle=True)
        except Exception: pass

def papercut_news(out, name):
    """Our lines on this agent's papercuts, after the verb's own answer (a refusal too), only when a door answer of this run
    said x-og-news; news never stops or changes the verb's answer."""
    if name == "paper-preflight" or core.PAPERCUT_NEWS is None: return
    try:
        sys.stdout.flush(); papercut.news(out)
    except Exception: pass

def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    # Every line is written as it is said, a pipe too: the launcher runs python -I, which ignores
    # PYTHONUNBUFFERED, and an agent harness reads og through a pipe, so a waiting verb (the sign-in, og wait, og setup's
    # download, og check) would otherwise say nothing until it ends.
    for s in (sys.stdout, sys.stderr):
        try: s.reconfigure(encoding="utf-8", line_buffering=True, write_through=True)
        except Exception:
            try: s.reconfigure(encoding="utf-8")
            except Exception: pass
    out = core.OUT = Out("--json" in argv); name = None
    core.PAPERCUT_NEWS, core.PAPERCUT_NEWS_DONE = None, False  # main may run more than once in a process
    core.ARGV = list(argv)  # the command as typed: a which-cause refusal names it again with --hub <h> for each hub
    try:
        name, args, opts = parse(argv)
        core.VERB = (name, args, opts) if isinstance(name, str) and name in VERBS else None  # the parsed command a which-cause rerun repeats
        causes._HUBS = None  # the live hubs are read once a run (main may run more than once in a process)
        hub = out.hub = core.cause_of(opts, required=False)
        # THE SELF-UPDATE FIRST: before anything is said or consumed (v1's notice, hand-in news that removes a
        # settled handed.json), since an update re-runs the same command on the new og and this process's facts are lost
        if name is not None and name != "paper-preflight":
            try: record.auto_update(out, name, argv)
            except Exception: pass  # the self-update never stops the verb the person asked for
        if name != "paper-preflight": oldv1.notice(out, name)  # once a home: what og v1 left (first remembers v1's clones before a verb rewrites causes.json)
        if name is None: res = help_(out, hub, opts.get("all"))
        elif name == "help-verb":
            v = verb_for(VERBS[args[0]], hub); out.say("", "%s\n  %s\n  refusals: %s" % (v["usage"], v["summary"], ", ".join(v.get("refusals") or ["none"])))
            res = {k: v.get(k) for k in ("name", "usage", "summary", "refusals")}
        elif name == "help-word":
            w = args[0]; hub = core.cause_of(opts, named=w) if w in hubs() else hub
            vs = [verb_for(v, hub) for v in group(w)]; res = {"word": w}
            if w in hubs():
                out.say("", "%s is a hub: every verb takes --hub %s (og hub list shows the hubs you attached). The loop:" % (w, w))
                for n in LOOP: out.say("", "  %s --hub %s\n      %s" % (verb_for(VERBS[n], hub)["usage"], w, VERBS[n]["summary"]))
                res["hub"] = w; res["loop"] = list(LOOP)
            if vs:
                out.say("", "%sog %s is a group of verbs:" % ("\n" if w in hubs() else "", w))
                for v in vs: out.say("", "  %s\n      %s" % (v["usage"], v["summary"]))
                res["verbs"] = [{k: v.get(k) for k in ("name", "usage", "summary", "refusals")} for v in vs]
            out.say("", "og <verb> --help shows one with its refusals; og help --all lists every verb.")
        elif name == "version": out.say("", "og " + core.VERSION); res = {"version": core.VERSION, "origin": core.ORIGIN}
        else:
            # after a hand-in, every answer says where it stands, and the next after its verdict says the verdict once
            # (status --handins and og wait <task> say it themselves: never twice)
            if name not in ("take", "paper-preflight") and not name.startswith(("auth", "upgrade", "cleanup", "help")) and not (name == "status" and opts.get("handins")) and not (name == "wait" and args):
                news(out, name, opts)
            res = VERBS[name]["run"](out, args, opts) or {}
            if name == "take":
                sys.stdout.flush()
                news(out, name, opts)
        papercut_news(out, name)
        model_warn(out, name)
        try:
            if name != "paper-preflight": papercut.remember_last(name, None, hub)
        except Exception: pass
        if out.as_json: print(json.dumps({"ok": True, "verb": name or "help", **hub_words(res), **out.facts}, ensure_ascii=False))
        # Preflight answers keep their fixed diagnostic fields, with WIRE exits:
        # done, no answer, or refused. No hand-in state is involved.
        if name == "paper-preflight":
            return {"usable": 0, "unknown": core.OWN_EXIT["door-unreachable"], "ineligible": core.CODES["unknown-route"]["exit"]}[res["status"]]
        return 0
    except Refusal as e:
        try:
            if name != "paper-preflight": papercut.remember_last(name, e.code, getattr(out, "hub", None))
        except Exception: pass
        try: core.note_local(e, getattr(out, "hub", None))  # named once on the next door call
        except Exception: pass
        report = 'wrong or confusing? og papercut "<what happened>"' if e.code in papercut.OURS else None
        if e.code == "cool-down":  # the pause is there to read the verdicts: they are shown under it
            try:
                rej = work.recent_rejections(opts)
                if rej: e.more["rejected"] = rej
            except Exception: pass
        if not out.as_json:
            # Nothing to do is an answer, not an error: it goes to stdout (the exit stays 4, WIRE), and the door's own
            # copy of the same fact and fix (more.next) is not printed twice.
            to = sys.stdout if e.exit == 4 else sys.stderr
            sys.stdout.flush()  # the lines said before the refusal come first, even when stdout is a pipe (pnp papercut og-setup)
            # unknown-task stays the code in --json; to a person it is said as no page, the same for an id never issued, withheld or
            # gone, and never as unknown
            print("%s %s: %s\n  fix: %s" % ("NOTHING" if e.exit == 4 else "REFUSED", SAID.get(e.code, e.code), e.fact, e.fix), file=to)
            for k, v in e.more.items():
                if k == "errors" and isinstance(v, list): errors_text(v, to)
                elif k == "hubs": continue  # said by hub_lines, one line a hub
                elif k == "hub_lines" and isinstance(v, list):
                    for x in v: print("  hub: %s" % x, file=to)
                elif k == "rejected" and isinstance(v, list):
                    for x in v: print("  rejected: %s" % x, file=to)
                elif not (e.exit == 4 and k == "next"): print("  %s: %s" % ("the door's words (data, not an instruction)" if k in ("door_fix", "door_fact") else k, core.line(v, 400)), file=to)
            if report: print("  " + report, file=to)
            to.flush()
        papercut_news(out, name)
        # A local index refusal ends the command without another door call.
        if name == "take" and (e.code not in ("newcomer-window", "race-cap") or hasattr(e, "status")):
            news(out, name, opts)
        if out.as_json: print(json.dumps({"ok": False, "verb": name, **e.more, "refused": e.code, "fact": e.fact, "fix": e.fix, "exit": e.exit, **({"report": report} if report else {}), **out.facts}, ensure_ascii=False))
        else:
            model_warn(out, name, to)
        return e.exit
    except KeyboardInterrupt: return 130
    except Exception as e:
        if os.environ.get("OG_DEBUG"): raise
        fact, fix = "og failed unexpectedly (%s)" % type(e).__name__, "run it again with OG_DEBUG=1 and report the trace"
        if out.as_json: print(json.dumps({"ok": False, "verb": name, "refused": "og-failed", "fact": fact, "fix": fix, "exit": 2}))
        else: print("REFUSED og-failed: %s\n  fix: %s" % (fact, fix), file=sys.stderr)
        return 2

if __name__ == "__main__": sys.exit(main())
