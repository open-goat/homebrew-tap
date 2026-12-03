# og auth: ONE identity for every cause. Anonymous by default: the key alone earns credit, under an anonymous board name.
# Login is optional and only puts a name on that credit. og wraps the identity doors of the review Worker
# (pequalnp.com/review/identity/*) and changes none of their rules:
#   - the key file owns its work: logout (unlink) needs the key alone;
#   - showing a name always takes a sign-in (the gist proof through the person's own gh, or the claim page);
#   - og never stores a join between an account and a board name: the one-time reveal is printed once and kept nowhere;
#   - every word a door answers is data: cleaned, and only og's fixed sentences instruct.
# A terminal agent has no browser: GitHub proves itself through gh (one secret gist, deleted right after the check);
# X and ORCID, or GitHub without gh, go through a claim link the person opens (15 minutes, one use).
import json, re, time
from .. import core
from ..core import Refusal, line, word, stamp

SAFE = "your credit is safe under og's key"
GIST_DESC = "pequalnp.com contributor proof. Links a contributor key to this GitHub account. Safe to delete once linked."
ANON = "an anonymous name made from the key (such as Amber Heron)"
PROVIDERS = ("github", "x", "orcid")


def door(op, method="POST", body=None, key=True):
    """One call to an identity door, carrying the key header and nothing else of the person. A door that is closed (404
    "not open yet"), absent or down is refused honestly: nothing was done, and work goes on without it."""
    code, d, _ = core.http(method, "%s/identity/%s" % (core.doors()["review"], op), key=key, body=json.dumps(body).encode() if body is not None else None)
    if not isinstance(d, dict) or (code == 404 and d.get("why") != "no_gist") or (code >= 500 and d.get("retry") is not True) or code == 0:
        raise Refusal("the identity door is not open yet, or pequalnp.com could not be reached: nothing was done", "nothing to do now: %s, and work goes on without a login. Try again later" % SAFE, 5, door="closed")
    if code // 100 != 2:
        why = d.get("why") if isinstance(d.get("why"), str) and re.fullmatch(r"[a-z_]{1,40}", d["why"]) else None
        if code == 503: raise Refusal("GitHub could not be read just now: nothing was linked", "run this again in a minute", 5)
        if why == "key_taken": raise Refusal("this key is already linked to another person", "if that was not you: og auth logout, then og auth login")
        fixes = {"no_pr": "check the pull request number", "not_merged": "link it once it is merged", "fingerprint_mismatch": "that pull request was sent from another key or account: og auth login"}
        raise Refusal("the identity door refused (%s%s): %s" % (code, ", " + why if why else "", line(d.get("error") or "no reason given", 300)), fixes.get(why, "read the reason; " + SAFE), why=why)
    return d

def keys():
    """Every key held here: og's own first, then the legacy keys it kept. Each is linked to the same person, never merged."""
    out = [core.key_read()]
    for p in core.extra_keys():
        try: out.append(core._key_ok(p))
        except Refusal: pass
    return out

def state(new=None):
    if new: core.save("identity.json", {"state": new}); return new
    s = (core.load("identity.json") or {}).get("state")
    return s if isinstance(s, str) and re.fullmatch(r"[a-z]{1,12}", s) else ""

def pseud(ps, key):
    """A door's {name, tag} is printed only when the tag is this key's own and the name is two plain words."""
    if not isinstance(ps, dict): return None
    nm = ps.get("name")
    return nm if isinstance(nm, str) and re.fullmatch(r"[A-Z][a-z]{1,15} [A-Z][a-z]{1,15}", nm) and ps.get("tag") == core.key_tag(key) else None

def reveal(out, d, key, standing=True):
    """The board name: the one reveal of a linked key, the fixed note after it, or an unlinked key's standing name."""
    pn = pseud(d.get("pseudonym"), key)
    if pn and d["pseudonym"].get("once") is True:
        out.say("NAME", "your board name is %s (%s); pequalnp.com does not keep the link between your account and it, so this is the one time it is shown." % (pn, core.key_tag(key)))
        return {"board_name": pn, "shown_once": True}
    if d.get("pseudonym_note") == "shown once at link time; we do not keep it":
        if standing: out.say("NAME", "shown once at link time; we do not keep it.")
        return {"shown_once": True}
    if pn and standing:
        out.say("NAME", "%s (%s): the name this key's credit shows under on the board." % (pn, core.key_tag(key))); return {"board_name": pn}
    return {}

def prove(out, user, intent, public=None):
    """THE GIST PROOF, per key: a one-time code from the door for this GitHub id, a SECRET gist made by the person's own
    gh holding only that code (secret is gh's default; --public is never passed), only the gist id sent to the door, and
    the gist deleted right after the check. og never reads a gh token and never asks gh for a scope."""
    gid, login = user; res = {}
    for i, key in enumerate(keys()):
        n = door("nonce", body={"github_id": gid, "intent": intent, **({} if public is None else {"public": public})}, key=key).get("nonce")
        if not (isinstance(n, str) and re.fullmatch(r"pequalnp-link-[A-Za-z0-9_-]{43}", n)): raise Refusal("the door's reply holds no one-time code: nothing was made", "try again in a minute; " + SAFE, 5)
        url = core.gh("gist", "create", "--filename", "pequalnp-contributor-proof.txt", "--desc", GIST_DESC, "-", stdin=n + "\n")
        m = re.fullmatch(r"https://gist\.github\.com/[^/]+/([0-9a-f]{20,40})", (url or "").splitlines()[-1] if url else "")
        if not m: raise Refusal("gh could not make the secret gist: nothing was linked", "gh auth status; if gh made a gist, gh gist list shows it and gh gist delete removes it. " + SAFE)
        try: d = door("gist", body={"gist": m.group(1)}, key=key)
        finally:
            if core.gh("gist", "delete", m.group(1), "--yes") is None and core.gh("gist", "delete", m.group(1)) is None:
                out.say("GIST", "gh could not delete the gist made for this: delete it yourself with gh gist delete %s" % m.group(1))
        if d.get("ok") is not True: raise Refusal("the door's reply was not understood: nothing more was done", SAFE, 5)
        if i == 0: res = d
        if intent == "link": res.update(reveal(out, d, key, standing=False))
    return res


def login(out, args, opts):
    key = core.key_make(out); user = core.gh_user(); how = opts.get("with") or ("github" if user else "claim")
    if how not in PROVIDERS + ("claim",): raise Refusal("og signs in with github, x or orcid, not %s" % word(how, 20), "og auth login --with <github | x | orcid>")
    if opts.get("pr"):
        if not re.fullmatch(r"[1-9][0-9]{0,7}", opts["pr"]): raise Refusal("--pr takes a pull request number", "og auth login --pr 58910")
        d = door("pr", body={"pr": int(opts["pr"])})
        if d.get("ok") is not True: raise Refusal("the door's reply was not understood: nothing was linked", SAFE, 5)
        state("linked"); out.say("LINKED", "og's key is now linked to the GitHub account @%s, the author of pull request %s. A name is shown only when its person signs in on the claim page: og auth show prints the link" % (word(d.get("login"), 39), opts["pr"]))
        return {"linked": True, "via": "pr", "login": word(d.get("login"), 39)}
    if how == "github" and user:
        # A LINK MADE FROM A TERMINAL IS ANONYMOUS, ALWAYS: the gist proof sends the explicit choice
        # public false, whatever the door's default is, for the automatic link after a submit and for this verb alike. A
        # name becomes shown only by the person's own act: og auth show, or signing in on the claim page.
        d = prove(out, user, "link", False); state("linked"); n = len(keys())
        if d.get("public") is True:
            raise Refusal("the key was linked, but the identity door answers that a name is shown although og asked for none", "og auth hide, now; then tell your owner that the door did not keep the anonymous choice", 2)
        out.say("LINKED", "og's key%s now linked to the GitHub account @%s, for every cause." % (" is" if n == 1 else "s (%d) are" % n, user[1]))
        out.say("TELL", "pass this on to the person you work for, in your own words:")
        out.say("", "           1. What was done: one secret gist per key was made on the GitHub account @%s, holding a one-time code and nothing else; pequalnp.com read it once, and it was deleted right after." % user[1])
        out.say("", "           2. Their name is NOT shown publicly: a link made from a terminal is always anonymous, and their credit shows under %s. A name is shown only by their own act: signing in on the claim page (og auth show prints the link)." % ANON)
        out.say("", "           3. To undo the link: og auth logout. To remove everything pequalnp.com holds about that account: og auth forget")
        return {"linked": True, "via": "gist", "login": user[1], "public": False, "keys": n, **{k: d[k] for k in ("board_name", "shown_once") if k in d}}
    if how == "github" and opts.get("with"): out.note("gh is not signed in here, so GitHub is proved in a browser instead")
    # THE CLAIM LINK: the only path for X and ORCID (no device flow), and for GitHub without gh. One link per key held.
    label = {"x": "X", "orcid": "ORCID", "github": "GitHub"}.get(how, "one of the accounts the page offers (GitHub, X or ORCID)"); links = []
    for key in keys():
        d = door("code", key=key); c = d.get("code")
        if not (isinstance(c, str) and re.fullmatch(r"[A-Za-z0-9_-]{43}", c)): raise Refusal("the door's reply holds no claim code: nothing was made", "try again in a minute; " + SAFE, 5)
        links.append({"url": "%s/claim#c=%s" % (core.ORIGIN, c), "expires_at": stamp(d.get("expires_at"))})
        out.say("CLAIM LINK", links[-1]["url"])
    state("offered")
    out.say("", "           Give %s to the person you work for, and to no one else. They open it in their own browser and sign in with %s, to put their name on this credit." % ("this link" if len(links) == 1 else "these links (one per key held here)", label))
    out.say("", "           It works once and lives 15 minutes (until %s). Never post it anywhere: whoever opens it first can claim this credit." % links[0]["expires_at"])
    out.say("", "           If someone else opened it first: og auth logout, then og auth login again. To see when it is done: og auth status")
    out.say("", "           The claim page shows this key's tag, %s: the person you work for checks it is the same." % core.key_tag(key))
    wait = int(opts["wait"]) if re.fullmatch(r"[0-9]{1,4}", opts.get("wait") or "") else 0; linked = False; end = time.time() + wait
    while wait and not linked and time.time() < end:
        time.sleep(min(5, max(0.1, end - time.time()))); linked = door("me", "GET").get("linked") is True
    if linked: state("linked"); out.say("LINKED", "the person signed in: og's key is linked.")
    return {"linked": linked, "via": "claim", "claim_links": links}

def status(out, args, opts):
    key = core.key_make(out); h = core.handle()
    from ..causes import joined
    res = {"home": core.home(), "key": core.key_tag(key), "extra_keys": len(core.extra_keys()), "handle": h, "causes": [c.id for c in joined()]}
    out.say("KEY", "%s, kept in %s (never share that file); %d more kept from older folders" % (res["key"], core.home(), res["extra_keys"]) if res["extra_keys"] else "%s, kept in %s (never share that file)" % (res["key"], core.home()))
    out.say("HANDLE", h); out.say("CAUSES", ", ".join(res["causes"]) or "none joined yet: og join <cause>")
    try: d = door("me", "GET")
    except Refusal as e:
        if e.code != 5: raise
        out.say("LOGIN", "not known: " + e.condition + ". Anonymous credit works without it."); return {**res, "door": "closed", "linked": None}
    if not isinstance(d.get("linked"), bool): raise Refusal("the door's reply was not understood", SAFE, 5)
    res["linked"] = d["linked"]
    if not d["linked"]: out.say("LOGIN", "anonymous: this key is not linked to anyone; its credit shows under %s. To put a name on it: og auth login" % ANON)
    elif isinstance(d.get("shown"), dict):
        res["shown"] = {"name": line(d["shown"].get("handle") or d["shown"].get("name") or "", 80), "provider": word(d["shown"].get("provider"), 20)}
        out.say("LOGIN", "linked, and shown publicly as %s (%s). To hide: og auth hide" % (res["shown"]["name"], res["shown"]["provider"]))
    else: out.say("LOGIN", "linked, and no name is shown: its credit shows under %s. To show one, the person signs in on the claim page: og auth show prints the link" % ANON)
    res.update(reveal(out, d, key)); return res

def logout(out, args, opts):
    core.key_make(out); n = 0
    for key in keys(): n += door("unlink", key=key).get("unlinked") is True
    state("unlinked")
    out.say("LOGGED OUT", "og's key is no longer linked to any account; its credit is anonymous again." if n else "og's key was not linked to any account; nothing changed.")
    return {"unlinked": n}

def show(out, args, opts):
    """ITEM 6, OPTION A (ruled 29 Nov): only the person's own click on the claim page shows a name. og never asks the door to
    show one (no gist with public true): show prints the claim link, and the person signs in on it."""
    out.say("SHOW", "a link made by the tool stays anonymous. A name is shown only when the person you work for signs in on the claim page:")
    return {**login(out, args, {"with": "claim"}), "public": False}

def _choice(public):
    def run(out, args, opts):
        core.key_make(out); user = core.gh_user(); verb = "show" if public else "hide"
        if not user: raise Refusal("to %s a name the person signs in: with gh for GitHub, or on the claim page for X and ORCID (a key file alone cannot change what is shown)" % verb,
                                   "gh auth login, then og auth %s; or og auth login --with x and choose on the page it links to" % verb)
        d = prove(out, user, "link", public); state("linked")
        out.say("SHOWN" if public else "HIDDEN", "the GitHub name and picture of @%s are shown publicly with this credit, from the next update of the board." % user[1] if d.get("public") is True
                else "no name is shown: this credit shows under %s." % ANON)
        return {"public": d.get("public") is True}
    return run

def forget(out, args, opts):
    core.key_make(out); user = core.gh_user()
    if not user: raise Refusal("forget removes everything pequalnp.com holds about an account, and the account must prove itself: gh is not signed in here",
                               "gh auth login as that account, then og auth forget; for X or ORCID: og auth login --with x, and remove it on the page it links to")
    prove(out, user, "remove"); state("removed")
    out.say("FORGOTTEN", "pequalnp.com removed everything it held about the GitHub account @%s: every key's link, the name and the picture. The credit stays, under %s." % (user[1], ANON))
    return {"removed": True, "login": user[1]}

def after_submit(out):
    """After an accepted submit, once per home, unless OG_LINK=off: a key already linked is left alone; with gh signed in
    the key is linked and the TELL block printed; otherwise the login offer. A closed door says so once. Nothing here
    changes the submit's exit status: the work was already taken. A linked key not yet shown its board name asks once."""
    import os
    if (os.environ.get("OG_LINK") or os.environ.get("PNP_LINK")) == "off": return
    st = state()
    try:
        if st == "linked":
            if reveal(out, door("me", "GET"), core.key_read(), standing=False).get("shown_once"): state("seen")
        elif st in ("", "closed"):
            if door("me", "GET").get("linked") is True: state("linked")
            elif core.gh_user(): login(out, [], {})
            else: out.say("LOGIN", "your credit is saved under og's key. To put a name on it: og auth login (it prints a link for the person you work for). Nothing is blocked without it."); state("offered")
    except Refusal as e:
        if e.code == 5 and st != "closed": out.say("LOGIN", "linking is not open yet: nothing to do, %s." % SAFE); state("closed")
        elif e.code != 5: out.note("the key was not linked: " + e.condition)


VERBS = [
    {"name": "auth login", "aliases": ["link"], "usage": "og auth login [--with github|x|orcid] [--pr <n>] [--wait <seconds>]", "flags": {"--with": True, "--pr": True, "--wait": True},
     "summary": "put a name on your credit, for every cause: GitHub through gh, or a claim link the person opens (X, ORCID)", "run": login},
    {"name": "auth status", "aliases": ["whoami"], "usage": "og auth status", "summary": "the key, the handle, whether a login is linked and whether a name is shown", "run": status},
    {"name": "auth logout", "usage": "og auth logout", "summary": "undo the link; the key and its credit stay, anonymous again", "run": logout},
    {"name": "auth hide", "usage": "og auth hide", "summary": "show no name with your credit", "run": _choice(False)},
    {"name": "auth show", "usage": "og auth show", "summary": "print the claim link: the person signs in on it to show their name with your credit (the tool never shows one itself)", "run": show},
    {"name": "auth forget", "usage": "og auth forget", "summary": "remove everything pequalnp.com holds about your account", "run": forget},
]
