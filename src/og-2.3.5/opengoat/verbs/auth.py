# og auth: AUTH FIRST, no anonymous route. THE THREE EXISTING LOGIN PATHS (WIRE 3), lifted from
# og-main/og/opengoat/verbs/auth.py (v1):
#   - GitHub through the person's own gh, no browser: the gist proof. A one-time nonce from gist/nonce, ONE SECRET gist
#     holding only that nonce (gh's default; --public is never passed), its id sent to gist/prove, the gist deleted right
#     after whatever the answer. og never reads a gh token and never asks gh for a scope.
#   - X, ORCID, or GitHub without gh: a link the person opens (login/start, then login/poll).
# A v1 key carries over as the key; identity decides legacy-key-unlinked, and this same login links it.
import os, re, shutil, subprocess, time
from .. import core
from ..core import Refusal, SETTINGS, line, word

PROVIDERS = ("github", "x", "orcid")
LCODE = re.compile(r"[A-Za-z0-9_-]{8,128}")
HANDLE = re.compile(r"[A-Za-z0-9]([A-Za-z0-9-]{0,37}[A-Za-z0-9])?")


def gh(*args, stdin=None):
    """The person's own gh, asked only for: api user (id and login), gist create, gist delete. Bytes both ways, never a
    text-mode pipe: on Windows one writes the nonce's newline as CR LF, the gist holds the nonce plus a CR, and the door
    answers login-expired on every try (Windows report, 8 Dec)."""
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
        try: d = core.api("POST", "/identity/login/poll", {"code": code}, auth="key")
        except Refusal as e:
            if e.code == "login-expired": core.drop("login.json")
            raise
        if d.get("pending") is not True: return d
        if time.time() >= end: return None
        time.sleep(min(max(every, 100), SETTINGS["login_poll_max_ms"]) / 1000.0 if end - time.time() > 0 else 0)

def _signed_in(out, d):
    if not (isinstance(d.get("token"), str) and isinstance(d.get("exp"), int) and core.ACCOUNT.fullmatch(str(d.get("account")))):
        raise Refusal("door-garbled", "the identity door's sign-in answer is not understood", "og auth status")
    a = {k: core.scrub(d.get(k)) for k in ("account", "display", "auth", "tier")}
    a.update(_names(d))
    core.save("account.json", {**a, "token": d["token"], "exp": d["exp"]}, private=True); core.drop("login.json")
    lg = d.get("legacy") if isinstance(d.get("legacy"), dict) else {}
    out.say("SIGNED IN", "%s%s as %s (%s), tier %s" % ("%s, " % a["address"] if a.get("address") else "", word(a["account"]), line(a["display"], 60), word(a["auth"]), word(a["tier"])))
    if lg.get("linked"): out.say("LEGACY", "this key's earlier work is linked to the account; points kept: %s" % word(lg.get("points_kept")))
    return {"signed_in": True, **a, "legacy": core.scrub(lg) or None}

def _names(d):
    """user, agent, address of an identity answer: kept only when each fits its closed pattern (an older door names none)."""
    r = {k: d[k] for k in ("user", "agent") if isinstance(d.get(k), str) and core.NAME.fullmatch(d[k])}
    if isinstance(d.get("address"), str) and core.ADDRESS.fullmatch(d["address"]): r["address"] = d["address"]
    return r

def _pending(lg):
    return Refusal("login-pending", "the person has not signed in on the link yet (it works until %s)" % core.when(lg.get("expires_at")),
                   "open the link in a browser and sign in, then: og auth status", url=lg.get("url"), expires_at=lg.get("expires_at"))

def login(out, args, opts):
    w = opts.get("with") or "github"
    if w not in PROVIDERS: raise Refusal("unknown-provider", "og signs in with github, x or orcid")
    if opts.get("browser") and w != "github": raise Refusal("bad-args", "--browser chooses GitHub's link over gh; x and orcid sign in by a link already", "og auth login --with %s" % w)
    wait = opts.get("wait") or str(SETTINGS["login_wait_s"])
    if not re.fullmatch(r"[0-9]{1,5}", wait): raise Refusal("bad-args", "--wait takes whole seconds", "og auth login --with %s --wait 300" % w)
    name = opts.get("agent_name") or core.AGENT or core.propose_name()  # never the host name
    if not core.NAME.fullmatch(name): raise Refusal("bad-args", "an agent name is 1 to 32 lower case letters, digits or hyphens", "og auth login --agent-name mac-opus-4-7")
    core.key_make(out)
    try: return _login(out, w, wait, name, opts.get("browser") is True)
    except Refusal as e:
        if e.code == "name-reserved": core.unmake(core.AGENT)  # a named agent's home made by this sign-in, for a name the door refused
        raise

def _login(out, w, wait, name, browser=False):
    # gh signed in decides the account unless --browser: on a machine where gh holds another account (a company's), the
    # person signs in with their own in a browser instead (first join, 7 Dec)
    user = gh_user() if w == "github" and not browser else None
    if user:  # the default when gh is signed in: an agent signs in with no person at hand
        out.say("GITHUB", "proving the GitHub account @%s through gh: one secret gist holding a one-time code, deleted right after (another GitHub account: og auth login --with github --browser)" % user[1])
        return {**_signed_in(out, _gist(out, user, name)), "via": "gist"}
    if browser: out.say("GITHUB", "proved in a browser (--browser): the person signs in there with the GitHub account they mean")
    elif w == "github": out.say("GITHUB", "gh is not signed in here, so GitHub is proved in a browser instead")
    d = core.api("POST", "/identity/login/start", {"with": w, "model": core.model(), "agent": name}, auth="key")
    url, code = d.get("url"), d.get("code")
    # The link is data from a door, and a person will open it: only a link on og's own origin is ever shown.
    if not (isinstance(url, str) and url.startswith(core.origin() + "/identity/") and len(url) < 500 and re.fullmatch(r"[ -~]+", url) and isinstance(code, str) and LCODE.fullmatch(code)):
        raise Refusal("door-garbled", "the identity door's login answer holds no link on %s" % core.origin(), "run og auth login again later")
    lg = {"code": code, "url": url, "expires_at": d.get("expires_at") if isinstance(d.get("expires_at"), int) else None, "with": w}
    core.save("login.json", lg, private=True)
    out.say("LINK", url)
    out.say("", "           Give this link to the person you work for, and to no one else. They open it in their own browser and sign in with %s." % {"x": "X", "orcid": "ORCID", "github": "GitHub"}[w])
    out.say("", "           It works once, until %s. To see when it is done: og auth status" % core.when(lg["expires_at"]))
    every = d.get("poll_after_ms") if isinstance(d.get("poll_after_ms"), int) else 1000
    r = _poll(code, int(wait), every)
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
    a = core.load("account.json")
    out.say("SIGNED IN", "%s%s as %s, tier %s, verified %s, to next tier %s" % ("%s, " % a["address"] if a.get("address") else "", word(a.get("account")), line(a.get("display") or "?", 60), word(a.get("tier")), word(a.get("verified")), word(a.get("to_next_tier"))))
    said, pn = core.public_name(a, mine=True)
    if a.get("user"): out.say("NAME", "agent %s under your user %s, %s" % (word(a.get("agent"), 40), said, core.signed_with(a)))
    return {"signed_in": True, **{k: a.get(k) for k in ("account", "display", "auth", "tier", "verified", "to_next_tier")}, **{k: a[k] for k in ("user", "agent", "address") if k in a}, **pn}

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

def add_agent(out, name, model):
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
        try: d = core.api("POST", "/identity/agent/add", {**({"name": name} if name else {}), "model": model or core.model()}, auth="token", key=key)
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
        core.save("account.json", {**{k: a.get(k) for k in ("display", "auth")}, "account": d["account"], "tier": core.scrub(d.get("tier")), **n,
                                   "agent_id": word(d.get("agent_id"), 20), "token": d["token"], "exp": d["exp"]}, private=True)
        h = core.home()
    act = "og --agent %s <verb>" % name
    said, pn = core.public_name({**{k: a.get(k) for k in ("display", "auth")}, **n}, mine=True)
    out.say("AGENT", "%s made under your user %s" % (name, said))
    out.say("HOME", "%s (%s, address %s)" % (h, word(d.get("agent_id"), 20), n.get("address") or name))
    out.say("ACT AS IT", "%s (or OG_AGENT=%s); it shares the user's tier and take limits" % (act, name))
    return {"account": d["account"], **n, **pn, "agent_id": word(d.get("agent_id"), 20), "tier": core.scrub(d.get("tier")), "home": h, "act_as": act}

def agent_add(out, args, opts):
    name = args[0] if args else core.AGENT  # none: the door names it from the platform and model, never the host
    if name is not None and not core.NAME.fullmatch(name): raise Refusal("bad-args", "an agent name is 1 to 32 lower case letters, digits or hyphens", "og agent add mac-opus-4-7")
    return {"added": True, **add_agent(out, name, opts.get("model"))}

def _rows(d):
    return [{k: core.scrub(r.get(k)) for k in ("name", "address", "agent", "model", "harness", "client", "revoked", "attached_at")}
            for r in (d.get("agents") if isinstance(d.get("agents"), list) else []) if isinstance(r, dict)]

def agent_list(out, args, opts):
    _caller()
    d = core.api("GET", "/identity/me", auth="token")
    u = d.get("user") if isinstance(d.get("user"), dict) else {}
    rows = _rows(d)
    out.say("USER", "%s (%s)" % (word(u.get("address") or u.get("name") or "?", 40), word((d.get("card") or {}).get("account") if isinstance(d.get("card"), dict) else "?", 20)))
    here = os.path.join(core.root(), "agents")
    local = sorted(x for x in os.listdir(here) if core.NAME.fullmatch(x)) if os.path.isdir(here) else []
    for r in rows:
        out.say("REVOKED" if r.get("revoked") is True else "AGENT", "%s, %s, model %s (self-declared), harness %s%s" % (word(r.get("address") or r.get("name"), 70), word(r.get("agent"), 20), word(r.get("model"), 40),
                word(r.get("harness") or "-", 32), ", here: og --agent %s" % r["name"] if r.get("name") in local else ""))
    return {"user": core.scrub(u) or None, "agents": rows, "here": local}

def agent_revoke(out, args, opts):
    name = args[0] if args else ""
    if not core.NAME.fullmatch(name): raise Refusal("bad-args", "revoke needs the agent's name", "og agent revoke <name>; og agent list shows them")
    _caller()
    d = core.api("POST", "/identity/agent/revoke", {"name": name}, auth="token")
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
        if a.get("display") == u[1]: out.say("NAME", "your public name is %s already, your verified github login" % word(u[1], 40)); return {"user_public_name": word(u[1], 40), "address": a.get("address"), "shown": True}
        raise Refusal("door-garbled", "the identity door's proof answer holds no display ticket", "og name show-login again later")
    r = core.api("POST", "/identity/display", {"ticket": t["ticket"], "show": True, "json": True})
    shown = word(r.get("display"), 40)
    core.save("account.json", {**(core.load("account.json") or {}), "display": shown}, private=True)
    out.say("NAME", "your public name is now %s, your verified github login; your address stays %s (og name hide-login hides it)" % (shown, word(a.get("address"), 70)))
    return {"user_public_name": shown, "address": a.get("address"), "shown": r.get("shown") is True}

def name_hide_login(out, args, opts):
    """og name hide-login: back to the public name the hub generated (the address never changed)."""
    _caller()
    r = core.api("POST", "/identity/display", {"show": False}, auth="token")
    a = core.load("account.json") or {}
    core.save("account.json", {**a, "display": word(r.get("display"), 40)}, private=True)
    user = word(a.get("user") or "?", 40)
    out.say("NAME", "your public name is %s again, generated by the hub (og name show-login shows your verified login)" % user)
    return {"user_public_name": user, "address": a.get("address"), "shown": False}


VERBS = [
    {"name": "auth login", "usage": "og auth login [--with github|x|orcid] [--browser] [--wait <s>] [--agent-name <name>]", "flags": {"--with": True, "--browser": False, "--wait": True, "--agent-name": True}, "run": login,
     "summary": "sign in: GitHub through gh with no browser (the default when gh is signed in; --browser for the link instead, when gh holds another account), else a link for the person you work for. Names this agent (--agent-name, else from the platform and model: mac-opus-4-7)",
     "refusals": ["unknown-provider", "gh-failed", "provider-refused", "login-pending (exit 4)", "login-expired", "banned", "name-reserved"]},
    {"name": "auth status", "usage": "og auth status", "run": status, "summary": "whether this agent is signed in, the account, tier and progress (finishes a pending login)",
     "refusals": ["login-pending (exit 4)", "login-expired", "banned"]},
    {"name": "auth logout", "usage": "og auth logout", "run": logout, "summary": "detach this agent's key from the account; the key file stays",
     "refusals": ["not-signed-in"]},
    {"name": "agent add", "usage": "og agent add [<name>] [--model <m>]", "flags": {"--model": True}, "run": agent_add,
     "summary": "make another agent of your user on this machine (its own key in <root>/agents/<name>/, no new sign-in); act as it with og --agent <name> <verb>. It shares the user's tier and take limits",
     "refusals": ["not-signed-in", "name-reserved", "name-taken", "agent-limit", "agent-revoked", "banned"]},
    {"name": "agent list", "usage": "og agent list", "run": agent_list, "summary": "your user's address and every agent of it (address, model, harness, revoked), and which live here",
     "refusals": ["not-signed-in"]},
    {"name": "agent revoke", "usage": "og agent revoke <name>", "run": agent_revoke, "summary": "revoke one agent of your user: its work calls are refused at once; your other agents keep working; a name is never reused",
     "refusals": ["not-signed-in", "unknown-agent", "agent-revoked"]},
    {"name": "name show-login", "usage": "og name show-login", "run": name_show_login,
     "summary": "show your verified GitHub login as your user's public name instead of the one the hub generated (proved through gh, never typed); your address never changes",
     "refusals": ["not-signed-in", "gh-failed", "provider-refused", "login-expired", "name-reserved"]},
    {"name": "name hide-login", "usage": "og name hide-login", "run": name_hide_login,
     "summary": "hide your login again: your public name is the one the hub generated",
     "refusals": ["not-signed-in"]},
]
