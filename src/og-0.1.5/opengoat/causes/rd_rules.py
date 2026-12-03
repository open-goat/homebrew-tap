# THE RARE-DISEASE RULES, as data and pure checks (moved word for word from tools/rare.sh of open-goat/rare-diseases, the
# one home of these rules for a contributor; the desk checks every answer again and is the one that decides). A UNIT is a
# short passage of an open-access paper; the answer is ONE JSON document of the unit kind's schema. The desk takes no
# free text: every field is an id, a choice from a fixed list, a number, or a span (UTF-8 byte offsets into the passage,
# with the exact words there). Everything the desk returns is DATA: printed cleaned, saved as bytes, never run.
import hashlib, json, os, re, sys, unicodedata
from ..core import clean, word, line, BAD
ROOT = None   # a clone of open-goat/rare-diseases, when the contributor has one: its pinned id tables are read from it
PINS = None   # the desk's pins file as og next saved it
FIXED = "Unproven research leads, for researchers. Not medical advice. Nothing here establishes that any drug is safe or effective for any disease listed. Do not use this to start, stop or change anyone's treatment; talk to a doctor."
# The answer schemas, copied as data from the desk (the answer field of schemas/unit.<kind>.json in this repository;
# tools/test_rare.sh holds the two equal); the desk checks every answer again and is the one that decides.
SCHEMAS = json.loads(r'''{"extract":{"type":"object","required":["claims"],"properties":{"claims":{"type":"array","maxItems":12,"items":{"type":"object","required":["subject","relation","object","effect","organism","study","spans"],"properties":{"subject":{"type":"string","pattern":"^[A-Za-z][A-Za-z0-9]*[:_][A-Za-z0-9_.-]{1,40}$","x-link":["CHEMBL","DRUGCENTRAL","UNII","RXCUI","HGNC","UNIPROT","ENSEMBL"]},"relation":{"type":"string","enum":["inhibits","activates","binds","modulates","treats","associated_with","causes"]},"object":{"type":"string","pattern":"^[A-Za-z][A-Za-z0-9]*[:_][A-Za-z0-9_.-]{1,40}$","x-link":["HGNC","UNIPROT","ENSEMBL","REACTOME","GO","MONDO","ORPHA","HP"]},"effect":{"type":"string","enum":["positive","negative","null","unclear"],"description":"positive: the passage supports the relation; negative: it reports the opposite; null: no significant effect; unclear"},"organism":{"type":"string","enum":["human","mouse","rat","zebrafish","fly","worm","yeast","cell_line","in_silico","other"]},"study":{"type":"string","enum":["rct","cohort","case_control","case_series","case_report","animal","in_vitro","in_silico","review","other"]},"n_subjects":{"type":"integer","minimum":0,"maximum":10000000},"study_id":{"type":"string","maxLength":60,"pattern":"^(?:NCT[0-9]{8}|(?![Nn][Cc][Tt][ _-]?[0-9])[A-Za-z0-9][A-Za-z0-9'&()-]*(?: [A-Za-z0-9'&()-]+){0,7})$"},"potency":{"type":"object","x-unit":"concentration","x-tol":0.05,"description":"an IC50 / EC50 / Kd as reported; never a dose"},"note":{"type":"string","maxLength":400,"x-free":true,"description":"one short finding in plain words; held only inside the agreement engine, never shown raw or streamed"},"spans":{"type":"array","minItems":1,"maxItems":4,"items":{"type":"object","required":["start","end","quote"],"properties":{"start":{"type":"integer","minimum":0,"description":"UTF-8 byte offset relative to the passage pinned by passage_sha256"},"end":{"type":"integer","minimum":1},"quote":{"type":"string","maxLength":400,"description":"the exact source bytes between start and end"}}},"x-spans":true}}},"x-key":["subject","object"]}}},"link":{"type":"object","required":["id"],"properties":{"id":{"type":"string","pattern":"^[A-Za-z][A-Za-z0-9]*[:_][A-Za-z0-9_.-]{1,40}$","x-link":["MONDO","ORPHA","HP","CHEMBL","DRUGCENTRAL","UNII","RXCUI","HGNC","UNIPROT","ENSEMBL","REACTOME","GO"]}}},"review":{"type":"object","required":["verdicts"],"properties":{"verdicts":{"type":"array","minItems":1,"maxItems":64,"items":{"type":"object","required":["slot","choice"],"properties":{"slot":{"type":"string","pattern":"^claims\\[[A-Za-z][A-Za-z0-9]*[:_][A-Za-z0-9_.-]{1,40}\\|[A-Za-z][A-Za-z0-9]*[:_][A-Za-z0-9_.-]{1,40}\\]\\.(present|relation|effect|organism|study|n_subjects|study_id|potency)$","description":"one field of the unit, in the agreement engine slot form: claims[<subject>|<object>].<field>"},"choice":{"type":"string","enum":["a","b","none"]},"spans":{"type":"array","maxItems":4,"items":{"type":"object","required":["start","end","quote"],"properties":{"start":{"type":"integer","minimum":0,"description":"UTF-8 byte offset relative to the passage pinned by passage_sha256"},"end":{"type":"integer","minimum":1},"quote":{"type":"string","maxLength":400,"description":"the exact source bytes between start and end"}}}}}}}}},"hypothesize":{"type":"object","required":["drug","chain"],"properties":{"drug":{"type":"string","pattern":"^[A-Za-z][A-Za-z0-9]*[:_][A-Za-z0-9_.-]{1,40}$","x-link":["CHEMBL","DRUGCENTRAL","UNII","RXCUI"]},"chain":{"type":"array","minItems":1,"maxItems":4,"items":{"type":"object","required":["from","rel","to","evidence"],"properties":{"from":{"type":"string","pattern":"^[A-Za-z][A-Za-z0-9]*[:_][A-Za-z0-9_.-]{1,40}$","x-link":["CHEMBL","DRUGCENTRAL","UNII","RXCUI","HGNC","UNIPROT","ENSEMBL","REACTOME","GO"]},"rel":{"type":"string","enum":["inhibits","activates","binds","modulates","treats","associated_with","causes"]},"to":{"type":"string","pattern":"^[A-Za-z][A-Za-z0-9]*[:_][A-Za-z0-9_.-]{1,40}$","x-link":["HGNC","UNIPROT","ENSEMBL","REACTOME","GO","MONDO","ORPHA","HP"]},"evidence":{"type":"array","minItems":1,"maxItems":8,"items":{"type":"string","pattern":"^E-[0-9a-f]{8,16}$"}}}}}}}}''')
UNITS = {"mass": ["mg", "g", "kg", "ug", "mcg"], "volume": ["mL", "L", "uL"], "time": ["h", "min", "d", "wk"], "concentration": ["uM", "nM", "mM", "M", "pM"]}
# One strict form per id prefix, and the prefixes a LINK unit's `expect` takes (the desk's RX_ID and RX_EXPECT).
IDS = {"CHEMBL": r"CHEMBL[0-9]{1,9}", "DRUGCENTRAL": r"[0-9]{1,6}", "UNII": r"[A-Z0-9]{10}", "RXCUI": r"[0-9]{1,8}", "HGNC": r"[0-9]{1,6}",
       "UNIPROT": r"(?:[OPQ][0-9][A-Z0-9]{3}[0-9]|[A-NR-Z][0-9](?:[A-Z][A-Z0-9]{2}[0-9]){1,2})", "ENSEMBL": r"ENS[GTP][0-9]{11}", "REACTOME": r"R-HSA-[0-9]{1,8}",
       "GO": r"[0-9]{7}", "MONDO": r"[0-9]{7}", "ORPHA": r"[0-9]{1,7}", "HP": r"[0-9]{7}"}
EXPECT = {"disease": ["MONDO", "ORPHA"], "drug": ["CHEMBL", "UNII", "RXCUI"], "target": ["UNIPROT"], "pathway": [], "phenotype": []}
ANSWER_BYTES, DEPTH = 32768, 8
TABLE_BYTES = 64 * 1024 * 1024
MENTIONS_MAX, MENTION_IDS = 512, 64  # the desk's RX_MENTIONS and RX_MENTION_IDS
# The kind each id prefix names (the fleet's kindOfId): an id counts only under a mention of its own kind.
KIND_OF = {"CHEMBL": "drug", "UNII": "drug", "RXCUI": "drug", "DRUGCENTRAL": "drug", "UNIPROT": "target", "HGNC": "target", "ENSEMBL": "target",
           "MONDO": "disease", "ORPHA": "disease", "HP": "phenotype", "REACTOME": "pathway", "GO": "pathway"}
def isid(v):
    m = re.fullmatch(r"([A-Z]+):(.+)", v, re.S | re.A) if isinstance(v, str) else None
    return bool(m) and m.group(1) in IDS and re.fullmatch(IDS[m.group(1)], m.group(2), re.A) is not None
class No(Exception): pass
def no(m): raise No(m)
def pat(p): return re.compile(p[:-1] + r"\Z" if p.endswith("$") else p)
def shaped(s, v, p, cx, d):
    if d > DEPTH: no("%s nests deeper than %d" % (p, DEPTH))
    t = s.get("type")
    if t == "object":
        if not isinstance(v, dict): no(p + " must be an object")
        if s.get("x-unit"):
            us = UNITS.get(s["x-unit"], [])
            if len(v) != 2 or not isnum(v.get("value")) or v.get("unit") not in us: no("%s must be {value, unit}, unit one of %s" % (p, ", ".join(us)))
            return v
        props = s.get("properties", {})
        for k in v:
            if k not in props: no("%s.%s is not a field" % (p, k if re.fullmatch(r"[A-Za-z0-9_]{1,40}", k) else "<a key>"))
        for k in s.get("required", []):
            if k not in v: no("%s.%s is missing" % (p, k))
        span = "quote" in props and "start" in props; out = {}
        for k, f in props.items():
            if k not in v: continue
            if span and k == "quote":
                if not isinstance(v[k], str) or len(v[k]) > f.get("maxLength", 400): no("%s.quote must be a string of at most %d" % (p, f.get("maxLength", 400)))
                continue
            if f.get("x-free"): no("%s.%s is free text: the desk takes none" % (p, k))
            out[k] = shaped(f, v[k], p + "." + k, cx, d + 1)
        if span:
            if not out["end"] > out["start"]: no(p + ": end must be after start")
            b = cx["bytes"]
            if b is None or out["end"] > len(b): no(p + " is outside the unit's passage")
            if v["quote"].encode("utf-8") != b[out["start"]:out["end"]]: no(p + ".quote is not the passage's bytes at start..end (og rd span finds them)")
        return out
    if t == "array":
        if not isinstance(v, list): no(p + " must be an array")
        if not s.get("minItems", 0) <= len(v) <= s.get("maxItems", 0): no("%s takes %d to %d items" % (p, s.get("minItems", 0), s.get("maxItems", 0)))
        return [shaped(s["items"], x, "%s[%d]" % (p, i), cx, d + 1) for i, x in enumerate(v)]
    if t in ("integer", "number"):
        if not isnum(v) or (t == "integer" and not (abs(v) <= 2**53 - 1 and float(v).is_integer())): no("%s must be %s" % (p, "a whole number" if t == "integer" else "a number"))
        if ("minimum" in s and v < s["minimum"]) or ("maximum" in s and v > s["maximum"]): no(p + " is out of range")
        return v
    if t == "string":
        if not isinstance(v, str) or ("maxLength" in s and len(v) > s["maxLength"]): no("%s must be a string%s" % (p, " of at most %d" % s["maxLength"] if "maxLength" in s else ""))
        if "enum" in s and v not in s["enum"]: no("%s must be one of %s" % (p, ", ".join(s["enum"])))
        if "pattern" in s and not pat(s["pattern"]).search(v): no("%s must match %s" % (p, s["pattern"]))
        if "x-link" in s:
            m = re.fullmatch(r"([A-Z]+):(.+)", v, re.S | re.A)
            if not m or m.group(1) not in s["x-link"] or m.group(1) not in IDS or not re.fullmatch(IDS[m.group(1)], m.group(2), re.A):
                no("%s takes an id PREFIX:local of %s, each local part in its own strict form" % (p, ", ".join(s["x-link"])))
        if "enum" not in s and "pattern" not in s: no(p + " is free text: the desk takes none")
        return v
    no(p + " is of a type the desk does not take")
# THE PINNED ID TABLES, read as data: one JSON object a line, only its "id" string taken. Returns (ids, why): why is None
# only when the whole table was read, every non-blank line was a row whose id is an id of that prefix, and the bytes
# match the table's pin in data/pins.json (sha256); otherwise the ids prove no absence and the id is deferred to the desk.
def table_ids(pre):
    if not ROOT: return set(), "is not here (og has no rare-diseases clone to read it from)"
    f = os.path.join(ROOT, "data", "release.%s.jsonl" % pre); ids = set()
    if not re.fullmatch(r"[A-Z]{2,12}", pre) or not os.path.isfile(f): return ids, "is missing"
    try:
        if os.path.getsize(f) > TABLE_BYTES: return ids, "is larger than %d MB and was not read" % (TABLE_BYTES // (1024 * 1024))
        with open(f, "rb") as h: data = h.read(TABLE_BYTES + 1)
    except OSError: return ids, "could not be read"
    if len(data) > TABLE_BYTES: return set(), "is larger than %d MB and was not read" % (TABLE_BYTES // (1024 * 1024))
    for l in data.split(b"\n"):
        if not l.strip(): continue
        try: x = json.loads(l)
        except ValueError: return set(), "has a line that is not an id row"
        if not isinstance(x, dict): return set(), "has a line that is not an id row"
        if not (isinstance(x.get("id"), str) and pre in IDS and re.fullmatch(pre + ":" + IDS[pre], x["id"])): return set(), "has a row whose id is not a %s id" % pre
        ids.add(x["id"])
    try: pin = [r for r in json.load(open(os.path.join(ROOT, "data", "pins.json"), encoding="utf-8"))["releases"] if isinstance(r, dict) and r.get("ontology") == pre]
    except Exception: return set(), "has no readable pin (data/pins.json)"
    if len(pin) != 1 or pin[0].get("file") != "release.%s.jsonl" % pre or not isinstance(pin[0].get("sha256"), str): return set(), "has no pin in data/pins.json"
    if hashlib.sha256(data).hexdigest() != pin[0]["sha256"]: return set(), "does not match its pin in data/pins.json (git pull)"
    return ids, None
# THE DESK'S PINS against the clone's (data/pins.json releases[].{ontology, version, sha256}; the desk's status.json
# pins[].{ontology, version, sha256}, saved by next as .pnp/raredx/.pins.json). A version names its source artifacts
# ("assay-<a>+<b>+..."): a side whose artifacts are a strict subset of the other's is the older one.
def artifacts(v): return set(v.split("-", 1)[1].split("+")) if isinstance(v, str) and "-" in v else None
def pins_side():
    try:
        mine = {r["ontology"]: r for r in json.load(open(os.path.join(ROOT, "data", "pins.json"), encoding="utf-8"))["releases"]}
        desk = {r["ontology"]: r for r in json.load(open(PINS, encoding="utf-8"))["pins"]}
    except Exception: return set(), set(), set()
    ahead, behind, other = set(), set(), set()
    for o, d in desk.items():
        if not isinstance(o, str) or not re.fullmatch(r"[A-Z]{2,12}", o) or not isinstance(d, dict) or o not in mine: continue
        m = mine[o]
        if d.get("sha256") == m.get("sha256"): continue
        a, b = artifacts(m.get("version")), artifacts(d.get("version"))
        (ahead if a and b and b < a else behind if a and b and a < b else other).add(o)
    return ahead, behind, other
def isnum(x): return isinstance(x, (int, float)) and not isinstance(x, bool) and x == x and x not in (float("inf"), float("-inf"))
def check(kind, v, b, g=None):
    try: shaped(SCHEMAS[kind], v, "$", {"bytes": b}, 0)
    except No as e: return str(e)
    if g is None: return None
    # What the unit itself decides (the desk's rxAnswer after the schema): a LINK id's prefix fits what the mention is; a
    # REVIEW verdict names a claim result a or b makes; a chain cites this unit's evidence (or agreed evidence the desk knows).
    if kind == "link" and v["id"].split(":")[0] not in EXPECT.get(g.get("expect"), []):
        return ("a %s takes an id of %s" % (g.get("expect"), ", ".join(EXPECT[g.get("expect")]))) if EXPECT.get(g.get("expect")) else ("a %s takes no answer today: no %s ontology is pinned" % (g.get("expect"), g.get("expect")))
    # A LINK id must be a row of the clone's pinned table for its prefix (data/release.<PREFIX>.jsonl, the tables the desk
    # checks against). Only a table read in full proves an id missing: a missing, oversize or unreadable table is said and
    # the id goes unchecked here (the desk checks it). When the desk's table for that prefix is older than the clone's, the
    # desk may not have the row yet: that cannot be proved from here, so it is said, never refused.
    if kind == "link":
        pre = v["id"].split(":")[0]; ids, why = table_ids(pre)
        if why: print("note: data/release.%s.jsonl %s: %s was not checked here; the desk checks it" % (pre, why, v["id"]), file=sys.stderr)
        elif v["id"] not in ids: return "%s is not in data/release.%s.jsonl" % (v["id"], pre)
        if pre in pins_side()[0]: print("note: the desk's %s table is older than your clone's: %s may still be refused" % (pre, v["id"]), file=sys.stderr)
    # An EXTRACT unit that lists its passage's mentions (the desk's own rule at submit): every id a claim names (already one
    # its field admits, by the schema above) is an id of a listed mention of the id's own kind, and that mention lies inside
    # one of the claim's spans.
    if kind == "extract" and "mentions" in g:
        for i, c in enumerate(v["claims"]):
            for f in ("subject", "object"):
                on = [x for x in g["mentions"] if c[f] in x["ids"]]; k = KIND_OF.get(c[f].split(":")[0])
                if not on: return "claims[%d].%s %s is not one of this passage's listed ids" % (i, f, c[f])  # the desk's words
                at = [x for x in on if x["kind"] == k]
                if not at: return "claims[%d].%s %s is listed only under a %s mention, and a %s takes no %s id" % (i, f, c[f], on[0]["kind"], on[0]["kind"], c[f].split(":")[0])  # the desk's words
                if not any(s["start"] <= x["start"] and x["end"] <= s["end"] for x in at for s in c["spans"]):
                    return "claims[%d].%s %s is listed, but not inside any span this claim cites" % (i, f, c[f])  # the desk's words
    if kind == "review":
        pairs = {"%s|%s" % (c["subject"], c["object"]) for x in ("a", "b") for c in (g.get("results") or {}).get(x, {}).get("claims", [])}
        off = [x["slot"] for x in v["verdicts"] if re.match(r"claims\[(.*)\]\.", x["slot"]).group(1) not in pairs]
        if off: return "%s names a claim neither result makes" % off[0]
    if kind == "hypothesize":
        off = [i for e in v["chain"] for i in e["evidence"] if i not in (g.get("evidence") or [])]
        if off: print("note: %s is not this unit's evidence; the desk takes it only if it is agreed" % off[0], file=sys.stderr)
    return None
def strict(raw):
    """One JSON document, UTF-8, at most ANSWER_BYTES, brackets at most DEPTH deep, no NaN or Infinity, no key twice."""
    if not raw or len(raw) > ANSWER_BYTES: no("the answer is one JSON document of 1 to %d bytes" % ANSWER_BYTES)
    try: t = raw.decode("utf-8")
    except UnicodeDecodeError: no("the answer is not UTF-8 text")
    d = m = 0; q = False; i = 0
    while i < len(t):
        c = t[i]
        if q:
            if c == "\\": i += 1
            elif c == '"': q = False
        elif c == '"': q = True
        elif c in "{[": d += 1; m = max(m, d)
        elif c in "}]": d -= 1
        i += 1
    if m > DEPTH: no("the answer nests deeper than %d" % DEPTH)
    def pairs(kv):
        o = {}
        for k, x in kv:
            if k in o: no("the key %s is there twice" % (k if re.fullmatch(r"[A-Za-z0-9_]{1,40}", k) else "<a key>"))
            o[k] = x
        return o
    def const(c): no("the answer is not strict JSON (%s)" % c)
    try: return json.loads(t, object_pairs_hook=pairs, parse_constant=const)
    except No: raise
    except ValueError as e: no("the answer is not strict JSON (%s)" % word(e, 120))
HOW = {
  "link": ["the id of the thing the MENTION names, in the ontology its kind uses: one JSON object",
           '{"id": "<PREFIX>:<id>"}   PREFIX for a disease MONDO or ORPHA; a drug CHEMBL, UNII or RXCUI; a gene or protein UNIPROT',
           "                          (only the ontologies the desk checks today; a pathway or phenotype takes no answer yet)",
           "Name only what the mention itself names, read in its passage. Not sure which id? og handback <task> other"],
  "extract": ["every claim the PASSAGE ITSELF makes, each with the exact words that support it (at most 12; none: {\"claims\": []})",
              '{"claims": [{"subject": "<id>", "relation": "inhibits|activates|binds|modulates|treats|associated_with|causes",',
              '  "object": "<id>", "effect": "positive|negative|null|unclear", "organism": "human|mouse|rat|zebrafish|fly|worm|yeast|cell_line|in_silico|other",',
              '  "study": "rct|cohort|case_control|case_series|case_report|animal|in_vitro|in_silico|review|other",',
              '  "n_subjects": <a whole number, or leave it out>, "potency": <{"value": <n>, "unit": "uM|nM|mM|M|pM"}, an IC50, EC50 or Kd as reported, or leave it out>,',
              '  "spans": [{"start": <byte>, "end": <byte>, "quote": "<the exact words>"}]}]}   (1 to 4 spans a claim)',
              "subject: a drug or gene id (CHEMBL, DRUGCENTRAL, UNII, RXCUI, HGNC, UNIPROT, ENSEMBL); object: a gene, pathway, disease or",
              "phenotype id (HGNC, UNIPROT, ENSEMBL, REACTOME, GO, MONDO, ORPHA, HP). effect positive: the passage supports the relation;",
              "negative: it reports the opposite; null: no significant effect. No doses, ever, even when the passage gives one."],
  "review": ["for each field you judge, which result (A or B) the PASSAGE supports, or none, with the exact words",
             '{"verdicts": [{"slot": "claims[<subject>|<object>].<present|relation|effect|organism|study|n_subjects|potency>",',
             '  "choice": "a|b|none", "spans": [{"start": <byte>, "end": <byte>, "quote": "<the exact words>"}]}]}   (1 to 64 verdicts)'],
}
def shape_why(d):
    if not isinstance(d, dict) or not isinstance(d.get("gap"), dict) or not isinstance(d.get("lease"), dict): return "no unit and lease"
    g, l = d["gap"], d["lease"]
    if not isinstance(g.get("id"), str) or not re.fullmatch(r"U-[0-9a-f]{16}", g["id"]): return "the unit id"
    if g.get("kind") not in SCHEMAS: return "a unit kind this og does not know (og upgrade)"
    if not isinstance(l.get("id"), str) or not re.fullmatch(r"[A-Za-z0-9-]{1,64}", l["id"]): return "the lease id"
    if g["kind"] == "hypothesize":
        ev = g.get("evidence")
        if not isinstance(ev, list) or not all(isinstance(x, str) and re.fullmatch(r"E-[0-9a-f]{8,16}", x) for x in ev): return "the evidence ids"
        return None
    txt, h, p = g.get("text"), g.get("passage_sha256"), g.get("passage")
    if not isinstance(txt, str) or not txt: return "no passage"
    if not isinstance(h, str) or not re.fullmatch(r"[0-9a-f]{64}", h) or hashlib.sha256(txt.encode("utf-8")).hexdigest() != h: return "the passage is not the text its sha256 names"
    if any(c != "\n" and unicodedata.category(c) in BAD for c in txt): return "the passage holds a control or format character"
    b = txt.encode("utf-8")
    if not isinstance(p, dict) or type(p.get("start")) is not int or type(p.get("end")) is not int or p["end"] - p["start"] != len(b): return "the passage is not the length of its byte range"
    if g["kind"] == "link":
        m = g.get("mention")
        if not isinstance(m, dict) or type(m.get("start")) is not int or type(m.get("end")) is not int or not 0 <= m["start"] < m["end"] <= len(b): return "the mention is not inside the passage"
        if g.get("expect") not in ("disease", "drug", "target", "pathway", "phenotype"): return "what the mention is"
    if g["kind"] == "extract" and "mentions" in g:
        ms = g["mentions"]
        if not isinstance(ms, list) or len(ms) > MENTIONS_MAX or not all(isinstance(x, dict) and type(x.get("start")) is int and type(x.get("end")) is int
               and 0 <= x["start"] < x["end"] <= len(b) and x.get("kind") in EXPECT and isinstance(x.get("ids"), list) and 1 <= len(x["ids"]) <= MENTION_IDS
               and all(isid(i) for i in x["ids"]) for x in ms): return "the mentions"
    if g["kind"] == "review":
        r = g.get("results")
        if not isinstance(r, dict): return "the results under review"
        for x in ("a", "b"):
            why = check("extract", r.get(x), b)
            if why: return "result %s: %s" % (x, why)
    return None
