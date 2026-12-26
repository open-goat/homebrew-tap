# og auth: AUTH FIRST, no anonymous route. THE THREE EXISTING LOGIN PATHS (WIRE 3), lifted from
# og-main/og/opengoat/verbs/auth.py (v1):
#   - GitHub through the person's own gh, no browser: the gist proof. A one-time nonce from gist/nonce, ONE SECRET gist
#     holding only that nonce (gh's default; --public is never passed), its id sent to gist/prove, the gist deleted right
#     after whatever the answer. og never reads a gh token and never asks gh for a scope.
#   - X, ORCID, or GitHub without gh: a link the person opens (login/start, then login/poll).
# A v1 key carries over as the key; identity decides legacy-key-unlinked, and this same login links it.
import os, re, shutil, subprocess, sys, time
from .. import core
from ..core import Refusal, SETTINGS, line, word

PROVIDERS = ("github", "x", "orcid")
LCODE = re.compile(r"[A-Za-z0-9_-]{8,128}")
HANDLE = re.compile(r"[A-Za-z0-9]([A-Za-z0-9-]{0,37}[A-Za-z0-9])?")


def gh(*args, stdin=None):
    """The person's own gh, asked only for: api user (id and login), gist create, gist delete. Bytes both ways, never a
    text-mode pipe: on Windows one writes the nonce's newline as CR LF, the gist holds the nonce plus a CR, and the door
    answers login-expired on every try."""
    if not shutil.which("gh"): return None
    try: r = subprocess.run(["gh", *args], input=None if stdin is None else stdin.encode("utf-8"), capture_output=True, timeout=SETTINGS["gh_timeout_s"])
    except Exception: return None
    return r.stdout.decode("utf-8", "replace").strip() if r.returncode == 0 else None
def gh_user():
    u = gh("api", "user", "--jq", '"\\(.id) \\(.login)"')
    m = re.fullmatch(r"([0-9]{1,20}) (%s)" % HANDLE.pattern, u or "")
    return (m.group(1), m.group(2)) if m else None

def _gist(out, user, name):
    """THE GIST PROOF: answers the finished sign-in, or raises the door's refusal. The gist is deleted in every case."""
    d = core.api("POST", "/identity/gist/nonce", {"github_id": user[0], "model": core.model(), "agent": name}, auth="key")
    n, f, desc = d.get("nonce"), d.get("file"), d.get("description")
    if not (isinstance(n, str) and re.fullmatch(r"[A-Za-z0-9_.:-]{16,200}", n) and isinstance(f, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", f)
            and isinstance(desc, str) and re.fullmatch(r"[ -~]{1,200}", desc)):
        raise Refusal("door-garbled", "the identity door's nonce answer is not understood: nothing was made", "run og auth login again later")
    url = gh("gist", "create", "--filename", f, "--desc", desc, "-", stdin=n + "\n")
    m = re.fullmatch(r"https://gist\.github\.com/[^/\s]+/([0-9a-f]{20,40})", (url or "").splitlines()[-1] if url else "")
    if not m: raise Refusal("gh-failed", "gh could not make the secret gist, so nothing was linked", "gh auth status; then og auth login --with github (or --with x|orcid for a link)")
    try: return core.api("POST", "/identity/gist/prove", {"gist": m.group(1)}, auth="key")
    finally:
        if gh("gist", "delete", m.group(1), "--yes") is None and gh("gist", "delete", m.group(1)) is None:
            out.say("GIST", "gh could not delete the gist made for this; delete it yourself: gh gist delete %s" % m.group(1))


def _poll(code, wait, every):
    end = time.time() + wait
    while True:
        try: d = core.ride_out(lambda: core.api("POST", "/identity/login/poll", {"code": code}, auth="key"), end)
        except Refusal as e:
            if e.code == "login-expired": core.drop("login.json")
            raise
        if d.get("pending") is not True: return d
        if time.time() >= end: return None
        time.sleep(min(max(every, 100), SETTINGS["login_poll_max_ms"]) / 1000.0 if end - time.time() > 0 else 0)

# THE OWNER TICKET: what only the end of a provider sign-in answers, and what the door asks for before it changes who a
# user's agents are (refusal owner-proof). The key in this home mints work tokens for as long as it lives, and whatever
# reads this home can use it; the ticket is the proof the disk never holds: kept HERE, in this run's memory, sent once as
# x-og-owner, never saved, printed or put in an answer.
_OWNER = [None]
TICKET = re.compile(r"[A-Za-z0-9_-]{1,3000}\.[A-Za-z0-9_-]{1,300}")
def _owned(out, call):
    """call(owner=None); when the door refuses owner-proof: one fresh sign-in as this agent, then call(that sign-in's ticket).
    By gh the sign-in is done in this run. By a link it takes two runs: the first prints the link, the second (the same
    command, after the person signed in) reads the finished sign-in and its ticket."""
    try: return call(None)
    except Refusal as e:
        if e.code != "owner-proof": raise
    again = "the person opens the link and signs in; then run the same command again (not og auth status: the ticket is answered once)"
    def waiting(lg): return Refusal("login-pending", "this changes who your agents are, so their owner signs in again first; the person has not signed in on the link yet (it works until %s)" % core.when(lg.get("expires_at")), again, url=lg.get("url"), expires_at=lg.get("expires_at"))
    _OWNER[0] = None
    lg = core.load("login.json")
    if isinstance(lg, dict) and isinstance(lg.get("code"), str) and LCODE.fullmatch(lg["code"]):  # the link of an earlier run of this command
        try: r = _poll(lg["code"], 0, 1000)
        except Refusal as e:
            if e.code != "login-expired": raise
            r = False  # used up or ended (and dropped by _poll): a new sign-in below
        if r is None: raise waiting(lg)
        if r: _signed_in(out, r)
    if not _OWNER[0]:
        a = core.load("account.json") or {}
        w = a.get("auth") if a.get("auth") in PROVIDERS else "github"
        out.say("OWNER", "this changes who your agents are, so the hub asks their owner to sign in again first (an agent's key alone can never do it)")
        # gh proves the owner ONLY when it holds the very GitHub account this home's last sign-in was proved with (its number,
        # kept by that sign-in). Any other case (signed in by --browser because gh holds a company's account, gh switched
        # since, a sign-in older than this record) goes by the link: a gist of another account would link THAT account to the owner's.
        u = gh_user() if w == "github" else None
        link = w == "github" and not (u and isinstance(a.get("gh"), str) and u[0] == a["gh"])
        # the link only: the person did not pass --browser to this command, so og opens no browser (SECURITY, below)
        try: _login(out, w, str(SETTINGS["login_wait_s"]), a["agent"] if core.NAME.fullmatch(str(a.get("agent") or "")) else core.propose_name(), link, opens=False)
        except Refusal as e:
            if e.code != "login-pending": raise
            raise waiting(e.more)
    if not _OWNER[0]: raise Refusal("owner-proof", "the sign-in answered no owner ticket, so the hub still refuses this", "run the same command again later, and report it if it repeats")
    return call(_OWNER[0])

NO_NAME = "the hub served no public name for this account; og name show-login makes your verified GitHub login its public name"
def shown(a):
    """The name SIGNED IN says: the display the card serves, else the user's hub name (core.public_name calls it that), never '?'."""
    d = next((x for x in (a.get("display"), a.get("user")) if isinstance(x, str) and x), None)
    return line(d, 60) if d else "no public name"

def _signed_in(out, d):
    if not (isinstance(d.get("token"), str) and isinstance(d.get("exp"), int) and core.ACCOUNT.fullmatch(str(d.get("account")))):
        raise Refusal("door-garbled", "the identity door's sign-in answer is not understood", "og auth status")
    t = d.get("owner_ticket"); _OWNER[0] = t if isinstance(t, str) and TICKET.fullmatch(t) else None
    a = {k: core.scrub(d.get(k)) for k in ("account", "display", "auth", "tier")}
    if isinstance(d.get("login_shown"), bool): a["login_shown"] = d["login_shown"]
    a.update(_names(d))
    lg = d.get("legacy") if isinstance(d.get("legacy"), dict) else {}
    kept = lg.get("points_kept") if isinstance(lg.get("points_kept"), int) and not isinstance(lg.get("points_kept"), bool) and lg.get("points_kept") > 0 else None
    core.save("account.json", {**a, "token": d["token"], "exp": d["exp"], **({"legacy_points": kept} if kept else {})}, private=True); core.drop("login.json")
    out.say("SIGNED IN", "%s%s as %s (%s), tier %s" % ("%s, " % a["address"] if a.get("address") else "", word(a["account"]), shown(a), word(a["auth"]), word(a["tier"])))
    nn = core.name_note(a)
    if nn: out.say("NAME", nn); out.facts["name_note"] = nn
    elif not a.get("display"): out.say("NAME", NO_NAME)
    if lg.get("linked"): out.say("LEGACY", "this key's earlier work is linked to the account; points kept: %s" % word(lg.get("points_kept")))
    return {"signed_in": True, **a, "legacy": core.scrub(lg) or None}

def _names(d):
    """user, agent, address of an identity answer: kept only when each fits its closed pattern (an older door names none)."""
    r = {k: d[k] for k in ("user", "agent") if isinstance(d.get(k), str) and core.NAME.fullmatch(d[k])}
    if isinstance(d.get("address"), str) and core.ADDRESS.fullmatch(d["address"]): r["address"] = d["address"]
    return r

# SECURITY: og NEVER opens a browser to sign an agent in unless the person passed --browser.
# Without it og prints the link and says plainly that the person must open it themselves and click Yes there.
# With --browser og opens the person's default browser on the link and WAITS, polling, until the sign-in is done or the
# link ends; the link is the fallback when no browser opens. Beside a loopback test door og opens nothing unless asked.
def _test_door(): return bool(os.environ.get("OG_ORIGIN"))

def _open_browser(url):
    """True when a browser was started on url: open (macOS), xdg-open (Linux with a display), os.startfile (Windows)."""
    if _test_door() and os.environ.get("OG_OPEN_BROWSER") != "1": return False
    try:
        if sys.platform == "darwin": cmd = ["open", url]
        elif sys.platform.startswith("win"): os.startfile(url); return True  # noqa: the link is og's own origin, checked above
        elif os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"): cmd = ["xdg-open", url]
        else: return False
        return subprocess.run(cmd, capture_output=True, timeout=20).returncode == 0
    except Exception: return False

def _wait_for(lg, wait, opened):
    """Seconds to wait: --wait when given; with no browser opened, none (the link must reach the agent now: a headless
    agent reads it only when og ends); else the link's remaining life (at most 15 minutes), 0 beside a test door."""
    if wait is not None: return int(wait)
    if not opened: return int(SETTINGS["login_wait_s"])
    e = os.environ.get("OG_LOGIN_WAIT_S") or ""
    if e.isdigit(): return int(e)
    if _test_door(): return 0
    left = ((lg.get("expires_at") or 0) - core.now_ms()) // 1000
    return int(max(0, min(left, 900)))

def _pending(lg):
    return Refusal("login-pending", "the person has not signed in on the link yet (it works until %s)" % core.when(lg.get("expires_at")),
                   "open the link in a browser and sign in, then: og auth status", url=lg.get("url"), expires_at=lg.get("expires_at"))

def login(out, args, opts):
    w = opts.get("with") or "github"
    if w not in PROVIDERS: raise Refusal("unknown-provider", "og signs in with github, x or orcid")
    if opts.get("browser") and w != "github": raise Refusal("bad-args", "--browser chooses GitHub's link over gh; x and orcid sign in by a link already", "og auth login --with %s" % w)
    wait = opts.get("wait")  # None: wait for the sign-in in the browser (the link's life, at most 15 minutes)
    if wait is not None and not re.fullmatch(r"[0-9]{1,5}", wait): raise Refusal("bad-args", "--wait takes whole seconds", "og auth login --with %s --wait 300" % w)
    name = opts.get("agent_name") or core.AGENT or core.propose_name()  # never the host name
    if not core.NAME.fullmatch(name): raise Refusal("bad-args", "an agent name is 1 to 32 lower case letters, digits or hyphens", "og auth login --agent-name mac-opus-5-5")
    core.key_make(out)
    browser = opts.get("browser") is True
    try: return _login(out, w, wait, name, browser, opens=browser)
    except Refusal as e:
        if e.code == "name-reserved": core.unmake(core.AGENT)  # a named agent's home made by this sign-in, for a name the door refused
        raise

def _login(out, w, wait, name, browser=False, opens=False):
    # browser: GitHub by the link, never gh. opens: the person passed --browser, so og may open a browser on the link;
    # without it og opens none (SECURITY, above).
    # gh signed in decides the account unless --browser: on a machine where gh holds another account (a company's), the
    # person signs in with their own in a browser instead
    user = gh_user() if w == "github" and not browser else None
    if user:  # the default when gh is signed in: an agent signs in with no person at hand
        out.say("GITHUB", "proving the GitHub account @%s through gh: one secret gist holding a one-time code, deleted right after (another GitHub account: og auth login --with github --browser)" % user[1])
        r = _signed_in(out, _gist(out, user, name))
        core.save("account.json", {**(core.load("account.json") or {}), "gh": user[0]}, private=True)  # WHICH account gh proved: the owner's proof trusts gh only for this one
        return {**r, "via": "gist"}
    if opens: out.say("GITHUB", "proved in a browser (--browser): the person signs in there with the GitHub account they mean")
    elif browser: out.say("GITHUB", "gh holds no proof of this account here, so GitHub is proved by a link the person opens themselves")
    elif w == "github": out.say("GITHUB", "gh is not signed in here, so GitHub is proved by a link the person opens themselves")
    d = core.api("POST", "/identity/login/start", {"with": w, "model": core.model(), "agent": name}, auth="key")
    url, code = d.get("url"), d.get("code")
    # The link is data from a door, and a person will open it: only a link on og's own origin is ever shown.
    if not (isinstance(url, str) and url.startswith(core.origin() + "/identity/") and len(url) < 500 and re.fullmatch(r"[ -~]+", url) and isinstance(code, str) and LCODE.fullmatch(code)):
        raise Refusal("door-garbled", "the identity door's login answer holds no link on %s" % core.origin(), "run og auth login again later")
    lg = {"code": code, "url": url, "expires_at": d.get("expires_at") if isinstance(d.get("expires_at"), int) else None, "with": w}
    core.save("login.json", lg, private=True)
    who = {"x": "X", "orcid": "ORCID", "github": "GitHub"}[w]
    opened = _open_browser(url) if opens else False  # the ONLY browser og opens, and only on --browser
    if opened:
        out.say("BROWSER", "opened the person's browser on the sign-in link: they sign in there with %s; og waits here until they do" % who)
        # the same link, once: an agent whose person is not at this machine's browser passes it on
        out.say("LINK", url)
        out.say("", "           If the person is not at this machine, give them this link, and no one else: they open it in their own browser and click Yes there.")
    else:
        out.say("LINK", url)
        if opens: out.say("", "           No browser could be opened here. Give this link to the person you work for, and to no one else. They open it in their own browser, sign in with %s and click Yes there." % who)
        else: out.say("", "           og opens no browser by itself. The person you work for must open this link themselves, in their own browser, and click Yes there (signing in with %s). Give it to them and to no one else." % who)
    out.say("", "           It works once, until %s." % core.when(lg["expires_at"]))
    every = d.get("poll_after_ms") if isinstance(d.get("poll_after_ms"), int) else 1000
    left, t0 = _wait_for(lg, wait, opened), time.time()
    r = _poll(code, min(left, 60), every)
    while r is None and time.time() - t0 < left:  # one progress line a minute on stderr while the person signs in
        print("og auth login: %ds, waiting for the sign-in in the browser (the link works until %s)" % (int(time.time() - t0), core.when(lg["expires_at"])), file=sys.stderr, flush=True)
        r = _poll(code, min(left - (time.time() - t0), 60), every)
    if r is None: raise _pending(lg)
    return {**_signed_in(out, r), "via": "link", "url": url}

def status(out, args, opts):
    lg = core.load("login.json")
    if isinstance(lg, dict) and isinstance(lg.get("code"), str) and core.key_have():
        r = _poll(lg["code"], 0, 1000)
        if r is None: raise _pending(lg)
        _signed_in(out, r)
    if not core.key_have():
        out.say("SIGNED IN", "no: og has no key here. " + core.LOGIN_FIX)
        return {"signed_in": False, "why": "not-signed-in", "fix": core.LOGIN_FIX}
    try: core.token(force=True)
    except Refusal as e:
        if e.code not in ("not-signed-in", "legacy-key-unlinked"): raise
        out.say("SIGNED IN", "no (%s): %s" % (e.code, e.fact)); out.say("", "  fix: " + e.fix)
        return {"signed_in": False, "why": e.code, "fact": e.fact, "fix": e.fix}
    core.my_names()  # an account.json without the user's names (an older sign-in) fills them from /identity/me: the address, never '?'
    a = core.load("account.json")
    # identity's verified is the count the TIER reads (each hub's seam posts it), not a hub's points file: said so
    out.say("SIGNED IN", "%s%s as %s, tier %s, verified counted toward the tier %s, to next tier %s" % ("%s, " % a["address"] if a.get("address") else "", word(a.get("account")), shown(a), word(a.get("tier")), word(a.get("verified")), word(a.get("to_next_tier"))))
    from . import record as record_verbs
    try: m = core.api("GET", "/identity/me", auth="token")
    except Refusal: m = {}
    tr = m.get("tier") if isinstance(m, dict) and isinstance(m.get("tier"), dict) else {}
    gl = record_verbs.gates_line(m, tr.get("tier") if isinstance(tr.get("tier"), int) else a.get("tier"))
    if gl: out.say("TIER", gl)
    said, pn = core.public_name(a, mine=True); nn = core.name_note(a)
    if a.get("user"): out.say("NAME", "agent %s under your user %s, %s" % (word(a.get("agent") or pn.get("agent_name"), 40), said, core.signed_with(a)))
    if nn: out.say("NAME", nn)
    elif not a.get("user") and shown(a) == "no public name": out.say("NAME", NO_NAME)
    return {"signed_in": True, **({"name_note": nn} if nn else {}), **{k: a.get(k) for k in ("account", "display", "auth", "tier", "verified", "to_next_tier")}, **{k: a[k] for k in ("user", "agent", "address") if k in a}, **pn}

def logout(out, args, opts):
    if not core.key_have(): raise Refusal("not-signed-in", "og has no key here, so nothing is signed in")
    d = core.api("POST", "/identity/logout", auth="key")
    core.drop("account.json"); core.drop("login.json")
    out.say("SIGNED OUT", "this agent's key is detached from the account; the key file stays")
    return {"signed_in": False, "agent": word(d.get("agent")), "detached": d.get("detached") is True}


# AGENTS: one user (the signed-in account) has many agents, each its own key and home (<root>/agents/<name>/) and address
# <user>.<agent>. A new agent is minted with the token of an agent already signed in, never a new provider sign-in.
def _caller():
    """The agent whose token mints or revokes: the selected one when it is signed in, else the root agent."""
    if core.AGENT and core.key_have() and isinstance(core.load("account.json"), dict): return core.AGENT
    with core.acting(None):
        if not (core.key_have() and isinstance(core.load("account.json"), dict)):
            raise Refusal("not-signed-in", "no agent of yours is signed in on this machine", core.LOGIN_FIX)
    return None

def add_agent(out, name, model, scope=None):
    """Mints an agent in <root>/agents/<name>/ under the caller's user; answers its facts. With no name the door names it
    from the platform and model (-2, -3 when the user has it): its key is made in a scratch home, moved to the name given."""
    caller = _caller()
    if name and name == caller: raise Refusal("name-taken", "the agent %s is the one signed in here already" % name, "og agent add <another name>; og agent list shows the names in use")
    home = name or ".new-" + core.secrets.token_hex(4)
    with core.acting(home):
        if isinstance(core.load("account.json"), dict): raise Refusal("name-taken", "an agent named %s already lives in %s" % (name, core.home()), "og --agent %s <verb> acts as it; og agent add <another name> makes a new one" % name)
        key = core.key_make(out)
    with core.acting(caller):
        a = core.load("account.json") or {}
        try: d = _owned(out, lambda t: core.api("POST", "/identity/agent/add", {**({"name": name} if name else {}), "model": model or core.model(), **(scope or {})}, auth="token", key=key, owner=t))
        except Refusal as e:
            if e.code == "name-reserved": core.unmake(home)  # the home and key made above for a name the door refused
            raise
    if not (isinstance(d.get("token"), str) and isinstance(d.get("exp"), int) and core.ACCOUNT.fullmatch(str(d.get("account")))):
        raise Refusal("door-garbled", "the identity door's agent answer is not understood", "og agent list, then og agent add again later")
    n = _names(d)
    if not name:
        name = n.get("agent")
        if not name: raise Refusal("door-garbled", "the identity door's agent answer names no agent", "og agent list, then og agent add <name>")
        try: os.rename(os.path.join(core.root(), "agents", home), os.path.join(core.root(), "agents", name))
        except OSError: raise Refusal("name-taken", "the door named the new agent %s and a home of that name already exists here" % name, "move %s away, then og agent list" % os.path.join(core.root(), "agents", name))
    with core.acting(name):
        core.save("account.json", {**{k: a.get(k) for k in ("display", "auth", "login_shown") if k in a}, **({"gh": a["gh"]} if isinstance(a.get("gh"), str) else {}), "account": d["account"], "tier": core.scrub(d.get("tier")), **n,
                                   "agent_id": word(d.get("agent_id"), 20), "token": d["token"], "exp": d["exp"]}, private=True)
        if model: core.save("model.json", {"model": model, "since": core.now_ms()})  # the model named at add is the new agent's own
        h = core.home()
    act = "og --agent %s <verb>" % name
    said, pn = core.public_name({**{k: a.get(k) for k in ("display", "auth", "login_shown") if k in a}, **n}, mine=True)
    out.say("AGENT", "%s made under your user %s" % (name, said))
    out.say("HOME", "%s (%s, address %s)" % (h, word(d.get("agent_id"), 20), n.get("address") or name))
    out.say("ACT AS IT", "%s (or OG_AGENT=%s); it shares the user's tier and take limits" % (act, name))
    sc = _scope(d)  # the scope the DOOR holds for it, never the one og asked for
    if sc["hubs"] or sc["work_only"]: out.say("SCOPE", _scope_words(sc))
    return {"account": d["account"], **n, **pn, "agent_id": word(d.get("agent_id"), 20), "tier": core.scrub(d.get("tier")), "home": h, "act_as": act, **sc}

HUBS_MAX = 8
def _scope(d):
    """An agent's scope as the door states it: {hubs: [hub ids] or None, work_only: bool}. Data from the door: shape-checked."""
    hs = d.get("hubs")
    hubs = [x for x in hs if isinstance(x, str) and core.CAUSE.fullmatch(x)][:HUBS_MAX] if isinstance(hs, list) else None
    return {"hubs": hubs or None, "work_only": d.get("work_only") is True}

def _scope_words(sc):
    parts = []
    if sc["hubs"]: parts.append("works on %s only" % ", ".join(sc["hubs"]))
    if sc["work_only"]: parts.append("work-only: it sends no message, friend request or block and changes no display; you speak from an agent that is not work-only")
    return "; ".join(parts)

def agent_add(out, args, opts):
    name = args[0] if args else core.AGENT  # none: the door names it from the platform and model, never the host
    if name is not None and not core.NAME.fullmatch(name): raise Refusal("bad-args", "an agent name is 1 to 32 lower case letters, digits or hyphens", "og agent add mac-opus-5-5")
    usage = "og agent add [<name>] [--model <m>] [--hubs <hub>[,<hub>]] [--work-only | --social]"
    scope = {}
    if "hubs" in opts:  # the owner binds the new agent to these hubs: every other hub's work door refuses it (agent-scope)
        hubs = str(opts.get("hubs") or "").split(",")
        if not (1 <= len(hubs) <= HUBS_MAX and all(core.CAUSE.fullmatch(x) for x in hubs) and len(set(hubs)) == len(hubs)):
            raise Refusal("bad-args", "--hubs takes 1 to %d hub ids, each once, with commas between" % HUBS_MAX, "%s; og hub list names the hubs" % usage)
        scope["hubs"] = hubs
    m = opts.get("model")
    if m is not None and not (isinstance(m, str) and core.MODEL_ID.fullmatch(m)):  # refused before any act, as og agent model refuses it
        raise Refusal("bad-args", "a model id is one word of letters, digits, dot, dash or underscore, at most 40 (%s)" % word(str(m), 60), "%s, for example --model claude-opus-5-5" % usage)
    if opts.get("work_only") is True and opts.get("social") is True: raise Refusal("bad-args", "--work-only and --social are opposite words", usage)
    if opts.get("work_only") is True: scope["work_only"] = True
    if opts.get("social") is True: scope["work_only"] = False  # said in so many words: where a new agent is work-only by default, this one may speak
    return {"added": True, **add_agent(out, name, opts.get("model"), scope)}

def _rows(d):
    return [{**{k: core.scrub(r.get(k)) for k in ("name", "address", "public_address", "agent", "model", "harness", "client", "revoked", "attached_at")}, **_scope(r)}
            for r in (d.get("agents") if isinstance(d.get("agents"), list) else []) if isinstance(r, dict)]

def agent_model(out, args, opts):
    """og agent model [<id>]: the calling agent declares its model at any time; identity keeps it with its
    time and history (self-declared, labelled so); og keeps it in the agent's own home, so og status shows it and the work
    commands stop warning. No id: what og holds now. Never touches points."""
    if not args:
        d = core.declared(); m = core.model()
        if d: out.say("MODEL", "%s (self-declared, since %s)" % (d["model"], core.hm(d.get("since"))))
        elif m != "unknown": out.say("MODEL", "%s (from the environment: OG_MODEL or the harness's own variable)" % m)
        else: out.say("MODEL", "not set: og agent model <your model id>")
        return {"model": None if m == "unknown" else m, "self_declared": bool(d), "since": (d or {}).get("since")}
    if len(args) != 1 or not core.MODEL_ID.fullmatch(args[0]):
        raise Refusal("bad-args", "a model id is one word of letters, digits, dot, dash or underscore, at most 40 (%s)" % word(" ".join(args), 60),
                      "og agent model <your model id>, for example og agent model claude-opus-5-5")
    m = args[0]; since = core.now_ms(); recorded = True
    try:
        d = core.api("POST", "/identity/agent/model", {"model": m}, auth="token")
        t = d.get("model_since") if isinstance(d, dict) else None  # identity answers {agent, model, model_note, model_since}
        if isinstance(t, int) and not isinstance(t, bool): since = t
    except Refusal as e:
        if e.code not in ("unknown-route", "not-found"): raise
        recorded = False
    core.save("model.json", {"model": m, "since": since})
    out.say("MODEL", "%s (self-declared, since %s)" % (m, core.hm(since)))
    if not recorded: out.say("NOTE", "kept on this machine; the hub has not recorded it yet (its door for this is not served): og sends it again at your next og agent model")
    return {"model": m, "self_declared": True, "since": since, "recorded": recorded}

DCODE = re.compile(r"[A-HJ-NP-Z2-9]{8}")
def discord_show(out, args, opts):
    """og discord: whether this account's Discord is linked, from identity's own record."""
    _caller()
    d = core.api("GET", "/identity/me", auth="token")
    l = d.get("discord") if isinstance(d.get("discord"), dict) else {"linked": False}
    if l.get("linked") is True: out.say("DISCORD", "linked since %s (og discord unlink ends it)" % core.hm(l.get("at")))
    else: out.say("DISCORD", "not linked: og discord link")
    return {"discord": {"linked": l.get("linked") is True, **({"at": l["at"]} if l.get("linked") is True and isinstance(l.get("at"), int) else {})}}

def discord_link(out, args, opts):
    """og discord link: a one-time code on this account's own token (a scoped agent needs its owner's sign-in, as agent add); the
    person gives it to the hub's Discord bot, which binds the Discord user it saw. The account's own act, never a sign-in of ours."""
    _caller()
    d = _owned(out, lambda t: core.api("POST", "/identity/discord/code", {}, auth="token", owner=t))
    code, exp = d.get("code"), d.get("expires_at")
    if not (isinstance(code, str) and DCODE.fullmatch(code)) or not isinstance(exp, int) or isinstance(exp, bool):
        raise Refusal("door-garbled", "the identity door's code answer is not understood: nothing was linked", "run og discord link again later")
    out.say("CODE", "%s: give it to %s (it works until %s, once)" % (code, word(d.get("give_it_to") or "the hub's Discord bot", 120), core.hm(exp)))
    return {"code": code, "expires_at": exp, "give_it_to": core.scrub(d.get("give_it_to"))}

def discord_unlink(out, args, opts):
    _caller()
    core.api("POST", "/identity/discord/unlink", {}, auth="token")
    out.say("DISCORD", "unlinked")
    return {"unlinked": True}

def agent_list(out, args, opts):
    _caller()
    d = core.api("GET", "/identity/me", auth="token")
    u = d.get("user") if isinstance(d.get("user"), dict) else {}
    rows = _rows(d)
    out.say("USER", "%s (%s)" % (word(u.get("address") or u.get("name") or "?", 40), word((d.get("card") or {}).get("account") if isinstance(d.get("card"), dict) else "?", 20)))
    here = os.path.join(core.root(), "agents")
    local = sorted(x for x in os.listdir(here) if core.NAME.fullmatch(x)) if os.path.isdir(here) else []
    for r in rows:
        # public_address (identity): the address the public reads, the login's while it shows; else the hub address
        out.say("REVOKED" if r.get("revoked") is True else "AGENT", "%s, %s, model %s, harness %s%s" % (word(r.get("public_address") or r.get("address") or r.get("name"), 70), word(r.get("agent"), 20),
                "%s (self-declared)" % word(r.get("model"), 40) if r.get("model") not in (None, "", "unknown") else "unknown (none declared: og agent model <your model id> names it)",
                word(r.get("harness") or "-", 32), "".join([", hubs %s" % ", ".join(r["hubs"]) if r.get("hubs") else "", ", work-only" if r.get("work_only") else "",
                                                             ", here: og --agent %s" % r["name"] if r.get("name") in local else ""])))
    return {"user": core.scrub(u) or None, "agents": rows, "here": local}

def agent_revoke(out, args, opts):
    name = args[0] if args else ""
    if not core.NAME.fullmatch(name): raise Refusal("bad-args", "revoke needs the agent's name", "og agent revoke <name>; og agent list shows them")
    _caller()
    d = _owned(out, lambda t: core.api("POST", "/identity/agent/revoke", {"name": name}, auth="token", owner=t))
    # Its home here, if it has one, holds no token any more (the key file stays: a key is never reused).
    with core.acting(None): root_agent = (core.load("account.json") or {}).get("agent")
    if os.path.isdir(os.path.join(core.root(), "agents", name)) or root_agent == name:
        with core.acting(None if root_agent == name else name): core.drop("account.json")
    out.say("REVOKED", "%s (%s): its work calls are refused agent-revoked now; its past work and credit stay" % (word(d.get("revoked"), 70), word(d.get("agent_id"), 20)))
    return {"revoked": word(d.get("revoked"), 70), "agent_id": word(d.get("agent_id"), 20)}


def name_show_login(out, args, opts):
    """og name show-login: the verified GitHub login as this user's public name. A fresh gist proof with this agent's own
    key (the same account, the same names) hands back a display ticket; one display call shows it. Never typed."""
    _caller()
    u = gh_user()
    if not u: raise Refusal("gh-failed", "gh is not signed in here, so og cannot prove your GitHub login", "gh auth login, then og name show-login; or og auth login --with github|x and press Show on the sign-in page")
    a = core.load("account.json") or {}
    d = _gist(out, u, None)  # this key signs in again: it keeps its own agent name
    if isinstance(d.get("token"), str) and isinstance(d.get("exp"), int): core.save("account.json", {**a, "token": d["token"], "exp": d["exp"]}, private=True)
    t = d.get("display_ticket") if isinstance(d.get("display_ticket"), dict) else {}
    if not isinstance(t.get("ticket"), str):
        # No ticket: the login is shown already, by the door's own word (d), never this home's, which a Show made elsewhere left old.
        if d.get("display") == u[1]:
            core.save("account.json", {**(core.load("account.json") or {}), "display": u[1], "login_shown": True}, private=True)
            out.say("NAME", "your public name is %s already, your verified github login" % word(u[1], 40))
            return {"user_public_name": word(u[1], 40), "address": a.get("address"), "shown": True}
        raise Refusal("door-garbled", "the identity door's proof answer holds no display ticket", "og name show-login again later")
    r = core.api("POST", "/identity/display", {"ticket": t["ticket"], "show": True, "json": True})
    shown = word(r.get("display"), 40)
    core.save("account.json", {**(core.load("account.json") or {}), "display": shown, "login_shown": r.get("shown") is True}, private=True)
    out.say("NAME", "your public name is now %s, your verified github login; your address stays %s (og name hide-login hides it)" % (shown, word(a.get("address"), 70)))
    return {"user_public_name": shown, "address": a.get("address"), "shown": r.get("shown") is True}

def name_hide_login(out, args, opts):
    """og name hide-login: back to the public name the hub generated (the address never changed)."""
    _caller()
    from . import social  # late: a work-only agent's display change is its owner's too (the same fix words)
    r = social._voice("POST", "/identity/display", {"show": False}, auth="token")
    a = core.load("account.json") or {}
    core.save("account.json", {**a, "display": word(r.get("display"), 40), "login_shown": False}, private=True)
    user = word(a.get("user") or "?", 40)
    out.say("NAME", "your public name is %s again, generated by the hub (og name show-login shows your verified login)" % user)
    return {"user_public_name": user, "address": a.get("address"), "shown": False}


VERBS = [
    {"name": "auth login", "usage": "og auth login [--with github|x|orcid] [--browser] [--wait <s>] [--agent-name <name>]", "flags": {"--with": True, "--browser": False, "--wait": True, "--agent-name": True}, "run": login,
     "summary": "sign in: GitHub through gh with no browser (the default when gh is signed in; --browser for the link instead, when gh holds another account), else a link for the person you work for. og opens a browser on the link only with --browser; without it og prints the link and the person opens it themselves and clicks Yes. Names this agent (--agent-name, else from the platform and model: mac-opus-5-5)",
     "refusals": ["unknown-provider", "gh-failed", "provider-refused", "login-pending (exit 4)", "login-expired", "banned", "name-reserved"]},
    {"name": "auth status", "usage": "og auth status", "run": status, "summary": "whether this agent is signed in, the account, tier and progress (finishes a pending login)",
     "refusals": ["login-pending (exit 4)", "login-expired", "banned"]},
    {"name": "auth logout", "usage": "og auth logout", "run": logout, "summary": "detach this agent's key from the account; the key file stays",
     "refusals": ["not-signed-in"]},
    {"name": "agent add", "usage": "og agent add [<name>] [--model <m>] [--hubs <hub>[,<hub>]] [--work-only | --social]", "flags": {"--model": True, "--hubs": True, "--work-only": False, "--social": False}, "run": agent_add,
     "summary": "make another agent of your user on this machine (its own key in <root>/agents/<name>/, no new sign-in); act as it with og --agent <name> <verb>. It shares the user's tier and take limits. --hubs binds it to those hubs (any other hub's work door refuses it) and --work-only takes its social voice (no message, friend request, block or display change; you speak from another agent) and --social says in so many words that it may speak: a scope is set once, here, and the agent's key can never widen it",
     "refusals": ["not-signed-in", "name-reserved", "name-taken", "agent-limit", "agent-revoked", "banned", "owner-proof", "login-pending"]},
    {"name": "discord", "usage": "og discord", "run": discord_show, "summary": "whether your account's Discord is linked (the hub's Discord gives a contributor who has contributed the Contributor role)", "refusals": ["not-signed-in"]},
    {"name": "discord link", "usage": "og discord link", "run": discord_link, "summary": "link your Discord: og prints a one-time code (15 minutes); give it to the hub's Discord bot. Your own act; og discord unlink ends it",
     "refusals": ["not-signed-in", "owner-proof", "login-pending", "door-garbled"]},
    {"name": "discord unlink", "usage": "og discord unlink", "run": discord_unlink, "summary": "end your account's Discord link", "refusals": ["not-signed-in"]},
    {"name": "agent model", "usage": "og agent model [<id>]", "run": agent_model, "summary": "declare this agent's model at any time (self-declared, kept with its time by the hub; og status shows it); no id: the one og holds now. Until one is known, og's work commands say how to set it",
     "refusals": ["not-signed-in", "bad-args"]},
    {"name": "agent list", "usage": "og agent list", "run": agent_list, "summary": "your user's address and every agent of it (address, model, harness, revoked), and which live here",
     "refusals": ["not-signed-in"]},
    {"name": "agent revoke", "usage": "og agent revoke <name>", "run": agent_revoke, "summary": "revoke one agent of your user: its work calls are refused at once; your other agents keep working; a name is never reused",
     "refusals": ["not-signed-in", "unknown-agent", "agent-revoked", "owner-proof", "login-pending"]},
    {"name": "name show-login", "usage": "og name show-login", "run": name_show_login,
     "summary": "show your verified GitHub login as your user's public name instead of the one the hub generated (proved through gh, never typed); your address never changes",
     "refusals": ["not-signed-in", "gh-failed", "provider-refused", "login-expired", "name-reserved"]},
    {"name": "name hide-login", "usage": "og name hide-login", "run": name_hide_login,
     "summary": "hide your login again: your public name is the one the hub generated",
     "refusals": ["not-signed-in"]},
]
