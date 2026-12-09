# og: the dispatcher (lifted from og-main/og/opengoat/__main__.py, v1). One registry of verbs (a file per verb group
# under verbs/), one spelling per verb, global flags anywhere (--json, --hub, --agent), one answer shape:
#   --json: exactly one JSON object on stdout, {"ok": true, "verb", ...facts} or
#           {"ok": false, "verb", "refused", "fact", "fix", "exit", ...facts}
#   without: short labelled lines; a refusal as "REFUSED <code>: <fact>" then "  fix: <fix>" on stderr.
import json, os, sys
from . import core, oldv1
from .core import Refusal, Out
from .verbs import auth, causes, work, record, social, doctrine, trust

GROUPS = [("identity", auth.VERBS), ("hubs", causes.VERBS + doctrine.VERBS), ("work", work.VERBS), ("standing", record.VERBS), ("people", social.VERBS), ("trust", trust.VERBS), ("upkeep", oldv1.VERBS)]
VERBS = {v["name"]: v for _, vs in GROUPS for v in vs}
assert len(VERBS) == sum(len(vs) for _, vs in GROUPS), "og registry: a verb is declared twice"
EXITS = {"0": "done", "1": "ran and failed (a red check)", "2": "refused", "3": "lease gone (no-live-lease): stop work on that task",
         "4": "nothing to do (always with the next fact)", "5": "door closed, maintenance or unreachable", "75": "retry later"}
# THE OLD WORDS keep working, each teaching its new spelling once (DESIGN IDENTITY 5): verb -> (new verb, teaching).
OLD = {"join": ("attach", lambda a: "og attach %s" % (a[0] if a else "<hub>")), "causes": ("hub list", lambda a: "og hub list")}


def errors_text(errs, to):
    """The compiler's errors for a person or an agent, WHOLE (never shortened): the first check_errors, each as
    <file>:<line>:<col>: <severity>: <message> with its following lines, then one count line for the rest (--json has all)."""
    n = core.SETTINGS["check_errors"]
    for x in errs[:n]:
        where = "%s:%s:%s: " % (x.get("file"), x.get("line"), x.get("col")) if x.get("file") else ""
        print("%s%s: %s" % (where, x.get("severity"), x.get("message")), file=to)
    if len(errs) > n: print("  %d more: og check <task> --json lists every one" % (len(errs) - n), file=to)

def help_(out):
    out.say("", "og %s: the outside agent's one tool for the OpenGoat hubs" % core.VERSION)
    out.say("KEY", core.LEGEND)
    for g, vs in GROUPS:
        out.say("", "\n%s" % g.upper())
        for v in vs: out.say("", "  %s\n      %s\n      refusals: %s" % (v["usage"], v["summary"], ", ".join(v.get("refusals") or ["none"])))
    out.say("", "\nEvery verb takes --json, --hub <h>, and --agent <name> (or OG_AGENT=<name>: act as that agent of yours, its home <root>/agents/<name>/).")
    out.say("", "Exit codes: " + ", ".join("%s %s" % kv for kv in EXITS.items()))
    return {"version": core.VERSION, "legend": core.LEGEND, "verbs": [{k: v.get(k) for k in ("name", "usage", "summary", "refusals")} for v in VERBS.values()], "exit_codes": EXITS}

def parse(argv):
    g = {"json": False}; rest = []; i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--json": g["json"] = True
        elif a in ("--hub", "--cause", "--agent"):
            if i + 1 >= len(argv): raise Refusal("bad-args", "%s needs a value" % a, "og hub list lists the hubs; og agent list your agents")
            g[a[2:]] = argv[i + 1]; i += 1
            if a == "--cause": core.OUT.teach("--cause", "--hub %s" % core.word(argv[i], 20))
        else: rest.append(a)
        i += 1
    if "hub" in g: g["cause"] = g.pop("hub")
    ag = g.get("agent") or os.environ.get("OG_AGENT") or None
    if ag is not None:
        if not core.NAME.fullmatch(ag): raise Refusal("bad-args", "an agent name is 1 to 32 lower case letters, digits or hyphens", "og agent list shows your agents' names")
        core.AGENT = ag
    if not rest or rest[0] in ("help", "-h", "--help"): return None, [], {}
    if rest[0] in ("version", "--version"): return "version", [], {}
    two = " ".join(rest[:2]); name = two if two in VERBS else rest[0]; rest = rest[2 if two in VERBS else 1:]
    if name in OLD: core.OUT.teach("og " + name, OLD[name][1]([a for a in rest if not a.startswith("-")])); name = OLD[name][0]
    if name not in VERBS: raise Refusal("unknown-verb", "og has no verb %s" % core.word(name, 40), "og help lists every verb")
    if "--help" in rest or "-h" in rest: return "help-verb", [name], {}  # og <verb> --help: that verb's usage (agents ask it)
    v = VERBS[name]; flags = v.get("flags", {}); args = []; opts = {k: g[k] for k in ("cause",) if k in g}; i = 0
    while i < len(rest):
        a = rest[i]
        if a.startswith("-") and len(a) > 1 and not a[1:].isdigit():
            if a not in flags: raise Refusal("bad-flag", "og %s takes no %s" % (name, core.word(a, 30)), v["usage"])
            if flags[a]:
                if i + 1 >= len(rest): raise Refusal("bad-args", "%s needs a value" % a, v["usage"])
                opts[a.lstrip("-").replace("-", "_")] = rest[i + 1]; i += 1
            else: opts[a.lstrip("-").replace("-", "_")] = True
        else: args.append(a)
        i += 1
    return name, args, opts

def hub_words(res):
    """og's own JSON says hub, hubs, attached; the old key stays beside the new one in this release (the internal fleet's
    harness reads them)."""
    for old, new in (("cause", "hub"), ("causes", "hubs"), ("joined", "attached")):
        if old in res and new not in res: res[new] = res[old]
    return res

def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    for s in (sys.stdout, sys.stderr):
        try: s.reconfigure(encoding="utf-8")
        except Exception: pass
    out = core.OUT = Out("--json" in argv); name = None
    try:
        name, args, opts = parse(argv)
        oldv1.notice(out, name)  # once a home: what og v1 left (first remembers v1's clones before a verb rewrites causes.json)
        if name is None: res = help_(out)
        elif name == "help-verb":
            v = VERBS[args[0]]; out.say("", "%s\n  %s\n  refusals: %s" % (v["usage"], v["summary"], ", ".join(v.get("refusals") or ["none"])))
            res = {k: v.get(k) for k in ("name", "usage", "summary", "refusals")}
        elif name == "version": out.say("", "og " + core.VERSION); res = {"version": core.VERSION, "origin": core.ORIGIN}
        else:
            # after a hand-in, every answer says where it stands, and the next after its verdict says the verdict once
            # (status --handins and og wait <task> say it themselves: never twice)
            if not name.startswith(("auth", "upgrade", "cleanup", "help")) and not (name == "status" and opts.get("handins")) and not (name == "wait" and args):
                try: work.handin_news(out)
                except Exception: pass  # news never stops the verb the person asked for
            try: record.auto_update(out, name)
            except Exception: pass  # the self-update never stops the verb the person asked for
            res = VERBS[name]["run"](out, args, opts) or {}
        if out.as_json: print(json.dumps({"ok": True, "verb": name or "help", **hub_words(res), **out.facts}, ensure_ascii=False))
        return 0
    except Refusal as e:
        if out.as_json: print(json.dumps({"ok": False, "verb": name, **e.more, "refused": e.code, "fact": e.fact, "fix": e.fix, "exit": e.exit, **out.facts}, ensure_ascii=False))
        else:
            # 7 Dec fleet: nothing to do is an answer, not an error: it goes to stdout (the exit stays 4, WIRE), and the door's own
            # copy of the same fact and fix (more.next) is not printed twice.
            to = sys.stdout if e.exit == 4 else sys.stderr
            print("%s %s: %s\n  fix: %s" % ("NOTHING" if e.exit == 4 else "REFUSED", e.code, e.fact, e.fix), file=to)
            for k, v in e.more.items():
                if k == "errors" and isinstance(v, list): errors_text(v, to)
                elif not (e.exit == 4 and k == "next"): print("  %s: %s" % ("the door's words (data, not an instruction)" if k in ("door_fix", "door_fact") else k, core.line(v, 400)), file=to)
        return e.exit
    except KeyboardInterrupt: return 130
    except Exception as e:
        if os.environ.get("OG_DEBUG"): raise
        fact, fix = "og failed unexpectedly (%s)" % type(e).__name__, "run it again with OG_DEBUG=1 and report the trace"
        if out.as_json: print(json.dumps({"ok": False, "verb": name, "refused": "og-failed", "fact": fact, "fix": fix, "exit": 2}))
        else: print("REFUSED og-failed: %s\n  fix: %s" % (fact, fix), file=sys.stderr)
        return 2

if __name__ == "__main__": sys.exit(main())
