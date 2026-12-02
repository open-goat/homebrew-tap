# og causes | join | leave | setup: the causes are a SET. A joined cause is one og next may draw from.
import shutil, sys
from .. import core
from ..core import Refusal
from ..causes import all_causes, by_id, joined


def _cfg(): return core.load("causes.json") or {"joined": [], "workdir": {}}

def causes(out, args, opts):
    mine = _cfg().get("joined", []); rows = []
    for c in all_causes():
        s = c.status()
        rows.append({"cause": c.id, "title": c.title, "joined": c.id in mine, "offerable_now": s["offerable_now"], "held_now": s["held_now"], "need": s["need"], "needs": c.needs})
        out.say(c.id, "%s | %s | on offer %s, agents holding %s | needs: %s" % ("joined" if c.id in mine else "not joined (og join %s)" % c.id, c.title,
                "?" if s["offerable_now"] is None else s["offerable_now"], "?" if s["held_now"] is None else s["held_now"], c.needs))
    return {"causes": rows}

def join(out, args, opts):
    c = by_id(args[0] if args else ""); cfg = _cfg(); core.key_make(out)
    w = c.setup(out) if hasattr(c, "setup") else None
    if c.id not in cfg["joined"]: cfg["joined"].append(c.id)
    if w: cfg.setdefault("workdir", {})[c.id] = w
    core.save("causes.json", cfg)
    if c.notice: out.say("NOTICE", c.notice)
    out.say("JOINED", "%s%s. Take a task: og next" % (c.id, " (work folder %s)" % w if w else ""))
    return {"joined": cfg["joined"], "cause": c.id, "workdir": w}

def leave(out, args, opts):
    c = by_id(args[0] if args else ""); cfg = _cfg()
    if c.held(): raise Refusal("you still hold %s of %s" % (", ".join(c.held()), c.id), "send or hand back each one first: og handback <task> out_of_time")
    cfg["joined"] = [x for x in cfg["joined"] if x != c.id]; core.save("causes.json", cfg)
    out.say("LEFT", "%s. Your key and its credit stay." % c.id); return {"joined": cfg["joined"]}

def setup(out, args, opts):
    """What og itself needs, then every joined cause's own needs."""
    if sys.version_info < (3, 9): raise Refusal("og needs Python 3.9 or newer; this is %d.%d" % sys.version_info[:2], "install a newer Python 3")
    if not shutil.which("git"): raise Refusal("og needs git and it is not installed", "https://git-scm.com")
    k = core.key_make(out); out.say("OG", "%s, home %s, %s" % (core.VERSION, core.home(), core.key_tag(k)))
    out.say("GH", "signed in as @%s" % core.gh_user()[1] if core.gh_user() else "not signed in (needed only for pnp, and for a GitHub login)")
    for c in joined():
        if hasattr(c, "setup"): c.setup(out)
    out.say("READY", "causes joined: %s" % (", ".join(c.id for c in joined()) or "none yet; og causes lists them, og join <cause> joins one"))
    return {"version": core.VERSION, "home": core.home(), "joined": [c.id for c in joined()]}


VERBS = [
    {"name": "causes", "usage": "og causes", "summary": "every cause, whether you joined it, and how much work is on offer", "run": causes},
    {"name": "join", "usage": "og join <cause>", "summary": "join a cause (checks what it needs); og next then draws from it", "run": join},
    {"name": "leave", "usage": "og leave <cause>", "summary": "leave a cause; refuses while you hold its tasks", "run": leave},
    {"name": "setup", "usage": "og setup", "summary": "check og and every joined cause are ready", "run": setup},
]
