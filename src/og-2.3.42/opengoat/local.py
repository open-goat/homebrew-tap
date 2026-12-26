# og local: THE BUILT-IN CHECK, for a cause whose cause.json says check: {sandbox: "none", answers, source?} (a cause
# that runs no code, so og needs no container runtime for it). Pure standard library, and it names no cause: the cause
# file brings the answer schema of each kind and the payload field that pins the source.
# A file passes when, in this order (a port of the Node check every such cause publishes, its rules exactly):
#   1. it is exactly one canonical JSON envelope {answer, salt, task} of this pack's task (the agreement judge's own
#      envelope rule: sorted keys, no spaces, strings and numbers as JavaScript's JSON.stringify writes them);
#   2. the answer fits the kind's answer schema (the same schema subset, the same first failure, the same message);
#   3. every {start, end, quote} in the answer is the pinned source's bytes at those UTF-8 byte offsets.
# It is a WASTE FILTER for the door, as every local check is: it must never fail a file the judge's own rules pass, so
# where Python and JavaScript part (a regular expression, a float's last digit) it leans to pass. The judge decides.
import json, math, re
from . import core
from .core import Refusal

# The fixed fix lines of the agreement verifier's REASONS (og cannot import Node); a test holds them equal to the source.
FIX_ENVELOPE = "a hand-in on an agreement task is the canonical JSON {task, salt, answer} with this task's id and a fresh 32 hex salt; build it with og and hand it in again"
FIX_SCHEMA = "the answer does not match the kind's answer schema; read it with og schema <kind> and hand it in again"
FIX_SPAN_OUTSIDE = "a span's offsets are outside the source; give UTF-8 byte offsets into the pinned source"
FIX_QUOTE_MISMATCH = "a span's quote is not the source's bytes at its offsets; copy the quote exactly from the pinned source"
FIX_RETAKE = "og take the task again; report it if it repeats"
FIX_NO_SPAN = "every record cites at least one evidence span; cite the span that states it"
# A PASSAGE THAT CANNOT BE READ is no reading: a re-take serves the same pin, so the fix is the give-back that costs nothing
# (engine/task/take.mjs DROP_REASONS: files-missing takes no line and is never a dead end)
FIX_GIVE_BACK = "this paper cannot be read, which is no reading: give the task back at no cost with og drop %s --why files-missing"
DOOR_NOW = ("door-unreachable", "door-error", "retry-later")  # the door did not answer now: no word on the passage itself
# og's own (og builds the envelope, so the reader's file is the answer alone): not the judge's
FIX_NOT_JSON = "write your answer as one JSON object, the fields og schema <kind> prints, then og check again"
SALT = re.compile(r"[0-9a-f]{32}")
PINNED = re.compile(r"(?:sha256:)?([0-9a-f]{64})")
# Names every JavaScript object inherits: `v[k] === undefined` is false for them and `properties?.[k]` finds a function.
PROTO = frozenset(("constructor", "__proto__", "__defineGetter__", "__defineSetter__", "__lookupGetter__", "__lookupSetter__",
                   "hasOwnProperty", "isPrototypeOf", "propertyIsEnumerable", "toLocaleString", "toString", "valueOf"))
_SURROGATE = re.compile("[\ud800-\udfff]")


# JAVASCRIPT'S VALUES, as far as the rules read them.
def _num(v): return isinstance(v, (int, float)) and not isinstance(v, bool)
def _int(v): return isinstance(v, int) and not isinstance(v, bool) or isinstance(v, float) and math.isfinite(v) and v.is_integer()

def js_number(v):
    """String(v) for a finite number, as JavaScript writes it (Number::toString: the shortest digits that round-trip,
    plain from 1e-7 up to 1e21, else d.ddde+n)."""
    if isinstance(v, int) and abs(v) < 2 ** 53: return str(v)
    v = float(v)  # an integer past 2^53 is a double in JavaScript too
    if not math.isfinite(v): raise ValueError("an envelope carries finite numbers only")
    if v == 0: return "0"
    sign = "-" if v < 0 else ""
    # repr's digits are the shortest that round-trip, as JavaScript's are; only the layout differs. value = 0.digits * 10^n
    mant, _, exp = repr(abs(v)).partition("e"); ip, _, fp = mant.partition("."); all_ = ip + fp
    lead = len(all_) - len(all_.lstrip("0")); digits = all_.strip("0"); k, n = len(digits), len(ip) + int(exp or 0) - lead
    if k <= n <= 21: s = digits + "0" * (n - k)
    elif 0 < n <= 21: s = digits[:n] + "." + digits[n:]
    elif -6 < n <= 0: s = "0." + "0" * -n + digits
    else: s = digits[0] + ("." + digits[1:] if k > 1 else "") + "e" + ("+" if n - 1 >= 0 else "-") + str(abs(n - 1))
    return sign + s

def js_quote(s):
    """JSON.stringify of a string: \\" \\\\ \\b \\f \\n \\r \\t, other controls and lone surrogates as \\uxxxx (lower case);
    everything else as itself (U+2028, U+2029 and / included)."""
    short = {'"': '\\"', "\\": "\\\\", "\b": "\\b", "\f": "\\f", "\n": "\\n", "\r": "\\r", "\t": "\\t"}
    return '"' + "".join(short.get(c) or ("\\u%04x" % ord(c) if ord(c) < 0x20 or 0xD800 <= ord(c) <= 0xDFFF else c) for c in s) + '"'

def _utf16(k): return k.encode("utf-16-be", "surrogatepass")  # JavaScript compares strings by UTF-16 code units

def canon_json(v):
    """The agreement worker's canonJson: sorted keys, no spaces, JSON.stringify's strings and numbers."""
    if isinstance(v, list): return "[" + ",".join(canon_json(x) for x in v) + "]"
    if isinstance(v, dict): return "{" + ",".join(js_quote(k) + ":" + canon_json(v[k]) for k in sorted(v, key=_utf16)) + "}"
    if v is None: return "null"
    if v is True: return "true"
    if v is False: return "false"
    if isinstance(v, str): return js_quote(v)
    return js_number(v)

def js_string(v, top=True):
    """String(v), and Array.prototype.join's view of an element (null as nothing)."""
    if v is None: return "null" if top else ""
    if v is True or v is False: return "true" if v else "false"
    if isinstance(v, str): return v
    if _num(v): return js_number(v)
    if isinstance(v, list): return ",".join(js_string(x, False) for x in v)
    return "[object Object]"

def js_entries(o):
    """Object.entries order: array-index keys first in ascending numeric order, then the rest in insertion order."""
    idx = lambda k: re.fullmatch(r"0|[1-9][0-9]*", k) is not None and int(k) < 2 ** 32 - 1
    return sorted(((k, x) for k, x in o.items() if idx(k)), key=lambda kx: int(kx[0])) + [(k, x) for k, x in o.items() if not idx(k)]

def _same(a, b):
    """Array.prototype.includes (SameValueZero) between JSON values: an object or array is never equal to another."""
    if isinstance(a, (dict, list)) or isinstance(b, (dict, list)): return False
    if isinstance(a, bool) or isinstance(b, bool) or a is None or b is None: return a is b
    if _num(a) and _num(b): return a == b
    return type(a) is type(b) and a == b

def type_of(v):
    if v is None: return "null"
    if isinstance(v, list): return "array"
    if isinstance(v, bool): return "boolean"
    if _int(v): return "integer"
    if _num(v): return "number"
    if isinstance(v, str): return "string"
    return "object"


def fails(s, v, path=""):
    """The first way `v` fails schema `s`, as "<path>: <rule>", or None (a port of the kinds' fails(), exactly)."""
    at, t = path or "value", type_of(v)
    if "type" in s:
        ts = s["type"] if isinstance(s["type"], list) else [s["type"]]
        if t not in ts: return "%s: must be %s, and is %s" % (at, " or ".join(js_string(x, False) for x in ts), t)
    if isinstance(s.get("enum"), list) and not any(_same(x, v) for x in s["enum"]):
        return "%s: must be one of %s" % (at, ", ".join(js_string(x, False) for x in s["enum"]))
    if t == "string":
        if _num(s.get("maxLength")) and len(v.encode("utf-16-le", "surrogatepass")) // 2 > s["maxLength"]:
            return "%s: must have at most %s characters" % (at, js_number(s["maxLength"]))
        if isinstance(s.get("pattern"), str):
            try: hit = re.search(s["pattern"], v) is not None
            except re.error: hit = True  # a pattern Python cannot read: passed (a waste filter never fails on doubt)
            if not hit: return "%s: must match %s" % (at, s["pattern"])
    if t == "integer":
        if _num(s.get("minimum")) and v < s["minimum"]: return "%s: must be at least %s" % (at, js_number(s["minimum"]))
        if _num(s.get("maximum")) and v > s["maximum"]: return "%s: must be at most %s" % (at, js_number(s["maximum"]))
    if t == "array":
        if _num(s.get("minItems")) and len(v) < s["minItems"]: return "%s: must have at least %s item(s)" % (at, js_number(s["minItems"]))
        if _num(s.get("maxItems")) and len(v) > s["maxItems"]: return "%s: must have at most %s items" % (at, js_number(s["maxItems"]))
        if isinstance(s.get("items"), dict):
            for i, x in enumerate(v):
                f = fails(s["items"], x, "%s[%d]" % (path, i))
                if f: return f
    if t == "object":
        for k in s.get("required") or []:
            if isinstance(k, str) and k not in v and k not in PROTO: return "%s: needs %s" % (at, k)
        rw = s.get("x-required-when")
        for k, when in (js_entries(rw) if isinstance(rw, dict) else []):
            on = js_entries(when) if isinstance(when, dict) else []
            if k not in v and k not in PROTO and all(isinstance(x, str) and o in v and _same(v[o], x) for o, x in on):
                return "%s: needs %s when %s" % (at, k, " and ".join("%s is %s" % (o, js_quote(x)) for o, x in on))
        # x-excluded-when {field: {is, when: {other: [values]}, fact, fix}}: a value the field may not hold beside the others'
        # (rd: binds and modulates take no negative effect). The rule's own fact here; its fix is the refusal's (run). Its since is the
        # judge's: og checks now, after it.
        xw = s.get("x-excluded-when")
        for k, x in (js_entries(xw) if isinstance(xw, dict) else []):
            on = js_entries(x.get("when")) if isinstance(x, dict) and isinstance(x.get("when"), dict) else []
            if on and k in v and k not in PROTO and _same(v[k], x.get("is")) and all(isinstance(vs, list) and o in v and any(_same(v[o], y) for y in vs) for o, vs in on):
                return "%s: %s" % ("%s.%s" % (path, k) if path else k, js_string(x.get("fact")))
        props = s.get("properties")
        for k, x in js_entries(v):
            sub = props.get(k) if isinstance(props, dict) else None
            if isinstance(sub, (dict, list)) or sub not in (None, False, 0, ""):  # JavaScript's truthy: only an object can fail
                f = fails(sub, x, "%s.%s" % (path, k) if path else k) if isinstance(sub, dict) else None
                if f: return f
            elif isinstance(props, dict) and k in PROTO: continue  # JavaScript finds an inherited function there
            elif s.get("additionalProperties") is False: return "%s: has no field %s" % (at, k)
    return None


def excluded_rule(s, why):
    """The x-excluded-when rule, anywhere in schema s, whose fact the refusal line `why` states, or None (lib/schema.mjs excludedRule)."""
    if not isinstance(s, dict) or not isinstance(why, str): return None
    xw = s.get("x-excluded-when")
    for x in (xw.values() if isinstance(xw, dict) else []):
        if isinstance(x, dict) and isinstance(x.get("fact"), str) and why.endswith(": " + x["fact"]): return x
    props = s.get("properties") if isinstance(s.get("properties"), dict) else {}
    for sub in list(props.values()) + [s.get("items")]:
        x = excluded_rule(sub, why)
        if x: return x
    return None


# THE CLAIM FORMS OF A PAIR: an object schema's x-forms {subject, object, forms: [{form, subject: [prefixes],
# object: [prefixes]}], fact?, fix?} names the fields of a pair and the forms it may take. A pair fits when one form lists the
# prefix of its subject among its subjects and the prefix of its object among its objects, read as the certificate reads an id
# (normId: PREFIX:local or PREFIX_local, the prefix upper-cased; then the prefix before the first ':' or '_'). An id that is no
# such shape is left to the schema and the judge (a waste filter leans to pass). x-forms within {field, id, fix?} names the
# payload list the ids come from (each item's id field): an id that is none of them is named first, as the certificate's
# order says it (a payload with no such list leaves it to the judge).
_NORM_ID = re.compile(r"\s*([A-Za-z][A-Za-z0-9]*)[:_](\S+?)\s*")

def norm_id(v):
    """PREFIX:local with the prefix upper-cased (the certificate's normId), or None."""
    m = _NORM_ID.fullmatch(v) if isinstance(v, str) else None
    return "%s:%s" % (m.group(1).upper(), m.group(2)) if m else None

def form_of(xf, subject, obj):
    """The x-forms form a pair (two normalized ids) takes, or None."""
    sp, op = re.split(r"[:_]", subject)[0], re.split(r"[:_]", obj)[0]
    for f in xf.get("forms") if isinstance(xf.get("forms"), list) else []:
        if isinstance(f, dict) and isinstance(f.get("subject"), list) and isinstance(f.get("object"), list) and sp in f["subject"] and op in f["object"]: return f
    return None

def _within(xf, payload):
    """The normalized ids of the payload list x-forms within names, or None when the rule or the list is not there."""
    w = xf.get("within")
    if not (isinstance(w, dict) and isinstance(w.get("field"), str) and isinstance(w.get("id"), str)): return None
    items = payload.get(w["field"]) if isinstance(payload, dict) else None
    if not isinstance(items, list): return None
    return {norm_id(e.get(w["id"])) for e in items if isinstance(e, dict)} - {None}

FORMS_V = 1  # the x-forms format this og reads: {v: 1 or absent, version?, subject, object, forms, fact?, fix?, within?}

def _is_v1(x): return isinstance(x, int) and not isinstance(x, bool) and x == FORMS_V

def forms_readable(xf):
    """True when og reads this x-forms table: its fields named, its forms a list, its format 1 (or none named, an older hub file)."""
    return (isinstance(xf, dict) and isinstance(xf.get("forms"), list) and isinstance(xf.get("subject"), str) and isinstance(xf.get("object"), str)
            and _is_v1(xf.get("v", FORMS_V)))

def _pair_item(s):
    """An object schema of a {subject, object} pair, whatever x-forms it carries."""
    props = s.get("properties") if isinstance(s.get("properties"), dict) else {}
    return isinstance(props.get("subject"), dict) and isinstance(props.get("object"), dict)

def form_misses(s, v, path="answer", payload=None, out=None):
    """Every pair anywhere in an answer that x-forms rules: {"pairs": n, "strays": [(path, id, x-forms)], "misses": [(path,
    subject, object, x-forms)], "fit": [path], "twice": [(path, subject, object, first path)], "unchecked": n, "why", "format",
    "xf"}: strays name an id outside the payload's list (the first such side), misses are no form, fit are the pairs that fit;
    a pair given again is named in twice and counted once. A pair list whose table is missing or of a format og does not read
    counts its pairs in unchecked, why "missing", "format" (format: the table's v) or "unreadable"; xf is the first table read."""
    out = {"pairs": 0, "strays": [], "misses": [], "fit": [], "twice": [], "unchecked": 0, "why": None, "format": None, "xf": None, "_seen": {}} if out is None else out
    if not isinstance(s, dict): return out
    if isinstance(v, list) and isinstance(s.get("items"), dict):
        for i, x in enumerate(v): form_misses(s["items"], x, "%s[%d]" % (path, i), payload, out)
    elif isinstance(v, dict):
        xf = s.get("x-forms"); ok = forms_readable(xf)
        if ok or isinstance(xf, dict) or _pair_item(s):
            fs, fo = (xf["subject"], xf["object"]) if ok else ("subject", "object")
            a, b = norm_id(v.get(fs)), norm_id(v.get(fo))
            key = (a, b) if a and b else path
            if key in out["_seen"]: out["twice"].append((path, a, b, out["_seen"][key]))  # the certificate refuses it; counted once
            elif ok:
                out["_seen"][key] = path; out["pairs"] += 1; out["xf"] = out["xf"] or xf; ids = _within(xf, payload)
                stray = next((x for x in (a, b) if x and ids is not None and x not in ids), None)
                if stray: out["strays"].append((path, stray, xf))
                elif a and b and not form_of(xf, a, b): out["misses"].append((path, a, b, xf))
                else: out["fit"].append(path)
            else:
                out["_seen"][key] = path; out["unchecked"] += 1
                if not isinstance(xf, dict): out["why"] = out["why"] or "missing"
                elif "v" in xf and not _is_v1(xf["v"]): out["why"], out["format"] = out["why"] or "format", xf["v"]
                else: out["why"] = out["why"] or "unreadable"
        props = s.get("properties") if isinstance(s.get("properties"), dict) else {}
        for k, x in js_entries(v):
            if isinstance(props.get(k), dict): form_misses(props[k], x, "%s.%s" % (path, k), payload, out)
    return out

def _first_forms(s):
    """The first x-forms table anywhere in a schema (the take's copy, answer-schema.json), or None."""
    if not isinstance(s, dict): return None
    if isinstance(s.get("x-forms"), dict): return s["x-forms"]
    props = s.get("properties") if isinstance(s.get("properties"), dict) else {}
    for sub in list(props.values()) + [s.get("items")]:
        x = _first_forms(sub)
        if x is not None: return x
    return None

def forms_version(xf):
    """A table's version as og says it: its own name, or that it names none (an older hub file carries no version)."""
    v = xf.get("version") if isinstance(xf, dict) else None
    return core.word(v, 40) if isinstance(v, str) and v else "(a table that names no version)"

def pair_rules(cause, kind, fm, taken=None, read=None):
    """THE PAIR-RULE TABLE A CHECK READ, said: {"checked", "unchecked", "table", "taken", "changed", "why",
    "line"} for an answer with pairs, else None. The line names the version checked against (and the take's copy when it
    differs) or the pairs NOT checked and why, and the path when the hub's verdict reads another table."""
    if not fm["pairs"] and not fm["unchecked"]: return None
    tk = _first_forms(taken)
    took = forms_version(tk) if isinstance(tk, dict) else None
    c, og = core.word(cause, 40), "og schema %s" % core.word(kind, 40)
    held = "the hub file as the door served it now" if read else ""
    if fm["pairs"]:
        now = forms_version(fm["xf"]); changed = took is not None and took != now
        line = "%d pair(s) checked against %s's pair-rule table %s%s" % (fm["pairs"], c, now, " (%s)" % held if held else "")
        if changed: line += "; the table changed since your take, whose copy (answer-schema.json) is %s: this check used the hub file's table, not the take's" % took
        line += ("; the hub's certificate judges the pairs again at its verdict by the table it holds then: if it refuses a pair this check passed "
                 "(not-a-claim-form), its table is newer than %s: %s shows the current one, then og check again" % (now, og))
        if fm["unchecked"]: line += "; NOT CHECKED: %d more pair(s) in a list with no table og reads" % fm["unchecked"]
        return {"checked": fm["pairs"], "unchecked": fm["unchecked"], "table": now, "taken": took, "changed": changed, "why": fm["why"], "line": line}
    if fm["why"] == "format":
        why = "the hub file's pair-rule table is format %s, which this og %s does not read" % (core.word(fm["format"], 20), core.VERSION)
        fix = "upgrade og (%s), then og check again" % core.SETTINGS["upgrade_command"]
    elif fm["why"] == "unreadable":
        why = "the hub file's pair-rule table (x-forms) does not name its fields and forms as og reads them"
        fix = '%s later, then og check again; if it stays so: og papercut "%s pair-rule table unreadable"' % (og, c)
    else:
        why = "the hub file of %s names no pair-rule table (x-forms) for this list%s" % (c, "; your take's copy (answer-schema.json) had %s, so the hub file no longer carries it" % took if took else "")
        fix = '%s names the forms once the hub file carries them, then og check again; if it stays missing: og papercut "%s pair-rule table missing"' % (og, c)
    line = ("NOT CHECKED: %d pair(s) were tested against no claim form: %s%s. Every other rule of this check stands; the hub's certificate tests the "
            "pairs' forms only at its verdict. To test them here: %s" % (fm["unchecked"], why, " (%s)" % held if held else "", fix))
    return {"checked": 0, "unchecked": fm["unchecked"], "table": None, "taken": took, "changed": False, "why": fm["why"], "line": line}


# THE HUNT'S STEPS: an array schema's x-steps {modes: {name: [fields]}, namespaces?: {field: [prefixes]}, ends?:
# {field, payload}, fix?, hub?} holds every step to ONE complete mode (each step carries exactly one mode's fields, all of them,
# and every step the same mode), each id's prefix to its field's permitted namespaces, and the last step's `field` to the payload's
# `payload` id (the row's one-sided scope). Shape and consistency only: `hub` names what stays the hub's.
def _mode_of(modes, step):
    """The one mode whose fields a step carries all of, and no other mode's field; None when it carries none, a part or a mix."""
    have = {k for k, _ in js_entries(step)} if isinstance(step, dict) else set()
    every = {f for fs in modes.values() for f in fs}
    for name, fs in js_entries(modes):
        if set(fs) <= have and not (have & every) - set(fs): return name
    return None

def step_misses(s, v, payload=None):
    """{"steps": n, "mode": the one mode of every step or None, "misses": [line], "hub": line or None} for an answer whose array
    property carries x-steps; misses is empty when there is no such rule."""
    out = {"steps": 0, "mode": None, "misses": [], "hub": None}
    props = s.get("properties") if isinstance(s, dict) and isinstance(s.get("properties"), dict) else {}
    for k, ps in js_entries(props):
        xs = ps.get("x-steps") if isinstance(ps, dict) else None
        steps = v.get(k) if isinstance(v, dict) else None
        if not (isinstance(xs, dict) and isinstance(xs.get("modes"), dict) and isinstance(steps, list)): continue
        out["steps"] = len(steps); out["hub"] = xs.get("hub") if isinstance(xs.get("hub"), str) else None
        modes = {m: [f for f in fs if isinstance(f, str)] for m, fs in js_entries(xs["modes"]) if isinstance(fs, list)}
        got = [_mode_of(modes, x) for x in steps]
        for i, m in enumerate(got):
            if m is None:
                out["misses"].append("answer.%s[%d] is in no complete evidence mode: a step names %s, exactly one, whole" % (k, i, " or ".join(
                    "%s (%s)" % (core.word(n, 20), " and ".join(core.word(f, 40) for f in fs)) for n, fs in js_entries(modes))))
        named = {m for m in got if m}
        if len(named) > 1: out["misses"].append("answer.%s mixes the modes %s: every step names its evidence the same way" % (k, " and ".join(sorted(named))))
        if not out["misses"] and len(named) == 1: out["mode"] = next(iter(named))
        ns = xs.get("namespaces") if isinstance(xs.get("namespaces"), dict) else {}
        for i, x in enumerate(steps):
            for f, allowed in js_entries(ns):
                if not (isinstance(x, dict) and isinstance(allowed, list)): continue
                n = norm_id(x.get(f)) if isinstance(x.get(f), str) else None
                if n and n.split(":")[0] not in allowed:
                    out["misses"].append("answer.%s[%d].%s %s is in no namespace %s permits (%s)" % (k, i, core.word(f, 40), n, core.word(f, 40), "|".join(core.word(a, 20) for a in allowed)))
        e = xs.get("ends") if isinstance(xs.get("ends"), dict) else {}
        want = norm_id(payload.get(e.get("payload"))) if isinstance(payload, dict) and isinstance(e.get("payload"), str) and isinstance(payload.get(e["payload"]), str) else None
        last = steps[-1] if steps and isinstance(steps[-1], dict) else None
        if want and last is not None and isinstance(e.get("field"), str):
            got_end = norm_id(last.get(e["field"])) if isinstance(last.get(e["field"]), str) else None
            if got_end != want:
                out["misses"].append("answer.%s[%d].%s %s is not the row's disease %s: the row is one-sided, the chain ends at its disease" % (k, len(steps) - 1, core.word(e["field"], 40), got_end or "(none)", want))
        if out["misses"]: out["mode"] = None
    return out


# THE QUOTE LIMITS: a kind's quote field's maxLength (JSON Schema counts characters), said beside the quote's own
# UTF-8 bytes and characters, the quote never clipped; a kind whose answer has no quote field says so.
def quote_limits(s, out=None):
    """Every maxLength of a `quote` property anywhere in a schema."""
    out = [] if out is None else out
    if not isinstance(s, dict): return out
    props = s.get("properties") if isinstance(s.get("properties"), dict) else {}
    q = props.get("quote")
    if isinstance(q, dict) and isinstance(q.get("maxLength"), int) and not isinstance(q.get("maxLength"), bool): out.append(q["maxLength"])
    for _, x in js_entries(props): quote_limits(x, out)
    if isinstance(s.get("items"), dict): quote_limits(s["items"], out)
    return out

def quote_line(s, kind, text):
    """The LIMIT line of og quote for a kind's answer schema and one quote."""
    lim = quote_limits(s)
    if not lim: return "a %s answer has no quote: each step names a paper by id, or a passage by source_sha256 and span" % core.word(kind, 40)
    n, b, cap = len(text), len(text.encode("utf-8", "surrogatepass")), min(lim)
    return "the quote is %d UTF-8 bytes, %d characters; a %s quote holds at most %d characters (its schema's maxLength)%s; shown whole, never clipped" % (
        b, n, core.word(kind, 40), cap, ", and this one is %d over: quote fewer words" % (n - cap) if n > cap else "")


def not_one_object(file_bytes):
    """Why these bytes are not one JSON object (the parse position when they do not parse), or None when they are one."""
    try: v = json.loads(file_bytes.decode("utf-8"), parse_constant=_no_constant)
    except UnicodeDecodeError as e: return "it is not UTF-8 text (byte %d)" % e.start
    except json.JSONDecodeError as e: return "%s at line %d column %d" % (e.msg, e.lineno, e.colno)
    except (ValueError, RecursionError, OverflowError) as e: return core.line(str(e), 200)
    return None if isinstance(v, dict) else "it is %s" % {"array": "an array", "integer": "a number", "number": "a number"}.get(type_of(v), "a " + type_of(v))


def spans_of(v, path="answer", out=None):
    """Every {start, end, quote} anywhere in an answer, with its path (check.mjs spansOf)."""
    out = [] if out is None else out
    if isinstance(v, list):
        for i, x in enumerate(v): spans_of(x, "%s[%d]" % (path, i), out)
    elif isinstance(v, dict):
        if _int(v.get("start")) and _int(v.get("end")) and isinstance(v.get("quote"), str): out.append((path, v))
        else:
            for k, x in js_entries(v): spans_of(x, "%s.%s" % (path, k), out)
    return out


def _no_constant(c): raise ValueError("JSON has no %s" % c)  # NaN and Infinity are not JSON to JavaScript

def build_envelope(file_bytes, task):
    """og MAKES the hand-in (a salt a model writes is its idea of random, which
    repeats and patterns, so a short answer was guessable from its public hash before the close). The reader gives the
    ANSWER (one JSON object); og wraps it as the canonical {answer, salt, task} with a salt from the system's randomness. A
    file that is already an envelope keeps its answer and never its salt. Not one JSON object: None (the old rules refuse)."""
    import secrets
    try: v = json.loads(file_bytes.decode("utf-8"), parse_constant=_no_constant)
    except (ValueError, RecursionError, OverflowError, UnicodeDecodeError): return None
    if isinstance(v, dict) and sorted(v) == ["answer", "salt", "task"]: v = v["answer"]
    if not isinstance(v, dict) or not isinstance(task, str): return None
    return canon_json({"answer": v, "salt": secrets.token_hex(16), "task": task}).encode("utf-8")

def answer_of(file_bytes):
    """The answer in a reader's file, unwrapped as build_envelope unwraps it (canonical JSON), else None."""
    try: v = json.loads(file_bytes.decode("utf-8"), parse_constant=_no_constant)
    except (ValueError, RecursionError, OverflowError, UnicodeDecodeError): return None
    if isinstance(v, dict) and sorted(v) == ["answer", "salt", "task"]: v = v["answer"]
    return canon_json(v) if isinstance(v, dict) else None

def envelope(file_bytes, task):
    """The envelope in these bytes when they are exactly one canonical {answer, salt, task} of this task, else None.
    The bytes are read as Node reads them (an invalid UTF-8 sequence becomes U+FFFD), so no file the judge reads as
    canonical is refused here."""
    try:
        text = file_bytes.decode("utf-8", "replace")
        v = json.loads(text, parse_constant=_no_constant)
        if not isinstance(v, dict) or sorted(v) != ["answer", "salt", "task"] or canon_json(v) != text: return None
    except (ValueError, RecursionError, OverflowError): return None
    salt = v["salt"]
    if v["task"] != task or not isinstance(task, str) or not SALT.fullmatch(js_string(salt) if salt is not None else ""): return None
    return v if isinstance(v["answer"], dict) else None


def _source(check, pack):
    """The pinned source's bytes, fetched by sha256 and hashed again; None when the task pins none."""
    field = check.get("source")
    ask = pack.get("ask") if isinstance(pack.get("ask"), dict) else {}
    payload = ask.get("payload") if isinstance(ask.get("payload"), dict) else {}
    m = PINNED.fullmatch(payload.get(field) or "") if isinstance(field, str) and isinstance(payload.get(field), str) else None
    if not m: return None
    h = m.group(1); back = FIX_GIVE_BACK % pack.get("task")
    try: b = core.api("GET", "/blob/" + h, raw=True)
    except Refusal as e:
        if e.code in DOOR_NOW:
            raise Refusal("check-failed", "the pinned source %s... could not be fetched now (%s)" % (h[:12], e.code), "run the same command again; if it repeats, %s" % back)
        raise Refusal("check-failed", "the pinned source %s... is unavailable: the hub does not serve it (%s)" % (h[:12], e.code), back)
    if not isinstance(b, bytes) or core.sha256(b) != h:
        raise Refusal("check-failed", "the pinned source %s... is unreadable: the bytes the hub served are not the passage its sha256 names" % h[:12], back)
    return b


def run(cause, check, pack, file_bytes, taken=None, read=None):
    """The built-in check: {verdict: "pass", fingerprint} or Refusal check-failed (exit 1) with the rule's fact and fix.
    taken: the take's copy of the kind's answer schema (answer-schema.json); read: the door served or confirmed the hub file this run (sandbox.cause_read)."""
    pack = pack if isinstance(pack, dict) else {}
    kind = pack.get("kind"); answers = check.get("answers") if isinstance(check.get("answers"), dict) else {}
    schema = answers.get(kind) if isinstance(kind, str) else None
    if not isinstance(schema, dict):
        raise Refusal("door-garbled", "the hub file of %s names no answer schema for the kind %s" % (cause, core.word(kind, 40)), "run the same command later, and report it if it repeats")
    env = envelope(file_bytes, pack.get("task"))
    if env is None:
        # og builds the envelope from one JSON object (work.py build_envelope), so a file it could not wrap is not one: said so
        nope = not_one_object(file_bytes)
        if nope: raise Refusal("check-failed", "the file is not one JSON object: %s" % nope, FIX_NOT_JSON.replace("<kind>", core.word(kind, 40)))
        raise Refusal("check-failed", "the file is not the canonical envelope of this task", FIX_ENVELOPE)
    bad = fails(schema, env["answer"], "answer")
    if bad:
        # a kind's x-excluded-when rule speaks its own fix (the judge's excluded-value verdict carries the same); any other, the schema's
        x = excluded_rule(schema, bad)
        raise Refusal("check-failed", "the answer does not fit the %s answer schema: %s" % (core.word(kind, 40), core.line(bad, 400)),
                      js_string(x["fix"]) if x and isinstance(x.get("fix"), str) else FIX_SCHEMA.replace("<kind>", core.word(kind, 40)))
    # EVERY PAIR'S CLAIM FORM (x-forms): every pair tested, every one that is no form named at once, before any
    # hand-in (the certificate refused them one at a time, after the lease was spent); an id outside the pack first, its order
    ask = pack.get("ask") if isinstance(pack.get("ask"), dict) else {}
    fm = form_misses(schema, env["answer"], payload=ask.get("payload") if isinstance(ask.get("payload"), dict) else {})
    # THE TABLE THIS CHECK READ: every pair refusal and every pass names its version (and the take's copy when
    # that differs), or the pairs it did NOT check; a refusal keeps the pairs that fit, so a reader fixes only the others
    pr = pair_rules(cause, kind, fm, taken, read)
    kept = lambda: {"rules": pr["line"], "fit": "%d of %d pairs fit it%s" % (len(fm["fit"]), fm["pairs"], (": " + ", ".join(fm["fit"])) if fm["fit"] else "")} if pr else {}
    if fm["strays"]:
        w = fm["strays"][0][2]["within"]
        raise Refusal("check-failed", core.line("%d of %d pairs name an id that is not one of the pack's %s: %s" % (len(fm["strays"]), fm["pairs"], core.word(w["field"], 40),
                      ", ".join("%s (%s)" % (p, x) for p, x, _ in fm["strays"])), 8000),
                      core.line(w["fix"], 2000) if isinstance(w.get("fix"), str) else "name each pair by ids from the pack's %s, then og check again" % core.word(w["field"], 40), **kept())
    if fm["misses"]:
        xf = fm["misses"][0][3]
        said = xf.get("fact") if isinstance(xf.get("fact"), str) else "is no permitted claim form"
        raise Refusal("check-failed", core.line("%d of %d pairs are no claim form; each %s: %s" % (len(fm["misses"]), fm["pairs"], said,
                      ", ".join("%s (%s to %s)" % (p, a, b) for p, a, b, _ in fm["misses"])), 8000),
                      core.line(xf["fix"], 2000) if isinstance(xf.get("fix"), str) else "give each pair a subject and an object of one permitted claim form (og schema %s), then og check again" % core.word(kind, 40), **kept())
    if fm["twice"]:
        # the certificate refuses a pair given twice (bad-request): named here, each counted once
        raise Refusal("check-failed", core.line("%d pair(s) given twice, each counted once: %s" % (len(fm["twice"]),
                      ", ".join("%s (%s to %s, first at %s)" % (p, a or "?", b or "?", f) for p, a, b, f in fm["twice"])), 8000),
                      "give each pair once, with every span that states it, then og check again", **kept())
    # THE HUNT'S STEPS (x-steps): one complete evidence mode, each id's namespace, the last step at the row's disease
    sm = step_misses(schema, env["answer"], ask.get("payload") if isinstance(ask.get("payload"), dict) else {})
    if sm["misses"]:
        xs = next((p["x-steps"] for _, p in js_entries(schema.get("properties") or {}) if isinstance(p, dict) and isinstance(p.get("x-steps"), dict)), {})
        raise Refusal("check-failed", core.line("%d problem(s) in the steps: %s" % (len(sm["misses"]), "; ".join(sm["misses"])), 8000),
                      core.line(xs["fix"], 2000) if isinstance(xs.get("fix"), str) else "give every step one complete evidence mode, then og check again")
    # NOTHING IS ASSERTED WITHOUT ITS WORDS (spans.mjs recordWhy, the flat answer): a field marked x-spans that is absent or
    # empty refuses, unless the answer names a value of its x-spans.unless (a "not stated" has nothing to quote).
    props = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
    for k, ps in js_entries(props):
        xs = ps.get("x-spans") if isinstance(ps, dict) else None
        if not isinstance(xs, dict): continue
        unless = xs.get("unless") if isinstance(xs.get("unless"), dict) else {}
        nothing = any(isinstance(vals, list) and isinstance(env["answer"].get(f), str) and env["answer"][f] in vals for f, vals in unless.items())
        got = env["answer"].get(k)
        if (got is None or got == []) and not nothing:
            raise Refusal("check-failed", "answer.%s: no evidence span, and the answer does not say the source is silent" % core.word(k, 40), FIX_NO_SPAN)
    # AN ANSWER THAT QUOTES NOTHING STILL RESTS ON THE PASSAGE: a task that pins one has it fetched by its sha256 and verified on
    # every answer, so an empty read ("nothing stated") passes only on a passage that can be read, never on one nobody could open
    spans = spans_of(env["answer"]); source = _source(check, pack)
    for p, s in spans:
        if source is None: raise Refusal("check-failed", "%s quotes a source and the task pins none" % p, FIX_RETAKE)
        a, e = s["start"], s["end"]
        if a < 0 or e <= a or e > len(source):
            raise Refusal("check-failed", "%s: offsets %s..%s are outside the source (%d bytes)" % (p, js_number(a), js_number(e), len(source)), FIX_SPAN_OUTSIDE)
        if source[int(a):int(e)] != _SURROGATE.sub("\ufffd", s["quote"]).encode("utf-8"):
            # the source's own bytes there, said (a reader counted offsets by hand, often one off on a leading space): data, quoted
            q = _SURROGATE.sub("\ufffd", s["quote"]).encode("utf-8"); at = source.find(q) if q else -1
            # and where the quote does stand, its first place (offsets of a reader's own quote were counted by hand too)
            there = "; your quote is at %d..%d" % (at, at + len(q)) if at >= 0 else ""
            raise Refusal("check-failed", "%s: the quote is not the source's bytes at %s..%s, which are %s%s" % (p, js_number(a), js_number(e),
                          js_quote(core.clean(source[int(a):int(e)].decode("utf-8", "replace"), 600)), there), FIX_QUOTE_MISMATCH)
    return {"verdict": "pass", "fingerprint": "og-check.v1:" + core.sha256(file_bytes), "spans": len(spans), **({"steps": sm} if sm["mode"] else {}), **({"pairs": pr} if pr else {}),
            **({"passage": {"sha256": core.sha256(source), "bytes": len(source)}} if source is not None and not spans else {})}
