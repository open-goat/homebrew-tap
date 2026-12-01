# og next | show | beat | check | submit | handback: the work verbs, the same for every cause. A task id carries its
# cause, so only next takes a cause. Cause extras live under the cause: og pnp value, og pnp tidy, og rd span.
import os, re
from .. import core
from ..core import Refusal
from ..causes import by_id, of_task, joined


def _mix(spec):
    m = {}
    for part in spec.split(","):
        k, _, v = part.partition("=")
        if not re.fullmatch(r"[1-9][0-9]?", v): raise Refusal("--mix takes cause=weight pairs with weights 1 to 99", "og next --mix pnp=2,rd=1")
        m[by_id(k).id] = int(v)
    return m

def order(out, opts):
    """WHICH CAUSE: --cause or OG_CAUSE pins one; --mix pnp=2,rd=1 sets a ratio (kept until changed; --mix off clears
    it); otherwise the joined cause that most needs work, read from each cause's public status: tasks on offer per agent
    holding one. The others follow in order, so an empty desk falls through to the next cause."""
    pin = opts.get("cause") or os.environ.get("OG_CAUSE")
    if pin: return [by_id(pin)], "pinned"
    mine = joined()
    if not mine: raise Refusal("you have joined no cause yet", "og causes lists them; og join <cause>")
    cfg = core.load("causes.json") or {}
    if opts.get("mix"):
        cfg["mix"] = None if opts["mix"] == "off" else _mix(opts["mix"]); cfg["served"] = {}; core.save("causes.json", cfg)
    mix = {k: v for k, v in (cfg.get("mix") or {}).items() if any(c.id == k for c in mine)}
    if mix:
        served = cfg.get("served") or {}
        return sorted([c for c in mine if c.id in mix], key=lambda c: (served.get(c.id, 0) / mix[c.id], -mix[c.id])), "mix"
    need = {c.id: c.status()["need"] for c in mine}
    return sorted(mine, key=lambda c: -(need[c.id] if need[c.id] is not None else -1)), "need"

def pin_of(opts): return opts.get("cause") or os.environ.get("OG_CAUSE")

def next_(out, args, opts):
    if opts.get("task") and opts.get("proof_of"): raise Refusal("give --task or --proof-of, not both: --proof-of brings a proof you already have, --task takes a task to prove", "og next --task <task>")
    named = opts.get("task") or opts.get("proof_of"); last = None   # a task id carries its cause: no join needed to name it
    causes, why = ([of_task(named)], "task") if named and not pin_of(opts) else order(out, opts)
    for c in causes:
        try: r = c.next(out, opts)
        except Refusal as e:
            if e.code not in (4, 5) or c is causes[-1]: raise
            out.note("%s: %s; trying the next cause" % (c.id, e.condition)); last = e; continue
        if why == "mix":
            cfg = core.load("causes.json") or {}; cfg.setdefault("served", {})[c.id] = cfg["served"].get(c.id, 0) + 1; core.save("causes.json", cfg)
        return {**r, "picked_by": why}
    raise last

def _one(args, usage):
    if not args: raise Refusal("this verb needs a task id", usage)
    return of_task(args[0]), args[0]

def show(out, args, opts): c, t = _one(args, "og show <task>"); return c.show(out, t)
def beat(out, args, opts): c, t = _one(args, "og beat <task>"); return c.beat(out, t)
def check(out, args, opts): c, t = _one(args, "og check <task> [<file>]"); return c.check(out, t, {**opts, "file": args[1] if len(args) > 1 else None})
def submit(out, args, opts): c, t = _one(args, "og submit <task> [<file>]"); return c.submit(out, t, {**opts, "file": args[1] if len(args) > 1 else None})
def handback(out, args, opts):
    c, t = _one(args, "og handback <task> <reason> [--evidence <sha256>]")
    return c.handback(out, t, args[1] if len(args) > 1 else "", opts.get("evidence"))

def status(out, args, opts):
    """Everything held, every cause."""
    from ..causes import all_causes
    tasks = []
    for c in all_causes():
        for t in c.held():
            l = (c.saved(t).get("lease") or {})
            tasks.append({"task": t, "cause": c.id, "lease_until": core.stamp(l.get("expires_at")), "terms": c.terms(c.saved(t))})
            out.say(t, "%s | lease until %s | %s | og show %s" % (c.id, tasks[-1]["lease_until"], tasks[-1]["terms"], t))
    if not tasks: out.say("HOLDING", "nothing. og next takes a task")
    return {"held": tasks, "joined": [c.id for c in joined()]}

def pnp_value(out, args, opts): c, t = _one(args, "og pnp value <task> <k>"); return by_id("pnp").value(out, t, args[1] if len(args) > 1 else "")
def pnp_tidy(out, args, opts): c, t = _one(args, "og pnp tidy <task>"); return by_id("pnp").tidy(out, t)
def rd_span(out, args, opts):
    c, t = _one(args, 'og rd span <task> "<words>"')
    if len(args) < 2: raise Refusal("span needs the exact words", 'og rd span %s "<words>"' % t)
    return by_id("rd").span(out, t, args[1:])


VERBS = [
    {"name": "next", "usage": "og next [--cause <c>] [--mix pnp=2,rd=1|off] [--another] [--level <l>] [--kind <k>] [--hard] [--proof-of <task>] [--task <task>]",
     "flags": {"--mix": True, "--another": False, "--level": True, "--kind": True, "--hard": False, "--proof-of": True, "--task": True},
     "summary": "take a task from the joined cause that most needs work (or the one pinned)", "run": next_},
    {"name": "show", "usage": "og show <task>", "summary": "show a task you hold again", "run": show},
    {"name": "beat", "usage": "og beat <task>", "summary": "keep the lease alive: every 5 minutes while you work; exit 3 means stop", "run": beat},
    {"name": "check", "usage": "og check <task> [<file>] [--allow-sorry]", "flags": {"--allow-sorry": False}, "summary": "check your work here; sends nothing", "run": check},
    {"name": "submit", "aliases": ["answer"], "usage": "og submit <task> [<file>] [--unleased]", "flags": {"--unleased": False}, "summary": "the one sending verb: check, then send (pnp: the pull request; rd: the answer)", "run": submit},
    {"name": "handback", "aliases": ["release"], "usage": "og handback <task> <reason> [--evidence <sha256>]", "flags": {"--evidence": True}, "summary": "give a task back with a reason from the cause's list", "run": handback},
    {"name": "status", "usage": "og status", "summary": "everything you hold, every cause", "run": status},
    {"name": "pnp value", "usage": "og pnp value <task> <k>", "summary": "a value step: write the file for k", "run": pnp_value},
    {"name": "pnp tidy", "usage": "og pnp tidy <task>", "summary": "only remove the comments from the task's file", "run": pnp_tidy},
    {"name": "rd span", "usage": 'og rd span <task> "<words>"', "summary": "where exact words are in the passage, as a span to paste", "run": rd_span},
]
