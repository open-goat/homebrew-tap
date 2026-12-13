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
    """og MAKES the hand-in (coordinator ORDER 20:39:31Z; harden2 17:40Z: every salt on rd was a model's idea of random, which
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
    h = m.group(1)
    try: b = core.api("GET", "/blob/" + h, raw=True)
    except Refusal: b = None
    if not isinstance(b, bytes) or core.sha256(b) != h:
        raise Refusal("check-failed", "the pinned source %s... could not be read by its sha256" % h[:12], FIX_RETAKE)
    return b


def run(cause, check, pack, file_bytes):
    """The built-in check: {verdict: "pass", fingerprint} or Refusal check-failed (exit 1) with the rule's fact and fix."""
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
    spans = spans_of(env["answer"]); source = _source(check, pack) if spans else None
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
    return {"verdict": "pass", "fingerprint": "og-check.v1:" + core.sha256(file_bytes), "spans": len(spans)}
