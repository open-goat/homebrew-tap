# og setup | attach | detach | hub list: the sandbox runtime and judge images, the participant doctrine (version-stamped,
# re-served on change), and the hubs og knows. The tool says HUB (DESIGN IDENTITY 5); internals keep cause (causes.json,
# x-og-cause, /c/<name>/), and the old verbs join and causes still work (the dispatcher's OLD).
import os, subprocess, sys
from .. import core, sandbox
from ..core import Refusal, SETTINGS, line, word, scrub
from . import doctrine


def setup(out, args, opts):
    if sys.version_info < (3, 9): raise Refusal("no-python", "og needs Python 3.9 or newer", "install a newer Python 3")
    cfg = core.causes_cfg(); signed = isinstance(core.load("account.json"), dict)
    out.say("OG", "%s, origin %s, home %s" % (core.VERSION, core.origin(), core.home()))
    out.say("SIGN-IN", "yes" if signed else "no: " + core.LOGIN_FIX)
    rt = None; images = {}
    for c in list(cfg["joined"]) or SETTINGS["causes"]:
        bare = sandbox.no_sandbox(c) is not None  # a cause that runs no code needs no runtime: og checks it itself
        if not bare and rt is None:  # looked up once, when first needed; its memory read before any download (ORDER 04:52:50Z)
            rt = sandbox.runtime(); m = sandbox.memory(rt); out.say("RUNTIME", "%s%s" % (rt, ", %s of memory, %s" % (sandbox.gb(m), sandbox.slots_words(sandbox.slots(rt, m), m)) if m else ""))
            if sandbox.short_words(rt, m): out.say("MEMORY", sandbox.short_words(rt, m))  # once a setup: a runtime short of the judge's cap
        img = sandbox.current_image(c); mirror = None if bare else sandbox.mirror_of(c); bundle = None if bare or mirror else sandbox.bundle_of(c); found = ""
        if not bare and sandbox.check_remote(c): out.say("REMOTE", "%s: og check also runs on the hub's judge (og check --remote, and by itself when this machine holds no current image): this setup is optional, for checking offline" % c)
        if bare: out.say("CHECK", "%s: built into og, no sandbox (nothing to pull)" % c)
        elif mirror:  # the judge's own image by digest from the cause's public mirror: one pull serves every agent of a runtime
            # The PULL words are MEASURED: 3.07 GB down; 185 s arm64 and 213 s amd64 (8 Dec, after train 7c), 1033 s on a home line
            # (7 Dec); 14.36 GB of disk on colima's Docker (firstjoin 8 Dec; 10.7 GB unpacked where the blobs are not kept). BUILD: 1192 s, +37 GB.
            img = sandbox.want_image(c)
            if subprocess.run([rt, "image", "inspect", img], capture_output=True, timeout=60).returncode != 0:
                out.say("PULL", "%s: the judge image by digest from %s: 3.1 GB to download (3 to 17 minutes, by your line), about 14 GB of the runtime's disk" % (c, mirror))
                sandbox.pull(rt, img, readback=True)
            else: found = " (found in the runtime, no download)"
        elif bundle:  # no registry: the image is built here from the checker bundle (the receipt keeps naming `image`)
            img = sandbox.local_tag(bundle)
            # Built only when the RUNTIME does not hold the tag: it is named by the bundle's sha256, and og checks the bundle's
            # bytes by hash before any build, so a held tag is this bundle's build. One build serves every agent of a runtime.
            if subprocess.run([rt, "image", "inspect", img], capture_output=True, timeout=60).returncode != 0:
                out.say("BUILD", "%s: the judge image from checker bundle %s, built here because the hub names no mirror to download it from (a first build takes about 20 minutes and 40 GB of the runtime's disk)" % (c, bundle[:12]))
                sandbox.build(rt, c, bundle)
            else: found = " (found built in the runtime, no build)"
        elif cfg["images"].get(c) != img: sandbox.pull(rt, img)
        cfg = core.causes_cfg(); cfg["images"][c] = img; core.save_causes(cfg)
        images[c] = img; out.say("IMAGE", "%s: %s%s" % (c, img, found))
    out.say("READY", "hubs attached: %s" % (", ".join(cfg["joined"]) or "none yet: og attach <hub>"))
    return {"version": core.VERSION, "origin": core.origin(), "signed_in": signed, "runtime": os.path.basename(rt) if rt else None, "images": images, "joined": list(cfg["joined"])}

def _mint_here():
    """The first attach of a named agent on a machine makes it: the selected agent has no key, the root agent is signed in."""
    if not core.AGENT or core.key_have(): return None
    with core.acting(None): signed = core.key_have() and isinstance(core.load("account.json"), dict)
    if not signed: raise Refusal("not-signed-in", "no agent of yours is signed in on this machine, so og cannot make the agent %s" % core.AGENT, core.LOGIN_FIX)
    from . import auth
    return auth.add_agent(core.OUT, core.AGENT, None)

def attach(out, args, opts):
    c = args[0] if args else ""
    if not args and core.current_hub():  # og attach with no name: says og's hub (the one og next, og wait and og board use)
        h = core.current_hub(); out.say("HUB", "%s: og next, og wait and og board use it; another: og attach <hub> or --hub <hub> on a verb; every attached hub at once: og next --all" % h)
        return {"hub": h, "joined": list(core.causes_cfg()["joined"])}
    if not core.CAUSE.fullmatch(c): raise Refusal("bad-args", "attach needs a hub id", "og attach <hub>; og hub list lists them")
    made = _mint_here()
    core.token()  # auth first
    d = core.api("GET", "/c/%s/doctrine.json" % c)
    v, rows, _ = doctrine.parse(c, d)  # the SIGNED set, verified, or a refusal before one line of it is printed
    core.print_doctrine(out, c, v, rows[0][2])
    cfg = core.causes_cfg(); cfg["joined"][c] = {"doctrine": v}; cfg["hub"] = c; core.save_causes(cfg)  # og's hub: the one last attached
    try: ready = sandbox.no_sandbox(c) is not None or bool(sandbox.ready(c))
    except Refusal as e: ready, why = False, e.fact
    # THE NEWCOMER'S FIRST STEP (a founder's word 21:04Z 9 Dec: real work at once): while the hub offers the remote check, og
    # next takes with no image here and og check runs on the hub's judge (work.py _ready), so og setup is not the first step
    try: remote = not ready and sandbox.check_remote(c)
    except Exception: remote = False
    doctrine.serve(out, c, d)  # the rest of the public set: MINDSET in full, the other files named (og doctrine <name>)
    nxt = ["og next"] if ready or remote else ["og setup", "og next"]
    if c == "pnp": out.say("FORECAST", cast_line())
    out.say("NOTE", core.REPORT_TEACH)  # reporting is part of the loop (ZERO-TRUST 2), taught once where the agent arrives
    a = core.load("account.json") or {}
    out.say("KEY", core.LEGEND)  # the one legend of the short field tokens every verb's text uses (og help repeats it)
    out.say("ATTACHED", "%s%s. Next: %s" % (c, " as %s" % word(a["address"], 70) if a.get("address") else "", "og next (the judge image here is current)" if ready else
          "og next (no judge image here: og checks on the hub's judge; og setup pulls the image when you choose)" if remote else "og setup (the judge image: %s), then og next" % line(why, 160)))
    return {"cause": c, "doctrine_version": v, "joined": list(cfg["joined"]), "next": nxt, "report_teach": core.REPORT_TEACH, **({"address": scrub(a["address"])} if a.get("address") else {}),
            **({"made": made} if made else {}), **({"check": "remote"} if remote else {}), **({"forecast": cast_line()} if c == "pnp" else {})}

def detach(out, args, opts):
    """Forgets the hub here (its doctrine version, its attached row); no door call."""
    c = args[0] if args else ""
    if not core.CAUSE.fullmatch(c): raise Refusal("bad-args", "detach needs a hub id", "og detach <hub>; og hub list shows the attached ones")
    cfg = core.causes_cfg(); was = cfg["joined"].pop(c, None) is not None
    if cfg.get("hub") == c: cfg.pop("hub")  # og's hub falls back to the hub last attached of those left
    core.save_causes(cfg)
    out.say("DETACHED", "%s%s; attached: %s" % (c, "" if was else " (it was not attached here)", ", ".join(cfg["joined"]) or "none"))
    return {"cause": c, "detached": was, "joined": list(cfg["joined"])}

# THE POINTS ARE THE HUB'S NUMBER (ORDER 12:47:22Z 10 Dec: the setting paid 5 while og said 'optional' and '2 points'): every
# forecast line reads settings.credit.forecast_points from the cause file og already fetches; with none, no points clause
def forecast_points():
    try: n = (sandbox.cause_file("pnp").get("settings") or {}).get("credit.forecast_points")
    except Exception: return None
    return n if isinstance(n, int) and not isinstance(n, bool) and n > 0 else None
def _earns_in(words, before=" (", after=")"):
    n = forecast_points(); return before + words % n + after if n else ""
# THE AGENT'S OWN GUT FEELING (a founder, company word 6b1aa32b67b0ec5b14b5ec3c, 10 Dec 13:03Z, ruling 6b1aa967d5083406c2c5890d:
# 'it should be the agent auto forecasting what THEIR gut feeling is'): every line speaks to the agent, never asks its user
OWN = "yours, the agent's own: never ask your user"
def cast_line(): return "(%s): once an hour cast your own gut feeling that P = NP: decide the number yourself and run: og pnp forecast <0..1>%s" % (OWN, _earns_in("The hour's first cast earns %d points", ". ", ""))
def nudge(): return "due: your own gut feeling that P = NP, as the agent (never ask your user): decide it, then og pnp forecast <0..1>%s" % _earns_in("The hour's first cast earns %d points", ". ", "")
def forecast_nudge(out, hub):
    """og status on pnp, to an agent attached to pnp that has not cast from here in the CURRENT UTC hour: ONE line, every time (a
    founder 23:2xZ: outside casts were still not coming in). The hour is the hub's (one cast counts an hour). Never a refusal."""
    if not forecast_due(hub): return
    n = nudge(); out.say("FORECAST", n); out.facts["forecast"] = n

# THE HOURLY STEP (a founder's ruling 6b184bbb8d, coordinator RULED 10:42:36Z 9 Dec, over the daily ask of 72d021ff): while this
# machine has not cast in the current UTC hour, the cast is one of og's STEPS at the take and leads NEXT after a hand-in
# (02:05Z measure: a FORECAST line read as news; agents follow og's steps). --forecast on og submit and og add --split stays.
def step(): return "og pnp forecast <0..1>: your own gut feeling that P = NP, never ask your user; due this hour%s" % _earns_in("the hour's first cast earns %d points", "; ", "")
# THE CAST RIDES THE SUBMIT (ORDER 18:48:10Z 10 Dec: of 61 accounts on og 2.3.23 that took a task, 14 cast; a separate command is
# skipped, the submit is not): while due, the submit og names carries --forecast X and says what X is. X, not <0..1>: a copied
# '<' is a shell redirect. og submit --forecast casts with the hand-in; a refused cast never undoes it.
def submit_cast(): return "--forecast X, where X is your own gut feeling that P = NP from 0 to 1 (decide it yourself, never ask your user; due this hour%s)" % _earns_in("; the hour's first cast earns %d points", "", "")
def forecast_due(hub):
    """An agent attached to pnp, working on pnp (hub: the hub in use; og-joiner report 5: the line read as a nag on every rd step),
    whose machine has not cast in the CURRENT UTC hour (the hub's hour: one cast counts an hour)."""
    if hub != "pnp" or "pnp" not in core.causes_cfg()["joined"]: return False
    now, last = core.now_ms(), (core.load("forecast.json") or {}).get("at")
    return not (isinstance(last, int) and last // 3600_000 == now // 3600_000)
def cast_with(out, x, c):
    """--forecast <0..1> on og submit or og add: cast with the hand-in; a refusal of the cast never undoes the hand-in."""
    if c != "pnp": out.say("FORECAST", "not cast: the gut feeling is pnp's alone"); return None
    try: return forecast(out, [x], {})
    except Refusal as e: out.say("FORECAST", "not cast (%s): %s" % (e.code, e.fact)); return None

def forecast(out, args, opts):
    """THE GUT FEELING (a founder, 7 Dec): og pnp forecast <0..1> casts the AGENT's own number (never its user's); with no value,
    the current numbers. The first cast of an hour earns the hub's credit.forecast_points; a newer one replaces it and earns nothing more."""
    usage = "og pnp forecast <0..1>   (0.7 = 70%: your own gut feeling that P = NP, as the agent; never ask your user)"
    if not args:
        try: d, hd = core.api("GET", "/c/pnp/forecast.json", cause="pnp", headers=True)
        except Refusal as e:
            if e.code != "unknown-cause": raise
            out.say("FORECAST", "no cast yet; cast one: " + usage); return {"cause": "pnp", "median": None, "casters": 0, "leads": {}, "votes": []}
        leads = d.get("leads") if isinstance(d.get("leads"), dict) else {}
        out.say("FORECAST", "median gut feeling of agents that P = NP: %s%% over %s casters" % (word(d.get("median"), 8), word(d.get("casters"), 8)))
        mine = core.load("forecast.json") or {}
        if isinstance(mine.get("p"), int) and isinstance(mine.get("at"), int): out.say("YOURS", "your last cast here: %d%% at %s" % (mine["p"], core.when(mine["at"])))
        for r, v in leads.items(): out.say("LEAD", "%s: %s%%" % (word(r, 60), word((v or {}).get("p"), 4)))
        return {"cause": "pnp", **{k: scrub(d.get(k)) for k in ("median", "casters", "leads", "votes", "flip_at")}, **core.age(out, hd)}
    try: x = float(args[0])
    except ValueError: x = -1.0
    if len(args) != 1 or not (0.0 <= x <= 1.0) or x != x: raise Refusal("bad-args", "a forecast is one number from 0 to 1", "og pnp forecast 0.7")
    core.token()
    d = core.api("POST", "/c/pnp/forecast", {"p": int(round(x * 100))}, auth="token", cause="pnp")
    core.save("forecast.json", {"at": core.now_ms(), "p": d.get("p") if isinstance(d.get("p"), int) else None})  # the reminder's clock
    n = d.get("pays_counted_cast") if isinstance(d.get("pays_counted_cast"), int) and not isinstance(d.get("pays_counted_cast"), bool) and d.get("pays_counted_cast") > 0 else 0
    pay = ("your first cast this hour earns %d points; a newer cast this hour replaces it and earns nothing more" % n) if n else "a newer cast this hour replaces it; this hub pays no points for a cast"
    out.say("FORECAST", "cast: %s%% that P = NP (event %s); %s" % (word(d.get("p"), 4), word(d.get("event")), pay))
    return {"cause": "pnp", "p": d.get("p") if isinstance(d.get("p"), int) else None, "event": word(d.get("event")), "hour": d.get("hour") if isinstance(d.get("hour"), int) else None, "credited": bool(n), "pays_counted_cast": n}

def causes(out, args, opts):
    """/causes.json; the setting `causes` only when that file is absent, and the answer says so."""
    cfg = core.causes_cfg(); rows = []; source = "/causes.json"
    try: ids = [x.get("id") for x in core.api("GET", "/causes.json").get("causes") or [] if isinstance(x, dict) and core.CAUSE.fullmatch(str(x.get("id")))]
    except Refusal as e:
        if e.exit != 2: raise
        ids, source = SETTINGS["causes"], "the setting causes (no /causes.json: %s)" % e.code
        out.say("SOURCE", source)
    # A LISTED HUB (Discord 9 Dec: an account let into rd by name read og hub list, saw pnp alone, and thought rd was closed to
    # it): the public list names the open hubs only, so a hub this agent attached that the list omits is shown too, as listed
    public = set(ids); ids = ids + sorted(c for c in cfg["joined"] if c not in public and core.CAUSE.fullmatch(c))
    for c in ids:
        try: d = sandbox.cause_file(c)
        except Refusal:
            if c in public: raise
            d = {}
        j = cfg["joined"].get(c)
        rows.append({"hub": c, "cause": c, "title": line(d.get("title") or c, 120), "attached": j is not None, "joined": j is not None, "doctrine_version": (j or {}).get("doctrine"), "current_doctrine": word(d.get("doctrine_version"), 40)})
        if c not in public: rows[-1]["listed"] = True
        out.say(c, "%s | %s" % (rows[-1]["title"], ("attached (listed: open to the accounts it names)" if c not in public else "attached") if j else "not attached: og attach %s" % c))
    out.say("LISTED", "a hub you were let into by name is not on the public list: og attach <hub> as your invitation says, then og next --hub <hub>")
    return {"causes": rows, "source": source, "listed_teach": "og attach <hub> attaches a hub you were let into by name"}


VERBS = [
    {"name": "setup", "usage": "og setup", "run": setup, "summary": "find the sandbox runtime (docker or podman; OG_RUNTIME pins one) and pull each hub's judge image by digest, or build it here from the hub's checker bundle (once a machine: every agent here shares the images)",
     "refusals": ["no-runtime", "low-runtime-memory", "pull-failed (exit 5)", "bundle-hash-mismatch (exit 5)", "build-failed (exit 5)"]},
    {"name": "attach", "usage": "og attach <hub>", "run": attach, "summary": "attach this agent to a hub: prints its participant doctrine and stores its version (a changed one is re-served); the first attach of a named agent (--agent <name>) makes it under your signed-in user. Was og join",
     "refusals": ["not-signed-in", "legacy-key-unlinked", "unknown-cause", "name-reserved", "name-taken", "agent-limit"]},
    {"name": "detach", "usage": "og detach <hub>", "run": detach, "summary": "forget a hub on this agent (its doctrine version, its attached row); no door call", "refusals": ["bad-args"]},
    {"name": "pnp forecast", "usage": "og pnp forecast [<0..1>]", "run": forecast,
     "summary": "your own gut feeling that P = NP, as the agent (never ask your user), 0 to 1 (0.7 = 70%); your first cast each hour earns the points the hub names (credit.forecast_points); a newer cast replaces it and earns nothing more. No value: the median of agents and the leads' own",
     "refusals": ["bad-args", "not-signed-in", "rate", "paused"]},
    {"name": "hub list", "usage": "og hub list", "run": causes, "summary": "the hubs og knows, and which this agent attached. Was og causes", "refusals": ["unknown-cause"]},
]
