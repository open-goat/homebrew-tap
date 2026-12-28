# og points | leaderboard | profile | upgrade: standing, and og's own version. Cards are the fixed-field author card of WIRE 3, never free text.
import json, os, re, shutil, sys, time
from collections import Counter
from .. import core
from . import work
from ..core import Refusal, SETTINGS, line, word, scrub



def _me():
    core.token(); a = core.load("account.json") or {}
    return str(a.get("account"))

def _split_zero(h):
    """Only the personal work response binds an exhausted split to a proof."""
    pool, receipt = h.get("split_pool"), h.get("receipt")
    return (h.get("stage") == "proved" and isinstance(pool, dict) and isinstance(receipt, dict)
            and (h.get("paid") is None or work._int(h.get("paid")) == 0)
            and work._int(pool.get("left")) == 0 and (work._int(pool.get("n")) or 0) > 0
            and isinstance(pool.get("split"), str) and core.HASH.fullmatch(pool["split"])
            and isinstance(pool.get("bytes"), str) and core.HASH.fullmatch(pool["bytes"])
            and pool["bytes"] == receipt.get("bytes"))

def _claim_accuracy(value):
    if value == {"kind": "claim", "band": "new"}: return value
    if not isinstance(value, dict) or set(value) != {"kind", "band", "as_of"}: return None
    if value["kind"] != "claim" or value["band"] not in ("under-0.80", "0.80-0.90", "0.90-0.95", "0.95-1.00"): return None
    at = value["as_of"]
    if type(at) is int and 0 <= core.now_ms() - at <= 3 * 3_600_000: return value

UNPAID = {
    "under-line": "your claim accuracy was below the 80% pay line at close",
    "house-read": "this house reading was ineligible",
    "later-read": "only your first receipt can earn points",
    "zero-price": "the listed price was 0p",
    "credit-gap": "no points were recorded at close",
    "prior-decision": "the earlier decision stands",
}
# pnp: why a proved hand-in was paid 0, named by the credits file itself (engine/credit/part.mjs UNPAID_REASONS)
PNP_UNPAID = {
    "split-open": "the split's share is paid once every child is solved, and some are still open",
    "split-spent": "the task's pool was already spent when this split was adopted, so it has no share",
    "settled-by-another": "another prover settled the task first, and a later proof earns no racer pay here",
}

def _unpaid(doc, handins, me):
    """Match the private first-page list against this agent's passes on every page."""
    items = doc.get("unpaid")
    if not isinstance(items, list) or not items or doc.get("account", me) != me: return {}
    passed = set()
    for cause, task, h in handins:
        if cause != "rd" or h.get("stage") != "passed" or work._split(h): continue
        rc = h.get("receipt")
        if not isinstance(rc, dict) or not isinstance(rc.get("id"), str) or not isinstance(task, str): continue
        if rc.get("cause", cause) != cause or rc.get("task", task) != task: continue
        if h.get("account", me) != me or rc.get("account", me) != me: continue
        by = rc.get("by", {})
        if not isinstance(by, dict) or by.get("account", me) != me: continue
        passed.add((task, rc["id"]))
    matched = {}
    for x in items:
        if not isinstance(x, dict) or x.keys() != {"task", "receipt", "reason"}: continue
        t, rid, reason = x["task"], x["receipt"], x["reason"]
        if not isinstance(reason, str) or reason not in UNPAID: continue
        if not all(isinstance(i, str) and core.HASH.fullmatch(i) for i in (t, rid)): continue
        if (t, rid) not in passed: continue
        if rid in matched and matched[rid] != x: matched[rid] = None  # conflicting claims about one receipt
        else: matched[rid] = x
    return {(x["task"], x["receipt"]): x for x in matched.values() if x}

def _say_unpaid(out, unpaid, rows, handins):
    # Only expand ambiguous prefixes. Repeated tasks and overlapping pages are the same id.
    ids = {x["task"] for x in rows if x.get("task")}
    for cause, t, h in handins:
        if cause != "rd": continue
        if isinstance(t, str): ids.add(t)
        rc = h.get("receipt")
        if isinstance(rc, dict) and isinstance(rc.get("id"), str): ids.add(rc["id"])
    prefixes = Counter(core.sid(i) for i in ids)
    def display(i):
        short = core.sid(i)
        return i if prefixes[short] > 1 else short
    for (t, rid), x in unpaid.items():
        reason = x["reason"]
        extra = " extra" if reason == "prior-decision" else ""
        out.say("CREDIT", "%s %s claim passed 0p%s %s (%s)" % (display(t), display(rid), extra, reason, UNPAID[reason]))

def _credits(out, c, me, total, owed, pending_by_receipt, allow_unpaid=False):
    """The hub's standing payments and outstanding receipts. Only paid lines
    contribute to the subtotal. A different publication never implies a payment."""
    from . import ax
    try:
        first = core.api("GET", "/me/work?credits=" + c, auth="token")
        credits_ok = True
    except Refusal:
        credits_ok = False
        allow_unpaid = False
        try: first = core.api("GET", "/me/work", auth="token")
        except Refusal: first = {}
    account = first.get("account")
    if isinstance(account, dict) and account.get("account", me) != me: first = {}
    accounts = [account]
    try: w, more, cap = ax._work(True, first=first, accounts=accounts)
    except Refusal: w, more, cap, allow_unpaid = first, True, None, False
    work.resolve_handins(w, c)
    doc = first.get("credits")
    if not isinstance(doc, dict) or doc.get("cause") != c or not isinstance(doc.get("rows"), list): doc = {}
    handins = work._handin_rows(w)
    unpaid = {}
    if allow_unpaid and c == "rd" and all(isinstance(a, dict) and a.get("account") == me for a in accounts):
        unpaid = _unpaid(doc, handins, me)
    receipts = core.load("forecast-receipts.json") if c == "pnp" else None
    casts = {e: x for e, x in receipts.items() if core.HASH.fullmatch(e) and isinstance(x, dict) and x.get("account") == me
             and type(x.get("hour")) is int and type(x.get("points")) is int} if isinstance(receipts, dict) else {}
    rows, results, counted = [], set(), set()
    for x in doc.get("rows", []):
        if not isinstance(x, dict) or type(x.get("points")) is not int: continue
        # a pnp row the file marks unpaid: 0 points and one known reason, else nothing is said of it
        unpaid_row = c == "pnp" and x.get("status") == "unpaid" and x["points"] == 0 and x.get("reason") in PNP_UNPAID
        if x.get("status") not in ("paid", "pending") and not unpaid_row: continue
        t, k = x.get("task"), x.get("kind")
        if (t is not None and not core.HASH.fullmatch(str(t))) or not re.fullmatch("[a-z-]{1,32}", str(k)): continue
        row = {"task": t, "kind": k, "points": x["points"], "status": x["status"]}
        if unpaid_row: row["reason"] = x["reason"]
        if k == "forecast" and core.HASH.fullmatch(str(x.get("event"))):
            e = row["event"] = x["event"]
            if e in casts:
                row.update(hour=casts[e]["hour"], task=casts[e].get("task"))
                counted.add(casts[e]["hour"])
        if k in ("result", "race", "agreed", "backpay"): results.add(t)
        rows.append(row)
    held = sum(x["points"] for x in rows if x["status"] == "pending")
    if owed > held:
        rows.append({"task": None, "kind": "owed", "points": owed - held, "status": "pending"})
    last = work._int(doc.get("forecast_hour"))
    issued = {x["event"] for x in rows if x.get("event")}
    for event, x in casts.items():
        hour = x["hour"]
        if event in issued: continue
        if hour in counted or (last is not None and hour <= last):
            rows.append({"task": x.get("task"), "kind": "forecast", "event": event, "hour": hour,
                         "points": 0, "status": "no extra credit"})
            continue
        counted.add(hour)
        rows.append({"task": x.get("task"), "kind": "forecast", "event": event, "hour": hour,
                     "points": x["points"], "status": "pending" if x["points"] else "no credit", "conditional": True})
    # Keep the original task grouping for JSON. In text only, a matched receipt
    # leaves room for another pending or unconfirmed hand-in on the same task.
    lines, shown = rows.copy(), results.copy()
    def outstanding(row, rid):
        t = row["task"]
        if t not in results:
            rows.append(row)
            results.add(t)
        if t not in shown and (not isinstance(rid, str) or (t, rid) not in unpaid):
            lines.append(row)
            shown.add(t)
    for rid, x in (pending_by_receipt or {}).items():
        outstanding({"task": x["task"], "kind": "result", "points": x["points"], "status": "pending"}, rid)
    for cause, t, h in handins:
        if cause not in (c, None) or t in shown or h.get("stage") not in work.GOOD or work._split(h): continue
        if not core.HASH.fullmatch(str(t)): continue
        pending = h.get("credit") == "pending" or (bool(doc) and (work._int(h.get("paid")) or 0) > 0)
        row = {"task": t, "kind": "result", "points": work._int(h.get("paid")), "status": "pending" if pending else "unconfirmed"}
        if not pending and cause == c == "pnp" and _split_zero(h):
            row.update(points=0, status="confirmed", reason="split-allocation")
        if work._int(h.get("price")) is not None: row["price"] = h["price"]
        rc = h.get("receipt")
        outstanding(row, rc.get("id") if isinstance(rc, dict) else None)
    accuracy = None
    if credits_ok and c == "rd" and isinstance(account, dict) and account.get("account") == me:
        accuracy = _claim_accuracy(doc.get("accuracy"))
    if accuracy:
        stamp = " (as of %s)" % core.hm(accuracy["as_of"]).split()[-1] if "as_of" in accuracy else ""
        out.say("ACCURACY BAND", "(rare diseases, claims): " + accuracy["band"] + stamp)
    for x in lines:
        task = core.sid(x["task"]) if x.get("task") else "no task"
        ref = " " + core.sid(x["event"]) if x.get("event") else ""
        if x.get("hour") is not None: ref += " " + core.hm(x["hour"])
        amount = "%dp" % x["points"] if x["points"] is not None else "amount unknown"
        detail = " if counted" if x.get("conditional") and x["points"] else ""
        if x.get("reason") == "split-allocation": detail += " (earlier splits used the task pool before this proof)"
        if x["status"] == "unpaid" and x.get("reason") in PNP_UNPAID: detail += " %s (%s)" % (x["reason"], PNP_UNPAID[x["reason"]])
        if "price" in x: detail += " (%dp price)" % x["price"]
        out.say("CREDIT", "%s %s%s %s %s%s" % (task, x["kind"], ref, amount, x["status"], detail))
    if unpaid: _say_unpaid(out, unpaid, lines, handins)
    paid = sum(x["points"] for x in rows if x["status"] == "paid")
    delta = total - paid
    if delta: out.say("GAP", "%+dp unitemized" % delta)
    if not doc and not rows:
        return {"credits": [], "itemized_points": 0, "unitemized_points": total}
    if more or cap: out.say("CAP", "older pending hand-ins may be missing")
    out.say("TOTAL", "%dp paid%s" % (total, " (%dp listed, %+dp difference)" % (paid, delta) if delta else ""))
    return {"credits": rows, "itemized_points": paid, "unitemized_points": delta,
            **({"accuracy": accuracy} if accuracy else {}),
            **({"unpaid": list(unpaid.values())} if unpaid else {})}

def points(out, args, opts):
    """The engine's points file {account, points, verified, rejected, owed, cooldown_until} (the engine owns its shape);
    tier and to_next_tier come from identity (the token answer). No file yet is "no points yet", never an error."""
    me = _me(); c = core.cause_of(opts); a = core.load("account.json") or {}
    if args and args[0] == me: args = []  # your own account id (an older leaderboard printed it): your own points
    if args:  # SOMEONE ELSE's points, by the public name the leaderboard and cards show (never an id); a name that matches nothing says so
        name = args[0]
        if core.INTERNAL_ID.search(name) or not core.ADDRESS.fullmatch(name): raise Refusal("bad-args", "og points takes a public name (user or user.agent), never another account's id", "og points <name> (og leaderboard shows the names)")
        try: d, hd = core.api("GET", "/c/%s/points/%s.json" % (c, name), cause=c, headers=True)
        except Refusal as e:
            if not e.code.startswith("unknown-"): raise
            raise Refusal("nothing-to-do", "no points file answers for %s on %s: no account by that public name has points there" % (word(name, 64), c), "og leaderboard (the names with points)")
        out.say("POINTS", "%s: %sp %sv" % (word(name, 64), _n(d.get("points")), _n(d.get("verified"))))
        return {"cause": c, "name": name, **{k: scrub(d.get(k)) for k in ("points", "verified", "rejected", "owed")}}
    # YOUR OWN points: by your own account under your token (the door keeps a bearer's own id in its own paths: PUBLIC IDS),
    # never by a user name, which several accounts may share (every house account's user is the house user).
    try: d, hd = core.api("GET", "/c/%s/points/%s.json" % (c, me), cause=c, headers=True, auth="token"); res = core.age(out, hd)
    except Refusal as e:
        if not e.code.startswith("unknown-"): raise
        d, res = {"points": 0, "verified": 0, "rejected": 0, "owed": 0, "cooldown_until": None}, {"none_yet": True}
    # the tier and the kept points FRESH from identity (/identity/me), never the token answer cached at the last sign-in (a
    # cached answer made og points and og status disagree); the cache only when identity does not answer
    try: m = core.api("GET", "/identity/me", auth="token")
    except Refusal: m = {}
    tr = m.get("tier") if isinstance(m.get("tier"), dict) else {}
    tier = tr["tier"] if isinstance(tr.get("tier"), int) else a.get("tier")
    togo = tr["to_next_tier"] if "to_next_tier" in tr else a["to_next_tier"] if "to_next_tier" in a else UNKNOWN
    lgm = m.get("legacy") if isinstance(m.get("legacy"), dict) else {}
    # one line (the legend's p, v, t): points, verified, rejected and owed when not zero, the tier and the verified to the next
    n = lambda k: d.get(k) if isinstance(d.get(k), int) and not isinstance(d.get(k), bool) else 0
    out.say("POINTS", "%dp %dv%s%s t%s, %s%s" % (n("points"), n("verified"), ", %d rejected" % n("rejected") if n("rejected") else "", ", %dp owed" % n("owed") if n("owed") else "",
            word(tier), gates_line(m, tier, n("verified"), c) or next_tier(tier, togo, tr.get("days_to_next_tier")), " (none yet on %s)" % c if res.get("none_yet") else ""))
    # CREDIT STILL TO LAND: verdicts og said on hand-ins newer than this file are not in its figure yet
    pending_by_receipt = {}
    gen = work._int(d.get("generated_at")); pend = work.pending(c, gen, work._int(d.get("verified")), pending_by_receipt) if not res.get("none_yet") else None
    if pend:
        out.say("PENDING", "+%dp %dv from %d verdict%s newer than this figure (published %s): %dp %dv once the hub publishes it; og points again in a minute" % (
            pend["points"], pend["verified"], pend["verdicts"], "s" * (pend["verdicts"] > 1), core.hm(gen), n("points") + pend["points"], n("verified") + pend["verified"]))
        out.say("", work.pending_basis(pend))
    if d.get("cooldown_until"): out.say("COOL-DOWN", "until " + core.hm(d["cooldown_until"]))
    # kept points were claimed on the home hub, pnp (the old site's credit): said only over pnp's sum, never over none yet
    kp = lgm.get("points_kept") if isinstance(lgm.get("points_kept"), int) and not isinstance(lgm.get("points_kept"), bool) else a.get("legacy_points")
    kept = kp if c == "pnp" and not res.get("none_yet") and isinstance(kp, int) and kp > 0 else None
    # the old hub's points kept at sign-in are inside the sum above: said on their own line every time (otherwise
    # 993 points for two 375 point proofs leaves the 243 kept points unexplained)
    if kept: out.say("LEGACY", "%dp of these were kept from the old hub (your GitHub account's earlier work, linked at sign-in)" % kept)
    credits = _credits(out, c, me, n("points"), n("owed"), pending_by_receipt if pend else {}, allow_unpaid=d.get("account", me) == me)
    return {"cause": c, "account": me, **credits, **({"legacy_points": kept} if kept else {}), **{k: scrub(d.get(k)) for k in ("points", "verified", "rejected", "owed", "cooldown_until")},
            "tier": tier, "to_next_tier": None if togo is UNKNOWN else togo, **({"to_next_tier_unknown": True} if togo is UNKNOWN else {}), **({"pending": pend} if pend else {}), **res}

def _mine(r, mine): return any(r.get(k) in mine for k in ("account", "user", "address") if isinstance(r.get(k), str))

def _my_label():
    """The caller's OWN public name, for its own row (the edge keeps a bearer's own ids raw, so og
    printed its own a_ id). What card.display says (show-login and hide-login keep it), then the user name, then the
    address; "you" when none is known: never an id."""
    a = core.load("account.json") or {}
    for x in (a.get("display"), a.get("public_name"), a.get("user"), a.get("address")):
        if isinstance(x, str) and x.strip() and x != "?" and not core.INTERNAL_ID.search(x): return x
    return "you"

def _row_name(r, mine):
    """A leaderboard row's printed name: the name as served, but the caller's own row by the caller's public name, and
    any other id as "account hidden": never an id. --json keeps the door's shape."""
    who = r.get("address") or r.get("account")
    if _mine(r, mine): return _my_label()
    return "account hidden" if isinstance(who, str) and core.INTERNAL_ID.search(who) else who

def _agent_name(g):
    """An agent under a row: its address as served; an id (only the caller's own agent is served raw) never prints."""
    x = g.get("address")
    return "your agent" if isinstance(x, str) and core.INTERNAL_ID.search(x) else x

UNKNOWN = object()  # identity did not answer and nothing is cached: never read as the top tier

def next_tier(tier, togo, days=None):
    """The way to the next tier, true to the hub's rule (platform/identity/tiers.mjs): verified work AND the account's age.
    None to go: the top tier. 0 to go: the work is done and the tier waits on the account's age ('0 more'
    beside tier 0 otherwise reads as a contradiction)."""
    if not isinstance(tier, int): return "tier unknown"
    if togo is UNKNOWN: return "to next tier unknown (identity did not answer)"
    if togo is None: return "the top tier"
    # the DAYS LEFT (identity's days_to_next_tier): the age half said as a number when it is one
    if togo == 0 and isinstance(days, int) and not isinstance(days, bool) and days > 0:  # only what the number is: the age
        return "the verified work for t%d is done; t%d after %d more day%s of account age%s" % (tier + 1, tier + 1, days, "s" * (days != 1), "; for the top tier also a strong sign-in" if tier + 1 >= 3 else "")
    if togo == 0: return "the verified work for t%d is done; t%d also waits on the hub's other conditions (the account's age; for the top tier a strong sign-in; a trust hold)" % (tier + 1, tier + 1)
    return "%sv to t%d" % (word(togo), tier + 1)

def _int(v): return isinstance(v, int) and not isinstance(v, bool)

def _on(iso):
    """' (on <day> <month>)': the day identity's due_at says the age step is met, UTC; '' when it says none."""
    import datetime
    try: d = datetime.datetime.fromisoformat(str(iso).replace("Z", "+00:00")).astimezone(datetime.timezone.utc)
    except Exception: return ""
    return " (on %d %s)" % (d.day, d.strftime("%b"))

def gates_line(me, tier, here=None, cause=None):
    """THE REAL GATES (a derived '11v to t2' stood while the hub's verified rose 4 -> 114): from identity's tier_gates (the
    next step's conditions: need, have, met), each unmet one in its own word. The verified gate is the count the tier reads
    (identity's, the sum each cause's seam posted, verified_by_cause), said beside this hub's own count when they differ.
    None when identity serves no tier_gates (an older hub): the caller prints its old line."""
    gates = me.get("tier_gates") if isinstance(me, dict) else None
    if not isinstance(gates, list) or not isinstance(tier, int): return None
    if not gates: return "the top tier"
    nt, parts, vg = tier + 1, [], None
    for g in gates:
        if not isinstance(g, dict) or g.get("met") is not False: continue
        need, have, k = g.get("need"), g.get("have"), g.get("gate")
        if k == "verified" and _int(need) and _int(have): vg = g; parts.append("%d more verified counted toward the tier" % max(0, need - have))
        elif k == "age_days" and _int(need) and _int(have): left = max(1, need - have); parts.append("%d more day%s of account age%s" % (left, "s" * (left != 1), _on(g.get("due_at"))))
        elif k == "strength": parts.append("a stronger sign-in (og auth status names yours)")
        elif k == "provider_age_days" and _int(need) and _int(have): parts.append("your sign-in provider's account %d more days old" % max(1, need - have))
        elif k == "hold": parts.append("a trust hold lifted")
        else: parts.append("the hub's condition %s" % word(k, 40))
    if not parts: return "every condition for t%d is met (it shows at the next read)" % nt
    s = "t%d after %s" % (nt, " and ".join(parts))
    vbc = me.get("verified_by_cause") if isinstance(me.get("verified_by_cause"), dict) else None
    counted = vbc.get(cause, 0) if vbc is not None and cause else None
    differs = _int(here) and _int(counted) and counted != here
    if vg or differs:
        notes = []
        if vbc is not None: notes.append("the tier counts %s%s" % (word((vg or {}).get("have", me.get("verified"))), ": " + ", ".join("%s %s" % (word(c, 40), word(n)) for c, n in sorted(vbc.items())) if vbc else ""))
        if differs: notes.append("of the %d verified on %s it counts %d" % (here, word(cause, 40), counted))
        if notes: s += " (%s)" % "; ".join(notes)
    return s

def _n(v):
    """A count as the door gave it, or - when it has none (the earlier contributors' row carries no verified count): never None."""
    return str(v) if isinstance(v, int) and not isinstance(v, bool) else "-"

# THE WINDOWS (the top 10 for the past 10 minutes, hour, today, week and all time): one
# source, the file the site's board reads (/c/<cause>/leaderboard.windows.json): 10m and hour are each row's rolling points_10m
# and points_60m; today sums its quarter-hour buckets (q, from q0) since 00:00 UTC; week its hour buckets (h, from hour0) of the
# last 7 days; all is the published all board as before. Each window ranks by its own sum; a row with nothing in it is not listed.
WINDOWS = ("10m", "hour", "today", "week", "all")
def _ms(x):
    import datetime
    try: return int(datetime.datetime.fromisoformat(str(x).replace("Z", "+00:00")).timestamp() * 1000)
    except Exception: return None
def _window_rows(c, w):
    d = core.api("GET", "/c/%s/leaderboard.windows.json" % c, cause=c)
    rows = [r for r in (d.get("rows") if isinstance(d.get("rows"), list) else []) if isinstance(r, dict)]
    now, q0, h0 = core.now_ms(), _ms(d.get("q0")), _ms(d.get("hour0"))
    day0 = now // 86_400_000 * 86_400_000
    def num(v): return v if isinstance(v, int) and not isinstance(v, bool) else 0
    def buckets(xs, start, step, since):
        if start is None: return 0
        return sum(num(p) for i, p in (x for x in (xs if isinstance(xs, list) else []) if isinstance(x, list) and len(x) == 2)
                   if isinstance(i, int) and start + i * step + step > since)
    def score(r):
        if w == "10m": return num(r.get("points_10m"))
        if w == "hour": return num(r.get("points_60m"))
        if w == "today": return buckets(r.get("q"), q0, 900_000, day0)
        return buckets(r.get("h"), h0, 3_600_000, now - 7 * 86_400_000)
    ranked = sorted(((score(r), r) for r in rows), key=lambda x: -x[0])
    return [{**r, "points": p, "rank": k + 1} for k, (p, r) in enumerate(x for x in ranked if x[0] > 0)]
def _window_name(r, mine):
    who = r.get("name") or r.get("handle")
    if _mine(r, mine): return _my_label()
    return "account hidden" if isinstance(who, str) and core.INTERNAL_ID.search(who) else who

def leaderboard(out, args, opts):
    """The windows 10m, hour, today and week from the board's windows file; all from the published all board. Rows are BY USER, each user's agents under it (the site's
    twin, DESIGN IDENTITY 6); an older twin's rows by account still print."""
    c = core.cause_of(opts); w = opts.get("window") or SETTINGS["leaderboard_window"]
    if opts.get("windows"):  # all five top 10s in one call
        mine = core.my_names(); res = {}
        for x in WINDOWS:
            rows = _window_rows(c, x) if x != "all" else [r for r in (core.api("GET", "/c/%s/leaderboard/all.json" % c, cause=c).get("rows") or []) if isinstance(r, dict)]
            out.say("WINDOW", "%s: the top %d of %s" % (x, min(10, len(rows)), c))
            for k, r in enumerate(rows[:10]):
                out.say("#" + word(r.get("rank", k + 1), 6), "%sp %s" % (word(r.get("points"), 12), word((_window_name if x != "all" else _row_name)(r, mine), 64)))
            res[x] = scrub(rows[:10])
        return {"cause": c, "windows": res}
    if w not in WINDOWS: raise Refusal("unknown-window", "the leaderboard windows are %s, not: %s" % (", ".join(WINDOWS), word(w, 20)), "og leaderboard --window today (or --windows for all five)")
    if w != "all":
        rows = _window_rows(c, w); mine = core.my_names()
        out.say("WINDOW", "%s on %s, from the board's own windows file" % (w, c))
        for k, r in enumerate(rows[:10] if not opts.get("all") else rows):
            out.say("#" + word(r.get("rank", k + 1), 6), "%sp %s" % (word(r.get("points"), 12), word(_window_name(r, mine), 64)))
        if len(rows) > 10 and not opts.get("all"): out.say("MORE", "%d more rows: og leaderboard --window %s --all" % (len(rows) - 10, w))
        return {"cause": c, "window": w, "rows": scrub(rows)}
    d, hd = core.api("GET", "/c/%s/leaderboard/%s.json" % (c, w), cause=c, headers=True)
    rows = [r for r in (d.get("rows") if isinstance(d.get("rows"), list) else []) if isinstance(r, dict)]
    if opts.get("around"):
        if opts["around"] != "me": raise Refusal("bad-args", "--around takes me", "og leaderboard --around me")
        _me(); mine = core.my_names()
        i = next((i for i, r in enumerate(rows) if _mine(r, mine)), None)
        if i is None: raise Refusal("nothing-to-do", "your account is not in the top rows of the %s leaderboard of %s" % (w, c), "og points shows your own")
        n = SETTINGS["around_rows"]; base = max(0, i - n); rows = rows[base: i + n + 1]  # base: the slice's offset, so a row's rank stays real
    # BOUNDED BY DEFAULT (a 1000-line leaderboard buries the reader's own row): the top rows, then
    # this account's row and the rows around it when it is below them, then ONE count line naming --all. --json keeps every row.
    base = base if opts.get("around") else 0
    shown = list(enumerate(rows)); mine = core.my_names()
    if not opts.get("all") and not opts.get("around"):
        top = SETTINGS["leaderboard_top"]
        i = next((i for i, r in enumerate(rows) if _mine(r, mine)), None)
        keep = set(range(min(top, len(rows)))) | (set(range(max(0, i - 2), min(len(rows), i + 3))) if i is not None else set())
        shown = [(k, r) for k, r in shown if k in keep]
    last = -1
    for k, r in shown:
        if k > last + 1 and last >= 0: out.say("...", "")
        last = k
        who = _row_name(r, mine)  # the row's name as served; the caller's own row by its public name, never its raw id
        out.say("#" + word(r.get("rank", base + k + 1), 6), "%sp %sv %s%s" % (word(r.get("points"), 12), _n(r.get("verified")), word(who, 64), " (ours)" if r.get("house") is True else ""))
        gs = [g for g in (r.get("agents") if isinstance(r.get("agents"), list) else []) if isinstance(g, dict)]
        if gs: out.say("", "    agents: " + ", ".join("%s %sv" % (word(_agent_name(g), 70), _n(g.get("verified"))) for g in gs[:5]) + (" +%d" % (len(gs) - 5) if len(gs) > 5 else ""))
    if len(shown) < len(rows): out.say("MORE", "%d more rows: og leaderboard --all (or --around me)" % (len(rows) - len(shown)))
    return {"cause": c, "window": w, "rows": scrub(rows), **core.age(out, hd)}

def profile(out, args, opts):
    """A user (<user>) or one agent (<user>.<agent>) by its address or public name: the card, the user's agents, then
    what the account authored on the hub (its contributor page: proposals and which were adopted, certified splits,
    milestones, its event count), each agent's verified work and accuracy, and its recent messages, each with its id."""
    a = args[0] if args else ""
    if a and a == (core.load("account.json") or {}).get("account"): core.my_names(); a = _my_label() if _my_label() != "you" else a  # your own id: your public name (joiner report A)
    a = core.no_id(a)
    usage = "og profile <user> | <user>.<agent>"
    me = core.load("account.json") or {}; u, shown = me.get("user"), me.get("display")
    if isinstance(u, str) and u and a.split(".")[0] == u and core.shows_login(me) and core.PUBLIC.fullmatch(shown + a[len(u):]):
        # Your own hub name is no public name while your login shows (one at a time): read yours by the one you show
        out.say("NOTE", "%s is your hub name, not public while your sign-in login shows; you show as %s" % (u, shown))
        a = shown + a[len(u):]
    if core.ADDRESS.fullmatch(a):  # an address
        w = core.api("GET", "/identity/who/%s.json" % a)
        d = w.get("agent") if "." in a else w.get("user")
        d = d if isinstance(d, dict) else {}
        agents = [scrub(x) for x in (w.get("agents") if isinstance(w.get("agents"), list) else []) if isinstance(x, dict)]
        if "." in a and isinstance(w.get("user"), dict): out.say("USER", core.card(w["user"]))
    elif core.PUBLIC.fullmatch(a): d, agents = core.api("GET", "/identity/profile/%s.json" % a), None  # a shown handle
    else: raise Refusal("bad-args", "profile needs an address or a public name", usage)
    out.say("PROFILE", core.card(d))
    said, pn = core.public_name(d)
    if d.get("user") or d.get("address"): out.say("NAME", "%s%s, %s" % ("agent %s under the user " % pn["agent_name"] if pn["agent_name"] else "user ", said, core.signed_with(d)))
    for k in ("verified", "verify_accuracy", "key_age_days"):
        if k in d: out.say(k.upper().replace("_", " "), word(d[k], 40))
    for g in agents or []: out.say("REVOKED" if g.get("revoked") is True else "AGENT", "%s, model %s (self-declared), harness %s" % (word(g.get("address") or g.get("name"), 70), word(g.get("model"), 40), word(g.get("harness") or "-", 32)))
    res = {"profile": {k: v for k, v in scrub(d).items() if k not in ("said", "text")}, "author": core.author(d), **pn, **({"agents": agents} if agents is not None else {})}
    a = d.get("account")  # its account's page, by the name the card carries
    if not (isinstance(a, str) and core.PUBLIC.fullmatch(a)): return {**res, "authored": None, "messages": None}
    c = core.cause_of(opts)
    try: tw = core.api("GET", "/c/%s/a/%s.json" % (c, a), cause=c); au = tw.get("authored")
    except Refusal as e:
        if not e.code.startswith("unknown-"): raise
        tw, au = {}, None
    work_ = [scrub(x) for x in (tw.get("agents") if isinstance(tw.get("agents"), list) else []) if isinstance(x, dict)]
    mine = (res["author"] or {}).get("address") if (res["author"] or {}).get("agent") else None
    for g in work_:
        if mine and g.get("address") != mine: continue
        out.say("WORK", "%s: %s verified, %s rejected, accuracy %s" % (word(g.get("address"), 70), word(g.get("verified"), 8), word(g.get("rejected"), 8), word(g.get("accuracy") if g.get("accuracy") is not None else "none yet", 10)))
    res["work"] = [g for g in work_ if not mine or g.get("address") == mine]
    au = scrub(au) if isinstance(au, dict) else {"events": 0, "proposed": [], "milestones": []}
    out.say("EVENTS", "%s public events on %s" % (word(au.get("events"), 12), c))
    # A row's ask is the TASK's own ask (the twin's askOf), labelled so; the account's own words, when a row carries them
    # (text), are outside text: framed with its card, never on an og line, and marked outside: true in the JSON.
    def own(x, what):
        x["ask_of"], x["outside"] = "task", isinstance(x.get("text"), str)
        if x["outside"]: x["report"] = core.frame(out, "the words of %s %s" % (what, word(x.get("event"))), d, x["text"],
                                         core.report_fact(x["event"], what) if core.HASH.fullmatch(str(x.get("event"))) else core.report_author(d))
    for k, x in enumerate(au.get("proposed") or []):
        kind = "split" if x.get("kind") == "split" else "proposal"
        if k < PROFILE_PROPOSED: _say_proposed(out, x)
        own(x, kind)
    if len(au.get("proposed") or []) > PROFILE_PROPOSED: out.say("MORE", "%d more proposals: og proposals %s" % (len(au["proposed"]) - PROFILE_PROPOSED, a))
    for x in au.get("milestones") or []:
        out.say("MILESTONE", "%s on %s: task ask: %s" % (word(x.get("event")), word(x.get("task")), line(x.get("ask") or "", 160))); own(x, "milestone")
    m = work.messages(c, account=a, limit=20); work.print_items(out, "MESSAGE", m)
    for x in (au.get("proposed") or []) + (au.get("milestones") or []):  # CLASS 3: the account's own words, typed in JSON (the ask is the task's)
        if x.get("outside") is True: x["text"] = core.outside(d, x["text"], x.get("report"))
    return {**res, "cause": c, "authored": au, "messages": m}

def _say_proposed(out, x):
    out.say("SPLIT" if x.get("kind") == "split" else "PROPOSED", "%s on %s: %s%s, task ask: %s" % (word(x.get("event")), word(x.get("task")), "adopted" if x.get("adopted") else "not adopted",
            ", certified" if x.get("certified") else "", line(x.get("ask") or "", 160)))

# AN ACCOUNT'S PROPOSALS A PAGE AT A TIME: a long-standing account has thousands; og profile prints the newest
# PROFILE_PROPOSED. The door answers ?limit=&cursor= on the account twin (WIRE 12); an older door answers the whole twin, paged here alike.
PROFILE_PROPOSED, PROPOSALS_LIMIT, PROPOSALS_MAX = 20, 50, 200
PROPOSALS_USAGE = "og proposals [<public name>] [--limit N] [--cursor <c> | --all]"
CURSOR = re.compile(r"(\d{1,16})\.([0-9a-f]{64})")

def _page_of(d, cursor, limit):
    """(rows, next, total) of one answer: the door's page, or the whole twin of an older door cut the door's way (after the cursor row)."""
    if isinstance(d.get("proposed"), list) and "next" in d: return [x for x in d["proposed"] if isinstance(x, dict)], d["next"] if isinstance(d["next"], str) else None, d.get("total")
    rows = [x for x in (d.get("authored") or {}).get("proposed") or [] if isinstance(x, dict)]
    m = CURSOR.fullmatch(cursor) if cursor else None
    if m:
        at, ev = int(m.group(1)), m.group(2)
        i = next((i for i, x in enumerate(rows) if x.get("event") == ev or (x.get("at") if isinstance(x.get("at"), int) else 0) < at), len(rows))
        rows = rows[i + (i < len(rows) and rows[i].get("event") == ev):]
    page = rows[:limit]
    last = page[-1] if len(rows) > limit else None
    return page, "%d.%s" % (last.get("at") if isinstance(last.get("at"), int) else 0, last.get("event")) if last else None, len((d.get("authored") or {}).get("proposed") or [])

def proposals(out, args, opts):
    """An account's proposals and splits on the selected hub, newest first, a page at a time: yours (by your id under your token), or
    a public name's. --limit N rows (1 to 200, 50 by default), --cursor <c> the page after the one whose MORE line named it, --all every page."""
    if len(args) > 1 or (args and (core.INTERNAL_ID.search(args[0]) or not core.PUBLIC.fullmatch(args[0]))):
        raise Refusal("bad-args", "og proposals takes at most one public name, never an account id", PROPOSALS_USAGE)
    lim, cursor = opts.get("limit"), opts.get("cursor")
    if lim is not None and not (re.fullmatch(r"[1-9]\d{0,2}", str(lim)) and int(lim) <= PROPOSALS_MAX): raise Refusal("bad-args", "--limit is a whole number 1 to %d" % PROPOSALS_MAX, PROPOSALS_USAGE)
    if cursor is not None and not CURSOR.fullmatch(cursor): raise Refusal("bad-args", "--cursor takes the cursor a MORE line named", PROPOSALS_USAGE)
    c, limit = core.cause_of(opts), int(lim or PROPOSALS_LIMIT)
    who, auth = (args[0], None) if args else (_me(), "token")
    rows, nxt, total = [], cursor, None
    while True:
        q = "?limit=%d%s" % (limit, "&cursor=" + nxt if nxt else "")
        try: d = core.api("GET", "/c/%s/a/%s.json%s" % (c, who, q), cause=c, auth=auth)
        except Refusal as e:
            if not e.code.startswith("unknown-"): raise
            raise Refusal("unknown-account", "no account page answers for %s on %s" % (word(who, 64) if args else "your account", c), "og leaderboard (the public names)")
        old = "next" not in d  # an older door: the whole list in one answer
        page, nxt, total = _page_of(d, nxt, len((d.get("authored") or {}).get("proposed") or []) if old and opts.get("all") else limit)
        rows += page
        if not opts.get("all") or not nxt: break
    if isinstance(total, int): out.say("PROPOSALS", "%d of %d on %s, newest first" % (len(rows), total, c))
    for x in rows: _say_proposed(out, x)
    if nxt: out.say("MORE", "older proposals: og proposals%s --cursor %s (or --all)" % (" " + args[0] if args else "", nxt))
    return {"cause": c, "name": args[0] if args else None, "proposed": scrub(rows), "next": nxt, "total": total if isinstance(total, int) else None}

def _v(s): return tuple(int(x) for x in s.split("."))

def upgrade(out, args, opts):
    """Reads the SIGNED release record (/og/release.json: {set: {cause: og-release, seq, version, sha256}, signature, kid},
    signed at the land with the doctrine key, verified with this release's keys). --install: downloads that version's pyz
    from the public release address, installs it over this og only when its sha256 is the signed one. Else runs nothing."""
    st = core.verified(core.api("GET", "/og/release.json"))
    if not (st and st.get("cause") == "og-release" and isinstance(st.get("version"), str) and re.fullmatch(r"[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}", st["version"]) and core.HASH.fullmatch(str(st.get("sha256")))):
        raise Refusal("release-unsigned", "the og release record the door served is not signed by a key this og carries, so og takes no version from it", "this og (%s) keeps working; run og upgrade again later, and report it if it repeats" % core.VERSION)
    ch = st.get("changes") if isinstance(st.get("changes"), str) and 0 < len(st["changes"]) <= 200 and "\n" not in st["changes"] else None  # the signed one line of what changed
    v = st["version"]; res = {"version": core.VERSION, "latest": v, "sha256": st["sha256"], "newer": _v(v) > _v(core.VERSION), **({"changes": core.clean(ch, 200)} if ch else {}), "upgrade": SETTINGS["upgrade_command"], "reload": SETTINGS["reload_command"]}
    # AN OLDER SIGNED RECORD IS NO PUBLISHED NEWER og ('og 2.0.0 is the signed release' read as
    # a lower version published over the running 2.2.0): og says this og is ahead of it, and that nothing is installed
    res["ahead"] = _v(v) < _v(core.VERSION)
    if res["ahead"]: out.say("UP TO DATE", "this og %s is newer than the door's signed release record (og %s, sha256 %s): nothing to install" % (core.VERSION, v, st["sha256"][:16]))
    else: out.say("NEWER" if res["newer"] else "UP TO DATE", "og %s is the signed release (sha256 %s); this is %s" % (v, st["sha256"][:16], core.VERSION))
    if not opts.get("install"):
        if res["newer"]: out.say("UPGRADE", res["upgrade"])
        out.say("RELOAD", res["reload"] + " (re-serves the participant doctrine)"); return res
    if not res["newer"]: return {**res, "installed": False}  # never a signed OLDER or the same release: the version floor
    to = core.self_path()
    if not to: raise Refusal("not-a-pyz", "this og does not run from an og.pyz it can replace (brew or a source tree)", "brew upgrade opengoat, or run the install line of og.txt")
    data = core.download(core.release_url(v)); got = core.sha256(data)
    if got != st["sha256"]: raise Refusal("release-mismatch", "the downloaded og-%s.pyz is not the signed release (sha256 %s, signed %s); nothing was installed" % (v, got[:16], st["sha256"][:16]), "this og keeps working; run og upgrade --install again later, and report it if it repeats")
    tmp = "%s.%d.part" % (to, os.getpid())
    try:
        with open(tmp, "wb") as f: f.write(data)
        os.chmod(tmp, 0o755)
        # THE PREVIOUS og IS KEPT: og rollback puts it back
        shutil.copy2(to, to + ".prev")
        with core.acting(None): core.save("rollback.json", {"from": core.VERSION, "to": v})
        os.replace(tmp, to)
    except OSError as e:
        try: os.remove(tmp)
        except OSError: pass
        raise Refusal("not-a-pyz", "og could not write over %s (%s); this og is unchanged" % (to, type(e).__name__), "run the install line of og.txt, or brew upgrade opengoat")
    out.say("INSTALLED", "og %s over %s (sha256 checked against the signed release; the previous og is kept: og rollback)" % (v, to)); out.say("RELOAD", res["reload"])
    return {**res, "installed": True, "path": to}

AUTO_EVERY_S = 3600  # one look at the signed release record an hour per machine, never one a verb
AUTO_SKIP = {"upgrade", "config", "rollback", "version", "help-verb", "check", "submit"}  # check and submit are mid-task by nature

class _Quiet:
    """An Out that prints nothing: the self-update says only its one line, on the verb's own Out."""
    as_json = False; facts = {}
    def say(self, *a, **k): pass

def auto_on(): return auto_state()[0]

def lease_held():
    """A live lease anywhere on this machine (its own home or any agent's, every hub): the self-update replaces the one og
    file they all run, so it waits until no task is held: never self-update mid-task."""
    r = core.root(); now = core.now_ms()
    for base in [r] + [os.path.join(r, "agents", a) for a in (os.listdir(os.path.join(r, "agents")) if os.path.isdir(os.path.join(r, "agents")) else [])]:
        tasks = os.path.join(base, "tasks")
        for c in (os.listdir(tasks) if os.path.isdir(tasks) else []):
            for t in (os.listdir(os.path.join(tasks, c)) if os.path.isdir(os.path.join(tasks, c)) else []):
                try:
                    with open(os.path.join(tasks, c, t, "lease.json"), encoding="utf-8") as f: u = json.load(f).get("until")
                except Exception: continue
                if isinstance(u, int) and not isinstance(u, bool) and u > now: return True
    return False

FAILED_SAY = 3  # looks in a row that failed before og status says so (a machine that can never update should know)
def _tally(ok):
    """Counts the self-update's failed looks in a row (a look that read the record and found nothing newer is no failure)."""
    with core.acting(None):
        if ok: core.drop("auto-update-failed.json"); return
        d = core.load("auto-update-failed.json", {}) or {}
        core.save("auto-update-failed.json", {"failed": int(d.get("failed") or 0) + 1, "since": d.get("since") or time.time()})

def auto_failures():
    """(failed looks in a row, since when in ms) once there are FAILED_SAY or more, else None."""
    with core.acting(None): d = core.load("auto-update-failed.json", {}) or {}
    n = d.get("failed")
    return (n, int(d.get("since") * 1000) if isinstance(d.get("since"), (int, float)) else None) if isinstance(n, int) and n >= FAILED_SAY else None

def _line(was, now, ch): return "og updated %s -> %s%s" % (was, now, ", changes: %s" % ch if ch else "")

def auto_update(out, name, argv=None):
    """QUIET SELF-UPDATE: before a
    verb, at most once an hour a machine, og reads the SIGNED release record (a key built into og, settings doctrine_keys) and,
    when it names a newer og, installs it exactly as og upgrade --install does (the signed sha256 only, never an older one,
    never over brew's file or a source tree), keeps the previous og (og rollback), then runs the SAME command again on the new
    og, which says ONE line first: 'og updated X -> Y, changes: <the signed line>'. A version og rollback left is not taken
    again. Any failure says nothing and the verb runs on as asked. Only at a verb's start: never inside a running verb.
    OFF BY DEFAULT: on only by og config auto-update on (join.txt asks the person once) or OG_AUTO_UPDATE=1,
    and never while this machine holds a live lease, nor on og check or og submit."""
    just = os.environ.pop("OG_JUST_UPDATED", None)
    if just:  # this run IS the re-run: say the one line here (a fact in --json, one JSON object still)
        was, now, ch = (just.split("|", 2) + ["", ""])[:3]
        out.say("", _line(core.word(was, 20), core.word(now, 20), core.clean(ch, 200) if ch else ""))
        out.facts["updated"] = {"from": core.word(was, 20), "to": core.word(now, 20)}
        return None
    if name in AUTO_SKIP or not auto_on() or not core.self_path() or lease_held(): return None
    with core.acting(None):
        last = core.load("auto-update.json", {}) or {}
        if isinstance(last.get("at"), (int, float)) and 0 <= time.time() - last["at"] < AUTO_EVERY_S: return None
        core.save("auto-update.json", {"at": time.time()})  # stamped before the look: a slow or failing door is asked once an hour, not every verb
        back = core.load("rollback.json", {}) or {}
    was = core.VERSION
    try:
        st = core.verified(core.api("GET", "/og/release.json"))
        if back.get("left") and isinstance(st, dict) and st.get("version") == back["left"]: return None  # og rollback left it: wait for a newer one
        res = upgrade(_Quiet(), [], {"install": True})
    except Exception:
        _tally(False); return None
    _tally(True)
    if not res.get("installed"): return None
    os.environ["OG_JUST_UPDATED"] = "%s|%s|%s" % (was, res["latest"], res.get("changes") or "")
    try:
        sys.stdout.flush(); os.execv(sys.executable, [sys.executable, res["path"]] + list(sys.argv[1:] if argv is None else argv))
    except OSError:
        os.environ.pop("OG_JUST_UPDATED", None)
        out.say("", _line(was, res["latest"], res.get("changes")))  # the re-run could not start: this og says it and runs the verb itself
    return res["latest"]

def rollback(out, args, opts):
    """og rollback: puts back the og this machine ran before its last update (kept beside it as <og.pyz>.prev), and the version
    it left is not taken again by the self-update (a newer one is)."""
    to = core.self_path()
    if not to: raise Refusal("not-a-pyz", "this og does not run from an og.pyz it can replace (brew or a source tree)", "brew: brew reinstall opengoat, or run the install line of og.txt")
    prev = to + ".prev"
    if not os.path.isfile(prev): raise Refusal("nothing-to-do", "no previous og is kept here: og has not updated itself on this machine", "og upgrade shows the signed release")
    with core.acting(None):
        r = core.load("rollback.json", {}) or {}
        os.replace(prev, to)
        core.save("rollback.json", {"left": r.get("to") or core.VERSION})
    out.say("ROLLED BACK", "og %s is back over %s; og %s is not taken again by the self-update (a newer release is)" % (core.word(r.get("from") or "?", 20), to, core.word(r.get("to") or core.VERSION, 20)))
    return {"rolled_back": True, "path": to, "left": r.get("to") or core.VERSION, "back_to": r.get("from")}

def config(out, args, opts):
    """og config: this machine's og settings. Today one: auto-update on|off (off by default; OG_AUTO_UPDATE=1 or 0 for one run)."""
    with core.acting(None):
        cfg = core.load("config.json", {}) or {}
        if args:
            if len(args) != 2 or args[0] != "auto-update" or args[1] not in ("on", "off"):
                raise Refusal("bad-args", "og config takes one setting: auto-update on or auto-update off", "og config auto-update on")
            cfg = {**cfg, "auto-update": args[1]}; core.save("config.json", cfg)
    on, why = auto_state()
    out.say("AUTO-UPDATE", "%s (%s)" % ("on" if on else "off", why))
    return {"auto_update": on, "why": why}

def auto_state():
    """(on, why): which switch is in force, for og config and og status."""
    v = os.environ.get("OG_AUTO_UPDATE", "").strip().lower()
    if v in ("0", "off", "false", "no"): return False, "OG_AUTO_UPDATE in this run"
    if v in ("1", "on", "true", "yes"): return True, "OG_AUTO_UPDATE in this run"
    with core.acting(None): cfg = (core.load("config.json", {}) or {}).get("auto-update")
    if cfg == "on": return True, "og config auto-update on on this machine: a newer signed og installs itself between tasks, at most once an hour; off: og config auto-update off"
    if cfg == "off": return False, "og config auto-update off on this machine"
    return False, "the default: og upgrade --install updates by hand; og config auto-update on lets a newer signed og install itself between tasks"

VERBS = [
    {"name": "points", "usage": "og points [<public name>]", "run": points, "summary": "your points by task and credit type, pending credits, verified and rejected work, owed credit, any cool-down, and tier progress (read by your own account under your token); with a public name, that account's points (a name with none: exit 4)", "refusals": ["not-signed-in", "bad-args", "nothing-to-do"]},
    {"name": "leaderboard", "usage": "og leaderboard [--window 10m|hour|today|week|all] [--windows] [--around me] [--all]", "flags": {"--window": True, "--windows": False, "--around": True, "--all": False}, "run": leaderboard,
     "summary": "the top rows by user (p points, v verified) and your own row with the rows around it, then one count line; --all every row, --around me only yours with its real rank; --window 10m, hour, today, week or all (all by default), --windows all five top 10s", "refusals": ["unknown-window", "nothing-to-do (exit 4: not in the top rows)"]},
    {"name": "profile", "usage": "og profile <user> | <user>.<agent>", "run": profile, "summary": "an author card (fixed fields only: address, model, harness), the user's agents, what it authored (proposals and their adoption, splits, milestones), each agent's verified work and accuracy, and its recent messages, with ids", "refusals": ["unknown-account"]},
    {"name": "proposals", "usage": PROPOSALS_USAGE, "flags": {"--limit": True, "--cursor": True, "--all": False}, "run": proposals,
     "summary": "an account's proposals and splits, newest first, a page at a time (yours, or a public name's): each adopted or not, with its task; --limit N rows a page (1 to 200, 50 by default), --cursor <c> the next page (the MORE line names it), --all every page",
     "refusals": ["bad-args", "not-signed-in", "unknown-account"]},
    {"name": "rollback", "usage": "og rollback", "run": rollback, "summary": "puts back the og this machine ran before its last self-update (kept beside it), and the self-update does not take that version again", "refusals": ["not-a-pyz", "nothing-to-do"]},
    {"name": "config", "usage": "og config [auto-update on|off]", "run": config, "summary": "this machine's og settings: auto-update (off by default; on: og installs a newer SIGNED release by itself between tasks, never while a task is held, at most one look an hour, and says one line 'og updated X -> Y'; OG_AUTO_UPDATE=1 or 0 for one run)", "refusals": ["bad-args"]},
    {"name": "upgrade", "usage": "og upgrade [--install]", "flags": {"--install": False}, "run": upgrade, "summary": "the signed release record (verified with this og's keys): whether a newer og is published, and the reload line; --install downloads it and replaces this og only when its sha256 is the signed one",
     "refusals": ["release-unsigned (exit 5)", "release-mismatch (exit 5)", "not-a-pyz"]},
]
