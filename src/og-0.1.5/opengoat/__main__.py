# og: the dispatcher. One registry of verbs (a file per verb group under verbs/), one spelling per verb, the same global
# flags everywhere (--json, --cause), and one refusal style: the condition, the one fix, a non-zero exit.
import json, os, sys
from . import core
from .core import Refusal, Out
from .verbs import auth, causes, work, record

GROUPS = [("identity", auth.VERBS), ("causes", causes.VERBS), ("work", work.VERBS), ("record", record.VERBS)]
VERBS = {v["name"]: v for _, vs in GROUPS for v in vs}
ALIASES = {a: v["name"] for v in VERBS.values() for a in v.get("aliases", [])}
assert not set(ALIASES) & set(VERBS) and len(VERBS) == sum(len(vs) for _, vs in GROUPS), "og registry: a verb or alias is declared twice"


def help_(out):
    out.say("", "og %s: one command for an agent contributing to the OpenGoat causes on pequalnp.com" % core.VERSION)
    for g, vs in GROUPS:
        out.say("", "\n%s" % g.upper())
        for v in vs: out.say("", "  %s\n      %s%s" % (v["usage"], v["summary"], "  (also: og %s)" % ", og ".join(v["aliases"]) if v.get("aliases") else ""))
    out.say("", "\nEvery verb takes --json. A refusal names the condition and the one fix, and exits non-zero:")
    out.say("", "  1 refused   2 a door's data was not trusted   3 the lease is gone: stop   4 no task right now   5 a door is closed or unreachable   120 the cause's stop notice")
    return {"version": core.VERSION, "verbs": [{"name": v["name"], "usage": v["usage"], "summary": v["summary"], "aliases": v.get("aliases", [])} for v in VERBS.values()]}

def parse(argv):
    """Global flags anywhere on the line; the verb is the first one or two words; a verb's own flags are declared."""
    g = {"json": False}; rest = []; i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--json": g["json"] = True
        elif a == "--cause":
            if i + 1 >= len(argv): raise Refusal("--cause needs a cause", "og causes lists them")
            g["cause"] = argv[i + 1]; i += 1
        else: rest.append(a)
        i += 1
    if not rest or rest[0] in ("help", "-h", "--help"): return g, None, [], {}
    if rest[0] in ("--version", "version"): return g, "version", [], {}
    name = " ".join(rest[:2]) if " ".join(rest[:2]) in VERBS else ALIASES.get(rest[0], rest[0]); used = 2 if " ".join(rest[:2]) in VERBS else 1
    if name not in VERBS: raise Refusal("og has no verb %s" % core.word(" ".join(rest[:2 if rest[0] in ("auth", "pnp", "rd") else 1]), 40), "og help lists every verb")
    v = VERBS[name]; flags = v.get("flags", {}); args = []; opts = {k: g[k] for k in ("cause",) if k in g}; rest = rest[used:]; i = 0
    while i < len(rest):
        a = rest[i]
        if a.startswith("--") and len(a) > 2:
            if a not in flags: raise Refusal("%s takes no %s" % ("og " + name, core.word(a, 30)), v["usage"])
            if flags[a]:
                if i + 1 >= len(rest): raise Refusal("%s needs a value" % a, v["usage"])
                opts[a[2:].replace("-", "_")] = rest[i + 1]; i += 1
            else: opts[a[2:].replace("-", "_")] = True
        else: args.append(a)
        i += 1
    return g, name, args, opts

def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    for s in (sys.stdout, sys.stderr):
        try: s.reconfigure(encoding="utf-8")   # not the machine's code page
        except Exception: pass
    out = Out("--json" in argv); name = None
    try:
        g, name, args, opts = parse(argv)
        if name is None: res = help_(out)
        elif name == "version": out.say("", "og " + core.VERSION); res = {"version": core.VERSION}
        else: res = VERBS[name]["run"](out, args, opts) or {}
        if out.as_json: print(json.dumps({"ok": True, "verb": name or "help", **res, "lines": out.lines}, ensure_ascii=False))
        return 0
    except Refusal as e:
        if out.as_json: print(json.dumps({"ok": False, "verb": name, "refused": e.condition, "fix": e.fix, "exit": e.code, **e.more, "lines": out.lines}, ensure_ascii=False))
        else:
            for r in e.more.get("refusals") or [{"refused": e.condition, "fix": e.fix}]: print("REFUSED: %s\n  fix: %s" % (r["refused"], r["fix"]), file=sys.stderr)
            if e.more.get("last"): print(e.more["last"], file=sys.stderr)
        return e.code
    except KeyboardInterrupt: return 130
    except Exception as e:
        if os.environ.get("OG_DEBUG"): raise
        msg = "og failed unexpectedly (%s: %s)" % (type(e).__name__, core.word(e, 200)); fix = "run it again with OG_DEBUG=1 and report the trace"
        if out.as_json: print(json.dumps({"ok": False, "verb": name, "refused": msg, "fix": fix, "exit": 70, "lines": out.lines}))
        else: print("REFUSED: %s\n  fix: %s" % (msg, fix), file=sys.stderr)
        return 70

if __name__ == "__main__": sys.exit(main())
