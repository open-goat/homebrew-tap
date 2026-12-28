# witness.py: A FINDING'S EXPLICIT RATIONAL WITNESS, og's twin of schema/witness.mjs: the same shape, the same
# rules, the same words. A witness is {variables, values, claims}: a rational "p" or "p/q" per nonempty subset of the variables
# (its key: the subset's names in listed order joined by ","), and linear inequalities claimed over those values. og say checks it
# before it is sent (the door checks it again); og show <finding> --check-witness checks every claim exactly: Python's integers
# are unbounded, every value is a (numerator, denominator) pair of them, and no float is ever made.
import json, math, re

LIMITS = {"variables": 8, "claims": 64, "terms": 128, "digits": 60, "chars": 32768}
# a name is published with a passed finding but never screened (the screen reads the text), so its shape cannot carry a word
NAME = re.compile(r"[a-z][0-9]{0,2}")
OPS = (">=", "<=", ">", "<", "=")
RAT = re.compile(r"(-?)([0-9]+)(?:/([0-9]+))?")

def _norm(n, d):
    if d < 0: n, d = -n, -d
    g = math.gcd(n, d) or 1
    return (n // g, d // g)

def rational(s):
    """'p' or 'p/q' to a reduced (n, d) with d > 0, or a string saying why it is not a rational of a witness."""
    if not isinstance(s, str): return 'a rational is a string "p" or "p/q"'
    m = RAT.fullmatch(s)
    if not m: return '%s is not a rational: write "p" or "p/q", p an integer, q a positive integer' % json.dumps(s[:40])
    if len(m.group(2)) > LIMITS["digits"] or len(m.group(3) or "") > LIMITS["digits"]: return "%s has more than %d digits in a part" % (json.dumps(s[:40]), LIMITS["digits"])
    d = 1 if m.group(3) is None else int(m.group(3))
    if d == 0: return "%s has denominator 0" % json.dumps(s)
    return _norm(int(m.group(1) + m.group(2)), d)

CHUNK = 10 ** 1000  # a decimal chunk of 1000 digits: far under Python 3.11's default int-to-str limit (4300), which is never changed
def int_text(n):
    """An integer in decimal, of any size: written in 1000-digit chunks, so a side of a long failing sum (up to 128 terms of 60-digit
    parts: some 15000 digits) never meets the int-to-str limit, and no global setting is touched."""
    if n < 0: return "-" + int_text(-n)
    if n < CHUNK: return "%d" % n
    parts = []
    while n:
        n, r = divmod(n, CHUNK)
        parts.append(r)
    return "%d" % parts[-1] + "".join("%01000d" % p for p in reversed(parts[:-1]))

def rat_text(r): return int_text(r[0]) if r[1] == 1 else "%s/%s" % (int_text(r[0]), int_text(r[1]))

def subsets(names):
    """Every nonempty subset key of names, in the order of their bit masks (1, 2, 3, ...)."""
    return [",".join(x for i, x in enumerate(names) if m & (1 << i)) for m in range(1, 1 << len(names))]

def canon(w):
    """A witness as og sends it: each subset written in the variables' listed order ("b,a" is "a,b"), so an author may write a
    subset in any order. Anything it cannot read is left as it is, for fault() to name."""
    if not isinstance(w, dict) or not isinstance(w.get("variables"), list) or not all(isinstance(x, str) for x in w["variables"]): return w
    pos = {x: i for i, x in enumerate(w["variables"])}
    def key(k):
        if not isinstance(k, str): return k
        parts = [p.strip() for p in k.split(",")]
        if any(p not in pos for p in parts) or len(set(parts)) != len(parts): return k
        return ",".join(sorted(parts, key=pos.get))
    out = dict(w)
    if isinstance(w.get("values"), dict):
        vals = {}
        for k, v in w["values"].items():
            if key(k) in vals: return w  # two spellings of one subset: fault() names the second as it was written
            vals[key(k)] = v
        out["values"] = vals
    if isinstance(w.get("claims"), list):
        out["claims"] = [{**c, **{s: [{**t, "subset": key(t.get("subset"))} if isinstance(t, dict) else t for t in c[s]] for s in ("lhs", "rhs") if isinstance(c.get(s), list)}}
                         if isinstance(c, dict) else c for c in w["claims"]]
    return out

def fault(w):
    """What is wrong with witness w, as one line naming where, or None."""
    if not isinstance(w, dict): return "witness: must be an object {variables, values, claims}"
    for k in w:
        if k not in ("variables", "values", "claims"): return "witness: has no field %s (only variables, values, claims)" % str(k)[:40]
    size = len(json.dumps(w, separators=(",", ":"), ensure_ascii=False))
    if size > LIMITS["chars"]: return "witness: is %d characters as JSON, over the cap of %d" % (size, LIMITS["chars"])
    v = w.get("variables")
    if not isinstance(v, list) or not v or len(v) > LIMITS["variables"]: return "witness.variables: must list 1 to %d names" % LIMITS["variables"]
    for i, x in enumerate(v):
        if not isinstance(x, str) or not NAME.fullmatch(x): return "witness.variables[%d]: a name is a lowercase letter then up to 2 digits (x0, a)" % i
    if len(set(v)) != len(v): return "witness.variables: a name is listed twice"
    vals = w.get("values")
    if not isinstance(vals, dict): return "witness.values: must be an object, a rational per nonempty subset"
    want = subsets(v); have = set(want)
    for k in vals:
        if k not in have: return 'witness.values: %s is not a nonempty subset of the variables written in their listed order joined by ","' % json.dumps(str(k)[:60])
    for k in want:
        if k not in vals: return "witness.values: subset %s has no value (all %d nonempty subsets are named)" % (json.dumps(k), len(want))
        r = rational(vals[k])
        if isinstance(r, str): return "witness.values[%s]: %s" % (json.dumps(k), r)
    c = w.get("claims")
    if not isinstance(c, list) or not c or len(c) > LIMITS["claims"]: return "witness.claims: must list 1 to %d inequalities" % LIMITS["claims"]
    for i, x in enumerate(c):
        at = "witness.claims[%d]" % i
        if not isinstance(x, dict): return "%s: must be an object {lhs, op, rhs}" % at
        for k in x:
            if k not in ("lhs", "op", "rhs"): return "%s: has no field %s (only lhs, op, rhs)" % (at, str(k)[:40])
        if not isinstance(x.get("op"), str) or x["op"] not in OPS: return "%s.op: must be one of %s" % (at, " ".join(OPS))
        for side in ("lhs", "rhs"):
            s = x.get(side)
            if not isinstance(s, list) or len(s) > LIMITS["terms"]: return "%s.%s: must list 0 to %d terms {coef, subset}" % (at, side, LIMITS["terms"])
            for j, t in enumerate(s):
                tt = "%s.%s[%d]" % (at, side, j)
                if not isinstance(t, dict) or any(k not in ("coef", "subset") for k in t): return "%s: must be {coef, subset}" % tt
                if not isinstance(t.get("subset"), str): return "%s.subset: must be a string, a subset named in values" % tt
                if t["subset"] not in have: return "%s.subset: %s is not a subset named in values" % (tt, json.dumps(t["subset"][:60]))
                r = rational(t.get("coef"))
                if isinstance(r, str): return "%s.coef: %s" % (tt, r)
        if not x["lhs"] and not x["rhs"]: return "%s: both sides are empty" % at
    return None

def _side(terms, vals):
    n, d = 0, 1
    for t in terms:
        c, v = rational(t["coef"]), rational(vals[t["subset"]])
        n, d = _norm(n * c[1] * v[1] + c[0] * v[0] * d, d * c[1] * v[1])
    return (n, d)

def _holds(op, l, r):
    x = l[0] * r[1] - r[0] * l[1]  # the sign of lhs - rhs (both denominators positive)
    return {">=": x >= 0, "<=": x <= 0, ">": x > 0, "<": x < 0, "=": x == 0}[op]

def check(w):
    """THE EXACT CHECK of a well-formed witness (fault None): every claim in order. {pass: True, claims} or {pass: False, claims,
    index, op, lhs, rhs} for the first claim that fails, each side reduced."""
    for i, c in enumerate(w["claims"]):
        l, r = _side(c["lhs"], w["values"]), _side(c["rhs"], w["values"])
        if not _holds(c["op"], l, r): return {"pass": False, "claims": len(w["claims"]), "index": i, "op": c["op"], "lhs": rat_text(l), "rhs": rat_text(r)}
    return {"pass": True, "claims": len(w["claims"])}

def claim_text(c):
    """A claim as one line: 1*a + 1*b >= 1*a,b (subsets in brackets)."""
    side = lambda s: " + ".join("%s*[%s]" % (t["coef"], t["subset"]) for t in s) or "0"
    return "%s %s %s" % (side(c["lhs"]), c["op"], side(c["rhs"]))
