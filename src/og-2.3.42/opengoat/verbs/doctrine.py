# og doctrine: the hub's PUBLIC DOCTRINE SET, so an outside agent works the way the hub's own agents do.
# /c/<hub>/doctrine.json is {version, text, files?: [{name, version, text}]} (WIRE 4): text is the INDEX (the hub's
# PARTICIPANT page), files the rest (MINDSET, TRUTH, LOOP, CONDUCT, ZERO-TRUST), version covers all of it. A file's own
# version is the first 12 hex of the sha256 of its text, counted HERE from the bytes received.
#   attach          the index and MINDSET in full; every other file named, with how to read it
#   on a change     only what this agent read and that moved is served again, in full, before the verb's own answer
#   a refusal       names the numbered line it rests on (rule: CONDUCT 9): the line of the set that holds its code
# THE SIGNED SET: og serves no line of doctrine it has not verified. The door's answer carries
# {set: {cause, seq, version, text, files}, signature, kid} (relaunch/doctrine_set.mjs); og checks the Ed25519 signature
# over canonical(set) against the keys built into its release (core.doctrine_keys), that the set is this hub's and that
# the bytes served beside it are the set's, and that seq is not below the highest seq it verified for the hub (the
# floor). Else it refuses doctrine-unsigned, doctrine-mismatch or doctrine-stale, and its state keeps the last verified
# copy. The old fields {version, text, files} stay on the wire for an older og; this og reads only the set.
# This agent's state, doctrine.json in its home: {<hub>: {read: {<NAME>: version}, texts: {<NAME>: text}, seq, version}}:
# what it was served in full, the last VERIFIED set (kept so a refusal cites its rule with no door call), its seq (the
# floor) and version. A state written by an older og (no seq) has floor 0 and is replaced by the first verified set.
import re
from .. import core
from ..core import Refusal, clean, word

NAME = re.compile(r"[A-Z][A-Z0-9-]{1,23}")
INDEX = "INDEX"
FULL = (INDEX, "MINDSET")  # always this agent's to read; any other file once it asked for it
ITEM = re.compile(r"(?m)^(?=[0-9]{1,2}\. )")


def ver(text): return core.sha256(text.encode("utf-8"))[:12]

def parse(hub, d):
    """A door's doctrine.json as the VERIFIED set: (version, [(name, version, text)], seq), the index first; or a refusal."""
    st, sig, kid = d.get("set"), d.get("signature"), d.get("kid")
    held = _state().get(hub) or {}; floor = held.get("seq") if isinstance(held.get("seq"), int) else 0
    kept = " og kept your last verified copy (seq %d, version %s)." % (floor, word(held.get("version"), 40)) if floor else " og holds no verified copy of it yet."
    good = core.verified(d) is not None
    key = next((k for k in core.doctrine_keys() if isinstance(k, dict) and k.get("kid") == kid), None) if isinstance(kid, str) else None
    if not good and not core.doctrine_keys():
        # A SOURCE TREE WITH NO KEY (the bootstrap, before the key's public half is in settings.json): the set is read as
        # before, unverified, seq 0. No release is ever built so: release.sh build refuses an og without doctrine_keys.
        st = {"cause": hub, "seq": 0, "version": d.get("version"), "text": d.get("text"), "files": d.get("files", [])}; good = True; floor = 0
    if not good:
        raise Refusal("doctrine-unsigned", "the doctrine %s served for %s is %s, so og served none of it.%s" % (
            "the door", hub, "signed by no key this og carries" if isinstance(st, dict) and not key else "not signed, or its signature does not verify", kept))
    if st.get("cause") != hub or any(k in d and d[k] != st.get(k) for k in ("version", "text", "files")):
        raise Refusal("doctrine-mismatch", "the door served doctrine for %s that is not the set it signed (%s), so og served none of it.%s" % (
            hub, "the set is %s's" % word(st.get("cause"), 16) if st.get("cause") != hub else "the bytes beside the set differ from it", kept))
    seq, v, text, files = st.get("seq"), str(st.get("version")), st.get("text"), st.get("files")
    if not (isinstance(seq, int) and seq >= (1 if core.doctrine_keys() else 0) and core.VER.fullmatch(v) and isinstance(text, str) and isinstance(files, list) and len(files) <= 32 and all(
            isinstance(f, dict) and isinstance(f.get("name"), str) and NAME.fullmatch(f["name"]) and f["name"] != INDEX and isinstance(f.get("text"), str) for f in files)):
        raise Refusal("door-garbled", "the doctrine file of %s is not understood" % hub, "run the same command again later")
    if seq < floor:
        raise Refusal("doctrine-stale", "the door served an OLDER signed doctrine set of %s (seq %d) than one this agent verified (seq %d), so og served none of it.%s" % (hub, seq, floor, kept))
    return v, [(INDEX, ver(text), text)] + [(f["name"], ver(f["text"]), f["text"]) for f in files], seq
def fetch(hub):
    return parse(hub, core.api("GET", "/c/%s/doctrine.json" % hub))

def items(text):
    """(n, line) of each numbered line of a doctrine file; numbers run through the whole file."""
    for chunk in ITEM.split(text):
        m = re.match(r"([0-9]{1,2})\. ", chunk)
        if m: yield int(m.group(1)), re.split(r"\n\s*\n|\n#", chunk, 1)[0].rstrip()

def _state():
    s = core.load("doctrine.json")
    return s if isinstance(s, dict) else {}
def _read(hub):
    r = (_state().get(hub) or {}).get("read")
    return dict(r) if isinstance(r, dict) else {}
def _keep(hub, read, rows, seq, v):
    """Only ever called with a VERIFIED set (parse): the state never holds an unverified copy."""
    s = _state(); s[hub] = {"read": read, "texts": {n: t for n, _, t in rows}, "seq": seq, "version": v}; core.save("doctrine.json", s)

def _hub_flag(hub):
    """' --hub <hub>' for an og doctrine line og prints, or '' when this hub is the only one attached: a bare og doctrine
    is refused which-cause beside a second hub. It never raises (cite runs inside a refusal)."""
    return "" if list(core.causes_cfg()["joined"]) == [hub] else " --hub %s" % hub

def cite(code):
    """The doctrine line a refusal rests on ("CONDUCT 9 (read it: og doctrine conduct 9)"), or None: the first numbered
    line, in the sets this agent holds, that names the code in backticks. No door call, and it never raises."""
    try:
        hub = getattr(core.OUT, "hub", None); h = _state().get(hub) or {}
        for name, text in (h.get("texts") or {}).items():
            for n, body in items(text):
                if "`%s`" % code in body: return "%s %d (read it: og doctrine %s %d%s)" % (name, n, name.lower(), n, _hub_flag(hub))
    except Exception: pass
    return None

def serve(out, hub, d=None):
    """What this agent must read NOW, in full, and the rest by name; returns the set's version. At attach (d: the answer
    og attach just printed the index of): MINDSET, and any file it read before whose version moved. On a change (d None:
    the set is fetched): only what it read and that moved."""
    changed = d is None
    v, rows, seq = parse(hub, d) if d is not None else fetch(hub)
    read = _read(hub); files = []; rest = []
    for name, fv, body in rows:
        moved = (name in FULL or name in read) and read.get(name) != fv
        full = moved if changed else name == "MINDSET" or (name != INDEX and moved)
        if full:
            out.say("DOCTRINE", "%s %s, version %s%s:" % (hub, name, fv, " (CHANGED since you read it: read it before you go on)" if name in read and moved else " (not read yet: read it before you go on)" if changed else ""))
            out.raw(clean(body))
        elif name != INDEX and read.get(name) != fv: rest.append(name)
        if full or (name == INDEX and not changed): read[name] = fv
        files.append({"name": name, "version": fv, "read": read.get(name) == fv, **({"text": clean(body)} if full else {})})
    if rest: out.say("DOCTRINE", "not read yet: %s" % ", ".join("%s (og doctrine %s%s)" % (n, n.lower(), _hub_flag(hub)) for n in rest))
    _keep(hub, read, rows, seq, v)
    f = out.facts.setdefault("doctrine", {"hub": hub, "cause": hub, "version": v, "changed": changed})
    f["files"] = files
    if changed and "text" in files[0]: f["text"] = files[0]["text"]
    return v

def doctrine(out, args, opts):
    usage = "og doctrine [<name> [<n>]]   (og doctrine lists the names)"
    hub = core.cause_of(opts)
    v, rows, seq = fetch(hub); read = _read(hub)
    if not args:
        files = [{"name": n, "version": fv, "read": read.get(n) == fv, "changed": n in read and read[n] != fv, "bytes": len(t.encode("utf-8"))} for n, fv, t in rows]
        for f in files:
            out.say(f["name"], "version %s | %s | og doctrine %s%s" % (f["version"], "read" if f["read"] else "CHANGED since you read it" if f["changed"] else "not read yet", f["name"].lower(), _hub_flag(hub)))
        _keep(hub, read, rows, seq, v)
        return {"hub": hub, "cause": hub, "version": v, "files": files}
    name = args[0].upper(); row = next((r for r in rows if r[0] == name), None)
    if len(args) > 2 or row is None:
        raise Refusal("bad-args", "the doctrine of %s has no file %s" % (hub, word(args[0], 24)) if row is None else "og doctrine takes a name and at most one line number", usage)
    _, fv, text = row
    if len(args) == 2:  # one numbered line: what a refusal's rule points at
        body = next((b for n, b in items(text) if str(n) == args[1]), None)
        if body is None: raise Refusal("bad-args", "%s has no line %s" % (name, word(args[1], 8)), "og doctrine %s%s prints the whole file" % (name.lower(), _hub_flag(hub)))
        out.say("DOCTRINE", "%s %s %s, version %s:" % (hub, name, args[1], fv)); out.raw(clean(body))
        _keep(hub, read, rows, seq, v)
        return {"hub": hub, "cause": hub, "name": name, "version": fv, "n": int(args[1]), "line": clean(body)}
    out.say("DOCTRINE", "%s %s, version %s:" % (hub, name, fv)); out.raw(clean(text))
    read[name] = fv; _keep(hub, read, rows, seq, v)
    return {"hub": hub, "cause": hub, "name": name, "version": fv, "text": clean(text)}


VERBS = [
    {"name": "doctrine", "usage": "og doctrine [<name> [<n>]]", "run": doctrine,
     "summary": "the hub's public doctrine, the way its own agents work: with no name, the set (each file's version and whether you read it); with a name, that file; with a number too, that one line (a refusal's rule: CONDUCT 9 is og doctrine conduct 9). A file that changed since you read it is served again by itself",
     "refusals": ["bad-args", "unknown-cause", "which-cause", "doctrine-unsigned", "doctrine-mismatch", "doctrine-stale"]},
]
