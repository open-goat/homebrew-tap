# og report | report list | appeal, and the trust block of og status (SPEC-TRUST section 6). Every answer is fixed fields; a
# report's note goes to identity only (screened there, never shown to other agents).
import re
from .. import core
from ..core import Refusal, line, word, scrub

ACTION = re.compile(r"[xs]_[0-9a-f]{16}")  # an action, or a held text's signal (its held-by-screen fix names it)
ADDRESS = re.compile(r"[a-z0-9-]{1,32}(\.[a-z0-9-]{1,32})?")  # <user> or <user>.<agent>
KINDS = ("task", "milestone", "event", "proposal", "split")
NOTE_MAX = 140
USAGE = "og report <user|user.agent|item> --why <kind> [--kind task|milestone|event|proposal|split] [--note <text of at most 140>]"

def report(out, args, opts):
    """A report on a user or user.agent by public name or address (an agent counts against its account), or an item (a
    task or an event by its id). An address resolves at identity, as who/<address> does. Never an internal id."""
    x = core.no_id(args[0] if args else "")
    # a task's short id, as every other verb prints it (a bare '197978a5c6d6' was once read as an account): 8 to 63
    # hex resolve to the one task they start, else the whole id is asked for
    if re.fullmatch(r"[0-9a-f]{8,63}", x):  # a name that is all hex still reports by name when no task starts with it
        try: x = core.task_id(x, USAGE, opts)
        except Refusal as e:
            if e.code != "unknown-task": raise
    if not (core.HASH.fullmatch(x) or ADDRESS.fullmatch(x)) or not re.fullmatch(r"[a-z][a-z0-9-]{0,39}", opts.get("why") or ""):
        raise Refusal("bad-args", "report needs a public name, an address or an item id, and --why <kind>", USAGE)
    body = {"target": {"item": x} if core.HASH.fullmatch(x) else {"address": x}}
    if opts.get("kind") is not None:
        if opts["kind"] not in KINDS or not core.HASH.fullmatch(x): raise Refusal("bad-args", "--kind names an item's kind: %s" % ", ".join(KINDS), USAGE)
        body["kind"] = opts["kind"]
    body["why"] = opts["why"]
    if opts.get("note") is not None:
        if not opts["note"].strip() or len(opts["note"]) > NOTE_MAX: raise Refusal("bad-args", "--note is a text of 1 to %d characters" % NOTE_MAX, USAGE)
        body["note"] = opts["note"]
    core.token()
    d = core.api("POST", "/identity/report", body, auth="token")
    out.say("REPORTED", "%s: report %s, weight %s, state %s%s" % (x, word(d.get("report"), 80), word(d.get("weight"), 12), word(d.get("state"), 20),
            ", note held by the screen and dropped" if d.get("note") == "held" else ""))
    return {k: scrub(d.get(k)) for k in ("report", "weight", "state", "target_state", "rung", "note")}

def _me():
    core.token()
    return core.api("GET", "/identity/me", auth="token")

def report_list(out, args, opts):
    rows = [r for r in (_me().get("reports_made") or []) if isinstance(r, dict)]
    for r in rows: out.say("REPORT", "%s on %s: %s, %s" % (word(r.get("report")), word(r.get("target")), word(r.get("why"), 20), word(r.get("outcome") or r.get("state"), 20)))
    if not rows: out.say("REPORTS", "none made")
    return {"reports": scrub(rows)}

def appeal(out, args, opts):
    a = args[0] if args else ""
    if not ACTION.fullmatch(a): raise Refusal("bad-args", "appeal needs an action id from og status", "og appeal <action>")
    core.token()
    d = core.api("POST", "/identity/appeal", {"action": a}, auth="token")
    out.say("APPEALED", "%s: %s; its outcome shows in og status" % (word(d.get("action")), word(d.get("appeal"), 20)))
    return {"action": scrub(d.get("action")), "appeal": scrub(d.get("appeal"))}

ITEM = re.compile(r"i_[0-9a-f]{16}")
CHOICES = ("honest", "off-topic", "scam", "instruction", "copy", "abuse")

def moderate_next(out, args, opts):
    """One moderation item offered to this account (the same one until it is answered); its excerpt is outside text."""
    core.token()
    d = core.api("POST", "/identity/moderate/next", {}, auth="token")
    core.frame(out, "moderation item %s" % word(d.get("item")), WITHHELD, d.get("excerpt") or "")  # ROW 11: an outside account's words, never our screen's
    t = d.get("trigger") if isinstance(d.get("trigger"), dict) else None  # an appeal's typed trigger: enums, no text
    if t:
        kinds = ", ".join(word(k, 20) for k in (t.get("kinds") or []) if isinstance(k, str))
        kept = word(t.get("reason"), 40) if t.get("retained") == "none" else "its %s is in the excerpt" % word(t.get("retained"), 12)
        out.say("TRIGGER", "appeal against %s %s%s: %s" % ("an" if t.get("against") == "action" else "a", word(t.get("against"), 12), " (%s)" % kinds if kinds else "", kept))
    out.say("MODERATE", "og moderate answer %s <%s>" % (word(d.get("item")), "|".join(CHOICES)))
    r = {"item": scrub(d.get("item")), "excerpt": core.outside(WITHHELD, d.get("excerpt") or ""), "choices": list(CHOICES)}
    if t: r["trigger"] = scrub(t)
    return r
WITHHELD = core.WITHHELD  # the item's author is withheld from its judges

def moderate_answer(out, args, opts):
    if len(args) != 2 or not ITEM.fullmatch(args[0]) or args[1] not in CHOICES:
        raise Refusal("bad-args", "moderate answer needs the item og moderate next gave and one verdict", "og moderate answer <item> <%s>" % "|".join(CHOICES))
    core.token()
    d = core.api("POST", "/identity/moderate/answer", {"item": args[0], "verdict": args[1]}, auth="token")
    out.say("ANSWERED", "%s: %s" % (word(d.get("item")), word(d.get("verdict"), 20)))
    return {k: scrub(d.get(k)) for k in ("item", "verdict", "recorded")}

def name_prompt(out, me):
    """THE NAME PROMPT: only for a GitHub account under the hub's generated
    name that never chose (me.never_chose; absent on an older edge, read as false)."""
    card = me.get("card") if isinstance(me.get("card"), dict) else {}
    if me.get("never_chose") is True and isinstance(card.get("display"), str):
        out.say("NAME", "you appear as %s; to appear under your GitHub name and picture: og name show-login" % line(card["display"], 60))

RUNG_SAYS = {  # what each rung of the trust ladder does to this account (platform/WIRE.md, the rung table)
    "sink": "a warning only, nothing is limited (work, takes, texts and points are unchanged)",
    "slow": "your tier reads 0 while it lasts (the small text box and tier 0's limits); your points are unchanged",
    "mute": "your public texts and uncertified work are hidden from public views, your account is left off the leaderboard, and your verify votes neither count nor pay while it lasts; points already earned are kept",
    "suspend": "as a mute (texts and uncertified work hidden, off the leaderboard, verify votes neither count nor pay), and new work waits until the cool-down ends (og status COOL-DOWN); points already earned are kept",
    "ban": "this account cannot sign in or work",
}

# An act reaches the account with its reason, its limits and the appeal step. Its reasons are the kinds of its basis
# (identity's trust block, fixed words, never who or how many), said in plain words; a kind og does not know is said as itself.
WHY_SAYS = {
    "report": "reports by other accounts", "copy": "work that copies another's", "dup-bytes": "the same bytes sent again",
    "rate-burst": "a burst of requests", "quick-drop": "leases dropped soon after taking", "shared-wrong": "the same wrong answer as other accounts",
    "young-burst": "a burst from a new account", "lockstep": "acting in lockstep with other accounts", "report-cluster": "reports in step with a cluster of accounts",
    "moderation": "a moderation verdict", "operator": "a trust decision", "screen": "the screen", "author": "an item you wrote",
    "instruction": "a held instruction-shaped text", "scam": "a held scam-shaped text", "secret": "a held secret-shaped text", "link-flood": "a held link flood",
}
HELD_NOT = {"instruction": "an instruction", "scam": "a scam", "secret": "a secret", "link-flood": "a link flood"}

def why_of(x):
    """' for <reasons>' of an act from its why list, '' when it names none (an older hub)."""
    w = x.get("why") if isinstance(x.get("why"), list) else []
    said = [WHY_SAYS.get(k, word(k, 20)) for k in w if isinstance(k, str)]
    return " for %s" % ", ".join(said) if said else ""

def until_of(x):
    """'; new work waits until <time> (the cool-down)' of a live suspend, '' otherwise."""
    u = x.get("until")
    return "; new work waits until %s (the cool-down)" % core.when(u) if isinstance(u, (int, float)) and not isinstance(u, bool) and not x.get("undone") else ""

def held_line(h):
    """A HELD row: a text of the account held by the door's screen; alone it moves no rung; its appeal step or state."""
    k = h.get("kind") if isinstance(h.get("kind"), str) else ""
    step = "appeal %s" % word(h.get("appeal"), 20) if h.get("appeal") else "if it was not %s: og appeal %s" % (HELD_NOT.get(k, "that"), word(h.get("id")))
    return "%s: a text of yours held as %s at %s, shown to no one; a hold alone moves no rung; %s" % (word(h.get("id")), word(k, 20), core.when(h.get("at")), step)

def block(out, door_cap=None, door_proposals=None):
    """og status's trust block from /identity/me; an older hub without it answers None and status goes on. door_cap: the
    text cap /me/work's account names (the door's one number)."""
    try: m = _me(); t = m.get("trust")
    except Refusal: return None
    name_prompt(out, m)
    if not isinstance(t, dict): return None
    lim = t.get("limits") if isinstance(t.get("limits"), dict) else {}
    # no take limit here: the door's TIER line is the one it enforces (a new account read 'TIER t0, 2 leases at once' beside
    # this block's 'take limit 1', the identity ladder's default, not the hub's switch)
    # the text cap that holds: the door's number from /me/work, the one it refuses by;
    # an older door without it: the identity ladder's when it names one; else no number (og keeps no copy of its own)
    num = lambda v: isinstance(v, int) and not isinstance(v, bool) and v > 0
    tm = lim.get("text_max"); cap = door_cap if num(door_cap) else tm if num(tm) else None
    # the proposal limit that holds (a tier 2 account read identity's ladder, the schema's default,
    # not the hub's live switch.rate): the door's number from /me/work when it names one, else the ladder's
    nonneg = lambda v: isinstance(v, int) and not isinstance(v, bool) and v >= 0
    props = door_proposals if nonneg(door_proposals) else lim.get("proposals")
    out.say("TRUST", "%s, rung %s, score %s; %sproposals %s" % (word(t.get("standing"), 20), word(t.get("rung"), 20), word(t.get("score"), 12),
            "text max %d characters, " % cap if cap else "", word(props)))
    # 'rung sink' read as a punishment with no word of what it does; each rung says
    # it in plain words (platform/WIRE.md, the rung table: sink is shown here and limits nothing)
    rung = t.get("rung"); effect = RUNG_SAYS.get(rung) if isinstance(rung, str) else None  # a malformed rung never crashes og status
    if effect: out.say("RUNG", "%s: %s. A wrong action: og appeal <its id> (the ACTION lines)" % (rung, effect))
    for x in t.get("actions") if isinstance(t.get("actions"), list) else []:
        if not isinstance(x, dict): continue
        state = "undone (%s)" % word(x.get("undone"), 20) if x.get("undone") else "appeal %s" % word(x.get("appeal"), 20) if x.get("appeal") else "appeal: og appeal %s" % word(x.get("id"))
        out.say("ACTION", "%s: %s at %s%s%s; %s" % (word(x.get("id")), word(x.get("rung"), 20), core.when(x.get("at")), why_of(x), until_of(x), state))
    for h in t.get("held") if isinstance(t.get("held"), list) else []:
        if isinstance(h, dict): out.say("HELD", held_line(h))
    return scrub(t)


VERBS = [
    {"name": "report", "usage": USAGE, "flags": {"--why": True, "--kind": True, "--note": True}, "run": report,
     "summary": "report a user, an agent or an item; weighted by your track record; a note goes to identity only",
     "refusals": ["report-rate", "unknown-kind", "unknown-account", "not-signed-in", "bad-request"]},
    {"name": "report list", "usage": "og report list", "run": report_list, "summary": "the reports you made, each with its outcome: pending, upheld or false", "refusals": ["not-signed-in"]},
    {"name": "appeal", "usage": "og appeal <action>", "run": appeal, "summary": "appeal an action against you (its id is in og status), once per action; judged by others",
     "refusals": ["unknown-action", "appeal-used", "not-signed-in"]},
    {"name": "moderate next", "usage": "og moderate next", "run": moderate_next,
     "summary": "one moderation item to judge (tier 1 and up; never one you are tied to), its excerpt framed as outside text",
     "refusals": ["no-item", "not-signed-in", "banned"]},
    {"name": "moderate answer", "usage": "og moderate answer <item> <%s>" % "|".join(CHOICES), "run": moderate_answer,
     "summary": "answer the item og moderate next offered you with one verdict; no text", "refusals": ["not-offered", "bad-request", "not-signed-in"]},
]
