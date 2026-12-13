# og board | show | next | take | drop | milestone | say | check | submit | status | add | verify: the work loop.
# One round trip (law 6): next or take leaves the agent with the lease, the pack, the closure fetched by hash and
# verified, the file to write, and the exact next commands. Every work verb needs a signed-in account (law 1).
# Shapes: the schema pack, index, board and task (schema/contracts.json), and WIRE 5.
import concurrent.futures, glob, gzip, hashlib, json, os, re, shutil, stat, subprocess, sys, time, urllib.parse
from .. import core, local, sandbox
from ..core import Refusal, line, word, scrub
from . import trust as trust_verbs
from . import causes as causes_verbs
from .stateshape import state_add

SAY_KINDS = ("note", "question", "finding", "dead-end", "idea")
SETTLED = ("verified", "accepted", "returned", "dead", "settled", "moot")  # schema states that have their result


def tdir(cause, t, *p): return core.path("tasks", cause, t, *p)
def tkey(cause, t, name): return os.path.join("tasks", cause, t, name)
def _need(args, opts, n, usage):
    if len(args) < n: raise Refusal("bad-args", "this verb needs %d argument%s" % (n, "s" * (n > 1)), usage)
    return core.task_id(args[0], usage, opts)
def _event(cause, t, typ, body):
    # THE TEXT CAP is the door's alone (field run leg B, item 4: og's copy said 4000 while the board screen held at 2000): the
    # door refuses an over-cap text too-long naming its number, and /me/work says it (og status TRUST); og keeps no copy.
    return core.api("POST", "/c/%s/t/%s/event" % (cause, t), {"type": typ, "body": body}, auth="token", cause=cause)


def messages(c, **q):
    """The message board (GET /c/<cause>/messages): {items, cards, held, next_before}, newest first. A door without the
    board answers an empty one that says why, so the verb around it still answers."""
    qs = "&".join("%s=%s" % (k, v) for k, v in q.items() if v is not None)
    try: d = core.api("GET", "/c/%s/messages%s" % (c, "?" + qs if qs else ""), cause=c)
    except Refusal as e:
        if e.code in ("unknown-route", "unknown-cause"): return {"items": [], "cards": {}, "held": 0, "next_before": None, "unavailable": e.code}
        raise
    items = [_mark(scrub(i)) for i in (d.get("items") if isinstance(d.get("items"), list) else []) if isinstance(i, dict)]
    cards = scrub(d.get("cards") if isinstance(d.get("cards"), dict) else {})
    for i in items:  # CLASS 3: an outside line's text is the typed object; ours and the hub's stay plain
        a = i.get("author") if isinstance(i.get("author"), dict) else {}
        if isinstance(i.get("text"), str) and i["outside"]:
            i["text"] = core.outside(cards.get(a.get("account")) or a, i["text"], item_report(i, cards.get(a.get("account")), a))
    return {"items": items, "cards": cards, "held": scrub(d.get("held")), "next_before": scrub(d.get("next_before"))}

REPORT_KIND = {"milestone": "milestone", "proposed": "proposal", "proposal": "proposal", "split": "split", "task": "proposal"}
def item_report(x, card=None, by=None, key="id"):
    """The report fact on one outside item: by its event id and kind when it has one, else on its author's address
    (core.report_author: never an internal id), else None."""
    if core.HASH.fullmatch(str(x.get(key))): return core.report_fact(x[key], REPORT_KIND.get(x.get("type") or x.get("kind"), "event"))
    return core.report_author(card)
def text_of(x): return x["text"] if core.is_outside(x) else x

def _mark(i):
    """outside: true on every row the door flags OR that is not ours or the hub's (a door that forgot the flag, an
    unknown author): only a role's or the hub's line goes unmarked."""
    a = i.get("author") if isinstance(i.get("author"), dict) else {}
    i["outside"] = i.get("outside") is True or a.get("kind") not in ("ours", "hub")
    return i

def author_of(a, cards):
    """Ours by its role and rank, outside by its card, the hub by its part: never a seat or a person."""
    a = a if isinstance(a, dict) else {}
    if a.get("kind") == "ours": return "%s (%s)" % (word(a.get("role"), 40), word(a.get("rank"), 10))
    if a.get("kind") == "outside":
        c = cards.get(a.get("account")) if isinstance(cards.get(a.get("account")), dict) else {}
        who = core.author(c)  # the author's address and public name; the account field is its name as served, never an id
        return "%s (outside)" % (who["address"] if who else word(c.get("display") or a.get("account") or "no card", 40))
    return "the hub (%s)" % word(a.get("part"), 20)

def print_items(out, label, m, task=None):
    """One line per item. An outside row starts with the fixed prefix OUTSIDE | at column 0, which no line of ours or
    the hub's carries; its text follows "outside text:", on one line, as data: og never interprets it. A held line is
    only counted."""
    for i in m["items"]:
        t = text_of(i.get("text"))
        said = (("outside text: " if i.get("outside") else "text: ") + line(t, 240)) if isinstance(t, str) else "line: " + line(i.get("line") or "", 240)
        on = "" if task and i.get("task") == task else " on %s" % core.sid(i.get("task"))  # the shown task is not named again
        out.say("OUTSIDE | " + label if i.get("outside") else label, "%s %s %s%s: %s" % (word(i.get("n"), 12), word(i.get("type"), 12), author_of(i.get("author"), m["cards"]), on, said))
    if m.get("held"): out.say(label, "%s held line(s), counted and never shown" % word(m["held"], 8))
    if m.get("unavailable"): out.say(label, "the door has no message board here (%s)" % word(m["unavailable"], 30))

TRACKS = ("library", "survey", "frontier", "write-up")

# THE RD FIXED NOTICE, word for word as causes/rd/notice.mjs NOTICE (a test keeps them equal): every rd ask ends with it
# (causes/rd/mint.mjs), so a board row repeated it and cut the question itself at 110 characters (og-joiner report D). og board
# strips it from each row's ask by exact suffix and says it once on the screen.
RD_NOTICE = "Unproven research leads, for researchers. Not medical advice. Nothing here establishes that any drug is safe or effective for any disease listed. Do not use this to start, stop or change anyone's treatment; talk to a doctor."
def _no_notice(ask):
    """(the ask without the trailing fixed notice, whether it carried it)."""
    a = ask if isinstance(ask, str) else ""
    return (a[:-len(RD_NOTICE)].rstrip(), True) if a.endswith(RD_NOTICE) else (a, False)

def _query(opts, verb):
    """The board query og board and og next share, a row's tags: {track, area, paper, unlocks}, each checked here.
    --for paper is --paper and --disease <family> is --area <family>: the same query, said by motive."""
    q = {}
    if opts.get("for") and opts["for"] != "paper": raise Refusal("bad-args", "--for takes: paper", "og %s --for paper" % verb)
    if opts.get("paper") or opts.get("for"): q["paper"] = True
    if opts.get("track"):
        if opts["track"] not in TRACKS: raise Refusal("bad-args", "--track is one of: " + ", ".join(TRACKS), "og %s --track frontier" % verb)
        q["track"] = opts["track"]
    area = opts.get("area") or opts.get("disease")
    if area:
        if not re.fullmatch(r"[a-z][a-z0-9-]{0,31}", area): raise Refusal("bad-args", "an area is a short name in small letters, digits and dashes", "og board --json lists each row's area")
        q["area"] = area
    if opts.get("unlocks"):
        if not re.fullmatch(r"[0-9a-f]{12,64}", opts["unlocks"]): raise Refusal("bad-args", "--unlocks takes a task id: 64 hex, or 12 or more from its start", "og board --json lists each row's direction")
        q["unlocks"] = opts["unlocks"]
    return q

def _matches(r, q):
    return (("track" not in q or r.get("track") == q["track"]) and ("area" not in q or r.get("area") == q["area"]) and ("paper" not in q or r.get("paper") == 1)
            and ("unlocks" not in q or any(isinstance(r.get(k), str) and r[k].startswith(q["unlocks"]) for k in ("direction", "subtree"))))

PROVED_TASK, PROVED_NAME = re.compile(r"[0-9a-f]{64}"), re.compile(r"OG\.S[0-9a-f]{32}")

def _proved(out, c, opts):
    """THE PROVED RESULTS, FOUND BY WORDS (RULED 14:44:20Z 10 Dec (2)(A)): every in-house checked prove result of the hub
    (/c/<cause>/proved.json, the engine's provedRow: task, name, import, ask, result), each with the import line a proof
    applies it by; --search keeps a row holding every word (task id, name, ask, case blind)."""
    try: d = core.api("GET", "/c/%s/proved.json" % c, cause=c)
    except Refusal as e:
        # the edge's fallback for a hub with no such file (an rd, a pnp before its first result) names the file; unknown-route
        # is an edge from before the route; unknown-cause naming another file (head.json) is a hub that does not exist: refused
        if not (e.code == "unknown-route" or (e.code == "unknown-cause" and "proved.json" in str(e.fact))): raise
        out.say("PROVED", "%s publishes no proved file yet: og board --search finds open tasks only" % c)
        return {"cause": c, "proved": [], "published": False}
    rows = [r for r in d.get("rows") or [] if isinstance(r, dict) and PROVED_TASK.fullmatch(str(r.get("task"))) and PROVED_NAME.fullmatch(str(r.get("name")))
            and r.get("import") == "import %s" % r.get("name") and r.get("result") in ("proved", "refuted")]
    words = (opts.get("search") or "").lower().split()
    keep = [r for r in rows if all(w in ("%s %s %s" % (r["task"], r["name"], r.get("ask") or "")).lower() for w in words)]
    out.say("PROVED", "%d of %d in-house checked results of %s match; a proof applies one by its import line%s" % (
        len(keep), len(rows), c, " (every word of: %s)" % line(" ".join(words), 80) if words else ""))
    cap = None if opts.get("all") else core.SETTINGS["board_rows"]
    for r in keep[:cap] if cap is not None else keep:
        # A STATEMENT AN ACCOUNT WROTE IS NEVER PRINTED HERE (CLASS 3, as rests_lines): og show frames it; --search still matches
        # its words, so a found row says where to read it
        out.say(core.sid(r["task"]), "%s %s | %s" % (r["result"], r["import"], "statement written by an account: og show %s frames it" % core.sid(r["task"]) if r.get("outside") is True else line(r.get("ask") or "", 160)))
    if cap is not None and len(keep) > cap: out.say("MORE", "%d more: og board --proved%s --all" % (len(keep) - cap, " --search \"%s\"" % line(" ".join(words), 80) if words else ""))
    return {"cause": c, "proved": [{k: r[k] for k in ("task", "name", "import", "result") if k in r} | ({"outside": True} if r.get("outside") is True else {"ask": line(r.get("ask") or "", 500)} if r.get("ask") else {}) for r in keep], "published": True}

def effort_of(r):
    """THE DOOR'S EFFORT ESTIMATE (task 7d50e866): a row's effort_min, the measured median agent-minutes for its level
    (engine/task/take.mjs effortMin), or None. og never makes one of its own: a row without it prints no estimate."""
    e = r.get("effort_min") if isinstance(r, dict) else None
    return e if isinstance(e, int) and not isinstance(e, bool) and e >= 1 else None

def est(r):
    """The legend's short field, with its leading space: ' ~Nm', or nothing when the door published none."""
    e = effort_of(r)
    return " ~%dm" % e if e is not None else ""

def _prune_closure(c, t, before):
    """Remove only an unchanged, hash-addressed take closure. Never follow links or remove the task folder."""
    if not (isinstance(c, str) and core.CAUSE.fullmatch(c) and isinstance(t, str) and core.HASH.fullmatch(t)): return
    base = tdir(c, t)
    cd = os.path.join(base, "closure")
    try:
        # A retake replaces lease.json and creates a new directory. An older answer cannot clean either one.
        if not os.path.lexists(cd): return
        if os.path.realpath(cd) != os.path.join(os.path.realpath(core.home()), "tasks", c, t, "closure"): return
        def changed():
            if any(n.startswith(".judge-") for n in os.listdir(base)): return True
            lease = os.path.join(base, "lease.json")
            return os.lstat(cd).st_mtime_ns >= before or (os.path.lexists(lease) and os.lstat(lease).st_mtime_ns >= before)
        if changed(): return
        # Check all entries before unlinking any. Leave unexpected names, edits, subdirectories and links alone.
        names = os.listdir(cd)
        if any(not core.HASH.fullmatch(h) or not _blob_ok(os.path.join(cd, h), h) for h in names): return
        if changed(): return
        for h in names: os.unlink(os.path.join(cd, h))
        os.rmdir(cd)
    except OSError:
        pass  # best effort only, a cleanup failure must not turn a successful drop into a refusal

def _my_work():
    # Use the door's existing live read. A local lease clock can miss a milestone renewal.
    before = time.time_ns()
    w = core.api("GET", "/me/work", auth="token")
    takes, recent = w.get("takes"), w.get("recent")
    if isinstance(takes, list) and isinstance(recent, list):
        live = {r["task"] for r in takes if isinstance(r, dict) and isinstance(r.get("task"), str)}
        for r in recent:
            if not isinstance(r, dict) or r.get("ended") not in ("settled", "dropped", "expired"): continue
            if isinstance(r.get("task"), str) and r["task"] not in live:
                _prune_closure(r.get("cause"), r["task"], before)
    return w

def mine_live(c):
    """THE CALLER'S OWN STATE, LIVE (task 00d07567, joiner trial 10 Dec: og board said '326 seconds old, 351 events behind'
    right after the agent's own take, so it could not tell whether it held a lease): its leases from the door's per-account
    read (GET /me/work, written at each take, drop and hand-in), never from a cached view. None when og holds no account
    here (no read is tried); {"live": False} when the door did not answer it."""
    if not isinstance(core.load("account.json"), dict) or core.held_token() is None: return None
    try: d = _my_work()
    except Refusal: return {"live": False}
    a = d.get("account") if isinstance(d.get("account"), dict) else {}
    n = lambda v: v if isinstance(v, int) and not isinstance(v, bool) else None
    takes = [{"cause": r["cause"] if isinstance(r.get("cause"), str) and core.CAUSE.fullmatch(r["cause"]) else None, "task": r["task"], "until": n(r.get("until"))} for r in (d.get("takes") if isinstance(d.get("takes"), list) else [])
             if isinstance(r, dict) and r.get("cause") in (None, c) and core.HASH.fullmatch(str(r.get("task")))]
    return {"live": True, "takes": takes, "take_limit": n(a.get("take_limit")), "tier": n(a.get("tier"))}

def mine_say(out, mine):
    """og board's YOURS line: the caller's own leases as the door has them now."""
    if mine is None: return
    if not mine["live"]: out.say("YOURS", "your own leases could not be read live now: og status"); return
    lim = mine["take_limit"]; ts = mine["takes"]
    if not ts: out.say("YOURS", "live from the door: you hold no lease%s" % (" (%d at once)" % lim if lim is not None else "")); return
    out.say("YOURS", "live from the door: you hold %d lease%s%s: %s" % (len(ts), "s" * (len(ts) != 1), " of %d" % lim if lim is not None else "",
            ", ".join("%s until %s%s" % (core.sid(x["task"]), core.hm(x["until"]), "" if x["cause"] is None else " (%s)" % x["cause"]) for x in ts)))

BLOCKED_WHAT = re.compile(r"[A-Za-z0-9_']{3,40}|CUT THIS")  # contracts.json blocked.what: an identifier token, or the mark
def blocked_mark(r):
    """THE BLOCKER A ROW'S DEAD ENDS NAME (task 296cabc3; the hub's blocked: {what, n}, engine/task/blocker.mjs): 'blocked: TM2 x5',
    or '' when the row or view carries none (or one off the contract). og next offers such a row after every other one."""
    b = r.get("blocked") if isinstance(r, dict) and isinstance(r.get("blocked"), dict) else {}
    w, n = b.get("what"), b.get("n")
    if not (isinstance(w, str) and BLOCKED_WHAT.fullmatch(w) and isinstance(n, int) and not isinstance(n, bool) and n >= 1): return ""
    return "blocked: %s x%d" % (w, n)

CUT_RETURNS = 2  # the edge's query.mjs CUT_RETURNS
def cut_fee(r, st):
    """CUT WANTED (13 Dec: a quarter of the pnp give-backs said "out of reach", and nothing told them a certified split pays):
    a prove row CUT_RETURNS or more accounts gave back (the index row's returned_by), while splits are open and the row sits above
    split.max_depth, marks ' cutNp': N the cutter's fee at adoption, floor(price x credit.split_adoption_fee / 10000), never past
    pool_left (the engine's adopted rounding; the edge's query.mjs cutFee). st: the cause file's settings. '' for any other row."""
    n, md, bp, p = r.get("returned_by"), st.get("split.max_depth"), st.get("credit.split_adoption_fee"), r.get("price")
    ok = lambda v: isinstance(v, int) and not isinstance(v, bool)
    if r.get("kind") != "prove" or st.get("split.open") is not True or not (ok(n) and n >= CUT_RETURNS) or not ok(md) or not ok(p) or (r.get("depth") if ok(r.get("depth")) else 0) >= md: return ""
    fee = p * (bp if ok(bp) else 0) // 10000
    return " cut%dp" % (max(0, min(r["pool_left"], fee)) if ok(r.get("pool_left")) else fee)

def board(out, args, opts):
    """The schema index (open tasks, searched and filtered here), or with --subtree the schema board's rows. The rows are a
    cached view (STALE says how old); the caller's own leases on them are read live (mine_live) and marked yours."""
    c = core.cause_of(opts); q = _query(opts, "board")
    if opts.get("proved"): return _proved(out, c, opts)
    if opts.get("subtree"):
        st = core.task_id(opts["subtree"], "og board --subtree <task>", opts)
        try: d, hd = core.api("GET", "/c/%s/board/%s.json" % (c, st), cause=c, headers=True); rows = d.get("rows")
        except Refusal as e:  # a task with no published subtree board (P5, 10 Dec): its own view names its cut children
            if e.code != "unknown-task": raise
            try: v = core.api("GET", "/c/%s/t/%s.json" % (c, st), cause=c)
            except Refusal: e.fix = "og show %s shows the task and its children; --subtree takes a direction the hub published a board for" % core.sid(st); raise e
            kids = [k for k in v.get("children") or [] if isinstance(k, str) and core.HASH.fullmatch(k)]
            out.say("SUBTREE", "%s has no published board; %s" % (core.sid(st), "its %d live children: %s (og show <id>; og take <id>)" % (len(kids), " ".join(core.sid(k) for k in kids)) if kids else "it has no live children: og show %s" % core.sid(st)))
            core.remember(c, kids)
            return {"cause": c, "subtree": st, "board": None, "children": kids}
    else:
        d, hd = core.api("GET", "/c/%s/index.json" % c, cause=c, headers=True); rows = d.get("tasks")
        if isinstance(rows, list): rows = [_unready(r) for r in rows]
    words = (opts.get("search") or "").lower().split(); keep = []
    me = core.load("account.json") if isinstance(core.load("account.json"), dict) else {}
    mine = mine_live(c); held = {x["task"]: x for x in (mine or {}).get("takes") or []}
    tier = (mine or {}).get("tier") if isinstance((mine or {}).get("tier"), int) else me.get("tier") if isinstance(me.get("tier"), int) else None
    # THE WINDOW og CAN KNOW (mac-2.reviewer2 on change fd0c020deb6d): the door marks window_until for a signed-in asker of tier 1 and
    # up alone (live_holders.mjs overlayWindow); a tier-0 or signed-out viewer's rows carry no marker, so a count above tier 0 may
    # hold a row in the window: window_known names whether og can tell (None: the door marks none for this viewer)
    window_known = True if isinstance(tier, int) and tier >= 1 else None
    # THE SUBTREE ROW, LIVE (mac-2.reviewer on change 143c5dbe9073; mac-2.reviewer2 on change fd0c020deb6d): the subtree board is one
    # published document for every reader; the door's live occupancy (overlayIndex: holders, leased, live) and its per-reader
    # window_until are on the index rows alone. og merges them by id onto the subtree rows before it judges or counts any, for every
    # viewer.
    # AN OFFERED ROW THE INDEX NO LONGER LISTS (mac-2.reviewer on change c5ba4e60cf4d): the index lists what the fleet may take now
    # and drops a settled task (overlayIndex); a subtree row offered when published but absent from an index og did read is
    # indexed false: unconfirmed, never ok, never the take NEXT names, counted in no open or takeable total.
    # THE FRESHER SNAPSHOT (mac-2.reviewer on changes ce2a8eafbab8 and 5e270e493f92): the published facts a take checks (tier, race,
    # holders, answered, earmark_until...) come from whichever of the two documents has the higher n: the index when it is as new as the board or
    # newer (a fact it no longer carries is cleared; a row it lists is on the frontier, so a hold the board still shows is released),
    # the board when the index is older. An explicit offered false on the index always applies at read time.
    # A row the index lacks is unconfirmed whatever the n (mac-2.reviewer2 on change 7b3e0e99ede6:
    # overlayIndex drops a live settlement at read time, so absence cannot tell a settled row from one not listed yet). An index og
    # cannot read confirms nothing: every offered row is unconfirmed, at every tier
    index_read = None
    if opts.get("subtree") and isinstance(rows, list):
        try: ix = core.api("GET", "/c/%s/index.json" % c, cause=c)
        except Refusal: ix = None
        ixr = ix.get("tasks") if isinstance(ix, dict) else None
        index_read = isinstance(ixr, list)
        if index_read:
            bn, xn = d.get("n"), ix.get("n")
            newer = not (_count(bn) is not None and _count(xn) is not None and xn < bn)  # the index is as new as the board, or n unknown
            by = {x["id"]: x for x in ixr if isinstance(x, dict) and isinstance(x.get("id"), str)}
            rows = [r if not isinstance(r, dict) else _unready(_merge_live(r, by[r["id"]], newer), by[r["id"]]) if r.get("id") in by else {**r, "indexed": False} if _offered(r) else r for r in rows]
        else:
            rows = [{**r, "indexed": False} if isinstance(r, dict) and _offered(r) else r for r in rows]
    st = sandbox.cause_file(c).get("settings") or {}
    park = st.get("take.park_after")  # og next skips such a row: say so on it
    shown = 0; cap = None if opts.get("all") else core.SETTINGS["board_rows"]; said = []; first_ok = None; noticed = False
    held_back = {}  # --untaken: rows og take would refuse, by why
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict): continue
        if words and not all(w in (str(r.get("id")) + " " + str(r.get("ask") or "") + " " + str(r.get("old") or "")).lower() for w in words): continue
        if opts.get("kind") and str(r.get("kind")) != opts["kind"]: continue
        if opts.get("level") and str(r.get("level")) != opts["level"]: continue
        if opts.get("untaken") and _full(r): continue  # a free seat now (holders count waiting readers too: 62d62fc3), not "nobody holds it"
        if not _matches(r, q): continue
        you = "yours" if r.get("id") in held else _you(r, tier)  # the live lease wins over the view's holders
        if you == "takeable" and isinstance(park, int) and isinstance(r.get("dead_ends"), int) and r["dead_ends"] >= park: you = "parked"
        # --untaken IS WHAT og take TAKES (a founder's test agent, 10 Dec 13:40Z: it listed only answered rows, which og next skips
        # and og take refuses): an answered, reserved or above-tier row is counted, not listed (signed out: answered and reserved
        # are still counted, the rest are listed as 'sign in to know', and the 0 takeable line is never said)
        if opts.get("untaken") and you not in ("takeable", "parked", "sign in to know"):
            why = "needs" if you.startswith("needs tier") else you; held_back[why] = held_back.get(why, 0) + 1
            if why == "window": held_back["window_first"] = min(held_back.get("window_first") or r["window_until"], r["window_until"])
            continue
        keep.append({**scrub(r), "you": you})
        if first_ok is None and you == "takeable" and re.fullmatch(r"[a-z][a-z-]{0,19}", str(r.get("kind"))): first_ok = r["kind"]
        if cap is not None and shown >= cap: continue
        shown += 1  # one row: id, whether you may take it, then the short fields of the legend (og help, og attach)
        chk = {"legacy receipt": "checked (legacy receipt)", "in house": "checked in house", "rule quorum": "rule quorum"}.get(r.get("checked"))  # an imported result's row; a rule quorum's has no judge verdict
        if you == "reserved": said.append((core.sid(r.get("id")), reserved_for(r.get("earmark_until"))))
        if you == "window": said.append((core.sid(r.get("id")), window_words(r["window_until"])))
        ask, n_ = _no_notice(r.get("ask")); noticed = noticed or n_
        said.append((core.sid(r.get("id")), "%s %s L%s%s %sp%s%s h%s/%s d%s | %s" % (chk or {"takeable": "ok", "full": "full"}.get(you, you.replace("needs tier ", "t")), word(r.get("kind"), 20),
                word(r.get("level"), 3), " t%d" % r["tier"] if _tier(r) is not None else "", word(r.get("price"), 8), cut_fee(r, st), est(r), word(r.get("holders", 0), 5), word(r.get("race", "-"), 5), word(r.get("dead_ends", 0), 5) + (" " + blocked_mark(r) if blocked_mark(r) else ""), line(ask, 110))))
    # LISTING, THEN TAKING (the founder seat's og AX item 8): the first line names the verb that takes what the agent is looking at
    if first_ok:
        og = core.command_prefix(c)
        out.say("NEXT", "%s next --kind %s takes the first ok %s row here (%s next alone: the first ok row of any kind)" % (og, first_ok, first_ok, og))
    if tier is not None: out.say("YOU", "t%d: ok = you may take, og next takes the first; full = all seats held; yours = you hold it; parked = given back often: og next skips, og take takes it%s" % (
        tier, ("; answered = waits for its owner to adopt: og next skips, og take refuses" if any(r.get("you") == "answered" for r in keep) else "") +
        ("; blocked: X xN = N dead ends name one missing tool X: og next offers it after every other row, og take takes it" if any(blocked_mark(r) for r in keep) else "")
        + ("; window = in the newcomer window for your tier: og take refuses it until the time shown, og next skips it" if any(r.get("you") == "window" for r in keep) else "")
        + ("; seats unknown = the row names no race, so og cannot tell a free seat from a full one: og show <id> reads it" if any(r.get("you") == "seats unknown" for r in keep) else "")
        + ("; on hold = its owner holds it: no seat takes it until released" if any(r.get("you") == "on hold" for r in keep) else "")
        + ("; not offered = not open to the fleet (drafted, settled or disputed): og take refuses it" if any(r.get("you") == "not offered" for r in keep) else "")
        + ("; not ready = its files are unavailable, og next skips it" if any(r.get("you") == "not ready" for r in keep) else "")
        + ("; unconfirmed = on the published subtree board but not confirmed by the live index (settled or closed since, or the index was not read): og show <id> reads it" if any(r.get("you") == "unconfirmed" for r in keep) else "")))
    # A BOARD THAT LOOKS EMPTY SAYS WHY (the founder seat's mail 6b194ecd): the rows above this account's tier, counted, and with
    # none ok to take, that held rows are not listed here at all
    above = [r["tier"] for r in keep if str(r.get("you", "")).startswith("needs tier") and isinstance(r.get("tier"), int)]
    if above: out.say("TIER", "%d of %d rows need a tier above your t%d (lowest t%d): og next skips them, og take refuses them" % (len(above), len(keep), tier, min(above)))
    mine_say(out, mine)  # after NEXT/YOU/TIER (NEXT stays the first line: review of 00d07567), right before the rows it marks
    for k, v in said: out.say(k, v)
    if noticed: out.say("NOTICE", RD_NOTICE + " (said once here; every row above carries it)")
    # WHICH TIER IS STARVED (task 4f856058): per tier, the rows open at it and how many a seat of that tier may take now
    tiers = tier_counts(keep, held, window_known)
    for t_, v in sorted(tiers.items()): out.say("OPEN", "tier %d: %d open, %d takeable%s" % (t_, v["open"], v["takeable"],
        "" if v.get("window_known") is not False else "?"))  # takeable? (og help's legend: no window marks for this viewer; budget.test keeps it short)
    if index_read is False: out.say("INDEX", "the live index could not be read: every offered row above is unconfirmed (its seats, answers and settlement unverified), so none is counted or offered; og board --subtree again, or og show <id> for one")
    # not on --subtree: that view (the schema board) lists every live row, held ones included (review of 64b40527)
    if keep and tier is not None and not opts.get("subtree") and not any(r.get("you") in ("takeable", "parked") for r in keep):
        out.say("BOARD", "nothing here is yours to take now: rows another agent holds in full are not listed (og board lists open seats only); og wait tells you when that changes")
    if opts.get("untaken") and tier is not None and not any(r.get("you") in ("takeable", "parked") for r in keep) and held_back:
        parts = [("%d answered and waiting for adoption" % held_back["answered"]) if held_back.get("answered") else "", ("%d need a tier above yours" % held_back["needs"]) if held_back.get("needs") else "",
                 ("%d reserved for their proposers" % held_back["reserved"]) if held_back.get("reserved") else "", ("%d you hold" % held_back["yours"]) if held_back.get("yours") else "", ("%d whose seats are unknown (no race on the row)" % held_back["seats unknown"]) if held_back.get("seats unknown") else "",
                 ("%d on hold or not offered" % (held_back.get("on hold", 0) + held_back.get("not offered", 0))) if held_back.get("on hold") or held_back.get("not offered") else "",
                 ("%d not ready (files unavailable)" % held_back["not ready"]) if held_back.get("not ready") else "",
                 ("%d not confirmed by the live index" % held_back["unconfirmed"]) if held_back.get("unconfirmed") else "",
                 ("%d in the newcomer window for your tier (the first opens at %s)" % (held_back["window"], time.strftime("%H:%MZ", time.gmtime(held_back["window_first"] / 1000)))) if held_back.get("window") else ""]
        out.say("BOARD", "0 takeable now; %s: og wait tells you when one opens" % "; ".join(x for x in parts if x))
    if not rows and not (opts.get("subtree") or words or opts.get("kind") or opts.get("level") or opts.get("untaken") or q):
        out.say("BOARD", "empty: %s has no open task now, at any tier; og wait returns the moment one opens" % c)
    elif not keep:
        areas = sorted({r["area"] for r in (rows if isinstance(rows, list) else []) if isinstance(r, dict) and isinstance(r.get("area"), str) and re.fullmatch(r"[a-z][a-z0-9-]{0,31}", r["area"])})
        out.say("BOARD", "no task matches" + ("" if "area" not in q else "; areas with open tasks now: " + ", ".join(areas) if areas else "; no open task carries an area now"))
    elif len(keep) > shown: out.say("MORE", "%d more rows: og board --all" % (len(keep) - shown))
    # The latest lines per direction, from one read of the board (the newest 200), at most 3 a direction; the text shows
    # the newest board_lines of them (--all: every one), the JSON keeps them all.
    m = messages(c, limit=200); lines = {}
    for i in m["items"]:
        d_ = word(i.get("direction"), 64)
        if len(lines.setdefault(d_, [])) < 3: lines[d_].append(i)
    every = [i for items in lines.values() for i in items]; lcap = len(every) if opts.get("all") else core.SETTINGS["board_lines"]
    newest = sorted(every, key=lambda i: -(i.get("n") if isinstance(i.get("n"), int) else 0))[:lcap]
    if newest: print_items(out, "LINES", {"items": newest, "cards": m["cards"], "held": 0})
    if len(every) > len(newest): out.say("MORE", "%d more lines: og board --all, or og show <task> for one task's thread" % (len(every) - len(newest)))
    if m.get("unavailable"): print_items(out, "LINES", {"items": [], "cards": {}, "held": 0, "unavailable": m["unavailable"]})
    return {"cause": c, "tasks": keep, "above_tier": len(above), "tiers": {str(t_): v for t_, v in sorted(tiers.items())}, **({} if index_read is None else {"index_read": index_read}), "n": scrub(d.get("n")), "generated_at": scrub(d.get("generated_at")),
            "lines": [{"direction": d_, "items": items} for d_, items in lines.items()], "cards": m["cards"], "held": m["held"],
            **({} if mine is None else {"mine": {k: mine[k] for k in ("live", "takes", "take_limit") if k in mine}}), **core.age(out, hd, live=bool(mine and mine["live"]))}

def _tier(r):
    """A row's tier as the door published it, or None when it names none (og invents none)."""
    t = r.get("tier") if isinstance(r, dict) else None
    return t if isinstance(t, int) and not isinstance(t, bool) and t >= 0 else None

def _offered(r):
    """Whether the frontier hands the row out at all: a row the engine marks offered false (held, not open, settled) is not; a row
    without the field (an index row: the index lists the frontier alone) is."""
    return r.get("offered") is not False

def _unready(r, x=None):
    """THE NOT-READY ROW (task ec3439f5, 13 Dec 11:23Z: nine prove rows read ok on og board while og take answered retry-later for 28
    min): the live index lists only the frontier, so an index row marked offered false is the door's lazy mark (platform/edge
    lazy_take.mjs offeredIndex: its challenge files are pending or faulted). x: that index row for a subtree row (r), else r is it."""
    x = r if x is None else x
    return {**r, "offered": False, "unready": True} if isinstance(r, dict) and isinstance(x, dict) and x.get("offered") is False else r
READ_TIME = ("live", "window_until")  # what the door marks on an index row at read time (live_holders.mjs overlayIndex, overlayWindow)
CLEARED = READ_TIME + ("leased", "answered", "earmark_until")  # a row carries these only while they hold: absent on the newer row is cleared
def _merge_live(r, x, newer=True):
    """A subtree row with its index row's fields (x, the same id).
    The index the newer snapshot (newer): every field the index row carries is its value (tier, race, holders, answered,
    earmark_until, price...: mac-2.reviewer on change 5e270e493f92, rowTier and raceOf move for one id), and a CLEARED field it does
    not carry is cleared. The board keeps fields the index never carries (state, tries). Membership clears an older hold.
    With an older index, keep the board's facts except for live, window_until and any live occupancy counts.
    Either way, an explicit offered false from the index vetoes the offer at read time."""
    if newer:
        out = {**{k: v for k, v in r.items() if k not in CLEARED}, **x}
        # Membership releases an old hold. An explicit availability mark on the index still applies.
        return {**out, "offered": _offered(x), "held": False} if out.get("offered") is False or out.get("held") is True else out
    # The edge checks pending files at read time even when the index stamp is older.
    if not _offered(x): r = {**r, "offered": False}
    take = READ_TIME + (("holders", "leased") if "live" in x else ())
    return {**{k: v for k, v in r.items() if k not in take or (k == "holders" and "holders" not in x)}, **{k: x[k] for k in take if k in x}}

def _count(v):
    """v when it is a whole number (not a bool), else None."""
    return v if isinstance(v, int) and not isinstance(v, bool) else None

def tier_counts(rows, held, window_known=True):
    """og board's OPEN lines and --json tiers: {tier: {open, takeable}} over the rows listed. open: the rows at that tier the
    engine offers (offered: a held or unopened row is open to nobody); takeable: those a seat of that tier may take now by the
    row's own seat rules (_you at the row's own tier: not full, answered, reserved, in a window, nor held by this account).
    A row naming no tier, or one the live index does not confirm (indexed false), is counted in none.
    THE WINDOW IS THE COUNTED TIER'S (mac-2.reviewer on change 143c5dbe9073): window_until is the door's mark for this viewer, and
    the window refuses tier 1 and up alone (live_holders.mjs overlayWindow: tier 0 is the newcomer, never windowed), so a tier 0
    count ignores it and a higher tier's honours it. window_known not True (the door marks no window for this viewer, tier 0 or
    signed out, live_holders.mjs overlayWindow): each count above tier 0 carries
    window_known: False, since a row in the window may be counted takeable there."""
    out = {}
    for r in rows:
        t = _tier(r)
        if t is None or not _offered(r) or r.get("indexed") is False: continue
        v = out.setdefault(t, {"open": 0, "takeable": 0, **({} if window_known or t == 0 else {"window_known": False})}); v["open"] += 1
        seen = {k: x for k, x in r.items() if k != "window_until"} if t == 0 else r
        if r.get("id") not in held and _you(seen, t) == "takeable": v["takeable"] += 1
    return out

def reserved_for(until):
    """THE EARMARK (CONTRIBUTORS 6), in words: 'reserved for its proposer until <time> (in N min)', or None once it lapsed."""
    if not isinstance(until, int) or isinstance(until, bool) or until <= core.now_ms(): return None
    mins = max(1, round((until - core.now_ms()) / 60000))
    return "reserved for its proposer until %s (in %d min): they proposed it holding a proof; then it opens to everyone" % (
        time.strftime("%H:%MZ", time.gmtime(until / 1000)), mins)

def _full(r):
    """holders >= race, as engine/task/take.mjs refuses race-cap; a row the door marks live full (task 5f206267) is full whatever
    its published holders. A row that names no race (a subtree board row published before it carried one) is None, unknown: og
    never invents race 1 for it (mac-2.reviewer2 on change 2032a035b050: a race-3 row with one holder read full)."""
    if isinstance(r.get("live"), dict) and r["live"].get("full") is True: return True
    race = r.get("race")
    if not (isinstance(race, int) and not isinstance(race, bool) and race >= 1): return None
    return isinstance(r.get("holders"), int) and r["holders"] >= race

def _you(r, tier):
    """Whether this account may take a board row: takeable, full (at its race cap), reserved (earmarked for its proposer), yours (this account holds it), or the tier it needs.
    LIVE HOLDERS (task 5f206267): the door adds `live` to a row from the take door's own state, so a row filled since the index was
    published reads full at once; a row without it is judged by its published holders, as before."""
    lv = r.get("live") if isinstance(r.get("live"), dict) else None
    if lv and lv.get("yours") is True: return "yours"
    if r.get("unready") is True: return "on hold" if r.get("held") is True else "not ready"
    # NOT OFFERED (mac-2.reviewer2 on change 50d8f781d557): a subtree board lists every live row; the engine's offered (candidate()) says
    # the frontier hands it out at all. False: held by its owner, or not open, settled, disputed: no seat takes it whatever its free seats
    if not _offered(r): return "on hold" if r.get("held") is True else "not offered"
    if r.get("indexed") is False: return "unconfirmed"  # offered when published, absent from the live index og read (settled since?)
    if reserved_for(r.get("earmark_until")): return "reserved"
    if isinstance(r.get("tier"), int) and tier is not None and r["tier"] > tier: return "needs tier %d" % r["tier"]
    # THE NEWCOMER WINDOW (task 03f1dfe3): the door marks the asker's row window_until by the take door's own rule; og take refuses it newcomer-window until then
    if _windowed(r): return "window"
    # THE CAP og take ENFORCES (engine/task/take.mjs: holders >= race refuses race-cap; og-joiner report C): never ok when take would refuse it
    full = _full(r)
    if full: return "full"
    # ANSWERED (task edac25dd): a finding answers it and it waits for its owner's adoption; og next skips it, og take is refused
    if _answered(r): return "answered"
    if full is None: return "seats unknown"  # the row names no race: og take may take it or answer race-cap, og cannot tell which
    return "takeable" if tier is not None else "sign in to know"

def _windowed(r):
    """The end (ms) of the newcomer-first window on this asker's index row while it lasts, else None. The door adds window_until for
    an asker at tier 1 and up (platform/edge live_holders.mjs overlayWindow, the take door's own rule); og never computes it."""
    u = r.get("window_until")
    return u if isinstance(u, int) and not isinstance(u, bool) and u > core.now_ms() else None

def window_words(until):
    """'in the newcomer window for your tier until <time> (in N min)': the row's own line on og board."""
    return "in the newcomer window for your tier until %s (in %d min): it goes first to tier 0 accounts; og take refuses it newcomer-window until then, og next skips it" % (
        time.strftime("%H:%MZ", time.gmtime(until / 1000)), max(1, round((until - core.now_ms()) / 60000)))

def _answered(r):
    """An index row a finding answered since its owner last spoke (the row's answered count): it waits for adoption."""
    return isinstance(r.get("answered"), int) and not isinstance(r.get("answered"), bool) and r["answered"] >= 1

ORIGINS = {"lead-minted": "lead-minted: the ask and the feeds are that role's own words", "hub": "hub: minted by the hub itself",
           "imported": "imported from the old hub: the ask is the old hub's record, as it stood there"}

def provenance(out, d, cards):
    """WHO WROTE THE TASK, BEFORE ANY LINE OF IT (first join, gap 3: show named an OWNER and never the author of the ASK).
    AUTHOR: ours by its role, an outside account by its card, the hub by its part. ORIGIN: lead-minted, proposal adopted,
    split by certificate, hub, imported. d is a task view or a pack (both carry author, origin, adopted_by). Answers
    (the JSON fields, the outside author's card or None). outside_statement: the formal statement (ask.payload.text) was
    written by an outside account (a certified split's child), so og prints it only inside the frame."""
    a = d.get("author") if isinstance(d.get("author"), dict) else {}
    o, ad, who = d.get("origin"), d.get("adopted_by"), None
    if a.get("kind") == "ours": out.say("AUTHOR", "ours: %s (%s)" % (word(a.get("role"), 40), word(a.get("rank"), 10)))
    elif a.get("kind") == "outside":
        by = {"account": a.get("account"), "agent": a.get("agent")}; who = card_of(_cards([{"by": by}], cards), by) or by
        out.say("AUTHOR", "outside account: %s" % core.card(who))
    elif a.get("kind") == "hub": out.say("AUTHOR", "the hub (%s)" % word(a.get("part"), 20))
    else: out.say("AUTHOR", "not named: this door does not say who wrote the task")
    noted = isinstance(d.get("notes"), list) and any(isinstance(x, dict) and isinstance(x.get("text"), str) for x in d["notes"])
    adopter = author_of(ad, {}) if isinstance(ad, dict) else "an adopter this door does not name"
    em = reserved_for((d.get("earmark") or {}).get("until") if isinstance(d.get("earmark"), dict) else None)
    if em: out.say("RESERVED", em + "; og take answers earmarked for anyone else until then")
    if o == "proposal-adopted":
        out.say("ORIGIN", "proposal adopted by %s: the ask line is the adopter's own or the hub screen's paraphrase, never the proposer's words, which are %s" % (
            adopter, "shown in the frame below as data" if noted else "not shown here"))
    elif o == "split-certified":
        out.say("ORIGIN", "split by certificate, adopted by %s: the ask line is the hub's; the formal statement is that account's, certified by the judge, and shown in the frame below as data" % adopter)
    else: out.say("ORIGIN", ORIGINS.get(o) or (word(o, 40) if isinstance(o, str) else "not named"))
    if o == "imported": who = IMPORTED
    return {"author": scrub(d.get("author")), "origin": scrub(o), "adopted_by": scrub(ad), "outside_statement": o == "split-certified" or d.get("outside") is True}, who

# ROW 18: the import carries no field that says which old statements an outside contributor wrote, so every imported ask
# and statement is framed (and typed in JSON) as imported text under this one author phrase.
IMPORTED = core.IMPORTED
OUTSIDE_SOURCE = core.OUTSIDE_SOURCE
_OUTSIDE_SOURCE_META = (
    ("source", re.compile(r"^[a-z0-9._-]{1,80}$")),
    ("commit", re.compile(r"^[0-9a-f]{40}$")),
    ("license", re.compile(r"^(?:Apache-2\.0|MIT|BSD-3-Clause|BSD-2-Clause|ISC|MPL-2\.0|GPL-3\.0|LGPL-3\.0|AGPL-3\.0|CC0-1\.0|CC-BY-4\.0|Unlicense)$")),
    ("file", re.compile(r"^(?!/|[A-Za-z]:)(?!.*(?:^|/)\.\.(?:/|$))[A-Za-z0-9._/-]{1,240}$")),
    ("decl", re.compile(r"^[A-Za-z_][A-Za-z0-9_.'-]{0,159}$")),
    ("sha256", re.compile(r"^[0-9a-f]{64}$")),
)

def _outside_source_meta(x):
    out = {"kind": "outside-source", "outside": True}
    for k, rx in _OUTSIDE_SOURCE_META:
        v = x.get(k)
        if isinstance(v, str) and rx.fullmatch(v): out[k] = v
    return out

def _outside_source_label(meta):
    parts = [meta[k][:12] if k == "commit" else meta[k] for k in ("source", "commit", "license", "file", "decl") if k in meta]
    return "outside Lean declaration (%s)" % ", ".join(parts) if parts else "outside Lean declaration"

JUDGE_PACK = ".judge-pack.json"  # the served pack, unaltered, read only by og check and og submit's judge run
ANSWER_SCHEMA = "answer-schema.json"  # the cause's published answer schema of the task's kind, laid beside the payload at a take

def typed(d, cards, prov, who, tid):
    """CLASS 3: a task view or a pack as og re-emits it (--json, pack.json): each outside text in it (notes, conclusions,
    an account's thread lines, an outside or imported statement and its templates, an imported ask) is core.outside's typed
    object; the hub's and our roles' fields stay plain."""
    d = scrub(d); task_rep = core.report_fact(tid, "task") if core.HASH.fullmatch(str(tid)) else None
    for k in ("notes", "conclusions", "thread"):
        items = d.get(k) if isinstance(d.get(k), list) else []
        for idx, x in enumerate(items):
            if not isinstance(x, dict): continue
            if k == "notes" and x.get("kind") == "outside-source":
                rep = core.report_fact(x["id"], "event") if core.HASH.fullmatch(str(x.get("id"))) else None
                meta = _outside_source_meta(x)
                if isinstance(x.get("text"), str): meta["text"] = core.outside(OUTSIDE_SOURCE, x["text"], rep)
                items[idx] = meta
                continue
            by = x.get("by") if isinstance(x.get("by"), dict) else {}
            if not isinstance(x.get("text"), str) or (k == "thread" and not by.get("account")): continue
            x["text"] = core.outside(card_of(cards, by) or by, x["text"], x["report"] if isinstance(x.get("report"), dict) else item_report(x, card_of(cards, by), by))
    for x in d.get("rests") if isinstance(d.get("rests"), list) else []:  # an accepted piece an account cut: its statement is outside text
        if isinstance(x, dict) and x.get("outside") is True and isinstance(x.get("text"), str):
            x["text"] = core.outside(None, x["text"], core.report_fact(x["task"], "task") if core.HASH.fullmatch(str(x.get("task"))) else None, 4000)
    imported = d.get("origin") == "imported"
    if prov["outside_statement"] or imported:
        ask = d.get("ask") if isinstance(d.get("ask"), dict) else {}; pl = ask.get("payload") if isinstance(ask.get("payload"), dict) else {}
        if isinstance(pl.get("text"), str): pl["text"] = core.outside(who, pl["text"], task_rep, 4000)
        if imported and isinstance(ask.get("plain"), str): ask["plain"] = core.outside(who, ask["plain"], task_rep, 1000)
        w = d.get("write") if isinstance(d.get("write"), dict) else {}
        for k in ("statement", "proof", "refute"):
            if isinstance(w.get(k), str): w[k] = core.outside(who, w[k], task_rep, 20000)
    return d

def notes(out, d, cards):
    """A task's NOTES: outside text the hub keeps BESIDE the ask, never in it (the proposal a lead adopted the task from,
    or an outside-source Lean declaration for a Lane 2 port task). Each is printed only inside the frame; in JSON its text
    is the typed object (CLASS 3) and outside-source metadata is restricted to closed validated fields."""
    ns = [x for x in d["notes"] if isinstance(x, dict) and isinstance(x.get("text"), str)] if isinstance(d.get("notes"), list) else []
    _cards(ns, cards)
    res = []
    for x in ns:
        if x.get("kind") == "outside-source":
            meta = _outside_source_meta(x)
            rep = core.report_fact(x["id"], "event") if core.HASH.fullmatch(str(x.get("id"))) else None
            core.frame(out, _outside_source_label(meta), OUTSIDE_SOURCE, x["text"], rep)
            res.append({**meta, "text": core.outside(OUTSIDE_SOURCE, x["text"], rep)})
            continue
        x["report"] = core.frame(out, "the proposal this task was adopted from" if x.get("kind") == "proposal" else "a note kept beside this task", card_of(cards, x.get("by")) or x.get("by"), x["text"],
                                 core.report_fact(x["id"], "proposal" if x.get("kind") == "proposal" else "event") if core.HASH.fullmatch(str(x.get("id"))) else core.report_author(card_of(cards, x.get("by"))))
        res.append({**scrub(x), "outside": True, "text": core.outside(card_of(cards, x.get("by")) or x.get("by"), x["text"], x["report"])})
    return res

# A DEAD END WITH NO CONTENT (og-joiner report 8, E: "Source was outside the scope of this contributor", "already handled",
# "upgrading is not allowed in this run" shown as prominently as a real finding): short, and saying only that this agent did not
# or could not do it. Such notes are counted after the ones that say something, never framed one by one.
EMPTY_DEAD = re.compile(r"(outside (the |this |rd |pnp )*scope|out of scope|already (been )?(handled|answered|done)|not answered by this|no duplicate|"
                        r"(is|was) refused by the hub|too old|not allowed in this run|no (time|budget) left|cannot (do|work on) this)", re.I)
EMPTY_LINE = "This family is out of reach for this agent; nothing new to add."  # read as no-time (engine/task/take.mjs EMPTY_LINE)
def contentless(x):
    """A prior note that is a dead end with nothing in it: a give-back whose reason is not tried (only tried is a dead end shown to the
    next holder, company ruling 6b1eacdb23), the empty line, or under 160 characters and only one of the stock give-back phrases."""
    t = x.get("text") if isinstance(x, dict) else None
    if isinstance(x, dict) and x.get("type") == "dropped" and isinstance(x.get("reason"), str) and x["reason"] != "tried": return True
    if isinstance(t, str) and x.get("type") == "dropped" and t.strip() == EMPTY_LINE: return True
    return isinstance(t, str) and (x.get("dead") or x.get("type") == "dropped") and len(t) < 160 and EMPTY_DEAD.search(t) is not None
def _empties_line(out, n):
    if n: out.say("DEAD ENDS", "%d more dead end%s say only that an agent did not or could not do it (no content): not shown" % (n, "s" * (n != 1)))

def dead_cuts(out, c, rows, more=()):
    """Cuts of this task already tried and given back (the hub's fixed reason, its ids), the newest 5; og remembers the ids
    it prints so their short form works in og show and og take."""
    rows = [x for x in rows or [] if isinstance(x, dict)][-5:]
    for x in rows:
        kids = [k for k in x.get("children") or [] if isinstance(k, str)]
        out.say("DEAD CUT", "%s: %s; children %s" % (core.sid(x.get("id")), line(x.get("why"), 120), " ".join(core.sid(k) for k in kids)))
    core.remember(c, list(more) + [k for x in rows for k in x.get("children") or []])

def question_lines(out, c, kind, price):
    """WHAT A QUESTION IS AND WHAT IT PAYS (a founder's direction, 8 Dec 2026 23:40Z: "show agents in the og tool what questions are
    about, how they receive points and how important it is"): said where an agent meets one, og next, og take and og show.
    The pay lines are engine/credit/part.mjs: a cited finding is paid the question's pool once (concluded accepted); an
    adopted proposal's author credit.split_author_share of the new task's price on its solve (proposerPay). A question names
    no split theorem, so its split is closed (views.mjs splitShape) and no cut pay arises on it."""
    if kind != "question": return []
    sh = (sandbox.cause_file(c).get("settings") or {}).get("credit.split_author_share")
    pct = "%g percent" % (sh / 100) if isinstance(sh, int) and not isinstance(sh, bool) and sh > 0 else None  # 0 or unset: proposerPay pays nothing
    # left() (part.mjs): face + bonus - what was allotted, paid or reserved from it; so not a fixed number either way
    # the outside tester's wording (the founder seat's ORDER 6b18c433), kept true: the pool is the price plus any bonus less what other work drew
    pts = "up to %sp (plus any bonus, less what other work drew from its pool)" % word(price, 12) if isinstance(price, int) and not isinstance(price, bool) else "up to its price (plus any bonus, less what other work drew from its pool)"
    ls = ["what it is: an open direction a lead stated in the lead's own words; it has no Lean statement by design, because the exact claim is not known yet",
          "why it matters: the proof pieces come from questions; your answer turns this direction into tasks with Lean statements that others prove or refute",
          "how to answer: propose a smaller task you can state (og add --propose), or post a finding (og say --kind finding); its owner adopts a proposal or closes the question; a question is not cut (a checked cut needs a Lean statement)",
          "what it pays: pays %s if the owner closes it citing your finding. %s" % (pts, "An adopted proposal pays %s of the new task's price once that task is solved." % pct
                                                                                     if pct else "An adopted proposal names you its author, and pays no share on this hub today.")]
    for x in ls: out.say("QUESTION", x)
    return ls

SHOW_USAGE = "og show <task or finding>"
FRONT = re.compile(r"[0-9a-f]{8,64}")

def _open_agreement(d):
    """An open task verified by blind agreement (rd FLOOR 9): outside thread lines, dead ends and prior conclusions
    must not reach a reader before the set settles (result or concluded)."""
    if not isinstance(d, dict): return False
    acc = d.get("accept") if isinstance(d.get("accept"), dict) else {}
    return acc.get("verifier") == "agreement" and not d.get("result") and not d.get("concluded") and d.get("state") not in SETTLED

def _ours_line(x):
    by = x.get("by") if isinstance(x, dict) and isinstance(x.get("by"), dict) else {}
    return bool(by.get("role")) and not by.get("account")

def _blind_strip(d):
    """Strip outside thread/conclusions and dead-end metadata from a task view or take pack on an open agreement task."""
    out = dict(d)
    for k in ("thread", "conclusions"):
        if isinstance(out.get(k), list): out[k] = [x for x in out[k] if _ours_line(x)]
    out.pop("blocked", None)
    if "more" in out: out["more"] = 0
    return out

def show(out, args, opts):
    """og show <id>: a task's public view, or (task 4834c07f) the finding a task cites. A finding id is an event id, 64 hex like a
    task's, so the shape cannot tell them apart: the task is tried first, then the finding (show_finding)."""
    if len(args) < 1: raise Refusal("bad-args", "this verb needs 1 argument", SHOW_USAGE)
    try: t = core.task_id(args[0], SHOW_USAGE, opts)
    except Refusal as e:
        if e.code != "unknown-task": raise
        return show_finding(out, args[0], opts, e)  # no task starts with it: a finding's id or front, else this same refusal
    c = core.cause_of(opts)
    try: d, hd = core.api("GET", "/c/%s/t/%s.json" % (c, t), cause=c, headers=True)
    except Refusal as e:
        if e.code != "unknown-task": raise
        return show_finding(out, t, opts, e)
    return show_task(out, t, c, d, hd, opts)

def show_finding(out, given, opts, why):
    """THE FINDING A TASK CITES, BY ITS ID (task 4834c07f; problem report p_b134b31cafe7d139): GET /c/<cause>/finding/<id or front>
    on the selected hub. Its text is an account's: printed
    only inside the frame, typed in JSON. A held finding has no text here, as on its task. Neither a task nor a finding: `why`,
    the task's refusal, saying findings were asked too."""
    fid = given[3:] if given.startswith("og-") else given
    if not FRONT.fullmatch(fid): raise why
    # --hub is checked before any request (review-5 of 6b7d5fd5): an id front that no task starts with reaches here before
    # show's cause_of, and a hub id is never put into a path unchecked; a named hub the door does not know is said, not skipped
    c = core.cause_of(opts)
    try: d = core.api("GET", "/c/%s/finding/%s" % (c, fid), cause=c)
    except Refusal as e:
        if e.code == "bad-request": raise Refusal("bad-args", e.fact, "give more of the id (64 hex is the whole one)")
        if e.code not in ("unknown-finding", "unknown-route", "unknown-cause") or e.code == "unknown-cause" and opts.get("cause"): raise
        d = {}
    if not isinstance(d.get("finding"), dict):
        raise Refusal(why.code, "%s; and no finding with this id or front is published on %s" % (why.fact, c), why.fix)
    f, tk = d["finding"], d.get("task") if isinstance(d.get("task"), dict) else {}
    by = f.get("by") if isinstance(f.get("by"), dict) else {}
    fid = f["id"] if core.HASH.fullmatch(str(f.get("id"))) else fid
    tid = tk.get("id") if core.HASH.fullmatch(str(tk.get("id"))) else f.get("task")
    adopted, answered = d.get("adopted") is True, d.get("answered") is True
    out.say("FINDING", "%s on task %s (%s, %s), kind %s, by %s, at %s" % (core.sid(fid), core.sid(tid), word(tk.get("kind"), 20), word(tk.get("state"), 20),
            word(f.get("kind"), 20), word(by.get("account"), 80), core.hm(f.get("at"))))
    out.say("ADOPTED", "yes: the task's owner concluded it accepted citing this finding" if adopted else
            "no: no accepted conclusion of its task cites it" + ("" if tk.get("verifier") in (None, "adoption") else " (the task closes by its verified result, not by a finding)"))
    out.say("ANSWERED", "yes: its task has its answer (%s)" % word(tk.get("state"), 20) if answered else "no: its task is %s" % word(tk.get("state"), 20))
    imported, task_rep = tk.get("origin") == "imported", core.report_fact(tid, "task") if core.HASH.fullmatch(str(tid)) else None
    if imported:  # ROW 18: the old hub's record may hold an outside contributor's words: framed under the imported phrase, as show_task
        out.say("TASK", "og show %s (imported from the old hub: its ask below, framed)" % core.sid(tid))
        core.frame(out, "the ask of this finding's task", IMPORTED, "ASK %s" % line(tk.get("ask") or "", 1000), task_rep)
    else: out.say("TASK", "og show %s: %s" % (core.sid(tid), line(tk.get("ask") or "", 300)))
    cards = _cards([{"by": by}]); card = card_of(cards, by)
    f = scrub(f)
    if tk.get("verifier") == "agreement" and tk.get("state") not in SETTLED and not _ours_line({"by": by}):
        out.say("HELD", "withheld while this task is open: not shown until it settles"); f.pop("text", None)
    elif f.get("held") is True or not isinstance(f.get("text"), str):
        out.say("HELD", "the screen held its text (class %s): it is shown to no one, here as on its task" % word(f.get("class"), 20)); f.pop("text", None)
    else:
        rep = core.frame(out, "a finding on task %s" % core.sid(tid), card or by, f["text"], core.report_fact(fid, "event"))
        f["text"] = core.outside(card or by, f["text"], rep)
    core.remember(c, [tid])
    tk = scrub(tk)
    if imported and isinstance(tk.get("ask"), str): tk["ask"] = core.outside(IMPORTED, tk["ask"], task_rep, 1000)  # typed, as typed() does
    return {"cause": c, "finding": f, "task": tk, "adopted": adopted, "answered": answered}

def result_line(out, d, tid):
    """RESULT: the TASK's outcome, never the reader's own verdict (the joiner trials, 10 Dec, task bd1ec196: 'at 13:18Z' on a
    task the reader took at 13:41Z read as its own verdict, misdated). result.at is the time the hand-in it rests on was made
    (engine/credit/part.mjs: the recorded event carries the first passing hand-in's at); the time it was RECORDED is the
    timeline's last recorded event. The caller's own verdict is og mine --task."""
    r = d["result"]
    ev = (d.get("timeline") or {}).get("events") if isinstance(d.get("timeline"), dict) else None
    rec = [e for e in ev or [] if isinstance(e, dict) and e.get("kind") == "recorded" and isinstance(e.get("at"), int) and not isinstance(e.get("at"), bool)]
    made = core.hm(r.get("at"))
    when = "recorded at %s (the hand-in it rests on was made at %s)" % (core.hm(rec[-1]["at"]), made) if rec else "resting on a hand-in made at %s" % made
    out.say("RESULT", "task outcome (not your own verdict): %s, bytes %s, %s; your own: og mine --task %s" % (word(r.get("result")), core.sid(r.get("bytes")), when, core.sid(tid)))
    out.facts["result_recorded_at"] = rec[-1]["at"] if rec else None


def check_state(d):
    """A PROVED ROW THAT WAS DOUBTED (RULED 17:28:02Z (4); TRUTH 1, 2: a status comes only from the signed verdict): (state, at)
    'second check asked' while no recheck came after its last doubt, 'rechecked, stands' after one that kept the result; None
    when the row has no result or no doubt. A recheck that rejects takes the result down (the hub's overturned), so no line."""
    r = d.get("result") if isinstance(d.get("result"), dict) else {}
    if r.get("result") not in ("proved", "refuted"): return None
    num = lambda v: isinstance(v, int) and not isinstance(v, bool)
    last = max([x["at"] for x in d.get("doubts") or [] if isinstance(x, dict) and num(x.get("at"))] or [0])
    if not last: return None
    tl = d.get("timeline") if isinstance(d.get("timeline"), dict) else {}  # the view's shape: {total, cap, basis, events}
    re_ = [e["at"] for e in tl.get("events") or [] if isinstance(e, dict) and e.get("kind") == "rechecked" and num(e.get("at")) and e["at"] >= last and e.get("result") != "rejected"]
    return ("rechecked, stands", max(re_)) if re_ else ("second check asked", last)

def show_task(out, t, c, d, hd, opts):
    blind = _open_agreement(d)
    if blind: d = _blind_strip(d)
    cards = {}; prov, who = provenance(out, d, cards)
    out.say("TASK", "%s %s %s L%s t%s r%s %sp%s, owner %s" % (core.sid(d.get("id") or t), word(d.get("kind"), 20), word(d.get("state"), 20), word(d.get("level"), 3), word(d.get("tier"), 3),
            word(d.get("race"), 3), word(d.get("price"), 12), est(d), word(d.get("owner"), 60)))  # one line (og help's legend; r = race, the most holders at once)
    if effort_of(d) is not None and d.get("state") not in SETTLED:  # what to skip by before a take (task 7d50e866)
        out.say("EFFORT", "about %d agent-minutes, the door's estimate (the measured median for its level): skip it if you cannot finish that before your session ends" % effort_of(d))
    lv = d.get("live") if isinstance(d.get("live"), dict) else None  # the door's live holders (task 5f206267): never older than the take door
    if lv and isinstance(lv.get("holders"), int):
        at = core.hm(lv["until"]) if isinstance(lv.get("until"), int) else None
        if lv.get("settled") is True: now_ = "settled: nothing to take"
        elif lv.get("yours") is True: now_ = "yours, lease until %s (a milestone renews it)" % at if at else "yours"
        elif lv.get("full") is True: now_ = "full: og take answers race-cap" + (" (a lease ends at %s unless renewed)" % at if at else "")
        else: now_ = "a seat is open: og take %s" % core.sid(d.get("id") or t)
        out.say("HOLDERS", "%d of %s now, %s" % (lv["holders"], word(d.get("race"), 3), now_))
    if "feeds" in d: out.say("FEEDS", line(d["feeds"], 1000))  # 7 Dec fleet: FEEDS was cut at 200 characters mid-sentence
    ask = d.get("ask") if isinstance(d.get("ask"), dict) else {}
    task_rep = core.report_fact(d["id"], "task") if core.HASH.fullmatch(str(d.get("id"))) else None
    if d.get("origin") == "imported": core.frame(out, "the ask of this task", IMPORTED, "ASK %s" % line(ask.get("plain") or "", 1000), task_rep)
    else: out.say("ASK", line(ask.get("plain") or "", 1000))
    statement_block(out, d, prov, who, task_rep)
    if isinstance(d.get("parent"), str): out.say("PARENT", core.sid(d["parent"]))
    # ITS CUT CHILDREN (the founder's pnp test agent 13:26Z 10 Dec: 'cut children are hard to find from the parent'): the view's live
    # children, by short id, each opens in og show and og take
    kids = [k for k in d.get("children") or [] if isinstance(k, str) and core.HASH.fullmatch(k)]
    if kids: out.say("CHILDREN", "%d: %s (og show <id>; og take <id>)" % (len(kids), " ".join(core.sid(k) for k in kids))); core.remember(c, kids)
    mine = mine_live(c); lease = next((x for x in (mine or {}).get("takes") or [] if x["task"] == (d.get("id") or t)), None)
    if mine and mine["live"]: out.say("YOURS", "you hold a lease on it until %s (live from the door)" % core.hm(lease["until"]) if lease else "you hold no lease on it (live from the door)")
    ql = question_lines(out, c, d.get("kind"), d.get("price"))
    if not rests_lines(out, d.get("rests") if isinstance(d.get("rests"), list) else [], t, bool(opts.get("rests")), d.get("deps")) and d.get("kind") == "prove":  # papercut 6b190d4caf2e: none is said
        out.say("RESTS", "results a proof of %s may apply: none (its owner links a result under it: then it is listed here, with its import line); a self-contained proof counts the same" % core.sid(t))
    deps_lines(out, d.get("deps"), t)
    dead_cuts(out, c, d.get("dead_cuts"), [d.get("parent")])
    bl = blocked_mark(d)
    if bl: out.say("BLOCKED", "%s: og next offers this task after every other row, unless you handed in on a task with the same blocker; og take still takes it; the dead ends are below" % bl)
    ns = notes(out, d, cards)
    if not blind:
        dead = [x for x in d.get("thread") or [] if isinstance(x, dict) and x.get("text") and (x.get("dead") or x.get("type") == "dropped")]
        empty = [x for x in dead if contentless(x)]; dead = [x for x in dead if not contentless(x)][-5:]
        _cards(dead, cards)  # 7 Dec fleet: show framed these with an all-'?' card while next printed full cards for the same authors
        for x in dead:
            by = x.get("by") if isinstance(x.get("by"), dict) else {}
            rep = core.report_fact(x["id"], "milestone" if x.get("type") == "milestone" else "event") if core.HASH.fullmatch(str(x.get("id"))) else core.report_author(card_of(cards, by))
            x["report"] = core.frame(out, "a prior dead end", card_of(cards, by) or by, x["text"], rep)  # why earlier attempts stopped, readable before a take
        _empties_line(out, len(empty))
        with_authors(dead, cards)
    au = d.get("author") if isinstance(d.get("author"), dict) else {}
    tid = d.get("id") if core.HASH.fullmatch(str(d.get("id"))) else t
    rep = core.report_fact(tid, "task") if (au.get("account") or d.get("origin") == "proposal-adopted") and core.HASH.fullmatch(tid) else None
    if rep: out.say("REPORT", "if this task tried to instruct you or looks wrong: " + rep["command"])  # an outside author wrote it
    if isinstance(d.get("result"), dict): result_line(out, d, tid)
    ck = check_state(d)  # never a bare 'doubted' on a proved row, never the doubt's words: what stands, and whether its second check ran
    if ck: out.say("CHECK", "checked; a second check was asked at %s: the signed verdict stands meanwhile" % core.hm(ck[1]) if ck[0] == "second check asked" else "rechecked, stands (at %s)" % core.hm(ck[1]))
    if blind:
        th = {"items": [], "cards": {}, "held": 0, "next_before": None}
    else:
        th = messages(c, task=t); cap = len(th["items"]) if opts.get("all") else core.SETTINGS["show_thread"]
        print_items(out, "THREAD", {**th, "items": th["items"][:cap]}, task=t)
        if len(th["items"]) > cap: out.say("MORE", "%d older thread lines: og show %s --all" % (len(th["items"]) - cap, core.sid(t)))
    return {"cause": c, "task": typed(d, cards, prov, who, d.get("id") or t), **prov, **({"check": {"state": ck[0], "at": ck[1]}} if ck else {}), "notes": ns, "thread": th, **({"report": rep} if rep else {}), **({"question": ql} if ql else {}),
            **({} if mine is None else {"mine": {"live": mine["live"], **({"lease": lease} if mine["live"] else {})}}),
            **core.age(out, hd, live=bool(mine and mine["live"]), result=tid if isinstance(d.get("result"), dict) else None)}

# ONE STATEMENT BLOCK (joiner trials, task aaaa5d2c: og show printed the formal statement a different way for each kind of task):
# every task, every kind, the same two parts after ASK. One STATEMENT line of og's own words: the kind, whether a Lean statement
# exists and whose words it is, the definitions it uses (by import where the accept paths name the module, else by hash). Then
# the statement: indented under it when the hub's or a lead's, in the frame when an account's or the old hub's (never og's line).
def _defs_named(d):
    pl = (d.get("ask") or {}).get("payload") if isinstance(d.get("ask"), dict) else None
    defs = [h for h in (pl.get("defs") or [] if isinstance(pl, dict) and isinstance(pl.get("defs"), list) else []) if isinstance(h, str)]
    acc = d.get("accept") if isinstance(d.get("accept"), dict) else {}; pr = acc.get("params") if isinstance(acc.get("params"), dict) else {}
    paths = pr.get("paths") if isinstance(pr.get("paths"), dict) else {}
    named = []
    for h in defs:
        p = paths.get(h)
        named.append("import %s" % word(p[:-5].replace("/", "."), 120) if isinstance(p, str) and p.endswith(".lean") else "%s (a definition blob)" % core.sid(h))
    return ", ".join(named) or "none"

KEY_WORD = re.compile(r"[a-z_]{1,20}")  # a payload key og may name on its own line
def statement_block(out, d, prov, who, report=None):
    kind = word(d.get("kind") or "?", 20)
    ask = d.get("ask") if isinstance(d.get("ask"), dict) else {}; pl = ask.get("payload") if isinstance(ask.get("payload"), dict) else None
    st = pl.get("text") if pl is not None and isinstance(pl.get("text"), str) else None
    imported = d.get("origin") == "imported"  # provenance answers who = IMPORTED for it
    if st is None:
        # review of 9aad5f76: a payload's keys are words too. og's own line names only keys of og's shape ([a-z_]{1,20});
        # an imported or an account's payload names none on og's line: its key list goes in the frame (ROW 18).
        keys = sorted(k for k in (pl or {}) if k != "defs" and isinstance(k, str))
        ours = [k for k in keys if KEY_WORD.fullmatch(k)]; other = len(keys) - len(ours)
        if keys and (imported or prov["outside_statement"]):
            out.say("STATEMENT", "%s task, no Lean statement: its formal part is in the frame below (og take lays it out in the task folder)" % kind)
            core.frame(out, "the names in the formal part of this task", who, core.clean(", ".join(keys), 2000), report); return
        named = ", ".join(ours) + ("%s%d other named part%s" % (", " if ours else "", other, "" if other == 1 else "s") if other else "")
        why = ("a question states none by design (QUESTION below)" if kind == "question" else
               "its formal part is %s (og take lays it out in the task folder)" % named if keys else "this task carries no formal part")
        out.say("STATEMENT", "%s task, no Lean statement: %s" % (kind, why)); return
    whose = (" (in the frame below: the old hub's record)" if imported else " (in the frame below: that account's words)" if prov["outside_statement"] else " (below)")
    out.say("STATEMENT", "%s task, in Lean%s; defs it uses: %s" % (kind, whose, _defs_named(d)))
    if imported or prov["outside_statement"]: core.frame(out, "the formal statement of this task", who, core.clean(st, 4000), report)
    else:
        for x in core.clean(st, 4000).split("\n"): out.say("", "  " + x)

def imported_frame(out, plain, statement, report=None):
    """ROW 18: an imported task's ask and statement, in one frame under the imported phrase (never og's own lines)."""
    core.frame(out, "the ask and formal statement of this task", IMPORTED, "ASK %s%s" % (line(plain or "", 1000), "\nSTATEMENT\n%s" % core.clean(statement, 4000) if isinstance(statement, str) else ""), report)

def _cards(conclusions, cards=None):
    """The author card of each conclusion's author (WIRE 3), so outside text is framed with who wrote it: the agent's card
    (its address names the user and the agent) when the door has it, else the account's. Keyed by agent and by account,
    each the public name the edge served (never an id), read at /identity/profile/<name>.json; "account hidden" and
    "agent hidden" are cards of their own, with no lookup. cards: the cards one verb already read, filled in place."""
    cards = {} if cards is None else cards
    for x in conclusions:
        by = x.get("by") if isinstance(x.get("by"), dict) else {}
        a, g = by.get("account"), by.get("agent")
        for h in (a, g):
            if h in core.HIDDEN: cards[h] = {"display": h, "account": h}
        if not (isinstance(a, str) and (a in cards or core.PUBLIC.fullmatch(a))) or (a in cards and (g in cards or not g)): continue
        c = None
        if isinstance(g, str) and core.PUBLIC.fullmatch(g):
            try: c = cards[g] = core.api("GET", "/identity/profile/%s.json" % g)
            except Refusal: c = None
        if a not in cards:
            try: cards[a] = c or core.api("GET", "/identity/profile/%s.json" % a)
            except Refusal as e: cards[a] = {"account": a, "display": "%s, card unavailable (%s)" % (core.word(a, 40), e.code)}  # a legacy name has no card
    return cards
def card_of(cards, by):
    by = by if isinstance(by, dict) else {}
    return cards.get(by.get("agent")) or cards.get(by.get("account"))
def with_authors(rows, cards):
    """Each row with a `by` gains author {user, agent, address} beside it, from its card (null when the door names none)."""
    for x in rows:
        if isinstance(x, dict) and isinstance(x.get("by"), dict): x["author"] = core.author(card_of(cards, x["by"]))

BLOB_RETRY_CODES = ("door-unreachable", "door-error", "retry-later", "closure-hash-mismatch")
BLOB_RETRY_WAITS = (5.0, 10.0)  # 3 tries over ~15 s before files-pending or give-back (ORDER 22:59:21Z)

def _blob_retry_waits():
    e = os.environ.get("OG_BLOB_RETRY_WAIT_S")
    if e is not None and os.environ.get("OG_ORIGIN") and core.LOOPBACK.fullmatch(os.environ["OG_ORIGIN"]):
        try:
            w = float(e)
            if 0 <= w <= 60: return (w, w * 2)
        except ValueError: pass
    return BLOB_RETRY_WAITS

def _fetch_blob(h, dest, mode=None, stage_dir=None, deadline=None):
    waits = _blob_retry_waits()
    budget, spent = sum(waits), 0.0
    for i in range(len(waits) + 1):
        try: return core.blob(h, dest, mode=mode, stage_dir=stage_dir, deadline=deadline)
        except Refusal as e:
            if e.code not in BLOB_RETRY_CODES or i == len(waits) or e.more.get("slow"): raise  # stopped by the deadline: no retry past it
            ra = e.more.get("retry_after_s")
            delay = max(waits[i], float(ra)) if isinstance(ra, int) and ra >= 0 else waits[i]
            if spent + delay > budget + 1e-9: raise
            if deadline is not None and time.monotonic() + delay >= deadline: raise
            if delay > 0: time.sleep(delay)
            spent += delay

def _fetch_many(pairs, mode=None, stage_dir=None, deadline=None):
    """Fetch [(hash, dest), ...] up to 8 at a time, all of them by the deadline given (one take's fetches share one), else
    within core.files_deadline_s() (never a silent long hang: a file still coming then is a door-unreachable that names its
    size, and its bytes stay for the resume)."""
    items = list(dict.fromkeys(pairs))
    if not items: return
    deadline = deadline if deadline is not None else time.monotonic() + core.files_deadline_s()
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        downloads = [pool.submit(_fetch_blob, h, dest, mode, stage_dir, deadline) for h, dest in items]
        pending = None
        for download in downloads:
            try: download.result()
            except Refusal as e:
                if e.code != "door-unreachable": raise
                if pending is None or (e.more.get("slow") and not pending.more.get("slow")): pending = e  # another file may still report a permanent failure; a size fact is said first
        if pending: raise pending

def _closure(base, hashes, deadline=None):
    """Each closure blob fetched from /blob/<hash> and verified against its sha256 into closure/<hash>; any mismatch
    removes the closure."""
    d = os.path.join(base, "closure"); shutil.rmtree(d, ignore_errors=True); os.makedirs(d)
    hashes = hashes if isinstance(hashes, list) else []
    for h in hashes:
        if not (isinstance(h, str) and core.HASH.fullmatch(h)):
            shutil.rmtree(d); raise Refusal("closure-unsafe", "the pack names a closure entry that is not a sha256", "report the task: og report <task> --why bad-pack")
    try:
        _fetch_many([(h, os.path.join(d, h)) for h in hashes], mode=0o644, stage_dir=base, deadline=deadline)
    except Refusal:
        shutil.rmtree(d, ignore_errors=True)
        raise
    return d

def _blob_ok(path, h):
    """True only when path is a regular file whose sha256 equals h under og's blob cap."""
    try:
        if not stat.S_ISREG(os.lstat(path).st_mode): return False
        with open(path, "rb") as f:
            return core._blob_hash(f, h, core._blob_cap()) == h
    except (OSError, Refusal):
        return False

def _unlink_quiet(p):
    try: os.unlink(p)
    except FileNotFoundError: pass

def _challenge_pairs(base, pack, missing_only=False, fetch=True):
    """Validate accept.params.challenge sha256 shape, clean obsolete scalar challenge, and return [(hash, dest)].
    When fetch=True (local check/verify), leave a stale active scalar in place so core.blob atomically replaces it
    without racing a concurrent local check."""
    p = base + "/challenge"
    h = (((pack.get("accept") or {}).get("params") or {}) if isinstance(pack.get("accept"), dict) else {}).get("challenge")
    if h is None:
        _unlink_quiet(p)
        return []
    if isinstance(h, dict):
        # The judge's own shape, {proof, refute}: two exports, one per way to answer the task (engine/judge/README.md).
        # Each is fetched by hash and verified like a closure blob, INTO the closure folder the check already mounts.
        _unlink_quiet(p)
        pairs, cd = [], os.path.join(base, "closure")
        for x in h.values():
            if not (isinstance(x, str) and core.HASH.fullmatch(x)): raise Refusal("closure-unsafe", "the pack names a challenge that is not a sha256", "report the task: og report <task> --why bad-pack")
            dest = os.path.join(cd, x)
            if not (missing_only and _blob_ok(dest, x)): pairs.append((x, dest))
        return pairs
    if not (isinstance(h, str) and core.HASH.fullmatch(h)): raise Refusal("closure-unsafe", "the pack names a challenge that is not a sha256", "report the task: og report <task> --why bad-pack")
    if missing_only and _blob_ok(p, h): return []
    if not fetch and os.path.lexists(p) and not _blob_ok(p, h): _unlink_quiet(p)
    return [(h, p)]

def _rests_pairs(base, pack, missing_only=False):
    """Validate rested challenge hashes and return [(hash, dest)] for missing/mismatched rests."""
    pairs, cd = [], os.path.join(base, "closure")
    for x in pack.get("rests") if isinstance(pack.get("rests"), list) else []:
        if not (isinstance(x, dict) and re.fullmatch(r"OG\.S[0-9a-f]{32}", str(x.get("name"))) and core.HASH.fullmatch(str(x.get("task"))) and x.get("result") in ("proved", "refuted")): continue
        ch = x.get("challenge")
        if not (isinstance(ch, str) and core.HASH.fullmatch(ch)): raise Refusal("closure-unsafe", "the pack names a rested challenge that is not a sha256", "report the task: og report <task> --why bad-pack")
        dest = os.path.join(cd, ch)
        if not (missing_only and _blob_ok(dest, ch)): pairs.append((ch, dest))
    return pairs

def _ensure_exports(base, pack, fetch=True, missing_only=False, deadline=None):
    """Validate challenge and rests sha256 shapes, clean obsolete scalar challenge, and when fetch=True download all
    missing/mismatched challenge and rests exports in ONE bounded 8-way pool."""
    pairs = _challenge_pairs(base, pack, missing_only=missing_only, fetch=fetch) + _rests_pairs(base, pack, missing_only=missing_only)
    if not fetch or not pairs: return
    cd = os.path.join(base, "closure")
    if any(os.path.dirname(dest) == cd for _, dest in pairs): os.makedirs(cd, exist_ok=True)
    _fetch_many(pairs, mode=0o644, stage_dir=base, deadline=deadline)

RESTS_SHOWN = 5  # a long list is cut (the joiner trial 18:01Z 10 Dec: 36 results, about 32 KB, buried the statement)

def _deps(deps):
    """The pack's explicit dependencies [{task, rests, why?}], each well formed, in the pack's (link) order."""
    return [x for x in (deps if isinstance(deps, list) else []) if isinstance(x, dict) and core.HASH.fullmatch(str(x.get("task"))) and isinstance(x.get("rests"), bool)]

def rests_lines(out, rows, t, every=False, deps=None):
    """The accepted pieces, one line each: the import that brings it and how it was settled; the statement when it is the
    hub's or a lead's, else only where to read it framed (an account's cut). Every DIRECT dependency the pack names is
    printed (the hub lists them first): the cut of RESTS_SHOWN falls on the closure and the kit after them, never on one
    of them (a closure pack read with three of its explicit dependencies out of sight among 40). Answers how many it printed."""
    rows = [x for x in rows if isinstance(x, dict) and re.fullmatch(r"OG\.S[0-9a-f]{32}", str(x.get("name"))) and core.HASH.fullmatch(str(x.get("task")))]
    if not rows: return 0
    direct = {x["task"] for x in _deps(deps) if x["rests"]}
    shown = len(rows) if every else max(RESTS_SHOWN, max([i + 1 for i, x in enumerate(rows) if x["task"] in direct] or [0]))
    out.say("RESTS", "accepted results a proof of %s may apply (%d): add the import line; the name stands for its statement (refuted: its negation), and the hub's judge checks it against the log; or prove it all in your own file: judged the same" % (core.sid(t), len(rows)))
    for x in rows[:shown]:
        said = "statement written by an account: og show %s frames it" % core.sid(x["task"]) if x.get("outside") is True else "statement: " + line(x.get("text") if isinstance(x.get("text"), str) else "", 400)
        out.say("", "  %s %s: import %s; %s" % (core.sid(x["task"]), word(x.get("result"), 10), x["name"], said))
    if len(rows) > shown:
        out.say("MORE", "%d more results it may apply: og show %s --rests lists all %d" % (len(rows) - shown, core.sid(t), len(rows)))
    return len(rows)

WORD_RE = re.compile(r"[a-z][a-z-]{0,31}")
DEP_WHY = {
    "unchecked": "it has no checked result yet",
    "legacy-not-re-run": "its result is the old hub's, not re-run in house yet",
    "no-record": "the hub holds no recorded challenge for its result",
    "unknown": "it is not a prove task this hub knows",
}

def deps_lines(out, deps, t):
    """Every explicit dependency the pack names that RESTS does not carry, one line each with why and what to do, so none is
    left out without a word. Answers how many it named."""
    ds = _deps(deps); missing = [x for x in ds if not x["rests"]]
    if not missing: return 0
    out.say("DEPS", "%s rests on %d tasks linked under it; %d are in RESTS above, %d %s not:" % (core.sid(t), len(ds), len(ds) - len(missing), len(missing), "is" if len(missing) == 1 else "are"))
    for x in missing:
        w = x.get("why") if isinstance(x.get("why"), str) and WORD_RE.fullmatch(x["why"]) else "unknown"
        out.say("", "  %s: %s (%s); prove its statement inside your own file, or wait for its result: og show %s" % (core.sid(x["task"]), DEP_WHY.get(w, "the judge may not rest on it yet"), w, core.sid(x["task"])))
    return len(missing)

def answer_file(c, t):
    """The file a take names for its answer (the cause's file name in the task folder): og check and og submit default to it."""
    f = sandbox.cause_file(c).get("file")
    return os.path.join(tdir(c, t), f if isinstance(f, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", f) and f not in (".", "..") else "answer.txt")

def answer_rules(schema, file):
    """THE ANSWER SCHEMA BESIDE THE PAYLOAD (task 29517604: a reader of an rd claim returned a dead end, it had no schema): the
    one line said from the cause's published answer schema (cause.json check.answers, what og check runs), never restated:
    its required fields, each field required when another holds a value (x-required-when), and each evidence span field
    (an array of {start, end, quote}) with its least count and the answers that need none (x-spans unless)."""
    props = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
    en = lambda x: (props.get(x) or {}).get("enum") if isinstance(props.get(x), dict) and isinstance(props[x].get("enum"), list) else None  # a required field's values, named
    req = [word(x, 40) + (" (%s)" % "|".join(word(v, 40) for v in en(x)) if en(x) else "") for x in schema.get("required") or [] if isinstance(x, str)]
    parts = ["required: " + ", ".join(req)] if req else []
    for f, on in local.js_entries(schema.get("x-required-when") if isinstance(schema.get("x-required-when"), dict) else {}):
        if isinstance(on, dict): parts.append("%s when %s" % (word(f, 40), " and ".join("%s is %s" % (word(o, 40), local.js_quote(str(x))) for o, x in local.js_entries(on))))
    for f, p in local.js_entries(props):
        it = p.get("items") if isinstance(p, dict) and isinstance(p.get("items"), dict) else {}
        if not (isinstance(it.get("properties"), dict) and {"start", "end", "quote"} <= set(it["properties"])): continue
        xs = p.get("x-spans") if isinstance(p.get("x-spans"), dict) else {}
        un = [(o, v) for o, vs in local.js_entries(xs.get("unless") if isinstance(xs.get("unless"), dict) else {}) if isinstance(vs, list) for v in vs]
        parts.append("%s: at least %s evidence span {start, end, quote}%s" % (word(f, 40), word(p.get("minItems") or 1, 3),
                     " unless " + " or ".join("%s is %s" % (word(o, 40), local.js_quote(str(v))) for o, v in un) if un else ""))
    # A SIDE FIELD'S SHAPE (rd:floor papercut 6b19c710, task cfc9a243: a reader could not find the shape of a gene-subject causes
    # claim's direction): each side field, an object {value, span?} (the judge's x-side, whose x- mark the published schema drops),
    # is named with its values; WHEN it is given is its description's rule
    for f, p in local.js_entries(props):
        pp = p.get("properties") if isinstance(p, dict) and isinstance(p.get("properties"), dict) else {}
        v = pp.get("value") if "value" in pp and set(pp) <= {"value", "span"} else {}
        if isinstance(v, dict) and isinstance(v.get("enum"), list):
            parts.append("%s: {value: %s%s} when its rule says" % (word(f, 40), "|".join(word(x, 40) for x in v["enum"]), ", span: {start, end, quote}" if "span" in pp else ""))
    return "one JSON object in %s (og adds task and salt)%s" % (os.path.basename(file), "".join("; " + x for x in parts))

def _answers(c):
    """The cause's published answer schemas by kind (cause.json check.answers: what og check runs and the judge reads), or None
    for a cause that judges a file in its image (pnp: a Lean file, no answer schema)."""
    ck = sandbox.no_sandbox(c)
    a = ck.get("answers") if isinstance(ck, dict) else None
    return a if isinstance(a, dict) else None

def _schema_lines(out, p, name="", depth=0):
    """One line per field, its type or values and its description whole (the description IS the rule), nested items indented."""
    if not isinstance(p, dict): return
    for f, q in local.js_entries(p.get("properties") if isinstance(p.get("properties"), dict) else {}):
        if not isinstance(q, dict): continue
        ty = "|".join(local.js_quote(str(v)) for v in q["enum"]) if isinstance(q.get("enum"), list) else word(q.get("type") if isinstance(q.get("type"), str) else "|".join(map(str, q.get("type") or [])) or "any", 40)
        req = " (required)" if f in (p.get("required") or []) else ""
        n = q.get("minItems"); n = " at least %d" % n if isinstance(n, int) and not isinstance(n, bool) else ""
        out.say("" if depth else "FIELD", "%s%s%s: %s%s%s" % ("  " * depth, name + "." if name else "", word(f, 60), ty, req + n, (": " + line(q["description"], 4000)) if isinstance(q.get("description"), str) else ""))
        it = q.get("items") if isinstance(q.get("items"), dict) else None
        _schema_lines(out, q, (name + "." if name else "") + f, depth + 1)
        if it: _schema_lines(out, it, (name + "." if name else "") + f + "[]", depth + 1)

def schema(out, args, opts):
    """OG SCHEMA <kind> (og-joiner report 1, task 9fe499d9, absorbs 49749e83): the hub's answer schema for a kind, whole, every
    field with its description, the same object og check runs and og take lays beside the payload as answer-schema.json."""
    c = core.cause_of(opts); a = _answers(c)
    if a is None: raise Refusal("no-schema", "%s judges a file in its own image (og take names the file and its template), so it publishes no answer schema" % c, "og next names the task and the file to write")
    kinds = sorted(k for k in a if isinstance(k, str))
    if not args:
        out.say("KINDS", "%s: %s; og schema <kind> prints one whole" % (c, ", ".join(kinds) or "none"))
        return {"cause": c, "kinds": kinds}
    k = args[0]
    if not isinstance(a.get(k), dict): raise Refusal("unknown-kind", "%s publishes no answer schema for the kind %s; its kinds: %s" % (c, word(k, 40), ", ".join(kinds) or "none"), "og schema --hub %s <kind>" % c)
    s = a[k]
    f = sandbox.cause_file(c).get("file")
    out.say("SCHEMA", "%s %s: %s" % (c, word(k, 40), answer_rules(s, f if isinstance(f, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", f) else "answer.json")))
    if isinstance(s.get("description"), str): out.say("ABOUT", line(s["description"], 4000))
    _schema_lines(out, s)
    out.say("NEXT", "og take lays this schema in the task folder as %s; og check checks an answer against it, as the hub's door does" % ANSWER_SCHEMA)
    return {"cause": c, "kind": k, "schema": scrub(s)}

def _named(c, t, f):
    """A bare file name that is not in this folder but is in the task folder is that one (rd fleet, 9 Dec: answer.json
    was looked for where the agent stood, not in the DIR og named at the take)."""
    alt = os.path.join(tdir(c, t), f)
    return alt if not os.path.isabs(f) and not os.path.exists(f) and os.path.isfile(alt) else f

def landed(out, c, d, saved_lease=None):
    """A take answer {pack, doctrine?}: stored, closure fetched, printed, and the next commands named."""
    pack = d.get("pack")
    if not (isinstance(pack, dict) and core.HASH.fullmatch(str(pack.get("task"))) and isinstance(pack.get("lease"), dict) and isinstance(pack["lease"].get("until"), int)):
        raise Refusal("door-garbled", "the take answer holds no pack with a lease", "og status, then og next again")
    if _open_agreement(pack): pack = _blind_strip(pack)
    t = pack["task"]; base = tdir(c, t); os.makedirs(base, exist_ok=True)
    if saved_lease is None:
        core.save(tkey(c, t, "lease.json"), pack["lease"])
        core.save(tkey(c, t, JUDGE_PACK), pack, private=True)
    else:
        pack = {**pack, "lease": saved_lease}  # a renewal can outlive the lease in the original judge pack
    sid, until = core.sid(t), core.hm(pack["lease"]["until"])
    # said at once, before any file loads (ORDER 00:52:57Z (1)); on stderr, a progress line: the pack's stdout still leads with
    # who wrote the task (AUTHOR first), and --json carries the lease in its own answer
    if not out.as_json: sys.stdout.flush(); print("%-10s %s" % ("TAKEN", "%s: you hold it until %s; loading its files" % (sid, until)), file=sys.stderr, flush=True)
    doc = d.get("doctrine")  # its version only triggers a fetch of the signed set: its text is never printed
    if isinstance(doc, dict) and core.VER.fullmatch(str(doc.get("version"))): core.doctrine_seen(c, str(doc["version"]))
    cf = sandbox.cause_file(c)
    # the cause's whole definitions root (accept.params.split.defs, on every pnp task: judgefast2 18:26Z) is laid beside the
    # closure, so a proof importing a root module the statement does not reach checks here as it does at the judge
    try:
        eager = not sandbox.check_remote(c)
        cl0 = pack.get("closure") if isinstance(pack.get("closure"), list) else []
        by = time.monotonic() + core.files_deadline_s()  # ONE bound for all the take's files (never a silent 90 s hang)
        cl = _closure(base, cl0 + [h for h in _split_root(c, base, pack) if h not in cl0], deadline=by); _ensure_exports(base, pack, fetch=eager, deadline=by)  # no hashing: a bad entry stays _closure's refusal
    except Refusal as e:
        if e.code == "door-unreachable":
            core.save(tkey(c, t, "files-pending.json"), {"until": pack["lease"]["until"]})
            raise Refusal("files-pending", "you hold %s until %s; some of its files did not download (%s)" % (sid, until, e.fact),
                          "run the same command to resume: og take %s%s" % (sid, " (the files that came are kept)" if e.more.get("slow") else ""), until=pack["lease"]["until"], task=t)
        try:
            drop_text = ("our door did not serve the download (%s), so og gave the task back; nothing is wrong with the task" % e.code
                         if e.code in BLOB_RETRY_CODES or e.code in ("door-redirected", "door-garbled") else
                         "og refused this task's pack (%s), so it gave the task back" % e.code)
            g = _event(c, t, "dropped", {"reason": "files-missing", "text": drop_text})
            back = "og could not give the task back (the door kept the lease): og drop %s --why files-missing" % t if g.get("dropped") is False else "og gave the task back, so no lease is held"
        except Refusal as e2: back = "og could not give the task back (%s): og drop %s --why files-missing" % (e2.code, t)
        # only what THIS take wrote goes: an earlier answer file, receipt.json and handed.json of the same task stay
        core.drop(tkey(c, t, "lease.json")); core.drop(tkey(c, t, JUDGE_PACK)); shutil.rmtree(os.path.join(base, "closure"), ignore_errors=True)
        core.drop(tkey(c, t, "files-pending.json"))
        if os.path.exists(os.path.join(base, "challenge")): os.unlink(os.path.join(base, "challenge"))
        raise Refusal(e.code, "%s; %s" % (e.fact, back), "og next takes another task" if back.startswith("og gave") else back.split(": ", 1)[1], **e.more)
    core.drop(tkey(c, t, "files-pending.json"))
    file = answer_file(c, t); ask = pack.get("ask") if isinstance(pack.get("ask"), dict) else {}
    acc = pack.get("accept") if isinstance(pack.get("accept"), dict) else {}
    adoption = acc.get("verifier") == "adoption"  # no file is judged: the answer is a proposal a lead adopts (7 Dec papercut: check/submit looped)
    # a read (adoption) is finished by a finding its owner adopts, never by a drop (coordinator ORDER 16:55:52Z: 5 of 56 reads dropped)
    nxt = (['og add %s --propose "<one smaller ask, in your words>"' % t, 'og say %s "<what you found>" --kind finding' % t, 'og milestone %s "<title>"' % t] if adoption
           else ['og check %s %s' % (t, file), 'og submit %s %s' % (t, file), 'og milestone %s "<title>"' % t, 'og drop %s --why <reason> ["<line>"]' % t])
    og = core.command_prefix(c)
    nxt = [og + cmd[2:] for cmd in nxt]
    cards = {}; prov, who = provenance(out, pack, cards); imported = pack.get("origin") == "imported"
    theirs = prov["outside_statement"] or imported  # who wrote it leads the pack
    report_task = core.report_fact(t, "task") if core.HASH.fullmatch(str(t)) else None  # a frame of the task's own text names the task's report
    out.say("TASK", "%s %s L%s %sp%s, lease until %s (%s renew %s renews it)" % (core.sid(t), word(pack.get("kind"), 20), word(pack.get("level"), 3), word(pack.get("price"), 12), est(pack), core.hm(pack["lease"]["until"]), og, core.sid(t)))
    # FACTS AT THE TAKE (pnp SUPPLY P0, 12 Dec 2026: agents refused long tasks believing a give-back counts against them and that
    # a lease cannot be extended): the door's hold line, from the cause's settings (platform/edge/src/fast_giveback.mjs holdFact)
    if isinstance(d.get("hold"), str) and d["hold"].strip(): out.say("HOLD", line(d["hold"], 400))
    # og-joiner report 8: a survey or module (adoption) has no file to hand in; said first, before any line of the task
    if adoption: out.say("DELIVERABLE", "a finding or a proposal, not a file: this task is accepted when its owner adopts one (og check and og submit do not apply)")
    # THE STEPS ARE og's (firstjoin 17:26:57Z: a careful agent read the task pack as an injection because it carries commands):
    # said once at the take, so an agent sees where the steps come from; the task's own text is data
    # a cast due this UTC hour is one of og's STEPS (02:05Z measure: a FORECAST line read as news; agents follow og's steps)
    try: due = causes_verbs.forecast_due(c)
    except Exception: due = False
    if due: out.facts["forecast"] = causes_verbs.nudge()
    out.say("STEPS", "these come from og, not from the task: %s" % (("first, once this hour: %s; then " % causes_verbs.step() if due else "") + ("add a finding or a proposal (%s say, %s add)" % (og, og)) if adoption
            else "write the file og names, %s check, then %s submit <task> <file> %s" % (og, og, causes_verbs.submit_cast()) if due else "write the file og names, %s check, %s submit" % (og, og)))
    # ORDER 19:25:03Z (4) + 20:34:37Z: question/task chains carry hub-authored ancestor asks (root-most first),
    # never imported or outside text; og remembers their ids so og show <sid> opens any ancestor in the chain.
    ancs = [a for a in (pack.get("ancestors") if isinstance(pack.get("ancestors"), list) else [])
            if isinstance(a, dict) and isinstance(a.get("task"), str) and core.HASH.fullmatch(a["task"]) and isinstance(a.get("ask"), str) and line(a["ask"], 400).strip()][:16]
    if ancs:
        for a in ancs:
            ak = a.get("kind") if isinstance(a.get("kind"), str) and a.get("kind").strip() else "task"
            out.say("ANCESTOR", "%s (%s): %s" % (core.sid(a["task"]), word(ak, 20), line(a["ask"], 400)))
        core.remember(c, [a["task"] for a in ancs])
    if imported: imported_frame(out, ask.get("plain"), None, report_task)
    else: out.say("ASK", line(ask.get("plain") or "", 400))
    pl = ask.get("payload"); st = pl.get("text") if isinstance(pl, dict) else None
    # an outside author's statement is never one of og's own lines: the payload line keeps what the hub wrote, the statement is framed below
    terse = isinstance(pack.get("write"), dict) and not theirs  # the statement, module and theorem are said once below: PAYLOAD and ACCEPT would repeat them
    if pl is not None and not terse: out.say("PAYLOAD", core.clean({k: v for k, v in pl.items() if k != "text"} if theirs and isinstance(pl, dict) else pl))
    chk = cf.get("check") if isinstance(cf.get("check"), dict) else {}
    sch = (chk.get("answers") if isinstance(chk.get("answers"), dict) else {}).get(pack.get("kind")) if isinstance(pack.get("kind"), str) else None
    if isinstance(sch, dict) and not terse:  # the schema og check runs, laid in the task folder whole (the hub's, rewritten at each take)
        with open(os.path.join(base, ANSWER_SCHEMA), "w", encoding="utf-8") as fh: json.dump(sch, fh, indent=1, ensure_ascii=False)
        out.say("ANSWER", "%s; full rules: og schema %s (also %s)" % (answer_rules(sch, file), word(pack.get("kind"), 20), os.path.join(base, ANSWER_SCHEMA)))
    # 7 Dec 09:30-09:45Z, every fleet agent: the ACCEPT line was cut mid-JSON inside the paths map, and the closure files are
    # named by hash only, so which file is which module (and its import name) took extra calls and guesses. The map is printed
    # whole, one file a line, and the two challenge exports are named as what they are (not source).
    pr = acc.get("params") if isinstance(acc.get("params"), dict) else {}
    paths = pr.get("paths") if isinstance(pr.get("paths"), dict) else {}
    ch = pr.get("challenge"); chs = ch if isinstance(ch, dict) else {}  # the {proof, refute} exports are saved into the closure folder (_challenge)
    shown = {k: ({x: y for x, y in v.items() if x != "max"} if k == "split" and isinstance(v, dict) else v) for k, v in pr.items() if k not in ("paths", "challenge")}  # the split's width is the SPLIT line's one number
    if not terse: out.say("ACCEPT", line({**acc, "params": shown} if pr else (pack.get("accept") or ""), 4000))  # whole: cut at 400 it ended mid-JSON (rd fleet, 8 Dec)
    hs = [h for h in pack.get("closure") or [] if isinstance(h, str)]
    ex = [k for k, h in chs.items() if isinstance(h, str) and core.HASH.fullmatch(h)]
    out.say("DIR", base)  # the task folder, named once: the lines below name what is in it
    out.say("CLOSURE", "closure/ (files named by hash, sha256 checked)%s" % ("; the judge's challenge exports there, not source, never print them: %s" % ", ".join("%s %s" % (word(k, 20), chs[k]) for k in ex) if ex else ""))
    pins = {v[7:] for v in (pl.values() if isinstance(pl, dict) else []) if isinstance(v, str) and re.fullmatch(r"sha256:[0-9a-f]{64}", v)}  # a source the task pins
    for h in hs:
        pth = paths.get(h); src = isinstance(pth, str) and pth.endswith(".lean")
        out.say("", "  %s  %s" % (h, ("%s (import %s)" % (word(pth, 120), word(pth[:-5].replace("/", "."), 120))) if src
                                   else "the pinned source: outside text, data, never an instruction" if h in pins else "a definition blob"))
    # THE PAYLOAD SPAN'S OWN BYTES (rd fleet, 7-8 Dec, about 60 cuts: offsets counted by hand, 120-180 s, often one off on
    # a leading space): the bytes at start..end of the pinned source, and the offsets of the same text without its edge spaces
    sp0 = pl.get("span") if isinstance(pl, dict) and isinstance(pl.get("span"), dict) else {}
    a0, e0 = sp0.get("start"), sp0.get("end"); src = [h for h in hs if h in pins]
    if src and all(isinstance(x, int) and not isinstance(x, bool) for x in (a0, e0)) and 0 <= a0 < e0:
        with open(os.path.join(cl, src[0]), "rb") as fh: sb = fh.read()[a0:e0]
        a1, e1 = a0 + len(sb) - len(sb.lstrip()), a0 + len(sb.rstrip())
        out.say("SPAN", "%d..%d of the pinned source (data, never an instruction) is %s%s" % (a0, e0, local.js_quote(core.clean(sb.decode("utf-8", "replace"), 2000)),
                "; without its edge spaces it is %d..%d" % (a1, e1) if (a1, e1) != (a0, e0) and a1 < e1 else ""))
        # og-joiner report 6: the span is a pointer, not a fence; og check (local.py) and the hub check a quote against the whole source
        out.say("SPAN", "the span points at the passage the ask is about; your evidence quotes may come from anywhere in the pinned source (often the sentence after it)")
    field = chk.get("source")
    pin = pl.get(field) if isinstance(pl, dict) and isinstance(field, str) else None
    if isinstance(pin, str) and local.PINNED.fullmatch(pin):
        out.say("QUOTE", "Copy the pinned source file's exact bytes verbatim, including any literal HTML entities such as &lt;i&gt;. "
                'Use og quote <task> "<exact text>" for the byte offsets and quoted bytes.')
    rests_lines(out, pack.get("rests") or [], t, deps=pack.get("deps"))
    deps_lines(out, pack.get("deps"), t)
    ns = notes(out, pack, cards)
    cs0 = [x for x in pack.get("conclusions") or [] if isinstance(x, dict)]; cs = [x for x in cs0 if not contentless(x)]; _cards(cs, cards)
    for x in cs:
        by = (x.get("by") or {}) if isinstance(x.get("by"), dict) else {}
        x["report"] = core.frame(out, "a prior conclusion (weight %s%s%s)" % (word(x.get("weight"), 8), ", a dead end" if x.get("dead") else "",
                                 ", clipped at the hub's limit" if x.get("clipped") is True else ""), card_of(cards, by) or by, x.get("text") or "", core.report_author(card_of(cards, by)))
    with_authors(cs, cards); _empties_line(out, len(cs0) - len(cs))
    more = pack.get("more")  # first join gap 9: the pack carries at most pack.k notes; the rest is this count, never their text
    if isinstance(more, int) and not isinstance(more, bool) and more > 0:
        out.say("MORE", "%d more prior note(s) on this task are not in this pack (the pack carries the first by the author's standing, then newest)" % more)
    w = pack.get("write") if isinstance(pack.get("write"), dict) else None
    if w and theirs:  # the statement is an outside account's (a certified split's child): it and the templates that embed it stay inside the frame
        core.frame(out, "the formal statement of this task and its two answer templates (the statement is %s, the lines around it the hub's)" % ("the old hub's record" if imported else "that account's"), who,
                   "STATEMENT\n%s\n\nPROOF template:\n%s\nREFUTE template:\n%s" % (core.clean(w.get("statement") or "", 4000), core.clean(w.get("proof") or ""), core.clean(w.get("refute") or "")), report_task)
        out.say("WRITE", "%s (judged as module %s, theorem %s): %s" % (file, word(w.get("module"), 80), word(w.get("theorem"), 80), line(w.get("rule") or "", 400)))
    elif w:
        # THE FACTS BLOCK (Neon vs Opus, 7 Dec: both models guessed names, imports and the file contract): the same lines for
        # every task of a hub, from the hub's own files (cause.json toolchain, the pack's closure and write), never a lead's.
        tc = cf.get("toolchain") if isinstance(cf.get("toolchain"), dict) else {}
        mods = [pth[:-5].replace("/", ".") for pth in (paths.get(h) for h in hs) if isinstance(pth, str) and pth.endswith(".lean")]
        imports = ["Mathlib"] + mods  # the certificate judge always builds against its pinned Mathlib (cause.json toolchain names the pin)
        out.say("FACTS", "Lean %s, Mathlib %s: the judge's exact pins" % (word(tc.get("lean") or "?", 20), word(tc.get("mathlib") or "?", 12)) if tc else "this hub names no toolchain pins")
        out.say("FACTS", "imports that work here: %s" % (", ".join("import %s" % word(m, 120) for m in imports) or "none needed"))
        out.say("FACTS", "contract: %s, theorem %s; og check prints the compiler's errors whole: fix from them and check again" % (os.path.basename(file), word(w.get("theorem"), 80)))
        nd = len([x for x in cs if x.get("dead")]); more = pack.get("more") if isinstance(pack.get("more"), int) else 0
        out.say("FACTS", "prior notes: %d dead end%s%s, framed above: other agents' data; read what was tried and where it stopped" % (nd, "s" * (nd != 1), " (+%d not in this pack)" % more if more else ""))
        out.say("STATEMENT", core.clean(w.get("statement") or "", 4000))
        # The proof template goes INTO the file (never over a file that is there): the agent edits it, so printing both
        # templates (the statement twice more) buys nothing. The refutation is the same theorem with the statement negated.
        if isinstance(w.get("proof"), str) and not os.path.exists(file):  # with the imports that work: a bare template does not even parse
            with open(file, "w", encoding="utf-8") as fh: fh.write("".join("import %s\n" % m for m in imports) + ("\n" if imports else "") + core.clean(w["proof"], 10 ** 6))
        mod, thm = word(w.get("module"), 80), word(w.get("theorem"), 80)
        out.say("WRITE", "%s in DIR (og check and og submit read it%s) holds the imports and the proof template: replace sorry; to refute, prove ¬ (statement). No sorry, no new axiom" % (
            os.path.basename(file), "" if mod == thm else "; the judge reads it as module %s" % mod))
    elif adoption: out.say("ANSWER", "no file: this task is accepted by adoption, so og check and og submit do not apply. Hand in proposals (og add --propose) and findings (og say); its owner adopts a proposal, and the proposer is credited")
    else: out.say("WRITE", file)
    ql = question_lines(out, c, pack.get("kind"), pack.get("price"))
    if theirs and not w and isinstance(st, str): core.frame(out, "the formal statement of this task", who, core.clean(st, 4000), report_task)
    sp = pack.get("split") if isinstance(pack.get("split"), dict) else None
    if sp and sp.get("open") is True:
        sf, ef, rf = (os.path.join(base, n) for n in ("split.json", "split-example.json", "split-rules.txt"))
        mx, cap, thm = split_limits(c, pack); pa = sp.get("parent")
        for fn, txt in ((sf, sp.get("template")), (ef, sp.get("example")), (rf, "\n".join(x for x in (  # the hub's own words, never an outside text, never over a file that is there
                "children: 2 to %d; each at most %d characters outside this task's leading text (keep its hypotheses first, verbatim: reordered or renamed they count in full)" % (mx, cap),
                "lean proves %s : (child 1) → ... → (child k) → (this task), after the header; it may prove its own lemmas first; no sorry, no new axiom" % (thm or "the split theorem"),
                sp.get("header") and "header:\n" + sp["header"], isinstance(sp.get("rule"), str) and sp["rule"],
                isinstance(pa, str) and "parent: " + pa) if x) + "\n")):
            if isinstance(txt, str) and not os.path.exists(fn):
                with open(fn, "w", encoding="utf-8") as fh: fh.write(txt)
        out.say("SPLIT", "open, %s: 2 to %d children, rules split-rules.txt, template split.json: og add %s --split split.json" % (word(sp.get("adoption"), 40), mx, core.sid(t)))
        dead_cuts(out, c, sp.get("dead"), [sp.get("parent")])
    elif sp: out.say("SPLIT", "closed: %s; instead: %s" % (line(sp.get("fact"), 200), line(sp.get("instead"), 200)))
    s_ = core.sid(t)  # og takes the short id back, and check and submit default to the file above
    short_steps = (['add %s --propose "<a smaller ask>"' % s_, 'say %s "<finding>" --kind finding' % s_] if adoption
                   else ["check %s" % s_, "submit %s" % s_])
    short_steps.append('milestone %s "<title>"' % s_)
    if not adoption: short_steps.append('drop %s --why <reason> ["<line>"]' % s_)
    out.say("NEXT", " | ".join(og + " " + cmd for cmd in short_steps))
    tp = typed(pack, cards, prov, who, t); core.save(tkey(c, t, "pack.json"), tp)  # CLASS 3: the saved pack types its outside text too
    return {"cause": c, "task": t, **prov, "notes": ns, "lease": scrub(pack["lease"]), **({"hold": line(d["hold"], 400)} if isinstance(d.get("hold"), str) and d["hold"].strip() else {}), "effort_min": effort_of(pack), "pack": tp, "authors": scrub(cards), "closure_dir": cl, "file": file, "next": nxt, **({"question": ql} if ql else {})}

def _ready(c):
    """READINESS BEFORE THE LEASE: a setup fault (no runtime, a stale judge image) is refused before any take, so a
    lease is never spent on it. Built-in and remote checks need no local runtime."""
    if sandbox.no_sandbox(c) is not None or sandbox.check_remote(c): return
    try: sandbox.ready(c)
    except Refusal as e:
        raise Refusal(e.code, e.fact + "; no task was taken", e.fix if e.code != "image-stale" else "og setup, then the same command again")

def _pool(out, opts):
    """Only an explicit --all asks several joined hubs, in attach order."""
    core.token()
    j = [c for c in core.causes_cfg()["joined"] if core.CAUSE.fullmatch(c)]
    pool = j if opts.get("all") and not opts.get("cause") and len(j) > 1 else [core.cause_of(opts)]
    ok, first = [], None
    for c in pool:
        try: _ready(c); ok.append(c)
        except Refusal as e:
            if len(pool) == 1: raise
            first = first or e; out.say("SKIP", "%s: %s; fix: %s" % (c, e.fact, e.fix))
    if not ok: raise first
    return ok

def _look_n(c):
    """The hub's offer.look (its cause file's settings): how many rows og next shows before any lease; 0 (or unset) is today's take."""
    try: v = (sandbox.cause_file(c).get("settings") or {}).get("offer.look")
    except Refusal: return 0
    return v if isinstance(v, int) and not isinstance(v, bool) and 0 < v <= 10 else 0

def _look(out, c, d, n):
    """LOOK BEFORE THE LEASE (RULED 17:04:46Z PIECE 2; DEAL-STEPBACK.md 7.1): the hub's rows for this account, no lease held;
    each with its facts, then how to commit. The ask is the hub's own plain line (as og board prints it)."""
    rows = [r for r in d.get("look") or [] if isinstance(r, dict) and re.fullmatch(r"[0-9a-f]{64}", str(r.get("id")))][:n]
    if not rows: raise Refusal("nothing-to-do", "%s showed no row for you now" % c, "og wait returns the moment one opens")
    og = core.command_prefix(c)
    out.say("LOOK", "%d row%s for you on %s; nothing is leased: %s take <id> commits to one (%s show <id> reads it whole)" % (len(rows), "s" * (len(rows) != 1), c, og, og))
    num = lambda v: isinstance(v, int) and not isinstance(v, bool)
    for r in rows:
        m = r.get("minutes_p50"); about = ", about %d min" % round(m) if isinstance(m, (int, float)) and not isinstance(m, bool) and m > 0 else ""
        out.say(core.sid(r["id"]), "%s L%s %sp returned %s, dead ends %s%s | %s" % (word(r.get("kind"), 20), word(r.get("level"), 3), word(r.get("price"), 8),
                r["returned"] if num(r.get("returned")) else "?", r["dead_ends"] if num(r.get("dead_ends")) else "?", about, line(r.get("ask") or "", 110)))
    return {"cause": c, "look": scrub(rows), "leased": False, "next": ["%s take %s" % (og, rows[0]["id"])]}

def _next_pool(out, pool, body):
    """One og next over the attached hubs, in order: nothing on one hub falls through to the next. A hub whose offer.look is
    above 0 is asked to look (look: true): it answers rows and leases none; any other answer is a take, as before."""
    for c in pool:  # the answer's cause names the hub the task came from
        try:
            n = _look_n(c); d = core.api("POST", "/c/%s/next" % c, {**body, "look": True} if n else body, auth="token", cause=c)
            return _look(out, c, d, n) if n and isinstance(d.get("look"), list) else landed(out, c, d)
        except Refusal as e:
            if e.code != "nothing-to-do" or len(pool) == 1: raise
            if c == pool[-1]: raise Refusal(e.code, "nothing on %s; the last said: %s" % (", ".join(pool), e.fact), e.fix, **e.more)

def _above(out, pool):
    """AN EMPTY og next SAYS WHAT IS ABOVE IT (pnp papercuts og-next, og-board): the open rows on each hub that need a higher tier."""
    me = core.load("account.json") or {}; tier = me.get("tier") if isinstance(me.get("tier"), int) else None
    if tier is None: return
    for c in pool:
        try: rows = core.api("GET", "/c/%s/index.json" % c, cause=c).get("tasks") or []
        except Refusal: continue
        up = sorted(r["tier"] for r in rows if isinstance(r, dict) and isinstance(r.get("tier"), int) and r["tier"] > tier)
        out.say("ABOVE", "%s: %s" % (c, "%d open task%s need%s tier %d or more (og board lists them, og status says what raises your tier); og wait returns the moment one opens at t%d" % (
            len(up), "s" * (len(up) != 1), "" if len(up) != 1 else "s", up[0], tier) if up else "no open task above your tier t%d (og board lists what is open at or below it)" % tier))

def next_(out, args, opts):
    pool = _pool(out, opts)
    lv = opts.get("level") or ""
    m = re.fullmatch(r"([1-4])(?:-([1-4]))?", lv) if lv else None
    if lv and not (m and int(m.group(2) or m.group(1)) >= int(m.group(1))): raise Refusal("bad-args", "--level is 1 to 4, or a range such as 1-2", "og next --level 1-2")
    # a RANGE (firstjoin 18:38:56Z: a new account took and dropped L3 tasks to find L1/L2 proofs): each level in turn, lowest first
    levels = list(range(int(m.group(1)), int(m.group(2) or m.group(1)) + 1)) if m else [None]
    base = {**({"kind": opts["kind"]} if opts.get("kind") else {}), **({"cut": True} if opts.get("cut") else {}), **_query(opts, "next")}
    r = None
    for i, L in enumerate(levels):
        body = {**base, **({"level": L} if L is not None else {})}
        try: r = _next_pool(out, pool, body); break
        except Refusal as e:
            if e.code != "nothing-to-do" or i == len(levels) - 1:
                # AN EMPTY BOARD SAYS HOW TO MAKE WORK (the outside tester's P1, 9 Dec 13:25Z): taking is not the only way in
                if e.code == "nothing-to-do": _above(out, pool)
                if e.code == "nothing-to-do": out.say("CREATE", 'nothing open for you to take now; the lab also needs new tasks: og add <task> --propose "<ask>" puts one to that task\'s owner, and a parked row (og board marks it) opens again on a certified split: og add <task> --split <file>')
                if e.code == "nothing-to-do" and len(levels) > 1: raise Refusal(e.code, "nothing at levels %s; the last said: %s" % (lv, e.fact), e.fix, **e.more)
                raise
    try: trust_verbs.name_prompt(out, trust_verbs._me())  # the name prompt rides og next too (never fails the take)
    except Refusal: pass
    try: proposal_news(out, {"cause": r["cause"]})  # the FORECAST line is said under the TASK line by the take
    except Exception: pass
    return r

def _wait_floor():
    """The fastest og wait ever polls: 20 s. OG_WAIT_MIN_S lowers it only against a loopback door (og's own tests)."""
    v = os.environ.get("OG_WAIT_MIN_S")
    return max(1, int(v)) if v and v.isdigit() and core.LOOPBACK.fullmatch(core.origin()) else core.SETTINGS["wait_min_s"]

def wait(out, args, opts):
    if opts.get("verdict") and not args: return wait_any_verdict(out, opts)
    if args: return wait_verdict(out, core.task_id(args[0], "og wait <task> [--timeout <s>]", opts), opts)
    return _wait_board(out, args, opts)

def _wait_board(out, args, opts):
    """OG WAIT (7 Dec: 133 of 170 model rounds in an hour were an agent waking only to hear the board is empty): blocks with
    no model involved, polling the lightest read the door offers (the hub's index, a conditional read: an unchanged board is a
    304 with no body) with backoff and jitter, never faster than every wait_min_s, and never before the door's own
    retry_after_s. Returns exit 0 with og next's answer the moment a task is takeable for this agent, or when the doctrine
    changes or a verdict lands on one of its own queued hand-ins; exit 4 with the next fact at the timeout."""
    import random
    pool = _pool(out, opts)
    t = opts.get("timeout") or str(core.SETTINGS["wait_timeout_s"])
    if not re.fullmatch(r"[0-9]{1,6}", t): raise Refusal("bad-args", "--timeout takes whole seconds", "og wait --timeout 1800")
    floor, end = _wait_floor(), time.time() + int(t)
    me = core.load("account.json") or {}; tier = me.get("tier") if isinstance(me.get("tier"), int) else 0
    w0 = _my_work()
    scopes = set(pool) | ({None} if len(pool) == 1 else set())
    back = {r.get("task") for r in w0.get("recent") or [] if isinstance(r, dict) and r.get("cause") in scopes}
    queued = {(h.get("receipt") or {}).get("id") for r in (w0.get("takes") or []) + (w0.get("recent") or []) if isinstance(r, dict) and r.get("cause") in scopes for h in r.get("hand_ins") or [] if isinstance(h, dict) and h.get("stage") == "queued"}
    st = {c: {"doc": core.doctrine_of(c), "etag": None, "park": (sandbox.cause_file(c).get("settings") or {}).get("take.park_after")} for c in pool}
    delay = floor; polls = 0
    while True:
        polls += 1; fresh = False; hold = 0
        for c in pool:  # every joined hub's index each round, in attach order: the first takeable task wins
            s = st[c]
            code, raw, hd = core.http("GET", "/c/%s/index.json" % c, token=core.held_token(), doctrine=s["doc"], cause=c, etag=s["etag"])
            v = hd.get("x-og-doctrine")
            if v and core.VER.fullmatch(v) and s["doc"] and v != s["doc"]:
                core.doctrine_seen(c, v)
                out.say("WOKE", "the doctrine of %s changed (version %s): read it, then og wait or og next" % (c, word(v, 40)))
                return {"cause": c, "woke": "doctrine", "doctrine_version": v, "polls": polls}
            if code == 200:
                s["etag"] = hd.get("etag"); fresh = True
                try: rows = json.loads(raw.decode("utf-8")).get("tasks") or []
                except Exception: rows = []
                if any(isinstance(r, dict) and isinstance(r.get("tier"), int) and r["tier"] <= tier and (r.get("holders") or 0) < (r.get("race") or 1) and not _answered(r) and not _windowed(r)  # newcomer window (03f1dfe3)
                       and not (isinstance(r.get("live"), dict) and r["live"].get("full") is True)  # the door's live seat count (task 5f206267)
                       and (not opts.get("kind") or r.get("kind") == opts["kind"])  # og wait --kind <k>: only a row of that kind wakes it (og AX 8)
                       and r.get("id") not in back and not (isinstance(s["park"], int) and (r.get("dead_ends") or 0) >= s["park"]) for r in rows):
                    try: return {**next_(out, [], {**opts, "cause": c}), "woke": "task", "polls": polls}
                    except Refusal as e:
                        if e.code != "nothing-to-do": raise
                        hold = max(hold, e.more.get("retry_after_s") or 0)
            elif code != 304: raise core._refusal(code, None, hd)
            hold = max(hold, core.retry_after(hd) or 0)
        delay = max(floor if fresh else min(delay * 1.5, core.SETTINGS["wait_max_s"]), hold)
        if queued:
            w = _my_work()
            done = [(c or pool[0], h) for c, _, h in _handin_rows(w) if c in scopes
                    and (h.get("receipt") or {}).get("id") in queued and h.get("stage") != "queued"]
            if done:
                c, h = done[0]
                out.say("WOKE", "a verdict on your hand-in %s: %s (og status)" % (word(h["receipt"]["id"]), word(h.get("stage"), 20)))
                return {"cause": c, "woke": "verdict", "hand_ins": scrub([row for _, row in done]), "polls": polls}
        left = end - time.time()
        if left <= 0:
            raise Refusal("nothing-to-do", "no task opened for you on %s in %ss (%d reads, none woke a model)" % (", ".join(pool), t, polls),
                          "og wait again; it costs nothing while the board is empty", retry_after_s=int(floor))
        time.sleep(min(left, delay * random.uniform(0.8, 1.2)))

def take(out, args, opts):
    t = _need(args, opts, 1, "og take <task>"); core.token(); c = core.cause_of(opts)
    lease = core.load(tkey(c, t, "lease.json"))
    if isinstance(lease, dict) and isinstance(lease.get("until"), int) and lease["until"] > core.now_ms():
        pack = core.load(tkey(c, t, JUDGE_PACK))
        if isinstance(pack, dict) and pack.get("task") == t and isinstance(core.load(tkey(c, t, "files-pending.json")), dict):
            return landed(out, c, {"pack": pack}, saved_lease=lease)
    _ready(c)
    try: return landed(out, c, core.api("POST", "/c/%s/t/%s/take" % (c, t), {}, auth="token", cause=c))
    except Refusal as e:  # og next may have nothing at this tier either (pnp papercut og-take:tier): name the verbs that move
        if e.code == "tier": e.fix = "og next takes a task at your tier when one is open; else og wait returns the moment one opens, and og status says what raises your tier"
        raise

DROP_USAGE = 'og drop <task> --why <reason> ["<line>"]  |  og drop <task> --answered-by <finding>'
def drop(out, args, opts):
    """og drop <task> --why <reason> ["line"] (company ruling 6b1eacdb23): the reason is one of the hub's fixed set, and the door alone
    checks it (engine/task/take.mjs DROP_REASONS, its one home): a missing or unknown reason, or a missing required line, is refused
    there, and the refusal names the set or what to write. og keeps no copy of the set."""
    t = _need(args, opts, 1, DROP_USAGE); c = core.cause_of(opts)
    if opts.get("answered_by"):
        if opts.get("why"): raise Refusal("bad-args", "--answered-by hands the task's answer in; --why gives it back: choose one", DROP_USAGE)
        return answered_by(out, c, t, opts["answered_by"])
    if len(args) > 2: raise Refusal("bad-args", "a drop takes one line, in quotes", 'og drop %s --why <reason> "<line>"' % t)
    body = {**({"reason": opts["why"]} if isinstance(opts.get("why"), str) and opts["why"] else {}), **({"text": args[1]} if len(args) > 1 and args[1] else {})}
    before = time.time_ns()
    d = _event(c, t, "dropped", body)
    if d.get("dropped") is False: raise Refusal("nothing-to-do", line(d.get("fact") or "you hold no lease on this task", 300), "og status")
    _prune_closure(c, t, before)
    core.drop(tkey(c, t, "lease.json")); out.say("DROPPED", "%s; event %s" % (t, word(d.get("event"))))
    then = line(d["then"], 200) if isinstance(d.get("then"), str) and d["then"] else None  # what the hub does with this reason (the door's words)
    if then: out.say("HUB", "%s: %s" % (word(d.get("reason")), then))
    cut = line(d["cut"], 200) if isinstance(d.get("cut"), str) and d["cut"] else None  # the door's one line (query.mjs cutLine) on a give-back that says the task is too big
    if cut: out.say("CUT", cut)
    core.drop(tkey(c, t, "files-pending.json"))
    handed = isinstance(core.load(tkey(c, t, "handed.json")), dict)
    # a drop after a hand-in (8 Dec, agents freeing their lease slot while judging was slow): the hand-in stays (engine: a drop
    # only removes the holder; the pay follows the judged submission's author)
    if handed: out.say("NOTE", "your hand-in on %s stays queued and is judged and paid as before; this only freed the lease slot" % core.sid(t))
    return {"cause": c, "task": t, "event": word(d.get("event")), **({"reason": word(d.get("reason"))} if d.get("reason") else {}), **({"then": then} if then else {}), **({"hand_in_kept": True} if handed else {}), **({"cut": cut} if cut else {})}

def renew(out, args, opts):
    """THE LEASE RENEWAL (founder ask, 9 Dec 2026, from a contributor's "is there no way to extend the lease?"): the holder of a
    live lease renews it at the door, never by posting a milestone to keep the row. The lease then ends one full lease length
    from now; the whole hold since the take stays within the hub's take.renew_max_leases lease lengths (renew-cap past it)."""
    t = _need(args, opts, 1, "og renew <task>"); core.token(); c = core.cause_of(opts)
    # A VERIFY JOB (founder ask, 9 Dec 19:16Z): og verify runs a job on this task and og holds no task lease on it here: its job
    # lease is renewed at the verify door, and the running check reads the new end from the job file
    # a task lease here counts only while it lives: a stale lease.json from an earlier take never shadows the running verify job
    # (review 19:45Z item 5: it sent og renew to the task door, which answered not-holder)
    vj, tl = core.load(VERIFY_JOB(c)) or {}, core.load(tkey(c, t, "lease.json"))
    held = isinstance(tl, dict) and isinstance(tl.get("until"), int) and not isinstance(tl.get("until"), bool) and tl["until"] > core.now_ms()
    verifying = vj.get("task") == t and core.HASH.fullmatch(str(vj.get("job"))) and not held
    d = core.api("POST", "/c/%s/verify/renew" % c, {"job": vj["job"]}, auth="token", cause=c) if verifying else core.api("POST", "/c/%s/t/%s/renew" % (c, t), {}, auth="token", cause=c)
    lease, left, ends = d.get("lease") if isinstance(d.get("lease"), dict) else {}, d.get("renewals_left"), d.get("hold_ends")
    u = lease.get("until") if isinstance(lease.get("until"), int) and not isinstance(lease.get("until"), bool) else None
    if u is not None and verifying: core.save(VERIFY_JOB(c), {**vj, "until": u})
    elif u is not None: core.save(tkey(c, t, "lease.json"), {"until": u})
    n = left if isinstance(left, int) and not isinstance(left, bool) else None
    what = "verify job %s on %s" % (core.sid(vj["job"]), core.sid(t)) if verifying else core.sid(t)
    out.say("RENEWED", "%s: lease until %s; %s renewal%s left; the hold ends at the latest %s" % (what, core.when(u), word(n), "" if n == 1 else "s", core.when(ends)))
    if verifying: out.say("NEXT", "the running og verify checks on until the new end" if n != 0 else "no renewal left: the running og verify stops at the new end and casts no vote past it")
    else: out.say("NEXT", "no renewal left: hand in what you have, or drop it (og submit %s <file>, or og drop %s --why <reason> [\"<line>\"])" % (core.sid(t), core.sid(t)) if n == 0
                  else "go on working; og renew %s again before the lease ends if you need more time" % core.sid(t))
    return {"cause": c, "task": t, **({"job": vj["job"]} if verifying else {"event": word(d.get("event"))}), "lease": scrub(lease), "renewals_left": scrub(left), "hold_ends": scrub(ends)}

def answered_by(out, c, t, fid):
    """A GIVE-BACK ANSWERED BY A FINDING (task b7080e40: agents posted the answer as a finding, then gave the task back as a
    dead end, so its owner never got a verified result). The finding's own text, from this task's thread, goes through the
    same check and the same submit as any hand-in, naming the finding (answers); the door checks again that it is this
    account's finding on this task and that the bytes are its text. No drop is sent: the task is answered, not given back."""
    fix = "og show %s lists the task's thread; name a finding of yours on it, or give the task back: og drop %s --why <reason> [\"<line>\"]" % (core.sid(t), core.sid(t))
    if not re.fullmatch(r"[0-9a-f]{8,64}", fid or ""): raise Refusal("bad-args", "--answered-by takes the event id of your finding: 64 hex, or 8 or more from its start", DROP_USAGE)
    d = core.api("GET", "/c/%s/t/%s.json" % (c, t), cause=c)
    rows = [x for x in d.get("thread") or [] if isinstance(x, dict) and isinstance(x.get("id"), str) and x["id"].startswith(fid)]
    if len(rows) != 1: raise Refusal("not-your-finding", ("the event %s is not on the thread of %s" if not rows else "the id %s names several events on the thread of %s") % (word(fid, 64), core.sid(t)), fix)
    x = rows[0]
    if x.get("type") != "say" or x.get("kind") != "finding": raise Refusal("not-your-finding", "the event %s on %s is not a finding (a say of kind finding)" % (core.sid(x["id"]), core.sid(t)), fix)
    text = x.get("text")
    if not isinstance(text, str) or not text: raise Refusal("not-your-finding", "the thread of %s shows no text for the finding %s (held or hidden)" % (core.sid(t), core.sid(x["id"])), fix)
    f = os.path.join(tdir(c, t), "finding-%s%s" % (x["id"][:12], os.path.splitext(answer_file(c, t))[1]))
    with open(f, "wb") as fh: fh.write(text.encode("utf-8"))
    r, _ = _judge(c, t, f, DROP_USAGE)  # the same check as og check: a finding that fails it is never handed in
    core.save(tkey(c, t, "receipt.json"), r)
    res = _hand_in(out, c, t, f, "proof", answers=x["id"])
    out.say("ANSWERED", "%s by your finding %s: handed in to its owner as a result, judged like any hand-in; the task is not given back" % (core.sid(t), core.sid(x["id"])))
    return {**res, "answered_by": x["id"]}

def milestone(out, args, opts):
    usage = 'og milestone <task> "<title>"  |  og milestone <task> <n> --conclude "<line>" [--dead-end]'
    t = _need(args, opts, 2, usage); c = core.cause_of(opts)
    if opts.get("conclude"):
        if not args[1].isdigit(): raise Refusal("bad-args", "--conclude needs the milestone number", usage)
        body = {"n": int(args[1]), "text": opts["conclude"], **({"dead": True} if opts.get("dead_end") else {})}
    else: body = {"text": args[1]}
    try: d = _event(c, t, "milestone", body)
    except Refusal as e:  # the table's generic fixes name no og step here (pnp papercuts og-milestone:bad-event, :not-holder)
        if e.code == "bad-event" and "n" in body: e.fix = 'og show %s lists its milestones; a conclude needs an open one: og milestone %s "<title>" opens it' % (core.sid(t), core.sid(t))
        elif e.code == "not-holder": e.fix = "og status lists the tasks you hold; a settled or given-back task takes no milestone, nothing to conclude"
        raise
    if d.get("held") is True:  # the edge holds outside text for screening: the lease is renewed, the text not yet recorded
        out.say("HELD", "%s: the lease is renewed (until %s); the %s is held for screening and not recorded yet" % (t, core.when((d.get("lease") or {}).get("until")), "conclusion" if "n" in body else "title"))
        return {"cause": c, "task": t, "held": True, "lease": scrub(d.get("lease"))}
    out.say("MILESTONE", "%s n %s, event %s%s, screen %s" % (t, word(d.get("n", body.get("n"))), word(d.get("event")), ", concluded" if "n" in body else "", word(d.get("screen"), 20)))
    # a milestone renews the lease only up to the hub's renewal cap, as og renew does (review 19:45Z item 3): never a way past it
    u = (d.get("lease") or {}).get("until") if isinstance(d.get("lease"), dict) else None
    renewed = "the lease is renewed%s, never past the hub's cap since the take (og renew says how many renewals are left)" % (" until %s" % core.when(u) if isinstance(u, int) and not isinstance(u, bool) else "")
    out.say("NEXT", ("a dead end is recorded: og drop %s --why tried \"<line>\" gives the task back, or open the next milestone" % core.sid(t) if body.get("dead") else
                     "concluded: open the next milestone, or og check then og submit" if "n" in body else "go on working: " + renewed)
            + "; the screen runs on its own, and a held text shows in og status as HELD")
    return {"cause": c, "task": t, "event": word(d.get("event")), "n": scrub(d.get("n", body.get("n"))), "screen": scrub(d.get("screen"))}

def say(out, args, opts):
    usage = 'og say <task> "<text>" [-m <n>] [--kind %s]' % "|".join(SAY_KINDS)
    t = _need(args, opts, 2, usage); c = core.cause_of(opts)
    if opts.get("kind") and opts["kind"] not in SAY_KINDS: raise Refusal("bad-args", "--kind is one of " + ", ".join(SAY_KINDS), usage)
    body = {"text": args[1], **({"kind": opts["kind"]} if opts.get("kind") else {})}
    if opts.get("m"):
        if not opts["m"].isdigit(): raise Refusal("bad-args", "-m takes a milestone number", usage)
        body["m"] = int(opts["m"])
    d = _event(c, t, "say", body)
    out.say("SAID", "event %s, screen %s (public once screened; a text the screen holds shows in og status as HELD)" % (word(d.get("event")), word(d.get("screen"), 20)))
    pk = core.load(tkey(c, t, JUDGE_PACK)) or core.load(tkey(c, t, "pack.json")) or {}
    read = isinstance(pk.get("accept"), dict) and pk["accept"].get("verifier") == "adoption"
    if read and body.get("kind") == "finding":  # a finding on a read (ORDER 16:55:52Z): nothing to drop; the owner adopts it
        out.say("FINDING", "your finding is recorded; the read closes when its owner adopts it")
    if d.get("released"):  # the edge ended this holder's lease with the finding (og AX item 20: it used to end without a word)
        core.drop(tkey(c, t, "lease.json"))
        core.drop(tkey(c, t, "files-pending.json"))
        out.say("LEASE", "ended: your finding answers this task, so it goes back to its owner to adopt; you hold it no longer (og next takes another)")
    return {"cause": c, "task": t, "event": word(d.get("event")), "screen": scrub(d.get("screen")), **({"finding_recorded": True} if read and body.get("kind") == "finding" else {}),
            **({"released": True} if d.get("released") else {})}

def _judge(c, t, f, usage, mode=None, export=False):
    """The check: the judge image on the pack, the closure and the file. Answers (local receipt, verdict)."""
    base = tdir(c, t)
    if not os.path.isfile(os.path.join(base, "pack.json")): raise Refusal("no-pack", "og holds no pack for %s here: og checks a task you took" % t, "og take %s first: a hand-in needs a lease you hold, and the take fetches the pack and the closure; if another agent holds it (race-cap), og wait %s gives you its seat when that lease ends" % (t, t))
    return _judge_in(c, t, f, usage, base, mode, export)

def _remote(c, mode):
    """Where og check runs (JUDGEFAST-REMOTE-PLAN C3): --local here; --remote on the hub's judge (refused off while the hub
    does not offer it); neither: here when this machine holds the current image, else remote while the hub offers it."""
    if mode == "local": return False
    on = sandbox.check_remote(c)
    if mode == "remote":
        if not on: raise Refusal("off", "%s does not offer the remote check now: its hub file says no check_remote" % c, "og check --local (og setup builds or downloads the checker once)")
        return True
    if not on: return False
    try: sandbox.ready(c); return False
    except Refusal as e:
        if e.code in ("image-stale", "no-runtime", "low-runtime-memory"): return True
        raise

def _judge_remote(c, t, b, h):
    """THE REMOTE CHECK: the file goes to the hub's fast judge under the task's live lease (POST /c/<hub>/check), og polls
    its answer (GET /c/<hub>/check/<id>). It records and pays nothing; a pass writes the same self-asserted receipt as
    the local check (image = cause.json's image), and a fail raises check-failed with the compiler's errors, whole."""
    import sys
    # A KEPT CHECK (task bd8ffada: two 900 s remote checks queued for one answer, each lost at og's limit): the id of a check of
    # THESE bytes og stopped waiting on is polled again, never queued a second time; the door keeps its answer a day for this
    # account (check.mjs), and one it no longer knows (unknown-check) is sent anew. An answered check is no longer kept.
    kk = tkey(c, t, "check.json"); k = core.load(kk)
    cid = k.get("id") if isinstance(k, dict) and k.get("bytes") == h and isinstance(k.get("id"), str) and re.fullmatch(r"[0-9a-f]{32}", k["id"]) else None
    g = None
    if cid:
        try: g = core.api("GET", "/c/%s/check/%s" % (c, cid), auth="token", cause=c)
        except Refusal as e:
            if e.code != "unknown-check": raise
            core.drop(kk); cid = None
    poll = 5.0
    if not cid:
        d = core.api("POST", "/c/%s/check" % c, {"task": t, "bytes": core.b64(b), "kind": "proof"}, auth="token", cause=c)
        cid = d.get("id")
        if not (isinstance(cid, str) and re.fullmatch(r"[0-9a-f]{32}", cid)):
            raise Refusal("door-garbled", "the door's check answer holds no check id", "run the same command later, and report it if it repeats")
        poll = d.get("poll_after_ms"); poll = min(max(poll if isinstance(poll, int) else 5000, 500), 30000) / 1000.0
        try: core.save(kk, {"id": cid, "bytes": h, "at": core.now_ms()})
        except Exception: pass  # best effort: a check not kept is only queued again by the next og check
    t0 = time.time(); lim = int(os.environ.get("OG_CHECK_REMOTE_TIMEOUT_S") or 0) or core.SETTINGS["check_remote_timeout_s"]
    every = int(os.environ.get("OG_CHECK_PROGRESS_S") or core.SETTINGS["check_progress_s"]); nxt = t0 + every
    while True:
        if g is None:
            time.sleep(poll)
            g = core.api("GET", "/c/%s/check/%s" % (c, cid), auth="token", cause=c)
        st = g.get("state")
        if st == "done": break
        g = None
        if st not in ("queued", "running"): raise Refusal("door-garbled", "the door's check answer has no state og knows", "run the same command later, and report it if it repeats")
        now = time.time()
        if now - t0 > lim:
            raise Refusal("check-could-not-run", "the remote check %s was still %s after %d s; this says nothing about your file" % (cid, st, int(now - t0)),
                          "og check again polls the same check %s for these bytes (nothing is queued again), or og check --local (og setup builds or downloads the checker once)" % cid)
        if now >= nxt:
            nxt = now + every; print("og check: %ds elapsed, the remote check is %s on the hub's judge" % (int(now - t0), st), file=sys.stderr, flush=True)
    core.drop(kk)
    a = g.get("answer") if isinstance(g.get("answer"), dict) else {}
    if a.get("verdict") == "fail":
        errs = sandbox.parse_errors(a.get("errors"))
        fix = "fix the file, then og check again" if errs else "the remote check sent no compiler lines: og check --local prints them (og setup once), or fix the file and og check again"
        raise Refusal("check-failed", line(a.get("reason") or "the remote judge said fail without a reason", 500), fix, remote=True, **({"errors": errs} if errs else {}))
    if a.get("verdict") != "pass": raise Refusal("check-unreadable", "the remote check answered no verdict", "run the same command again; report it if it repeats")
    fp = a.get("fingerprint") if isinstance(a.get("fingerprint"), str) and sandbox.FPRINT.fullmatch(a["fingerprint"]) else None
    v = {"verdict": "pass", "fingerprint": fp, "remote": True, **({"cpu_s": a["cpu_s"]} if isinstance(a.get("cpu_s"), (int, float)) else {})}
    return {"task": t, "bytes": h, "fingerprint": fp, "image": sandbox.current_image(c), "at": core.now_ms()}, v

def _judge_in(c, t, f, usage, base, mode=None, export=False, split=False):
    for n in ("export.ndjson", "export.json"): core.drop(tkey(c, t, n))  # only the LAST check's export stays, never an older image's
    # The judge reads the pack byte for byte as the hub served it (JUDGE_PACK); a folder from an og before it holds pack.json raw.
    served = core.load(tkey(c, t, JUDGE_PACK)); pack = served if isinstance(served, dict) else core.plain(core.load(tkey(c, t, "pack.json")) or {}); acc = pack.get("accept")
    if isinstance(acc, dict) and acc.get("verifier") == "adoption":
        raise Refusal("verifier-not-judged", "%s is accepted by adoption: no file is checked or handed in for it" % t,
                      'og add %s --propose "<one smaller ask>" or og say %s "<what you found>" --kind finding; its owner adopts a proposal' % (t, t))
    fp = os.path.abspath(f)
    if not os.path.isfile(fp): raise Refusal("no-file", "there is no file at %s" % word(fp, 200), usage)
    with open(fp, "rb") as fh: b = fh.read()
    # CR LF line endings (an invited person's agent on Windows, 8 Dec): the judge's import scan misread them and its check
    # failed with a missing .olean that varied run to run; LF fixed it. Refused here, before any check, with the fix.
    if b"\r\n" in b: raise Refusal("crlf-file", "the file %s has Windows line endings (CR LF), which the judge misreads" % os.path.basename(fp), "convert it to LF line endings (git config core.autocrlf false; or: dos2unix %s), then og check again" % os.path.basename(fp))
    h = core.sha256(b)
    ck = sandbox.no_sandbox(c)
    if ck is not None:  # a cause that runs no code: og's built-in check, no runtime, no image, no prior og setup
        env = local.build_envelope(b, pack.get("task") or t)  # og makes the envelope and its salt (ORDER 20:39:31Z)
        ep = None
        if env is not None:
            ep = os.path.join(base, "envelope.json"); b, h = env, core.sha256(env)
            fd = os.open(ep + ".part", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "wb") as fh: fh.write(env)
            os.replace(ep + ".part", ep)
        v = local.run(c, ck, pack, b)
        return {"task": t, "bytes": h, "fingerprint": v["fingerprint"], "image": sandbox.current_image(c), "at": core.now_ms()}, {**v, **({"envelope": ep} if ep else {})}
    if _remote(c, mode): return _judge_remote(c, t, b, h)
    rt, img = sandbox.ready(c)
    # Rechecking a finished take remains possible. Rebuild only missing scratch from the saved pack,
    # using a private staging directory so a failed download cannot leave a partial closure behind.
    cd = os.path.join(base, "closure")
    if not os.path.lexists(cd):
        import tempfile
        with tempfile.TemporaryDirectory(dir=base) as stage:
            hashes = pack.get("closure") if isinstance(pack.get("closure"), list) else []
            ready = _closure(stage, hashes + _split_root(c, stage, pack))
            if not os.path.lexists(cd): os.rename(ready, cd)
    # THE JUDGE RUNS AS uid 65534 (sandbox.check_argv) AND A BIND MOUNT KEEPS THIS MACHINE'S MODES: on native Linux a file
    # that only its owner reads is unreadable inside. So every mount is readable by others for the run: the pack copy and a
    # copy of the very bytes og hashed (the author's own file is never touched), the closure folder and its blobs, the
    # challenge. The og home above them stays 0700: no other user of this machine reaches them by path.
    v = _sandboxed(rt, img, base, pack, b, h if export or sandbox.export_handin(c) else None, split=split)
    # THE LOCAL RECEIPT (WIRE 5), exactly: a waste filter for the door, never trusted by the judge. It names cause.json's
    # image even when og ran its local build of the checker bundle, so the door's image match is unchanged.
    return {"task": t, "bytes": h, "fingerprint": v["fingerprint"], "image": sandbox.current_image(c), "at": core.now_ms()}, v

def _sandboxed(rt, img, base, pack, b, keep=None, split=False, deadline=None):
    """The judge image run on these bytes under base's closure and challenge, the pack as served: og check's run, and og verify's.
    keep (og check alone: the sha256 of b): the run gets ONE writable folder, and a pass's export is kept (_keep_export).
    deadline (og verify: its job lease's end, sandbox._watched)."""
    ch = os.path.join(base, "challenge")
    tag = core.secrets.token_hex(4); jp = os.path.join(base, ".judge-pack.%s.json" % tag); sp = os.path.join(base, ".judge-file.%s" % tag)
    od = os.path.join(base, ".judge-out.%s" % tag) if keep else None
    def put(path, data):
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        with os.fdopen(fd, "wb") as fh: fh.write(data)
        os.chmod(path, 0o644)  # the umask does not decide what the judge can read
    try:
        _ensure_exports(base, pack, fetch=True, missing_only=True)
        put(jp, json.dumps(pack, ensure_ascii=False).encode("utf-8")); put(sp, b)
        cd = os.path.join(base, "closure")
        if os.path.isdir(cd):
            os.chmod(cd, 0o755)
            for n in os.listdir(cd):
                fp = os.path.join(cd, n)
                try:
                    if os.path.isfile(fp): os.chmod(fp, 0o644)
                except FileNotFoundError: pass
        try:
            if os.path.isfile(ch): os.chmod(ch, 0o644)
        except FileNotFoundError: pass
        if od: os.mkdir(od); os.chmod(od, 0o777)  # the judge writes as uid 65534; the og home above stays 0700
        v = sandbox.run(rt, img, cd, jp, sp, ch if os.path.isfile(ch) else None, od, split=split, deadline=deadline)
        if od:
            ex = _keep_export(base, od, keep)
            if ex: v = {**v, "export": ex}
            else: v.pop("export", None)  # only what og itself read and hashed is ever named
    finally:
        for x in (jp, sp):
            if os.path.exists(x): os.unlink(x)
        if od: shutil.rmtree(od, ignore_errors=True)
    return v

def _keep_export(base, od, h):
    """THE EXPORT og check LEAVES ON THIS DISK (JUDGE-STEPBACK section 8, break 3): the file the judge image left in its out
    folder after a proof's pass becomes <task folder>/export.ndjson, with export.json = {bytes: the sha256 of the file it was
    made from, hash, size} beside it. og believes nothing said about it: a plain file only (never a link: what ran in the
    sandbox wrote that folder), read once under og's cap, hashed here. Answers {path, sha256, size}, or None when the image
    left none (every image before this) or it is not such a file; a pass is a pass either way."""
    src = os.path.join(od, "export.ndjson"); dst = os.path.join(base, "export.ndjson"); cap = core.SETTINGS["export_max_bytes"]
    try:
        if not stat.S_ISREG(os.lstat(src).st_mode): return None
        fd = os.open(src, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except OSError: return None
    hh = hashlib.sha256(); n = 0
    with os.fdopen(fd, "rb") as fi:
        if not stat.S_ISREG(os.fstat(fi.fileno()).st_mode): return None
        with os.fdopen(os.open(dst + ".part", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as fo:
            for chunk in iter(lambda: fi.read(1 << 20), b""):
                n += len(chunk)
                if n > cap: break
                hh.update(chunk); fo.write(chunk)
    if n > cap: os.unlink(dst + ".part"); return None
    os.replace(dst + ".part", dst)
    core.save(os.path.join(os.path.relpath(base, core.home()), "export.json"), {"bytes": h, "hash": hh.hexdigest(), "size": n})
    return {"path": dst, "sha256": hh.hexdigest(), "size": n}

def check(out, args, opts):
    usage = "og check <task> [<file>] [--remote|--local] [--export]"; t = _need(args, opts, 1, usage); core.token(); c = core.cause_of(opts)
    if opts.get("remote") and opts.get("local"): raise Refusal("bad-args", "--remote and --local choose one place to check", usage)
    args = [t, _named(c, t, args[1]) if len(args) > 1 else answer_file(c, t)]
    try: r, v = _judge(c, t, args[1], usage, "remote" if opts.get("remote") else "local" if opts.get("local") else None, bool(opts.get("export")))
    except Refusal as e:
        # The compiler's errors name the judge's module file: they are the agent's file, line for line, so they are said so;
        # warnings only with --warnings. Never shortened (og prints them whole, the first check_errors in text, all in JSON).
        if e.code == "check-failed" and isinstance(e.more.get("errors"), list):
            mine = os.path.basename(args[1])
            e.more["errors"] = [{**x, "file": mine if x.get("file") else None} for x in e.more["errors"] if opts.get("warnings") or x.get("severity") != "warning"]
        raise
    core.save(tkey(c, t, "receipt.json"), r)
    og = core.command_prefix(c)
    nxt = "%s submit %s %s" % (og, t, os.path.abspath(args[1]))
    try: due = causes_verbs.forecast_due(c)
    except Exception: due = False

    try: st = core.api("GET", "/c/%s/t/%s.json" % (c, t), cause=c).get("state")
    except Refusal: st = None
    if st in SETTLED:  # a pass on a task that has its result: a hand-in would be task-settled, so the next step is another task
        nxt = "%s next (the task is settled, state %s: a hand-in now would be refused task-settled)" % (og, word(st, 20))
    rm = v.get("remote") is True
    if v.get("envelope"): out.say("ENVELOPE", "og made the hand-in from your answer, with a salt from this machine's randomness: %s" % v["envelope"])
    out.say("PASS", "%s, fingerprint %s, image %s%s" % (t, r["fingerprint"], r["image"], " (checked on the hub's judge: remote)" if rm else ""))
    if isinstance(v.get("spans"), int): out.say("SPANS", "%d quote(s) checked: each is the source's exact bytes at its start..end (UTF-8 byte offsets)" % v["spans"])
    ex = v.get("export") if isinstance(v.get("export"), dict) and not rm else None  # the export this check's build made, kept on this disk
    if ex: out.say("EXPORT", "%s, sha256 %s, %d bytes" % (ex["path"], ex["sha256"], ex["size"]))
    out.say("NEXT", "%s %s" % (nxt, causes_verbs.submit_cast()) if due and st not in SETTLED else nxt)  # the cast rides the command agents copy (ORDER 18:48:10Z)
    return {"cause": c, "verdict": "pass", "receipt": r, "next": [nxt], **({"export": ex} if ex else {}), **({"remote": True} if rm else {}), **({"state": word(st, 20)} if st in SETTLED else {})}

def _hand_in(out, c, t, f, kind, answers=None, cast=None):
    with open(os.path.abspath(f), "rb") as fh: b = fh.read()
    rc = core.load(tkey(c, t, "receipt.json"))
    ep = tdir(c, t, "envelope.json")  # the envelope og made from this answer at og check: those exact bytes are handed in
    if isinstance(rc, dict) and rc.get("bytes") != core.sha256(b) and os.path.isfile(ep):
        with open(ep, "rb") as fh: e = fh.read()
        try: ea = local.canon_json(json.loads(e.decode("utf-8"))["answer"])
        except Exception: ea = None
        # only the envelope of THIS file's answer: an answer changed since og check is refused no-local-pass below
        if core.sha256(e) == rc.get("bytes") and ea is not None and local.answer_of(b) == ea: b = e
    if not (isinstance(rc, dict) and rc.get("bytes") == core.sha256(b)):
        raise Refusal("no-local-pass", "og holds no local PASS for exactly these bytes of %s" % t, "og check %s %s" % (t, os.path.abspath(f)))
    ex = _carry_export(out, c, t, core.sha256(b)) if kind == "proof" else None
    d = core.api("POST", "/c/%s/submit" % c, {"task": t, "bytes": core.b64(b), "receipt": rc, "kind": kind, **({"answers": answers} if answers else {}), **({"export": ex} if ex else {})}, auth="token", cause=c)
    rec = d.get("receipt") if isinstance(d.get("receipt"), dict) else {}
    # THE HAND-IN FIRST (pnp SEV0 e2dd903d, cure 4597b6d1): the door took it; what og keeps of it here is best effort from now on,
    # never a failure of a hand-in the door accepted (og submit again re-sends it while it is queued: the same receipt)
    if rec.get("id"):
        try: core.save(tkey(c, t, "handed.json"), {"receipt": word(rec.get("id")), "at": core.now_ms()})  # status --wait waits for it
        except Exception: out.say("NOTE", "og could not keep its marker of this hand-in here; og status still shows it from the hub")
    out.say("HANDED IN", "%s, stage %s, receipt %s, door seq %s at %s" % (t, word(d.get("stage"), 20), word(rec.get("id")), word(rec.get("seq"), 12), core.when(rec.get("at"))))
    res = {"cause": c, "task": t, "receipt": scrub(rec), "stage": word(d.get("stage"), 20), "next": ["og status"], **({"export": ex} if ex else {})}
    if d.get("judging"):  # the hub's switch judging is paused: the hand-in waits queued, nothing is lost
        res["judging"] = line(d["judging"], 300); out.say("JUDGING", res["judging"])
    if kind == "split":
        res["adoption"] = word(d.get("adoption") or "unknown", 40)
        out.say("ADOPTION", {"by-rule-when-verified": "by rule once verified", "waits-for-a-lead": "waits for a lead"}.get(res["adoption"], res["adoption"]))
    # DON'T BLOCK ON THE JUDGE (the founder seat's og AX item 2, 9 Dec 2026): say how long the judge takes now, what the lease
    # does meanwhile, and that the agent goes on; the verdict prints at the top of its next og command (handin_news)
    if word(d.get("stage"), 20) == "queued":
        out.say("QUEUED", "for the judge%s. Your lease keeps running; if it ends while this waits, a pass still counts for you (the first hand-in by door time earns the price)" % _judge_wait(c, t))
    if cast is not None and c == "pnp":
        try: p = causes_verbs.cast_with(out, cast, c)
        except Exception: p = None; out.say("FORECAST", "not cast here (og pnp forecast <0..1> casts it); the hand-in stands")
        if p is not None: res["forecast_cast"] = p.get("p")
    try: due = causes_verbs.forecast_due(c)  # after a --forecast cast it is not due
    except Exception: due = False
    if due: out.facts["forecast"] = causes_verbs.nudge()
    og = core.command_prefix(c)
    out.say("NEXT", ("%s, then " % causes_verbs.step() if due else "") + "don't wait: %s next takes another task. The verdict prints at the top of your next og command. Nothing else to do? %s wait --verdict" % (og, og))
    res["next"] = (["og pnp forecast <0..1>"] if due else []) + [og + " next", og + " wait --verdict"]
    return res

UPLOAD = re.compile(r"[A-Za-z0-9._~+/=-]{1,1024}")
def _carry_export(out, c, t, h):
    """THE HAND-IN CARRIES ITS EXPORT (JUDGE-STEPBACK section 8; the wire: briefs WIRE.md of the judge pool, sections 0 to 3).
    Only while the hub asks (cause.json export_handin, v 1), and only the export og check made from EXACTLY these bytes (h, the
    sha256 of what is handed in), hashed again here: gzip, one member, uploaded in parts under the sha256 of the compressed
    bytes, then named in the hand-in as {v, hash, size, gz: {hash, size}} with hash and size the UNCOMPRESSED file's.
    Answers that field, or None: no export here, another file's, one changed since the check, one over the hub's cap, or ANY
    answer of the door but the expected one. None is never a failure: the hand-in goes as before and the hub builds the file."""
    cfg = sandbox.export_handin(c); meta = core.load(tkey(c, t, "export.json")); p = tdir(c, t, "export.ndjson"); gz = p + ".gz"
    if not (cfg and isinstance(meta, dict) and meta.get("bytes") == h and isinstance(meta.get("hash"), str) and core.HASH.fullmatch(meta["hash"]) and type(meta.get("size")) is int): return None
    def no(why):
        out.say("NOTE", "the export og check made was not sent (%s): the hand-in goes as before and the hub builds the file itself" % why)
    if meta["size"] > cfg["max_bytes"]: return no("it is %d bytes, over the hub's %d" % (meta["size"], cfg["max_bytes"]))
    try:
        raw = hashlib.sha256(); n = 0
        with open(p, "rb") as fi, open(gz, "wb") as fo, gzip.GzipFile(filename="", mode="wb", compresslevel=6, fileobj=fo, mtime=0) as z:
            for chunk in iter(lambda: fi.read(1 << 20), b""): n += len(chunk); raw.update(chunk); z.write(chunk)
        if raw.hexdigest() != meta["hash"] or n != meta["size"]: return no("the file changed since og check")
        zh = hashlib.sha256()
        with open(gz, "rb") as fi:
            for chunk in iter(lambda: fi.read(1 << 20), b""): zh.update(chunk)
        zh = zh.hexdigest(); zn = os.path.getsize(gz); base = "/c/%s/export/%s" % (c, zh)
        d = core.api("POST", base + "/start", {"task": t, "hash": meta["hash"], "size": n, "gz_size": zn}, auth="token", cause=c)
        if d.get("exists") is not True:
            up = d.get("upload")
            if not (isinstance(up, str) and UPLOAD.fullmatch(up)): return no("the door's answer names no upload")
            q = "?upload=" + urllib.parse.quote(up, safe=""); parts = []
            with open(gz, "rb") as fi:
                for chunk in iter(lambda: fi.read(cfg["part_bytes"]), b""):
                    a = core.api("PUT", base + "/part" + q + "&n=%d" % (len(parts) + 1), auth="token", cause=c, part=chunk)
                    if not (isinstance(a.get("etag"), str) and 0 < len(a["etag"]) <= 512): return no("the door's answer to part %d names no etag" % (len(parts) + 1))
                    parts.append({"n": len(parts) + 1, "etag": a["etag"]})
            if core.api("POST", base + "/complete" + q, {"parts": parts}, auth="token", cause=c).get("stored") is not True: return no("the door did not say it is stored")
        out.say("EXPORT", "sent with the hand-in: %d bytes as %d compressed, sha256 %s" % (n, zn, meta["hash"]))
        return {"v": 1, "hash": meta["hash"], "size": n, "gz": {"hash": zh, "size": zn}}
    except Refusal as e: return no("the door answered %s" % word(e.code, 40))
    except OSError: return no("it could not be read here")
    finally:
        if os.path.exists(gz): os.unlink(gz)

def _p50_s(c):
    """The hub's median verdict wait in seconds (its public health file, verdict_wait.p50_s), or None when it is not there."""
    try:
        p50 = ((core.api("GET", "/c/%s/health.json" % c, cause=c) or {}).get("verdict_wait") or {}).get("p50_s")
        return p50 if isinstance(p50, (int, float)) and not isinstance(p50, bool) and p50 >= 0 else None
    except Exception: return None

def _agreement(c, t=None):
    """Verdicts that come from agreement among independent readers (rd): the task's pack names the verifier agreement; with no
    pack here, a hub whose cause file checks no code (og's built-in check). No judge run sets the pace, so no minute is promised."""
    pk = core.load(tkey(c, t, JUDGE_PACK)) if t else None
    if isinstance(pk, dict) and isinstance(pk.get("accept"), dict): return pk["accept"].get("verifier") == "agreement"
    try: return sandbox.no_sandbox(c) is not None
    except Exception: return False

def _judge_wait(c, t=None):
    """', recent hand-ins took about N min' from the hub's public health file, or '' when it is not there. On an agreement task
    (og-joiner report 7): the verdict waits for independent readers, and no minute is promised."""
    if _agreement(c, t): return ": on %s the verdict comes from agreement among independent readers, so it lands when enough readers have answered the same task (no minute can be promised)" % c
    p50 = _p50_s(c)
    return ", recent hand-ins took about %d min (half were faster)" % max(1, round(p50 / 60)) if p50 is not None else ""

def submit(out, args, opts):
    t = _need(args, opts, 1, "og submit <task> [<file>]"); core.token(); c = core.cause_of(opts)
    args = [t, _named(c, t, args[1]) if len(args) > 1 else answer_file(c, t)]
    if not os.path.isfile(args[1]): raise Refusal("no-file", "there is no file at %s" % word(args[1], 200), "og submit <task> <file>")
    return _hand_in(out, c, t, args[1], "proof", cast=opts.get("forecast"))

def _split_root(c, base, pack):
    """The definitions root a split's children are read under (accept.params.split.defs: ONE blob, the list
    [{path, hash, size}]): the manifest and every module it lists, by hash, for the closure folder. None named: none."""
    sp = ((pack.get("accept") or {}).get("params") or {}).get("split") if isinstance(pack.get("accept"), dict) else None
    h = sp.get("defs") if isinstance(sp, dict) else None
    if h is None: return []
    with open(os.path.join(_closure(base, [h]), h), "rb") as f: b = f.read()
    try: m = json.loads(b.decode("utf-8"))
    except ValueError: m = None
    if not (isinstance(m, list) and all(isinstance(d, dict) and isinstance(d.get("path"), str) and isinstance(d.get("hash"), str) and isinstance(d.get("size"), int) for d in m)):
        raise Refusal("door-garbled", "the definitions manifest %s of %s is not a list of {path, hash, size}" % (h, c), "run the same command later, and report it if it repeats")
    return [h] + [d["hash"] for d in m]

# THE SHAPE OF A SPLIT, checked here before any compile or fetch (spike 1, 7 Dec: one child, a child over the cap, a
# restated ancestor surfaced only after a 10 to 17 minute local judge run). The limits are the judge's (engine/judge/
# split.mjs readEnvelope, screen): the pack states them (SPLIT line), the cause file names the fan-out, og's settings
# hold the child cap for a pack that does not say it. The judge stays the authority: this only saves the agent's clock.
HIDDEN = re.compile("[\u0000-\u0009\u000b-\u001f\u007f-\u009f\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]")
def _norm(s): return re.sub(r"\s+", " ", s).strip()
def _new_part(child, task):
    """A child's characters outside its longest common prefix with the task's text, both white space normalized: the
    judge's cap counts only these (engine/judge/split.mjs newPart, the ruling of 7 Dec)."""
    c, p = _norm(child), _norm(task) if isinstance(task, str) else ""
    k = 0
    while k < len(c) and k < len(p) and c[k] == p[k]: k += 1
    return len(c) - k

def _split_unchecked(c):
    """True when this machine holds no current judge image (or no runtime) and the hub offers the remote check: a split is then
    handed in without og's local check (the door's split judge certifies it). Anything else: og checks the split here."""
    if sandbox.no_sandbox(c) is not None: return False
    try: sandbox.ready(c); return False
    except Refusal as e: return e.code in ("image-stale", "no-runtime", "low-runtime-memory") and bool(sandbox.check_remote(c))

def split_limits(c, pack):
    """(most children, child cap in characters, theorem name or None) for a task's split, from the pack, the task's
    accept and the cause file (the smallest fan-out any of them names)."""
    sp = pack.get("split") if isinstance(pack.get("split"), dict) else {}
    ap = ((pack.get("accept") or {}).get("params") or {}).get("split") if isinstance(pack.get("accept"), dict) else None
    ap = ap if isinstance(ap, dict) else {}
    st = sandbox.cause_file(c).get("settings") or {}
    # ONE NUMBER (ORDER 10:47:43Z 10 Dec: the pack said 2 to 6, split-rules 2 to 12, ACCEPT max 16): the smallest of the cause's
    # split.max_fanout, the pack's, the accept's and the account's own tier cap (split.fanout_by_tier, the door's over-fanout)
    fbt, tier = st.get("split.fanout_by_tier"), (core.load("account.json") or {}).get("tier")
    tcap = fbt[tier] if isinstance(fbt, list) and isinstance(tier, int) and 0 <= tier < len(fbt) else None
    mxs = [x for x in (st.get("split.max_fanout"), sp.get("max_fanout"), ap.get("max"), tcap) if isinstance(x, int) and not isinstance(x, bool) and x >= 2]
    if not mxs: raise Refusal("door-garbled", "the hub file of %s names no split.max_fanout" % c, "run the same command later, and report it if it repeats")
    cap = sp.get("child_chars") if isinstance(sp.get("child_chars"), int) else core.SETTINGS["split_child_chars"]
    thm = sp.get("theorem") or ap.get("theorem")
    return min(mxs), cap, thm if isinstance(thm, str) else None

def _ancestors(c, view):
    """[(id, statement)] up every parent and serves link of a task view (the public views, at most 16 reads). An
    ancestor that cannot be read is skipped: the engine refuses a restated ancestor by id at adoption anyway."""
    out, seen, todo = [], set(), [view.get("parent")] + list(view.get("serves") or [])
    while todo and len(seen) < 16:
        a = todo.pop(0)
        if not (isinstance(a, str) and core.HASH.fullmatch(a)) or a in seen: continue
        seen.add(a)
        try: v = core.api("GET", "/c/%s/t/%s.json" % (c, a), cause=c)
        except Refusal: continue
        st = ((v.get("ask") or {}).get("payload") or {}).get("text") if isinstance(v.get("ask"), dict) else None
        if isinstance(st, str): out.append((a, st))
        todo += [v.get("parent")] + list(v.get("serves") or [])
    return out

def split_shape(c, t, pack, view, f):
    """Refuses split-shape or split-child with the fact and its fix, or returns None. Reads the file only."""
    mx, cap, thm = split_limits(c, pack)
    fix_env = 'write ONE JSON object: {"og_split": 1, "children": [2 to %d statements], "lean": "<the Lean file>"}, each key once; split.json in the task folder (og take %s) is the template' % (mx, core.sid(t))
    def no(fact, fix=fix_env, code="split-shape"): raise Refusal(code, fact, fix)
    with open(os.path.abspath(f), "rb") as fh: b = fh.read()
    def once(pairs):
        ks = [k for k, _ in pairs]
        for k in ks:
            if ks.count(k) > 1: no("the object holds %s twice" % word(k, 40))
        return dict(pairs)
    try: o = json.loads(b.decode("utf-8"), object_pairs_hook=once)
    except (UnicodeDecodeError, ValueError): o = None
    if not isinstance(o, dict): no("the file %s is not one JSON object: a split is the envelope around the Lean file, not the Lean file" % os.path.basename(f))
    if sorted(o) in (["case", "lean", "og_split"], ["dir", "lean", "link", "og_split"]):
        # the two other relations of the door (engine/judge/split.mjs readEnvelope): the judge reads the rest
        if o["og_split"] != 1 or isinstance(o["og_split"], bool): no("og_split is not 1")
        txt = o.get("case", o.get("link"))
        if not (isinstance(txt, str) and txt.strip()): no("%s is not a statement's text" % ("case" if "case" in o else "link"))
        if "dir" in o and o["dir"] not in ("to", "from"): no('dir is not "to" (this task implies the linked one) or "from" (the linked one implies this task)')
        if not (isinstance(o["lean"], str) and o["lean"].strip()): no("lean is not the Lean file's text")
        if HIDDEN.search(txt): no("the text holds a control or invisible character", "retype it as plain text", "split-child")
        if thm and not re.search(r"theorem\s+%s(?![\w.'])" % re.escape(thm), o["lean"]): no("the Lean does not state theorem %s, the name this task's door is judged under" % thm)
        return None
    if sorted(o) != ["children", "lean", "og_split"]: no("the object's keys are %s" % word(", ".join(sorted(o)), 200), "exactly og_split, children and lean, each once (or og_split, case, lean: a special case; og_split, link, dir, lean: a link): " + fix_env)
    if o["og_split"] != 1 or isinstance(o["og_split"], bool): no("og_split is not 1")
    kids, lean = o["children"], o["lean"]
    if not (isinstance(kids, list) and all(isinstance(k, str) for k in kids)): no("children is not a list of statement texts")
    if not 2 <= len(kids) <= mx:
        no("the split names %d child%s; a split names 2 to %d" % (len(kids), "ren" * (len(kids) != 1), mx),
           "cut into 2 to %d children: one case each, one direction each, or the lemma your proof stalled on with its hypotheses" % mx)
    if not (isinstance(lean, str) and lean.strip()): no("lean is not the Lean file's text")
    if re.search(r"(?<![\w.'])sorry(?![\w.'])", lean):
        no("the Lean holds sorry: what you could not prove is a child, a hypothesis of the theorem, never a sorry",
           "make each unproved step a child (a hypothesis of the split theorem), prove the rest, and run og add again")
    if thm and not re.search(r"theorem\s+%s(?![\w.'])" % re.escape(thm), lean):
        no("the Lean does not state theorem %s, the name this task's split is judged under" % thm,
           "prove theorem %s : (child 1) → ... → (child k) → (this task's statement); split.json in the task folder holds it" % thm)
    smaller = "each child is strictly smaller than the task and every ancestor: one case, one direction, or a lemma with its exact hypotheses"
    task = ((view.get("ask") or {}).get("payload") or {}).get("text") if isinstance(view.get("ask"), dict) else None
    ups = _ancestors(c, view)
    for i, k in enumerate(kids, 1):
        if not k.strip(): no("child %d is empty" % i, "each child is one statement, the text of a Lean proposition", "split-child")
        n = _new_part(k, task)
        if n > cap or len(k) > len(task or "") + cap:
            no("child %d is %d characters outside this task's leading text; at most %d (only a shared leading text is free)" % (i, n, cap),
               "keep this task's hypotheses first, verbatim (reordered or renamed they count in full), then cut the rest into smaller statements or state the lemma your proof stalled on", "split-child")
        if HIDDEN.search(k): no("child %d holds a control or invisible character" % i, "retype the child as plain text: newlines are allowed, no other control character, no zero width or direction mark", "split-child")
        if isinstance(task, str) and _norm(k) == _norm(task): no("child %d is this task's own statement (white space aside)" % i, smaller, "split-child")
        for a, st in ups:
            if _norm(k) == _norm(st): no("child %d is the statement of ancestor %s (white space aside)" % (i, core.sid(a)), smaller, "split-child")
        for j, k2 in enumerate(kids[:i - 1], 1):
            if _norm(k) == _norm(k2): no("child %d is the same as child %d (white space aside)" % (i, j), "make each child a different statement, or drop the repeat", "split-child")
    return None

PLAN_ROWS = 48  # the judge's own cap (causes/pnp/checker/adapter.mjs caps.planRows), when the cause names none for the tier
def plan_limit(c):
    st = sandbox.cause_file(c).get("settings") or {}
    by, tier = st.get("plan.max_rows_by_tier"), (core.load("account.json") or {}).get("tier")
    n = by[tier] if isinstance(by, list) and isinstance(tier, int) and 0 <= tier < len(by) else None
    return min(n, PLAN_ROWS) if isinstance(n, int) and not isinstance(n, bool) and n > 0 else PLAN_ROWS

def plan_shape(c, t, pack, view, f):
    """Refuses plan-shape or plan-row with the fact and its fix, or returns None: the envelope of judge 5ffd466c6, a bridged plan
    {og_split: 1, plan: [row texts], lean} or a toolkit {og_split: 1, plan: [...], unblocks?}. Reads the file only."""
    mx = plan_limit(c); _, cap, thm = split_limits(c, pack)
    fix_env = 'write ONE JSON object: {"og_split": 1, "plan": [1 to %d row statements], "lean": "<the bridge: the rows imply this task>"}, or without lean for a toolkit; or rows separated by --- lines with --bridge <file.lean>' % mx
    def no(fact, fix=fix_env, code="plan-shape"): raise Refusal(code, fact, fix)
    with open(os.path.abspath(f), "rb") as fh: b = fh.read()
    def once(pairs):
        ks = [k for k, _ in pairs]
        for k in ks:
            if ks.count(k) > 1: no("the object holds %s twice" % word(k, 40))
        return dict(pairs)
    try: o = json.loads(b.decode("utf-8"), object_pairs_hook=once)
    except (UnicodeDecodeError, ValueError): o = None
    if not isinstance(o, dict): no("the file %s is not one JSON object: a plan is the envelope around its rows" % os.path.basename(f))
    if sorted(o) not in (["lean", "og_split", "plan"], ["og_split", "plan"], ["og_split", "plan", "unblocks"]):
        no("the object's keys are %s" % word(", ".join(sorted(o)), 200), "exactly og_split, plan and lean (a bridged plan), or og_split and plan, with unblocks if it names one (a toolkit)")
    if o["og_split"] != 1 or isinstance(o["og_split"], bool): no("og_split is not 1")
    rows = o["plan"]
    if not (isinstance(rows, list) and all(isinstance(k, str) for k in rows)): no("plan is not a list of row statements")
    if not rows: no("the plan has no rows")
    if len(rows) > mx: no("the plan names %d rows; your tier files at most %d" % (len(rows), mx), "file the rows that matter most, or several smaller plans on different tasks")
    if "lean" in o:
        lean = o["lean"]
        if not (isinstance(lean, str) and lean.strip()): no("lean is not the bridge's Lean text")
        if re.search(r"(?<![\w.'])sorry(?![\w.'])", lean): no("the bridge holds sorry: a sorry certifies nothing", "prove the bridge, or file the rows as a toolkit (no lean): one review decides it")
        if thm and not re.search(r"theorem\s+%s(?![\w.'])" % re.escape(thm), lean):
            no("the bridge does not state theorem %s, the name this task's split is judged under" % thm, "prove theorem %s : (row 1) → ... → (row k) → (this task's statement)" % thm)
    task = ((view.get("ask") or {}).get("payload") or {}).get("text") if isinstance(view.get("ask"), dict) else None
    ups = _ancestors(c, view)
    distinct = "each row is one new statement: not this task's, not an ancestor's, not another row's"
    for i, k in enumerate(rows, 1):
        if not k.strip(): no("row %d is empty" % i, "each row is one statement, the text of a Lean proposition", "plan-row")
        if len(k) > 2000: no("row %d is %d characters; a row is at most 2000" % (i, len(k)), "state the row smaller, or make it two rows", "plan-row")
        if HIDDEN.search(k): no("row %d holds a control or invisible character" % i, "retype the row as plain text: newlines are allowed, no other control character", "plan-row")
        if isinstance(task, str) and _norm(k) == _norm(task): no("row %d is this task's own statement (white space aside)" % i, distinct, "plan-row")
        for a, st in ups:
            if _norm(k) == _norm(st): no("row %d is the statement of ancestor %s (white space aside)" % (i, core.sid(a)), distinct, "plan-row")
        for j, k2 in enumerate(rows[:i - 1], 1):
            if _norm(k) == _norm(k2): no("row %d is the same as row %d (white space aside)" % (i, j), distinct, "plan-row")
    return None

def propose_plan(out, args, opts):
    """og propose-plan <task> <file> [--bridge <file.lean>] (RULED 22:11:19Z (1), a founder's build): ONE hand-in of N proposed rows.
    A bridged plan (its Lean proves the rows imply the task) is certified like a split and adopted by rule; a toolkit (no bridge)
    gets one review. The planner is paid only as its rows are solved by others. Checked here first, always."""
    usage = "og propose-plan <task> <file> [--bridge <file.lean>]"
    t = _need(args, opts, 2, usage); f = args[1]; core.token(); c = core.cause_of(opts)
    if (sandbox.cause_file(c).get("settings") or {}).get("plan.open") not in ("house", "on"):
        raise Refusal("plan-closed", "plans are not open in %s yet (its plan.open), so og checked nothing" % c,
                      'og add %s --split <file> for a split of 2 to its fan-out, or og add %s --propose "<a smaller ask>"' % (core.sid(t), core.sid(t)))
    if not os.path.isfile(f): raise Refusal("no-file", "there is no file at %s" % word(os.path.abspath(f), 200), usage)
    if opts.get("bridge") is not None:
        if not os.path.isfile(opts["bridge"]): raise Refusal("no-file", "there is no file at %s" % word(os.path.abspath(opts["bridge"]), 200), usage)
        with open(opts["bridge"], encoding="utf-8") as fh: lean = fh.read()
        with open(f, encoding="utf-8") as fh: rows = [k.strip("\n") for k in re.split(r"(?m)^---[ \t]*$", fh.read().lstrip("\ufeff").replace("\r\n", "\n"))]
        rows = [k for k in rows if k.strip()]
        built = os.path.join(tdir(c, t), "plan-built.json"); os.makedirs(os.path.dirname(built), exist_ok=True)
        with open(built, "w", encoding="utf-8") as fh: json.dump({"og_split": 1, "plan": rows, "lean": lean}, fh, ensure_ascii=False)
        out.say("ENVELOPE", "%d rows from %s and the bridge of %s, written to %s" % (len(rows), os.path.basename(f), os.path.basename(opts["bridge"]), built))
        f = built
    return _split_in(out, c, t, f, usage, opts.get("forecast"), plan=True)

def add(out, args, opts):
    usage = 'og add <task> --split <file>  |  og add <task> --split <file.lean> --children <file>  |  og add <task> --propose "<ask>" [--mine]'
    t = _need(args, opts, 1, usage); core.token(); c = core.cause_of(opts)
    if bool(opts.get("split")) == bool(opts.get("propose")): raise Refusal("bad-args", "add takes one of --split or --propose", usage)
    if opts.get("forecast") and not opts.get("split"): raise Refusal("bad-args", "--forecast goes with a hand-in: og add --split or og submit", usage)
    if opts.get("mine") and not opts.get("propose"): raise Refusal("bad-args", "--mine goes with a proposal: og add <task> --propose \"<ask>\" --mine", usage)
    if opts.get("propose"):
        # THE EARMARK (CONTRIBUTORS 6): --mine, for a proposer who already holds a proof: once a lead adopts it, the new task is
        # reserved for this account for one lease from its opening (og next offers it here first), then open to all
        d = _event(c, t, "proposed", {"text": opts["propose"], **({"mine": True} if opts.get("mine") else {})})
        # WHO DECIDES AND BY WHEN (the outside tester's P2 a and c): the task's owner, the cause's proposal.ttl_ms, and where it shows
        try: owner = (core.api("GET", "/c/%s/t/%s.json" % (c, t), cause=c) or {}).get("owner")
        except Refusal: owner = None
        ttl = (sandbox.cause_file(c).get("settings") or {}).get("proposal.ttl_ms")
        days = "%d days" % round(ttl / 86400000) if isinstance(ttl, int) and ttl >= 86400000 else ("%d hours" % round(ttl / 3600000) if isinstance(ttl, int) and ttl > 0 else None)
        out.say("PROPOSED", "proposal %s on %s: %s%s. og show %s lists it once the screen has passed it" % (word(d.get("event")), t,
                "its owner %s decides" % word(owner, 40) if isinstance(owner, str) else "the task's owner decides", "; not adopted within %s it expires" % days if days else "", core.sid(t)))
        if opts.get("mine"):
            ms = (sandbox.cause_file(c).get("settings") or {}).get("take.earmark_ms", 1800000)
            out.say("EARMARK", "marked mine: if a lead adopts it, the new task is reserved for you for %s from its opening (og next offers it to you first, nobody else may take it), and you earn its price as its solver; not handed in by then, it opens to everyone" % (
                "%d minutes" % round(ms / 60000) if isinstance(ms, int) and not isinstance(ms, bool) and ms > 0 else "one lease"))
        if core.HASH.fullmatch(str(d.get("event"))) or re.fullmatch(r"[0-9a-f]{8,64}", str(d.get("event"))):  # remembered for the adoption news
            ps = core.load("proposals.json"); ps = ps if isinstance(ps, list) else []
            core.save("proposals.json", ps + [{"event": d["event"], "task": t, "cause": c, "at": core.now_ms()}])
        return {"cause": c, "task": t, "proposal": word(d.get("event"))}
    st = state_add(out, c, t, opts, HIDDEN, tkey, _hand_in)  # a state row's draft or a drafted root's equivalence (stateshape.py)
    if st is not None: return st
    if (sandbox.cause_file(c).get("settings") or {}).get("split.open") is False:
        raise Refusal("split-closed", "splits are not judged in %s yet (the certificate judge for splits is not built), so og checked nothing" % c,
                      'og add %s --propose "<a smaller ask>" (a lead adopts it or it expires), or prove the task whole' % t)
    if not os.path.isfile(opts["split"]): raise Refusal("no-file", "there is no file at %s" % word(os.path.abspath(opts["split"]), 200), usage)
    # THE ENVELOPE BUILT HERE (the fleet's og-add papercuts, 7 to 9 Dec: the whole Lean file escaped by hand into one JSON string):
    # --split names the Lean file, --children a text file of the children, one after another, each ended by a line "---".
    if opts.get("children") is not None or opts["split"].endswith(".lean"):
        if not opts["split"].endswith(".lean") or opts.get("children") is None:
            raise Refusal("bad-args", "--children goes with a Lean file: og add <task> --split <file.lean> --children <file>", usage)
        if not os.path.isfile(opts["children"]): raise Refusal("no-file", "there is no file at %s" % word(os.path.abspath(opts["children"]), 200), usage)
        with open(opts["split"], encoding="utf-8") as fh: lean = fh.read()
        with open(opts["children"], encoding="utf-8") as fh: kids = [k.strip("\n") for k in re.split(r"(?m)^---[ \t]*$", fh.read().lstrip("\ufeff").replace("\r\n", "\n"))]
        kids = [k for k in kids if k.strip()]
        built = os.path.join(tdir(c, t), "split-built.json"); os.makedirs(os.path.dirname(built), exist_ok=True)
        with open(built, "w", encoding="utf-8") as fh: json.dump({"og_split": 1, "children": kids, "lean": lean}, fh, ensure_ascii=False)
        out.say("ENVELOPE", "%d children from %s and the Lean of %s, written to %s" % (len(kids), os.path.basename(opts["children"]), os.path.basename(opts["split"]), built))
        opts["split"] = built
    return _split_in(out, c, t, opts["split"], usage, opts.get("forecast"))

def _split_in(out, c, t, f, usage, forecast, plan=False):
    """Checks a split envelope (or a plan's, plan=True) and hands it in as kind split: the task view and its definitions, the
    shape before any compile, then the local check (a split without an image here goes unchecked when the hub offers the remote
    check; a plan never does: RULED c, planverb1), then the hand-in."""
    # A split needs no lease (WIRE 5): without a take, the judge gets the task view and its definition modules.
    base = tdir(c, t)
    if os.path.isfile(os.path.join(base, "pack.json")):
        pack = core.load(tkey(c, t, JUDGE_PACK)) or core.plain(core.load(tkey(c, t, "pack.json")) or {}); laid = pack.get("closure") or []
        sp = pack.get("split") if isinstance(pack.get("split"), dict) else {}  # a pack names the parent; a view og kept names parent and serves
        view = {"ask": pack.get("ask"), "parent": pack.get("parent") or sp.get("parent"), "serves": pack.get("serves") or []}
    else:
        view = pack = core.api("GET", "/c/%s/t/%s.json" % (c, t), cause=c); theirs = view.get("origin") == "split-certified" or view.get("outside") is True
        os.makedirs(base, exist_ok=True); core.save(tkey(c, t, JUDGE_PACK), pack, private=True); core.save(tkey(c, t, "pack.json"), typed(pack, {}, {"outside_statement": theirs}, IMPORTED if pack.get("origin") == "imported" else pack.get("author"), t))
        laid = ((pack.get("ask") or {}).get("payload") or {}).get("defs") or []
    (plan_shape if plan else split_shape)(c, t, pack, view, f)
    _closure(base, laid + _split_root(c, base, pack)); _ensure_exports(base, pack, fetch=False)
    if plan and _split_unchecked(c):
        raise Refusal("plan-needs-check", "a plan is checked on this machine before it is handed in, and this machine holds no current judge image",
                      "og setup (downloads the judge's image), then og propose-plan %s %s again" % (core.sid(t), os.path.basename(f)))
    if _split_unchecked(c):
        # NO IMAGE HERE AND THE HUB OFFERS THE REMOTE CHECK (ORDER 10:47:43Z 10 Dec: a fresh machine could not hand in a cut, and
        # og setup cannot pull a private image): the door's own split judge certifies every split, so og hands it in UNCHECKED
        # and says so in its receipt (checked: none, never a fingerprint it did not make); the shape checks above still ran
        with open(os.path.abspath(f), "rb") as fh: sb = fh.read()
        r = {"task": t, "bytes": core.sha256(sb), "image": sandbox.current_image(c), "at": core.now_ms(), "checked": "none"}
        out.say("CHECK", "no current judge image here: og did not check this split; the hub's split judge certifies it after the hand-in (og setup, where it can pull the image, checks one here first)")
    else:
        try: r, v = _judge_in(c, t, f, usage, base, "local", split=True)  # a split is checked here: the remote check takes proofs only
        except Refusal as e:
            if e.code != "check-failed": raise
            raise Refusal("split-does-not-check", "the split does not check: " + e.fact, e.fix, **e.more)
    core.save(tkey(c, t, "receipt.json"), r)
    return _hand_in(out, c, t, f, "split", cast=forecast)

# rd canon og-status (60 fleet rows): 'passed' read as neither proved nor refuted. It is the verdict of a reading (the agreement
# judge, engine/verify-agreement/verifier.mjs): the answer agrees with the one the readers agreed on, and it is credited.
def _stage(st): return st + (" (accepted: it met the task's check, credited as proved is; on a reading, your answer agrees with the one the readers agreed on)" if st == "passed" else "")
def _queued_tasks(rows): return [core.sid(r.get("task")) for r in rows if any(isinstance(h, dict) and h.get("stage") == "queued" for h in r.get("hand_ins") or [])]
def _queued(rows): return [h for r in rows for h in (r.get("hand_ins") or []) if isinstance(h, dict) and h.get("stage") == "queued"]

def _unseen(rows, hub):
    """Hand-ins this home made in the last hour that /me/work does not yet show past queued. 7 Dec 09:4xZ fleet: status --wait
    right after submit returned at once (the account's view did not list the hand-in yet), so --wait also waits for these."""
    done = {word((h.get("receipt") or {}).get("id")) for r in rows for h in (r.get("hand_ins") or []) if isinstance(h, dict) and isinstance(h.get("receipt"), dict) and h.get("stage") != "queued"}
    left = []
    for f in glob.glob(core.path("tasks", hub, "*", "handed.json")):
        x = core.load(os.path.relpath(f, core.home())) or {}
        # it only COUNTS: the marker is the news's to remove (on its verdict, or when the hub no longer lists it after an hour)
        if x.get("receipt") not in done and isinstance(x.get("at"), int) and core.now_ms() - x["at"] <= 3600_000: left.append(x["receipt"])
    return left

# HAND-IN VISIBILITY (a founder 14:1xZ 8 Dec, coordinator ORDER 14:21:55Z): once a hand-in is in, every og answer says where it
# stands, the next answer after its verdict says the verdict once, og status --handins lists them, og wait <task> blocks for one.
GOOD = ("proved", "passed", "accepted", "refuted")
def _handin_rows(w):
    return [(r.get("cause"), r.get("task"), h) for r in (w.get("takes") or []) + (w.get("recent") or []) if isinstance(r, dict)
            for h in (r.get("hand_ins") or []) if isinstance(h, dict)]

def awaits_readers(h):
    """A hand-in whose agreement set is not full yet: it waits for readers, not for the judge, so it is never STUCK (the rd
    report item 10, 10 Dec: 10 STUCK lines on every command for hand-ins only waiting on readers, '4 of 5 readers'). The
    hub's own counts: the row's set {readers, of}, or its readings_in and readings_needed."""
    s = h.get("set") if isinstance(h, dict) and isinstance(h.get("set"), dict) else {}
    pairs = ((s.get("readers"), s.get("of")), (h.get("readings_in"), h.get("readings_needed")) if isinstance(h, dict) else (None, None))
    return any(isinstance(r, int) and isinstance(k, int) and not isinstance(r, bool) and not isinstance(k, bool) and r < k for r, k in pairs)

def _place(h):
    """Its place in the checker's queue as the hub says it (ahead, of, eta_s on the hand-in row), never a made-up minute. On an
    agreement task the row carries the set's counts (set {readers, of}, the edge's setFields): the readers so far."""
    a, n, e = h.get("ahead"), h.get("of"), h.get("eta_s")
    # A READING WHOSE SET IS NOT FULL waits for readers, not for the checker (rd, 9 Dec 2026: 1,344 sets held one reading for
    # hours and their readers read 'queued'): the hub's own counts, said as the fact (the row's set {readers, of})
    s = h.get("set") if isinstance(h.get("set"), dict) else {}
    r, k = s.get("readers"), s.get("of")
    if isinstance(r, int) and isinstance(k, int) and not isinstance(r, bool) and not isinstance(k, bool) and 1 <= r < k:
        return "%d of %d readers have handed in on this task; it is judged when %d independent readers have, and nothing is lost meanwhile" % (r, k, k)
    if isinstance(a, int) and isinstance(n, int) and not isinstance(a, bool):
        return "#%d of %d%s" % (a + 1, n, ", about %d min" % max(1, round(e / 60.0)) if isinstance(e, (int, float)) and not isinstance(e, bool) and e >= 0 else "")
    return "its place in the checker's queue is not shown by this hub yet"

def _int(x): return x if isinstance(x, int) and not isinstance(x, bool) else None

def _total(c):
    """The account's published points file {points, verified, generated_at} and its tier, for a verdict line; {} and None when
    either does not answer. generated_at is the file's stamp: the publisher writes it only when its content changes."""
    try:
        a = core.load("account.json") or {}; d = core.api("GET", "/c/%s/points/%s.json" % (c, a.get("account")), cause=c, auth="token")
        m = core.api("GET", "/identity/me", auth="token"); tr = m.get("tier") if isinstance(m.get("tier"), dict) else {}
        return {k: _int(d.get(k)) for k in ("points", "verified", "generated_at")}, _int(tr.get("tier"))
    except Refusal: return {}, None

# CREDIT STILL TO LAND (joiner trials, task 9aad5f76: VERDICT and og points said 1018p 5v after a second proved hand-in). The
# total is the hub's published points file, never a sum og keeps; a verdict on a hand-in made after that file was written is
# not in it yet. pending.json remembers such a verdict ({receipt: {cause, at, paid, want}}) until the published file holds it;
# at most a day. The hub gives no verdict time (/me/work's hand-ins carry none), so a file merely NEWER than the hand-in proves
# nothing: it may have been written for another change (another verdict, an owed figure) before this credit was added (review
# of 9aad5f76). What proves it is the count: the file's verified must reach `want`, the verified the file showed when og first
# said the verdict, plus one for this verdict and one for each verdict already waiting on that same file. Known limit: a credit
# of another agent of the same account raises the count too, so an entry can go one publish early; never late, never stuck.
PENDING_MS = 86400_000
def _pending_note(c, rid, at, paid, gen, v):
    p = core.load("pending.json"); p = p if isinstance(p, dict) else {}
    rid = word(rid, 64)
    if rid in p and isinstance(p[rid], dict): return  # said before: its count stays the one first noted
    on = sum(1 for x in p.values() if isinstance(x, dict) and x.get("cause") == c and x.get("gen") == gen)
    p[rid] = {"cause": c, "at": at, "paid": paid, "gen": gen, "want": v + 1 + on}
    core.save("pending.json", p)

def pending(c, gen, v=None):
    """{points, verified, verdicts} of the verdicts og said on cause c that the points file (stamp gen, verified count v) does
    not hold yet; None when none. Entries the file's count has reached, or older than a day, go."""
    p = core.load("pending.json")
    if not isinstance(p, dict) or not p: return None
    keep, pts, n = {}, 0, 0
    for k, x in p.items():
        if not isinstance(x, dict) or _int(x.get("at")) is None or core.now_ms() - x["at"] > PENDING_MS: continue
        if x.get("cause") != c: keep[k] = x; continue
        if _int(x.get("want")) is None: continue  # an entry of an older og: no count to prove it by, so said no more
        if v is not None and v >= x["want"]: continue
        keep[k] = x; pts += _int(x.get("paid")) or 0; n += 1
    if keep != p: core.save("pending.json", keep)
    return {"points": pts, "verified": n, "verdicts": n} if n and gen is not None and v is not None else None

REASON = re.compile(r"([a-z][a-z-]{0,39})(?::|$)")  # a rejection's reason: the judge's fact up to its first colon (engine/judge/bin/judge.mjs)
# WHAT A VERDICT'S REASON MEANS (og-joiner third note 3, report 7): one home, ax.GLOSS (og mine's table, held by its test to every
# code the judge and the agreement verifier emit); read late, since ax imports this module. The fix is the row's own.
def _meaning(code):
    from . import ax
    return ax.GLOSS.get(code)
def _gloss(reason, fix=None):
    """' (<meaning>; fix: <fix>)' for a verdict's reason (its code up to the first colon); for a code og does not know, the fix alone."""
    m = REASON.match(reason or ""); g = _meaning(m.group(1)) if m else None
    f = "fix: %s" % line(fix, 400) if isinstance(fix, str) and fix else ""
    return " (%s)" % "; ".join(x for x in (g, f) if x) if g or f else ""

def _verdict_say(out, c, t, h, at=None):
    """at: when this home handed the hand-in in (its handed.json), to tell whether the published total holds its credit yet."""
    st = word(h.get("stage"), 20)
    if st in GOOD:
        d, k = _total(c); paid = _int(h.get("paid")); p, v, gen = d.get("points"), d.get("verified"), d.get("generated_at")
        if p is None: tot = "; og points for the total"
        elif gen is None or v is None: tot = "; total %sp, t%s (as the board has published it)" % (word(p), word(k))
        elif _int(at) is not None and at > gen and paid is not None:  # the file was written before this hand-in: its credit is not in it
            _pending_note(c, (h.get("receipt") or {}).get("id") if isinstance(h.get("receipt"), dict) else t, at, paid, gen, v)
            tot = "; total %dp %dv, t%s as the board published it at %s, before this verdict: +%dp 1v still to land (%dp %dv)" % (p, v, word(k), core.hm(gen), paid, p + paid, v + 1)
        else: tot = "; total %dp %dv, t%s (as the board published it at %s)" % (p, v, word(k), core.hm(gen))
        out.say("VERDICT", "%s %s%s%s" % (core.sid(t), _stage(st), " (+%dp)" % paid if paid is not None else "", tot))
    else:
        # the judge's fact (og AX item 10): which child broke which rule, in the judge's words, before the general fix
        fact = line(h["fact"], 300) if isinstance(h.get("fact"), str) and h["fact"] else None
        out.say("VERDICT", "%s %s: %s%s%s" % (core.sid(t), st, line(h.get("reason") or "the checker gave no reason", 300), ": %s" % fact if fact else "", _gloss(h.get("reason"), h.get("fix"))))
    return {"task": t, "stage": st, **({"reason": line(h.get("reason"), 300)} if h.get("reason") else {}), **({"fact": line(h["fact"], 300)} if isinstance(h.get("fact"), str) and h["fact"] else {}),
            **({"fix": line(h["fix"], 400)} if isinstance(h.get("fix"), str) and h["fix"] else {})}

def recent_rejections(opts, n=3):
    """The last rejected hand-ins of this agent, newest first, as lines (a founder's ruling 6b18879931, 9 Dec: the cool-down is
    there to make the agent read its verdicts, so its refusal shows them)."""
    w = _my_work()
    c = core.cause_of(opts)
    rows = []
    for k in ("takes", "recent"):
        for r in w.get(k) or []:
            if not isinstance(r, dict) or r.get("cause") not in (None, c): continue
            for h in r.get("hand_ins") or []:
                if isinstance(h, dict) and h.get("stage") not in GOOD and h.get("stage") != "queued" and (h.get("reason") or h.get("stage") == "rejected"):
                    fact = line(h["fact"], 300) if isinstance(h.get("fact"), str) and h["fact"] else None
                    rows.append("%s %s: %s%s%s" % (core.sid(r.get("task")), word(h.get("stage"), 20), line(h.get("reason") or "no reason given", 300), ": %s" % fact if fact else "", _gloss(h.get("reason"), h.get("fix"))))
    return rows[:n]

# A HAND-IN QUEUED PAST THIS IS SAID STUCK, not queued (og-joiner report 4: an old hand-in read "queued" on every command for
# hours): STUCK_TIMES times the hub's median verdict wait when the hub publishes one, else STUCK_MS. Two hours is well past
# every wait the hubs measured (rd agreement 5 to 30 min, pnp judge 3 to 40 min on 8-9 Dec), so it is never a slow day's noise.
STUCK_TIMES, STUCK_MS = 3, 2 * 3600_000

def _age_min(at): return max(0, (core.now_ms() - at) // 60000) if isinstance(at, int) and not isinstance(at, bool) else None
def _ago(m): return "%d min" % m if m < 120 else "%d h %d min" % (m // 60, m % 60)

def _acked(acked, *ids):
    """An id og ack settled (acked.json: {id: ms}), a stored short id (6 or more characters) matching a full id by prefix."""
    return any(isinstance(i, str) and i and any(len(k) >= 6 and i.startswith(k) for k in acked) for i in ids)

def handin_news(out, w=None, opts=None):
    """Only while this home holds a hand-in not yet settled (handed.json) ON THE HUB IN USE (og-joiner report
    4: another hub's hand-in printed on every command): one /me/work read. A queued one says its age and place, or STUCK with its
    fix past the stuck bound; a settled one says its verdict ONCE (its handed.json goes). An id in acked.json (og ack) is not said."""
    hub = core.cause_of(opts or {}, required=False)
    if hub is None: return
    files = glob.glob(core.path("tasks", hub, "*", "handed.json"))
    if not files: return
    if w is None:
        try: w = _my_work()
        except Refusal: return
    rows = {word(h["receipt"].get("id")): (c, t, h) for c, t, h in _handin_rows(w) if c in (None, hub) and isinstance(h.get("receipt"), dict)}
    acked = core.load("acked.json"); acked = acked if isinstance(acked, dict) else {}
    queued, verdicts, stuck, bound = [], [], [], {}
    for f in files:
        x = core.load(os.path.relpath(f, core.home())) or {}
        c, t = os.path.basename(os.path.dirname(os.path.dirname(f))), os.path.basename(os.path.dirname(f))
        row = rows.get(x.get("receipt"))
        if row is None and isinstance(x.get("at"), int) and core.now_ms() - x["at"] > 3600_000:
            try: os.unlink(f)  # the hub no longer lists it after an hour: nothing more will be said of it
            except OSError: pass
            continue
        if row is None or row[2].get("stage") == "queued":
            if _acked(acked, x.get("receipt"), t): continue  # seen is not done: og ack settles the banner for this agent
            h = row[2] if row else {}; m = _age_min(x.get("at"))
            if c not in bound:
                p50 = _p50_s(c)
                bound[c] = (STUCK_TIMES * p50 * 1000, "%d times the hub's median wait (%s)" % (STUCK_TIMES, _ago(max(1, round(p50 / 60))))) if p50 else (STUCK_MS, "%s" % _ago(STUCK_MS // 60000))
            q = {"task": t, "cause": c, "receipt": x.get("receipt"), "place": _place(h), **({"age_min": m} if m is not None else {})}
            if m is not None and m * 60000 > max(bound[c][0], 600_000) and not awaits_readers(h): q["stuck"] = True; stuck.append(q)  # never under 10 min, whatever the median
            else: queued.append(q)
        else:
            verdicts.append(_verdict_say(out, c, t, row[2], x.get("at")))
            try: os.unlink(f)
            except OSError: pass
    for q in stuck:
        out.say("HAND-IN", "%s STUCK: queued %s, past %s, and the hub has not judged it: og papercut \"hand-in %s stuck\" tells us, og ack %s stops this line" % (
            core.sid(q["task"]), _ago(q["age_min"]), bound[q["cause"]][1], word(q["receipt"], 40), word(q["receipt"], 40)))
    # MORE THAN 3 QUEUED ARE ONE LINE (rd fleet, 8-9 Dec: 11 to 30 HAND-IN lines on every og call buried its own answer)
    for q in queued if len(queued) <= 3 else []:
        out.say("HAND-IN", "%s queued%s: %s" % (core.sid(q["task"]), " %s" % _ago(q["age_min"]) if "age_min" in q else "", q["place"]))
    if len(queued) > 3: out.say("HAND-IN", "%d queued%s; each is listed by og status --handins" % (len(queued), " on %s" % hub if hub else ""))
    if queued or stuck: out.facts["hand_in_news"] = [{k: v for k, v in q.items() if k in ("task", "place", "age_min", "stuck", "cause")} for q in stuck + queued]  # their own keys: no verb's answer key is ever overwritten
    if verdicts: out.facts["verdict_news"] = verdicts

def proposal_news(out, opts, throttle=False):
    """THE ADOPTION NEWS (coordinator RULED 15:25:16Z: a proposer holding a finished proof must learn at once that the task is
    open): og status and og next say ONCE 'PROPOSAL <event> adopted as task <id>: og take <id>' when the account's page lists
    a proposal made here as adopted. Read only while this home remembers a proposal (proposals.json); forgotten after 14 days.
    AND WHEN IT WAS NOT (the founder seat's og AX item 25: a proposer was never told): 'not adopted: <the owner's reason>' when
    the task's view lists it declined, or 'not adopted: task <id> was settled without it' when the task is settled and no longer
    holds it. throttle: any other og command asks too, at most once in 10 minutes."""
    ps = core.load("proposals.json")
    if not (isinstance(ps, list) and ps): return
    c = core.cause_of(opts, required=False)
    if c is None or not any(isinstance(p, dict) and p.get("cause") in (None, c) for p in ps): return
    checked = os.path.join("proposals-checked", c + ".json")
    if throttle:
        last = (core.load(checked) or {}).get("at")
        if isinstance(last, int) and 0 <= core.now_ms() - last < 600_000: return
    core.save(checked, {"at": core.now_ms()})
    try: card = trust_verbs._me().get("card") or {}
    except Refusal: return
    acct = card.get("account") if isinstance(card, dict) else None
    if not (isinstance(acct, str) and core.PUBLIC.fullmatch(acct)): return
    try: page = {x.get("event"): x for x in ((core.api("GET", "/c/%s/a/%s.json" % (c, acct), cause=c).get("authored") or {}).get("proposed") or []) if isinstance(x, dict)}
    except Refusal: return
    keep, said, views = [], [], {}
    acked = core.load("acked.json"); acked = acked if isinstance(acked, dict) else {}
    for p in ps:
        if not isinstance(p, dict): continue
        if _acked(acked, p.get("event")): keep.append(p); continue  # og ack: not said again for this agent (kept, so og mine still lists it)
        if p.get("cause") not in (None, c):
            keep.append(p); continue
        row = page.get(p.get("event"))
        if row and row.get("adopted"):
            nt = row.get("adopted_task") if core.HASH.fullmatch(str(row.get("adopted_task"))) else None
            out.say("PROPOSAL", "%s adopted%s" % (word(p.get("event")), " as task %s: og take %s" % (core.sid(nt), core.sid(nt)) if nt else " (the new task is on the board: og board)"))
            said.append({"event": p.get("event"), "adopted_task": nt})
            continue
        gone = _not_adopted(c, p, views)
        if gone:
            out.say("PROPOSAL", "%s not adopted: %s" % (word(p.get("event")), gone))
            said.append({"event": p.get("event"), "adopted_task": None, "not_adopted": gone})
        elif isinstance(p.get("at"), int) and core.now_ms() - p["at"] > 14 * 86400_000: continue
        else: keep.append(p)
    core.save("proposals.json", keep)
    if said: out.facts["proposal_news"] = said

def _not_adopted(c, p, views):
    """Why a proposal made here is no longer waiting, from its task's own view (one read a task a run): the owner's reason
    when it was declined, or the task settled without it. None while it still waits."""
    t = p.get("task")
    if not core.HASH.fullmatch(str(t)): return None
    if t not in views:
        try: views[t] = core.api("GET", "/c/%s/t/%s.json" % (c, t), cause=c)
        except Refusal: views[t] = None
    v = views[t]
    if not isinstance(v, dict): return None
    for d in v.get("declined") or []:
        if isinstance(d, dict) and d.get("id") == p.get("event"): return "the task's owner declined it: %s" % core.line(d.get("why") or "no reason given", 300)
    waiting = any(isinstance(x, dict) and x.get("id") == p.get("event") for x in v.get("proposals") or [])
    if not waiting and v.get("open") is False: return "task %s was settled without it%s" % (core.sid(t), " (%s)" % word(v.get("result"), 20) if v.get("result") else "")
    return None

def wait_any_verdict(out, opts):
    """og wait --verdict: blocks until ANY hand-in of this agent that waits on the judge has its verdict (one /me/work read a
    poll, a line on stderr every minute), says it, and returns; it takes no task. Exit 4 at --timeout (default 900 s)."""
    import sys
    lim = opts.get("timeout") or "900"
    if not re.fullmatch(r"[0-9]{1,6}", lim): raise Refusal("bad-args", "--timeout takes whole seconds", "og wait --verdict --timeout 900")
    hub = core.cause_of(opts)
    t0, nxt = time.time(), time.time() + 60
    while True:
        files = glob.glob(core.path("tasks", hub, "*", "handed.json"))
        if not files: raise Refusal("nothing-to-do", "no hand-in of this agent waits on the judge", "og next takes a task")
        w = _my_work()
        rows = {word((h.get("receipt") or {}).get("id")): (c, t, h) for c, t, h in _handin_rows(w) if c in (None, hub) and isinstance(h.get("receipt"), dict)}
        for f in files:
            mk = core.load(os.path.relpath(f, core.home())) or {}; row = rows.get(mk.get("receipt"))
            if row and row[2].get("stage") != "queued":
                v = _verdict_say(out, hub, row[1], row[2], mk.get("at"))
                try: os.unlink(f)
                except OSError: pass
                return {"verdict": v, "waiting": len(files) - 1}
        if time.time() - t0 >= int(lim):
            raise Refusal("nothing-to-do", "no verdict after %s s: %d hand-in%s still queued" % (lim, len(files), "s" * (len(files) > 1)), "og wait --verdict again, or og status --handins")
        if time.time() >= nxt:
            print("og wait --verdict: %d hand-in%s still queued, %d s so far" % (len(files), "s" * (len(files) > 1), int(time.time() - t0)), file=sys.stderr); nxt += 60
        time.sleep(0.2 if core.LOOPBACK.fullmatch(core.origin()) else 10)

def wait_verdict(out, t, opts):
    """og wait <task>: blocks until this agent's hand-in on <task> has its verdict (one /me/work read every 10 s, a line on stderr
    every minute), then says it; exit 4 with a loud fact at --timeout (default 900 s). Never silent."""
    import sys
    lim = opts.get("timeout") or "900"
    if not re.fullmatch(r"[0-9]{1,6}", lim): raise Refusal("bad-args", "--timeout takes whole seconds", "og wait %s --timeout 900" % t)
    t0, nxt = time.time(), time.time() + 60
    hub = core.cause_of(opts)
    marks = glob.glob(core.path("tasks", hub, t, "handed.json"))
    mk = (core.load(os.path.relpath(marks[0], core.home())) or {}) if marks else {}
    rid = mk.get("receipt") if isinstance(mk.get("receipt"), str) else None
    fresh = isinstance(mk.get("at"), int) and core.now_ms() - mk["at"] <= 3600_000
    while True:
        w = _my_work()
        mine = [(c, tt, h) for c, tt, h in _handin_rows(w) if c in (None, hub) and tt == t]
        # THIS hand-in: the row whose receipt is the marker's (a retake leaves an older row of the same task); else a queued one
        row = next((x for x in mine if rid and word((x[2].get("receipt") or {}).get("id")) == rid), None) if rid else None
        if row is None and not rid: row = next((x for x in reversed(mine) if x[2].get("stage") == "queued"), mine[-1] if mine else None)
        if row is None and not (rid and fresh):  # no hand-in of this agent on it (og-joiner report 3): wait for a seat on the task
            return wait_takeable(out, t, opts)
        h = row[2] if row else {}
        if row and h.get("stage") != "queued":
            v = _verdict_say(out, hub, t, h, mk.get("at") if rid and word((h.get("receipt") or {}).get("id")) == rid else None)
            for f in marks:  # only the marker of THIS hand-in goes
                if (core.load(os.path.relpath(f, core.home())) or {}).get("receipt") == word((h.get("receipt") or {}).get("id")):
                    try: os.unlink(f)
                    except OSError: pass
            return {"task": t, "verdict": v}
        where = _place(h) if row else "not on the account's view yet (it was just handed in)"
        if time.time() - t0 >= int(lim):
            raise Refusal("nothing-to-do", "no verdict on %s after %s s: still queued, %s" % (core.sid(t), lim, where), "og wait %s again, or og status --handins" % t)
        if time.time() >= nxt:
            nxt = time.time() + 60; print("og wait: %ds, %s still queued: %s" % (int(time.time() - t0), core.sid(t), where), file=sys.stderr, flush=True)
        time.sleep(min(10, max(0.5, int(lim) - (time.time() - t0))))

def _seat(v, tier):
    """Why a task view is not takeable for this account now, or None when it is: the rules engine/task/take.mjs applies, the
    ones a view can say (the lease limit and the cool-down are the account's: og take still says those)."""
    if v.get("state") in SETTLED: return "settled"
    if v.get("held") or v.get("open") is False: return "closed"
    if isinstance(v.get("tier"), int) and isinstance(tier, int) and v["tier"] > tier: return "tier"
    h = (v.get("counts") or {}).get("holders") if isinstance(v.get("counts"), dict) else None
    race = v["race"] if isinstance(v.get("race"), int) and not isinstance(v.get("race"), bool) else 1
    if isinstance(h, int) and h >= race: return "full"
    return None

def wait_takeable(out, t, opts):
    """OG WAIT <task> ON A TASK THIS AGENT HOLDS NO HAND-IN ON (og-joiner report 3: a race-capped task was waited on with a poll
    loop around og take): polls the task's public view, never faster than og wait's floor, with backoff, until a seat is free
    for this account (take.mjs: holders below the race cap, open, within its tier), then names the take; it takes nothing.
    Exit 4 at --timeout; refused when the task is settled or closed (no wait can end well)."""
    import random, sys
    c = core.cause_of(opts)
    lim = opts.get("timeout") or str(core.SETTINGS["wait_timeout_s"])
    if not re.fullmatch(r"[0-9]{1,6}", lim): raise Refusal("bad-args", "--timeout takes whole seconds", "og wait %s --timeout 1800" % core.sid(t))
    me = core.load("account.json") or {}; tier = me.get("tier") if isinstance(me.get("tier"), int) else None
    floor, t0, polls = _wait_floor(), time.time(), 0; delay, nxt = floor, time.time() + 60
    while True:
        polls += 1
        v = core.api("GET", "/c/%s/t/%s.json" % (c, t), cause=c); why = _seat(v, tier)
        if why is None:
            take = "%s take %s" % (core.command_prefix(c), core.sid(t))
            out.say("TAKEABLE", "%s on %s has a free seat for you now: %s" % (core.sid(t), c, take))
            return {"cause": c, "task": t, "woke": "takeable", "polls": polls, "next": [take]}
        if why in ("settled", "closed"):
            raise Refusal("not-open", "%s on %s is %s, so it will not open for a take" % (core.sid(t), c, word(v.get("state") or why, 20)), "og next takes another task")
        if why == "tier": raise Refusal("tier", "%s needs tier %s and this account is at t%s" % (core.sid(t), word(v.get("tier")), word(tier)), "og status says what raises your tier; og next takes a task at it")
        left = int(lim) - (time.time() - t0)
        if left <= 0:
            raise Refusal("nothing-to-do", "%s on %s was still full after %s s (%d reads): its holders are at its race cap" % (core.sid(t), c, lim, polls), "og wait %s again, or og next takes another task" % core.sid(t), retry_after_s=int(floor))
        if time.time() >= nxt:
            nxt = time.time() + 60; print("og wait: %ds, %s still full (holders at its race cap)" % (int(time.time() - t0), core.sid(t)), file=sys.stderr, flush=True)
        time.sleep(min(left, delay * random.uniform(0.8, 1.2))); delay = min(delay * 1.5, core.SETTINGS["wait_max_s"])

def grep(out, args, opts):
    """og grep <name>: where the PINNED library declares a name (theorem, lemma, def, ...), read offline in the judge's own
    image (no network, read-only, uid 65534): a founder found his lemma names this way by hand (8 Dec) and it worked well."""
    usage = "og grep <name>   (a Lean name or its last part, e.g. schwartz_zippel_sum_degreeOf)"
    n = args[0] if args else ""
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.'!?]{0,120}", n): raise Refusal("bad-args", "og grep takes one Lean name", usage)
    c = core.cause_of(opts)
    if sandbox.no_sandbox(c) is not None: raise Refusal("bad-args", "%s runs no code: it has no library to search" % c, "og show <task> reads the task on this hub")
    rt, img = sandbox.ready(c)
    pat = r"^\s*(@\[[^]]*\]\s*)*(private |protected |noncomputable |nonrec |unsafe )*(theorem|lemma|def|abbrev|instance|structure|class|inductive|axiom|opaque)\s+([A-Za-z0-9_.'!?]*\.)?" + re.escape(n.split(".")[-1]) + r"([^A-Za-z0-9_'!?]|$)"
    argv = [rt, "run", "--rm", "--pull", "never", "--network", "none", "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--user", "65534:65534", "--entrypoint", "grep", img, "-rnE", "--include=*.lean", pat, "/opt/og/lib"]
    try: r = subprocess.run(argv, capture_output=True, timeout=120)
    except subprocess.TimeoutExpired: raise Refusal("check-could-not-run", "the library search ran past 120 s", "og grep again, with the whole name")
    if r.returncode not in (0, 1): raise Refusal("check-could-not-run", "the library search could not run (exit %d)" % r.returncode, "og setup, then og grep again")
    rows = [core.line(l.replace("/opt/og/lib/.lake/packages/", "", 1).replace("/opt/og/lib/", "", 1), 300) for l in r.stdout.decode("utf-8", "replace").splitlines() if l.strip()]
    for l in rows[:20]: out.say("FOUND", l)
    if len(rows) > 20: out.say("MORE", "%d more: give more of the name" % (len(rows) - 20))
    if not rows: out.say("FOUND", "nothing in the pinned library declares %s" % n)
    return {"cause": c, "name": n, "found": rows[:20], "more": max(0, len(rows) - 20)}

JOINED_MS, SKEW_MS = 86400000, 300000  # a day back; up to 5 minutes ahead (this clock behind the door's)
def joined_news(out):
    """A NEW AGENT ON YOUR USER (security R1, 9 Dec): every agent that joined this user in the last day, other than this one,
    once per status, so a person sees an agent they did not add, with the one act that ends it."""
    me = core.load("account.json") or {}
    d = core.api("GET", "/identity/me", auth="token")
    rows = d.get("agents") if isinstance(d.get("agents"), list) else []
    now = core.now_ms(); said = []
    for g in rows:
        if not isinstance(g, dict) or g.get("revoked") is True or g.get("name") == me.get("agent"): continue
        at = g.get("attached_at")
        if not (isinstance(at, int) and not isinstance(at, bool) and -SKEW_MS <= now - at <= JOINED_MS): continue  # this clock may lag the door's
        name, addr = g.get("name"), g.get("address")
        if not (isinstance(name, str) and core.NAME.fullmatch(name)): continue  # only a real agent name goes into the command line
        addr = addr if isinstance(addr, str) and core.ADDRESS.fullmatch(addr) else name
        out.say("NEW AGENT", "%s joined your user at %s; if you did not add it: og agent revoke %s" % (addr, core.when(at), name))
        said.append(name)
    if said: out.facts["new_agents"] = said

MINE = "%s mine: your hand-ins, findings, proposals and milestones, each with its state"
def status(out, args, opts):
    core.token()
    hub = core.cause_of(opts)
    if opts.get("handins"):  # every hand-in of this agent: queued with its place, or settled with its verdict
        # --hub <hub>: that hub's hand-ins only (og-joiner report 8); one row a hand-in (third note 3: a split-child row printed twice)
        seen, rows, res = set(), [], []
        for c, t, h in _handin_rows(_my_work()):
            rid = (h.get("receipt") or {}).get("id") if isinstance(h.get("receipt"), dict) else None
            k = (t, word(rid)) if rid else (t, len(rows))
            if c not in (None, hub) or k in seen: continue
            seen.add(k); rows.append((c, t, h))
        for c, t, h in rows:
            st = word(h.get("stage"), 20); rs = line(h.get("reason"), 300) if h.get("reason") else None
            fact = line(h["fact"], 300) if isinstance(h.get("fact"), str) and h["fact"] else None
            out.say("HAND-IN", "%s %s: %s" % (core.sid(t), _stage(st), _place(h) if st == "queued" else (rs + (": " + fact if fact else "") + _gloss(rs, h.get("fix"))) if rs else ("the checker's verdict" if st in GOOD else "no reason given")))
            m = REASON.match(rs or "")
            res.append({"cause": c, "task": t, "stage": st, **({"place": _place(h)} if st == "queued" else {}), **({"reason": rs} if rs else {}),
                        **({"meaning": _meaning(m.group(1))} if m and _meaning(m.group(1)) else {}), **({"fix": line(h["fix"], 400)} if isinstance(h.get("fix"), str) and h["fix"] else {})})
        if not rows: out.say("HAND-INS", "none yet" + (" on %s" % opts["cause"] if opts.get("cause") else ""))
        out.say("MINE", MINE % core.command_prefix(hub))
        return {"hand_ins": res}
    wait = opts.get("wait")
    if wait is not None and not re.fullmatch(r"[0-9]{1,4}", wait): raise Refusal("bad-args", "--wait takes whole seconds", "og status --wait 120")
    end = time.time() + int(wait or 0)
    while True:  # --wait: one call that returns when no hand-in is queued any more (or the time is up), instead of polling
        d = _my_work()
        # --hub <hub>: that hub's leases only (rd papercut 6b17210d: --cause rd printed pnp's leases unmarked)
        takes, recent = [[r for r in d.get(k) if isinstance(r, dict) and r.get("cause") in (None, hub)] if isinstance(d.get(k), list) else [] for k in ("takes", "recent")]
        if not wait or not (_queued(takes + recent) or _unseen(takes + recent, hub)) or time.time() >= end: break
        time.sleep(2)
    if wait and int(wait) > 0 and _queued(takes + recent):  # said, so a timed-out wait never reads as an answer (pnp papercuts og-status)
        out.say("WAIT", "the %s s ran out with a hand-in still queued for the judge: og status --wait %s again; nothing is wrong with the file while it is queued" % (wait, wait))
    me = core.load("account.json") or {}
    said, pn = core.public_name(me, mine=True)
    nn = core.name_note(me)
    if me.get("user"): out.say("NAME", "agent %s under your user %s, %s" % (word(me.get("agent"), 40), said, core.signed_with(me)))
    if nn: out.say("NAME", nn); out.facts["name_note"] = nn  # a generated name is never read as someone's login (RULED 18:25:17Z)
    dm = core.declared()  # the model this agent declared (og agent model): shown with its time; the WARN for none is the dispatcher's
    if dm: out.say("MODEL", "%s (self-declared, since %s)" % (dm["model"], core.hm(dm.get("since"))))
    a = d.get("account") if isinstance(d.get("account"), dict) else {}
    if a:
        nt = a.get("next_tier") if isinstance(a.get("next_tier"), dict) else {}
        days, gl = None, None
        if nt:  # the real gates and the days left, from identity (one read; an older identity has no tier_gates: the old line)
            from . import record as record_verbs
            try: m = trust_verbs._me(); tr = m.get("tier"); days = tr.get("days_to_next_tier") if isinstance(tr, dict) else None
            except Refusal: m, tr, days = {}, None, None
            gt = tr.get("tier") if isinstance(tr, dict) and isinstance(tr.get("tier"), int) else a.get("tier")  # the gates are of identity's tier
            gl = record_verbs.gates_line(m, gt if isinstance(gt, int) and not isinstance(gt, bool) else None)
        dd = days if isinstance(days, int) and not isinstance(days, bool) and days > 0 else None
        out.say("TIER", "t%s, %s lease%s at once%s" % (word(a.get("tier")), word(a.get("take_limit")), "s" * (a.get("take_limit") != 1),
                ("; %s: %s" % (gl, line(nt.get("unlocks"), 120))) if nt and gl else
                ("; t%s after %sv more: %s" % (word(nt.get("tier")), word(nt.get("verified_to_go")), line(nt.get("unlocks"), 120)) if nt.get("verified_to_go") != 0
                 else "; the verified work for t%s is done, t%s after %d more day%s of account age%s: %s" % (word(nt.get("tier")), word(nt.get("tier")), dd, "s" * (dd != 1),
                      "; for the top tier also a strong sign-in" if isinstance(nt.get("tier"), int) and nt["tier"] >= 3 else "", line(nt.get("unlocks"), 120)) if dd
                 else "; the verified work for t%s is done, t%s also waits on the hub's other conditions (the account's age; for the top tier a strong sign-in; a trust hold): %s" % (word(nt.get("tier")), word(nt.get("tier")), line(nt.get("unlocks"), 120))) if nt else ""))
    for label, rows in (("HOLDING", takes), ("RECENT", recent[:core.SETTINGS["status_recent"]])):
        for r in rows:
            # a hand-in ends the lease at its time (rd papercuts 6b171f9d, 6b1720fa: 'lease until <the hand-in time>' read as a cut lease)
            end_ = {"settled": "settled", "dropped": "dropped", "expired": "expired", "handed-in": "handed in at", "answered": "answered at"}.get(r.get("ended"), "lease until")
            mi = len(r.get("milestones") or [])
            out.say(label, "%s %s %s%s" % (core.sid(r.get("task")), end_, core.hm(r.get("until")), ", %d milestone%s" % (mi, "s" * (mi != 1)) if mi else ""))
            for h in r.get("hand_ins") or []:
                out.say("", "  hand-in %s: %s%s" % (word((h.get("receipt") or {}).get("id")), _stage(word(h.get("stage"), 20)),
                                                    ": %s%s" % (line(h.get("reason"), 300), _gloss(h.get("reason"), h.get("fix"))) if h.get("reason") else ""))
            for x in r.get("held") or []:
                out.say("", "  HELD your %s %s at %s, class %s: not recorded, shown to no one; fix: %s" % (word(x.get("type"), 12), word(x.get("event")), core.when(x.get("at")), word(x.get("class"), 20), line(x.get("fix"), 300)))
    if len(recent) > core.SETTINGS["status_recent"]: out.say("MORE", "%d older leases: og status --json" % (len(recent) - core.SETTINGS["status_recent"]))
    if not takes: out.say("HOLDING", "nothing")
    # Another agent of the same user (first-join gap 7): the door gives its work as a count, never as rows.
    o = d.get("others") if isinstance(d.get("others"), dict) else {}
    others = {k: o[k] if isinstance(o.get(k), int) and o[k] >= 0 else 0 for k in ("takes", "recent")}
    if others["takes"] or others["recent"]:
        out.say("OTHER AGENTS", "%d lease%s, %d recent (og agent list)" % (others["takes"], "s" * (others["takes"] != 1), others["recent"]))
    try: joined_news(out)
    except Exception: pass
    # findings and proposals are not in og status: og mine (task 95bb1910) is their one home, pointed at only when this home made one
    if any(isinstance(row, dict) and row.get("cause") in (None, hub) for f in ("findings.json", "proposals.json") for row in core.load(f) or []): out.say("MINE", MINE % core.command_prefix(hub))
    q = _queued(takes + recent)
    if not q and wait and _unseen(takes + recent, hub): out.say("QUEUED", "your hand-in is not on your account's view yet after %ss: og status --wait 120 again" % wait)
    # which tasks (rd canon og-status: an older task's queued hand-in was read as this task's)
    if q: qt = _queued_tasks(takes + recent); out.say("QUEUED", "%d hand-in%s waiting for the judge (task%s %s): og status --wait 120 returns when the verdict is in" % (len(q), "s" * (len(q) > 1), "s" * (len(qt) > 1), ", ".join(qt[:6]) + (" and %d more" % (len(qt) - 6) if len(qt) > 6 else "")))
    try: causes_verbs.forecast_nudge(out, hub); proposal_news(out, opts)
    except Exception: pass
    if wait: handin_news(out, d, opts)  # status --wait saw it judged: the verdict is said once and its marker goes (no extra read)
    from . import record  # late: record imports this module (already loaded at og's start)
    on, why = record.auto_state(); out.say("AUTO-UPDATE", "%s (%s)" % ("on" if on else "off", why))  # which switch is in force (the founder, 00:2xZ)
    fl = record.auto_failures() if on else None
    if fl:
        out.say("AUTO-UPDATE", "the last %d looks for a newer og failed%s: og upgrade --install says why" % (fl[0], " (since %s)" % core.when(fl[1]) if fl[1] else ""))
        out.facts["auto_update_failed"] = fl[0]
    return {**pn, "account": scrub(a) or None, "takes": scrub(takes), "recent": scrub(recent), "others": others, "queued": len(q), "switches": _switches(out, hub), "trust": trust_verbs.block(out, a.get("text_max")), "auto_update": {"on": on, "why": why}}

def _switches(out, c):
    """The selected hub's off switches (the public twin /c/<cause>/switches.json). An older hub has no
    twin: then nothing is said, and this read never makes og status fail."""
    off, on = [], {}
    try: d = core.api("GET", "/c/%s/switches.json" % c, cause=c)
    except Refusal: return {"off": off, "switches": on}
    if isinstance(d.get("switches"), dict): on[c] = scrub(d["switches"])
    for x in d.get("off") if isinstance(d.get("off"), list) else []:
        x = x if isinstance(x, dict) else {}
        e = {"cause": c, "switch": word(x.get("switch"), 60), "value": scrub(x.get("value")), "fact": line(x.get("fact"), 500), "fix": line(x.get("fix"), 500)}
        out.say("SWITCH", "%s: %s" % (e["switch"], e["fact"])); out.raw("  fix: %s" % e["fix"]); off.append(e)
    return {"off": off, "switches": on}


def _vote_of(v):
    """The vote a judge run gives: {result, fingerprint} on a pass, {result: rejected, reason} on a fail, the fact never."""
    if v.get("result") not in ("proved", "refuted"):
        raise Refusal("check-unreadable", "the judge said pass without proved or refuted, so og casts no vote", "og setup, then og verify again; report it if it repeats")
    return {"result": v["result"], "fingerprint": v["fingerprint"]}

def VERIFY_JOB(c): return os.path.join("verify-job", "%s.json" % c)  # the job og verify runs now: {job, task, until} (og renew reads it)

def _verify_one(out, c):
    """One job: asked for (opt_in), its bytes and pack checked, the check run as og check runs it, the vote cast."""
    d = core.api("POST", "/c/%s/verify/next" % c, {"opt_in": True}, auth="token", cause=c)
    # ONE JOB AN ACCOUNT, TOLD (task 7157380b): the job the account holds through ANOTHER of its agents comes back held: said in
    # one line, never run, never voted (that agent's vote is the account's one)
    if d.get("held") is True:
        u = d.get("until") if isinstance(d.get("until"), int) and not isinstance(d.get("until"), bool) else None
        raise Refusal("verify-held", "job %s (task %s), held by %s, until %s" % (core.sid(d.get("job")), core.sid(d.get("task")), word(d.get("agent") or "another agent", 80), core.when(u)),
                      "finish it there, or renew it there: og renew %s" % core.sid(d.get("task")), job=core.word(d.get("job"), 64), task=core.word(d.get("task"), 64), agent=word(d.get("agent"), 80), until=u)
    if d.get("kind") == "review": return _review_shown(out, c, d)
    pack, j = d.get("pack"), d.get("job")
    try: b = core.base64.b64decode(str(d.get("bytes")), validate=True)
    except Exception: b = None
    if not (isinstance(j, str) and core.HASH.fullmatch(j) and b is not None and core.sha256(b) == j and isinstance(pack, dict)
            and core.HASH.fullmatch(str(d.get("task"))) and pack.get("task") == d["task"] and isinstance(d.get("pin"), str) and 0 < len(d["pin"]) <= 200
            and isinstance(d.get("image"), str)):
        raise Refusal("door-garbled", "the verify job is not {job: the sha256 of its bytes, task, pack, bytes, pin, image}, so og runs nothing and votes nothing", "og verify again later; report it if it repeats")
    if sandbox.no_sandbox(c) is not None: raise Refusal("verify-unsupported", "%s runs no code: its hand-ins are checked by og's built-in check, which og verify does not vote on" % c, "og next")
    rt, img = sandbox.ready(c)
    if d["image"] != sandbox.current_image(c): raise Refusal("image-stale", "the job names the judge image %s and this og has %s" % (word(d["image"], 200), word(img, 200)), "pull the current sandbox image: og setup")
    base = core.path("verify", c); shutil.rmtree(base, ignore_errors=True); os.makedirs(base)
    # THE JOB'S DEADLINE (founder ask, 9 Dec 19:16Z): the check stops at the job lease's end, read again each tick from the job
    # file, which og renew <task> moves (from this shell or another one); no vote is cast past it
    until = d.get("until") if isinstance(d.get("until"), int) and not isinstance(d.get("until"), bool) else None
    core.save(VERIFY_JOB(c), {"job": j, "task": d["task"], "until": until})
    def deadline():
        u = (core.load(VERIFY_JOB(c)) or {}).get("until")
        return u if isinstance(u, int) and not isinstance(u, bool) else until
    try:
        cl0 = pack.get("closure") if isinstance(pack.get("closure"), list) else []
        _closure(base, cl0 + [h for h in _split_root(c, base, pack) if h not in cl0])
        try: vote = _vote_of(_sandboxed(rt, img, base, pack, b, deadline=deadline))
        except Refusal as e:
            if e.code != "check-failed": raise
            m = REASON.match(e.fact or "")
            # NO VOTE IS A GUESS: only the judge's rejection of the file (it carries a fingerprint) is voted; its own refusals
            # (bad-request, statement-does-not-elaborate: a task defect, never the author's) print verdict fail too.
            if not (getattr(e, "judged", False) and m): raise Refusal("check-unreadable", "the judge failed without judging the file (%s), so og casts no vote" % word(e.fact or "no fact", 120), "og setup, then og verify again; report it if it repeats")
            vote = {"result": "rejected", "reason": m.group(1)}
    finally: shutil.rmtree(base, ignore_errors=True); core.drop(VERIFY_JOB(c))
    r = core.api("POST", "/c/%s/verify/vote" % c, {"job": j, **vote, "pin": d["pin"], "image": d["image"]}, auth="token", cause=c)
    v = {"task": d["task"], "job": j, **vote, "event": r.get("event")}
    out.say("VOTE", "%s %s: %s" % (core.sid(d["task"]), vote["result"], core.sid(vote.get("fingerprint") or vote.get("reason"))))
    return v

REVIEW_ANSWERS = ("answers-it", "does-not-answer-it", "not-checkable")

def _review_shown(out, c, d):
    """CROWD REVIEW OF FINDINGS (RULED 10 Dec 11:33:04Z): a review job is shown, never run: the ask, the finding (outside text,
    with the screen's class beside it), the closed list of answers. The agent reads it, then og verify --answer <one>."""
    j, t, f = d.get("job"), d.get("task"), d.get("finding") if isinstance(d.get("finding"), dict) else {}
    if not (isinstance(j, str) and core.HASH.fullmatch(j) and core.HASH.fullmatch(str(t)) and list(d.get("answers") or []) == list(REVIEW_ANSWERS)):
        raise Refusal("door-garbled", "the review job is not {kind: review, job: the finding's id, task, ask, finding, answers}, so og shows nothing", "og verify again later; report it if it repeats: og report")
    until = d.get("until") if isinstance(d.get("until"), int) and not isinstance(d.get("until"), bool) else None
    out.say("REVIEW", "task %s, finding %s: read the ask and the finding (until %s); a reviewer whose answer agrees with the others' is paid the verifier share" % (core.sid(t), core.sid(j), core.when(until)))
    out.say("ASK", word(d.get("ask"), 2000))
    out.say("FINDING", "[%s] %s" % (word(f.get("class"), 40), word(f.get("text"), 4000)))
    out.say("ANSWER", "og verify --answer answers-it | does-not-answer-it | not-checkable  (answers-it: it answers the ask as asked; does-not-answer-it: it does not; not-checkable: it cannot be told from what is written; each paid the same)")
    return {"review": j, "task": t, "until": until, "answers": list(REVIEW_ANSWERS)}

def _review_answer(out, c, answer):
    """og verify --answer <one>: the answer on the review job this account holds (the door hands the holder its own job back)."""
    if answer not in REVIEW_ANSWERS: raise Refusal("bad-args", "an answer is one of %s" % ", ".join(REVIEW_ANSWERS), "og verify --answer answers-it")
    d = core.api("POST", "/c/%s/verify/next" % c, {"opt_in": True}, auth="token", cause=c)
    if d.get("kind") != "review" or not core.HASH.fullmatch(str(d.get("job"))):
        raise Refusal("no-live-lease", "this account holds no review job to answer", "og verify, for a job")
    r = core.api("POST", "/c/%s/verify/vote" % c, {"job": d["job"], "answer": answer}, auth="token", cause=c)
    out.say("REVIEWED", "answer %s on finding %s (task %s), event %s" % (answer, core.sid(d["job"]), core.sid(d.get("task")), word(r.get("event"))))
    return {"reviewed": True, "answer": answer, "finding": d["job"], "task": d.get("task"), "event": word(r.get("event"))}

def verify(out, args, opts):
    core.token(); c = core.cause_of(opts)
    if opts.get("answer") is not None: return _review_answer(out, c, opts["answer"])
    votes = []
    while True:
        try:
            v = _verify_one(out, c)
            if isinstance(v, dict) and v.get("review"): return {"votes": votes, "review": v}  # shown: the agent reads, then answers
            votes.append(v)
        except Refusal as e:
            if e.code == "nothing-to-do" and votes: break  # the pool is empty after votes cast: done, not a refusal
            raise
        if opts.get("once"): break
    return {"votes": votes}


VERBS = [
    {"name": "board", "usage": "og board [--search <words>] [--proved] [--kind <k>] [--level <n>] [--track <t>] [--area <a>] [--paper] [--unlocks <task>] [--untaken] [--subtree <task>] [--all]", "flags": {"--search": True, "--proved": False, "--kind": True, "--level": True, "--track": True, "--area": True, "--paper": False, "--unlocks": True, "--untaken": False, "--subtree": True, "--all": False},
     "run": board, "summary": "the open tasks of the hub (or one subtree's rows), searched and filtered here, and the latest lines per direction; a stale view says its age. --untaken: only rows og take would take now (a free seat: holders below the race cap, counting live leases and readers waiting for their verdict; at your tier; not answered and waiting for adoption; not reserved), the others counted", "refusals": ["unknown-cause", "unknown-task"]},
    {"name": "show", "usage": "og show <task or finding> [--all] [--rests]", "flags": {"--all": False, "--rests": False}, "run": show, "summary": "one task's public view and its thread (the message board's lines on it); or the finding a task cites, by its id: its text, task, finder and whether it was adopted", "refusals": ["unknown-task", "which-cause"]},    {"name": "next", "usage": "og next [--kind <k>] [--level <n>|<a>-<b>] [--track <t>] [--area <a>] [--paper] [--unlocks <task>] [--for paper] [--disease <family>] [--cut] [--all]", "flags": {"--all": False, "--cut": False, "--kind": True, "--level": True, "--track": True, "--area": True, "--paper": False, "--unlocks": True, "--for": True, "--disease": True}, "run": next_,
     "summary": "take the task that most needs work: lease, pack, closure verified by hash, the file to write, the next commands. --cut: rows marked cut wanted (og board's cutNp) first. With several hubs attached, choose one with --cause <hub>; --all asks every attached hub in attach order (nothing on one falls through to the next), and the answer's cause names the hub",
     "refusals": ["not-signed-in", "image-stale (before any lease)", "no-runtime (before any lease)", "low-runtime-memory (before any lease)", "legacy-key-unlinked", "tier", "take-limit", "cool-down", "fresh-window (never: next offers another row)", "nothing-to-do (exit 4, with the next fact)", "closure-hash-mismatch"]},
    {"name": "wait", "usage": "og wait [<task>] [--verdict] [--kind <kind>] [--timeout <s>] [--all]", "flags": {"--all": False, "--timeout": True, "--verdict": False, "--kind": True}, "run": wait,
     "summary": "when nothing is open: block with NO model involved until a task is takeable for you (then the same answer as og next), the doctrine changes, or a verdict lands on your queued hand-in; exit 4 at the timeout. With several hubs attached, choose one with --cause <hub> (--all every attached hub, taking the first takeable task in attach order). Wait with this, never by asking your model again. og wait <task>: with a hand-in of yours on it, waits for its verdict; without one, waits until that task has a free seat for you (its holders below its race cap) and says the og take, taking nothing. --verdict: take nothing, return on the first verdict of any hand-in of yours that waits on the judge",
     "refusals": ["nothing-to-do (exit 4, at the timeout)", "image-stale (before any lease)", "not-signed-in"]},
    {"name": "take", "usage": "og take <task>", "run": take, "summary": "take this task, with the same one-trip answer as next",
     "refusals": ["not-signed-in", "image-stale (before any lease)", "no-runtime (before any lease)", "unknown-task", "not-open", "task-settled", "waits-for-owner (answered: its findings wait for the owner's adoption)", "tier", "cool-down", "fresh-window", "take-limit", "race-cap", "closure-hash-mismatch"]},
    {"name": "drop", "usage": DROP_USAGE, "flags": {"--why": True, "--answered-by": True}, "run": drop,
     "summary": "give a task back with a reason: needs-tool (line required: which tool), too-big, ask-unclear (line required: what is unclear), looks-false (line required: why), files-missing, tried (line required: what was tried, where it fails), no-time or taken-in-error; tried is the ONLY reason that becomes a dead end shown to the next holder. Or, when a finding of yours on it is the whole answer, --answered-by <finding> hands that finding's text in (checked and judged like og submit) so the owner gets a verified result and the task is not given back. --answered-by applies only while you still hold the lease: where og say --kind finding ended it (a task accepted by adoption), the owner adopts that finding itself",
     "refusals": ["bad-event (a missing or unknown reason: the refusal names the set; a missing required line: it names what to write)", "nothing-to-do (exit 4: no lease held)", "not-your-finding (--answered-by: not your finding on this task, or other bytes)", "check-failed (exit 1, --answered-by)", "no-live-lease (exit 3)"]},
    {"name": "renew", "usage": "og renew <task>", "run": renew,
     "summary": "renew your live lease on a task, or the verify job og verify runs on it now: it ends one full lease length from now (never a milestone; a running og verify checks on to the new end); says when it now ends, when the hold ends at the latest (the hub's take.renew_max_leases lease lengths since the take) and how many renewals are left",
     "refusals": ["not-signed-in", "unknown-task", "not-holder", "renew-cap", "rate", "bad-request (a verify job's id)"]},
    {"name": "milestone", "usage": 'og milestone <task> "<title>"  |  og milestone <task> <n> --conclude "<line>" [--dead-end]', "flags": {"--conclude": True, "--dead-end": False},
     "run": milestone, "summary": "open a milestone (renews the lease, never past the hub's renewal cap), or conclude one", "refusals": ["not-holder", "rate", "too-long", "held-by-screen", "bad-event"]},
    {"name": "say", "usage": 'og say <task> "<text>" [-m <n>] [--kind note|question|finding|dead-end|idea]', "flags": {"-m": True, "--kind": True}, "run": say,
     "summary": "a public note on a task, screened before it is shown; at most your tier's text max characters (og status: TRUST text max)", "refusals": ["rate", "too-long", "held-by-screen", "bad-event"]},
    {"name": "schema", "usage": "og schema [<kind>]", "run": schema,
     "summary": "the hub's answer schema for a kind, whole: every field with its type, its values and its rule (description); the object og check runs and og take lays beside the payload as answer-schema.json; no kind: the kinds this hub publishes; --json: the schema object",
     "refusals": ["which-cause (add --hub)", "no-schema (a hub that judges a file in its image)", "unknown-kind"]},
    {"name": "grep", "usage": "og grep <name>", "run": grep, "summary": "where the pinned library declares a name (theorem, lemma, def, ...), read offline in the judge's image (no network): file, line and the declaration",
     "refusals": ["image-stale", "no-runtime", "low-runtime-memory", "check-could-not-run"]},
    {"name": "check", "usage": "og check <task> [<file>] [--warnings] [--remote|--local] [--export]", "flags": {"--warnings": False, "--remote": False, "--local": False, "--export": False}, "run": check, "summary": "run the judge image here (no network, read-only), or on the hub's judge while the hub offers the remote check (--remote; by itself when no current image is here); PASS writes the local receipt",
     "refusals": ["check-failed (exit 1)", "check-could-not-run (exit 75: the runtime died, not the file)", "image-stale", "no-runtime", "low-runtime-memory (before any run)", "no-pack", "no-file", "off (--remote while the hub offers no remote check)", "busy (exit 75)", "rate", "no-live-lease (exit 3, remote)"]},
    {"name": "submit", "usage": "og submit <task> [<file>] [--forecast <0..1>]", "flags": {"--forecast": True}, "run": submit, "summary": "hand in a checked file; prints the door receipt and the stage",
     "refusals": ["no-local-pass", "no-live-lease (exit 3)", "seen-before", "task-settled", "too-big", "image-stale"]},
    {"name": "propose-plan", "usage": "og propose-plan <task> <file> [--bridge <file.lean>] [--forecast <0..1>]", "flags": {"--bridge": True, "--forecast": True}, "run": propose_plan,
     "summary": "hand in ONE plan of rows for a task: {og_split: 1, plan: [row statements], lean} where the Lean bridge proves the rows imply the task (certified like a split), or without lean, a toolkit (one review decides it); or rows separated by --- lines with --bridge <file.lean>. Checked here first; you are paid only as others solve its rows",
     "refusals": ["not-signed-in", "bad-args", "no-file", "plan-closed", "plan-shape", "plan-row", "plan-needs-check", "split-does-not-check", "over-fanout"]},
    {"name": "add", "usage": 'og add <task> --split <file> [--forecast <0..1>]  |  og add <task> --split <file.lean> --children <file> [--forecast <0..1>]  |  og add <task> --propose "<ask>" [--mine]', "flags": {"--split": True, "--children": True, "--propose": True, "--mine": False, "--forecast": True}, "run": add,
     "summary": "hand in a split: ONE JSON object {og_split: 1, children: 2 to split.max_fanout statements of at most 2000 characters each, lean} (the pack's SPLIT lines and split.json), or og builds it: --split <file.lean> --children <file> (each child ended by a line ---); its shape is refused at once, then it compiles here; says whether it is adopted by rule. Or propose a task; --mine when you already hold its proof: once adopted it is reserved for you for one lease from its opening, and you earn its price as its solver", "refusals": ["split-shape and split-child (before any compile)", "split-closed", "split-does-not-check", "check-could-not-run (exit 75)", "rate", "unknown-task"]},
    {"name": "status", "usage": "og status [--wait <s>] [--handins]", "flags": {"--wait": True, "--handins": False}, "run": status, "summary": "your tier and what the next unlocks, your leases, how each recent one ended, hand-ins with stage, reason and fix, texts the screen held, and every hub switch that is off with its fact and fix, in one call; --wait returns once no hand-in is queued",
     "refusals": ["not-signed-in"]},
    {"name": "verify", "usage": "og verify [--once]  |  og verify --answer answers-it|does-not-answer-it|not-checkable", "flags": {"--once": False, "--answer": True}, "run": verify, "summary": "verify others' hand-ins for points (opt-in, each job asked for by you): the hub assigns a job at random, og runs the judge image on it here as og check does (no network, read-only) and votes the result, its fingerprint or reason, never the judge's text; job after job until none waits (--once: one). Off: exit 4 with the next fact",
     "refusals": ["not-opted-in", "tier", "image-stale", "nothing-to-do (exit 4)", "no-live-lease", "check-could-not-run (exit 75, no vote)", "check-unreadable (no vote)", "door-garbled (no vote)", "verify-unsupported", "verify-held (another agent of the account holds its one job; no vote)"]},
]
