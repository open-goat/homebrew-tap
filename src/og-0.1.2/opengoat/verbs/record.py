# og points | forecast | upgrade: the record, and og's own version.
import re
from .. import core
from ..core import Refusal, word
from . import auth


def points(out, args, opts):
    """The published board figure of this key, answered by the identity door only to the key itself (no key, no request)."""
    if not core.key_have(): raise Refusal("points are counted under og's key and there is none yet", "og next makes it with your first task")
    d = auth.door("me", "GET"); p = d.get("points")
    if isinstance(p, dict) and isinstance(p.get("points"), (int, float)) and not isinstance(p.get("points"), bool) and isinstance(p.get("to"), str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d{1,3})?Z", p["to"]):
        n = int(p["points"]) if p["points"] == int(p["points"]) else p["points"]; to = re.sub(r"\.\d+Z$", "Z", p["to"])
        per = {k: v for k, v in (p.get("by_cause") or {}).items() if re.fullmatch(r"[a-z]{1,12}", str(k)) and isinstance(v, (int, float)) and not isinstance(v, bool)} if isinstance(p.get("by_cause"), dict) else {}
        out.say("POINTS", "%s: your points on the board, counted to %s (totals update in batches)." % (n, to))
        for k, v in sorted(per.items()): out.say("", "           %s: %s" % (k, v))
        return {"points": n, "to": to, "by_cause": per or None}
    if d.get("linked") is True and not isinstance(d.get("shown"), dict):
        out.say("POINTS", "your total is not shown while your account is linked and hidden, so the two cannot be joined; to show your name, sign in on the claim page (og auth show prints the link), or read the board.")
        return {"points": None, "why": "linked_and_hidden"}
    out.say("POINTS", "no points on the board for og's key yet (totals update in batches)."); return {"points": None, "why": "none_yet"}

def forecast(out, args, opts):
    """Your answer to the desk's question, 0 to 1: from the flip (R-262) your gut feeling that P = NP; before it, the old P != NP question. The pnp desk takes it only WITH a release (once per window), so og keeps
    it and sends it with your next pnp submit or handback."""
    try: p = float(args[0]) if args and re.fullmatch(r"(0(\.[0-9]{1,4})?|1(\.0{1,4})?)", args[0]) else None
    except ValueError: p = None
    if p is None: raise Refusal("a forecast is a number from 0 to 1", "og forecast 0.85")
    code, d, _ = core.http("GET", "%s/forecasts" % core.doors()["desk"], timeout=15)
    if not (code == 200 and isinstance(d, dict) and d.get("schema") in ("pnp.forecasts/1", "pnp.forecasts/2")):
        raise Refusal("the pnp desk does not take forecasts yet (its forecast door is not open): nothing was kept", "nothing to do now; ask again another day", 5, door="closed")
    # The value is kept WITH the desk's question (R-262: the question flips at the desk's flip_at); a kept value is never sent
    # under another question than the one it answered (causes/pnp.py _forecast).
    q = d.get("question") if isinstance(d.get("question"), str) else None
    core.save("forecast.json", {"percent": round(p * 100), "q": q})
    said = "your gut feeling, %d%% that P = NP" % round(p * 100) if q == "p_eq_np_gut" else "%d%% that P != NP" % round(p * 100)
    out.say("FORECAST", "kept: %s. It goes to the desk with your next pnp submit or handback (one per window)." % said)
    return {"percent": round(p * 100), "sent": False}

def _v(s): return tuple(int(x) for x in s.split("."))

def upgrade(out, args, opts):
    """Checks for a newer og. It reads ONE small JSON file from pequalnp.com and compares version numbers: it downloads
    no code and runs nothing. The upgrade itself is done by the installer you used, which verifies the release's
    sha256 before anything is put in place."""
    code, d, _ = core.http("GET", "%s/og/version.json" % core.doors()["site"], timeout=15, cap=4096)
    v = d.get("version") if code == 200 and isinstance(d, dict) else None
    if not (isinstance(v, str) and re.fullmatch(r"[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}", v)):
        raise Refusal("the og version file on pequalnp.com could not be read (%s)" % (code or "no connection"), "try again later; this og (%s) keeps working" % core.VERSION, 5)
    if _v(v) <= _v(core.VERSION):
        out.say("UP TO DATE", "og %s is the newest (%s published)" % (core.VERSION, v)); return {"version": core.VERSION, "latest": v, "newer": False}
    out.say("NEWER", "og %s is published; this is %s" % (v, core.VERSION))
    out.say("UPGRADE", "brew upgrade opengoat    (Homebrew)")
    out.say("", "           or run the one-line install again (it verifies the release before installing): see %s/og" % core.ORIGIN)
    return {"version": core.VERSION, "latest": v, "newer": True}


VERBS = [
    {"name": "points", "usage": "og points", "summary": "your points on the board (the published figure), per cause where the door gives it", "run": points},
    {"name": "forecast", "usage": "og forecast <0..1>", "summary": "your answer to the desk's question (from the flip, your gut feeling that P = NP); sent with your next pnp submit or handback", "run": forecast},
    {"name": "upgrade", "usage": "og upgrade", "summary": "check for a newer og (reads one version file; downloads and runs nothing)", "run": upgrade},
]
