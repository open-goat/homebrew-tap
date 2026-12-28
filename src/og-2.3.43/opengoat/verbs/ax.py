# og quote | answer | ack | mine | why | note | whoami | hook install | hook remove | news: the agent's own surfaces.
# They read through the work loop's own calls and check through its own check;
# none of them takes, gives back or hands in, except og answer, which ends in og check (never og submit).
import difflib, glob, json, os, re, shlex, shutil, sys, time, unicodedata
from .. import core, local, sandbox
from ..core import Refusal, line, word, scrub
from . import work, papercut
from . import trust as trust_verbs


def _ago(at):
    """How long ago a wire time was, short: 40 s, 12 min, 5 h, 3 d ('?' when the door gave none)."""
    if not isinstance(at, int) or isinstance(at, bool): return "?"
    s = max(0, (core.now_ms() - at) // 1000)
    return "%d s" % s if s < 90 else "%d min" % (s // 60) if s < 5400 else "%d h" % (s // 3600) if s < 172800 else "%d d" % (s // 86400)

def _int(v): return isinstance(v, int) and not isinstance(v, bool)


# THE QUOTE (the most error-prone step of a reading was counting byte offsets by hand). A quote is found by its exact
# UTF-8 bytes in the pinned source, as og check and the judge compare them (local.run). The text is NFC-normalized first, and
# curly and straight quotes are folded only to FIND a stretch: the quote og gives back is always the source's own bytes.
QUOTE_USAGE = 'og quote <task> "<exact text>" [--all] | og quote <task> --bytes START:END'
NEAR_MAX, CONTEXT = 3, 30
FOLD = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201a": "'", "\u201b": "'", "\u2032": "'", "\u201c": '"', "\u201d": '"', "\u201e": '"', "\u201f": '"', "\u2033": '"'})

def _pack(c, t):
    """The pack as the hub served it (the judge's copy), else the saved pack; None when this agent never took the task."""
    served = core.load(work.tkey(c, t, work.JUDGE_PACK))
    if isinstance(served, dict): return served
    p = core.load(work.tkey(c, t, "pack.json"))
    return core.plain(p) if isinstance(p, dict) else None

def _source(c, t, pack=None):
    """The pinned source's bytes of a task, read by its sha256 as og check reads them (a task never taken: from its public view)."""
    ck = sandbox.no_sandbox(c)
    if ck is None: raise Refusal("no-source", "%s checks a file in its judge image, and its tasks pin no source passage to quote" % c, "og show %s says what the task asks" % core.sid(t))
    pack = pack or _pack(c, t)
    if pack is None:
        v = core.api("GET", "/c/%s/t/%s.json" % (c, t), cause=c)
        pack = {"task": t, "kind": v.get("kind"), "ask": v.get("ask")}
    src = local._source(ck, pack)
    if src is None: raise Refusal("no-source", "task %s pins no source passage, so there is nothing to quote" % core.sid(t), "og show %s says what the task asks" % core.sid(t))
    return src

def _b(s, i): return len(s[:i].encode("utf-8"))  # a character index of the decoded source as its UTF-8 byte offset

def find_all(src, text):
    """Every {start, end, quote} where the text stands: by its exact bytes (NFC), else with curly and straight quotes folded on
    both sides; the quote is the source's own text there either way."""
    t = unicodedata.normalize("NFC", text); q = local._SURROGATE.sub("\ufffd", t).encode("utf-8")
    hits, i = [], src.find(q)
    while i >= 0 and len(hits) < 200: hits.append({"start": i, "end": i + len(q), "quote": t}); i = src.find(q, i + 1)
    if hits: return hits
    s = src.decode("utf-8", "replace"); fs, ft = s.translate(FOLD), t.translate(FOLD)
    i = fs.find(ft) if ft else -1
    while i >= 0 and len(hits) < 200: hits.append({"start": _b(s, i), "end": _b(s, i + len(ft)), "quote": s[i:i + len(ft)]}); i = fs.find(ft, i + 1)
    return hits

def _lev(a, b):
    """The edit distance of two short strings (insertions, deletions, substitutions)."""
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1): cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]

def near(src, text, k=NEAR_MAX):
    """The source's stretches nearest a quote that is not in it, by edit distance: windows at the places its longest words
    (and its longest common run) stand, each trimmed to the stretch that matches, the best 20 by difflib's ratio ranked by
    edit distance, none overlapping, at most k. Each says where it first differs from the quote."""
    s, n = src.decode("utf-8", "replace"), len(text)
    if not s or not n: return []
    starts, low = set(), s.lower()
    for w in sorted(set(re.findall(r"\w{4,}", text)), key=len, reverse=True)[:5]:
        off, i, seen = text.find(w), s.find(w), 0
        while i >= 0 and seen < 40: starts.add(max(0, i - off)); i = s.find(w, i + 1); seen += 1
    i = low.find(text.lower())
    if i >= 0: starts.add(i)
    m = difflib.SequenceMatcher(None, s, text, autojunk=False).find_longest_match(0, len(s), 0, n)
    if m.size: starts.add(max(0, m.a - m.b))
    scored = []
    for a in starts:  # a window a half longer than the quote, trimmed to the stretch that matches it (a word may be longer there)
        w = s[a:a + n + n // 2 + 2]
        bl = [b for b in difflib.SequenceMatcher(None, w, text, autojunk=False).get_matching_blocks() if b.size]
        if not bl: continue
        lo, hi = a + bl[0].a, a + bl[-1].a + bl[-1].size
        scored.append((difflib.SequenceMatcher(None, s[lo:hi], text, autojunk=False).ratio(), lo, hi))
    ranked = sorted(((_lev(s[a:e][:600], text[:600]), a, e) for r, a, e in sorted(scored, reverse=True)[:20] if r >= 0.5))
    out = []
    for d, a, e in ranked:
        if len(out) >= k: break
        if any(a < x["_e"] and x["_at"] < e for x in out): continue
        w = s[a:e]; j = next((j for j in range(min(len(w), len(text))) if w[j] != text[j]), min(len(w), len(text)))
        out.append({"_at": a, "_e": e, "start": _b(s, a), "end": _b(s, e), "quote": w, "distance": d,
                    "differs_at": len(text[:j].encode("utf-8")), "source_has": "U+%04X" % ord(w[j]) if j < len(w) else "the end", "you_sent": text[j] if j < len(text) else "the end"})
    return [{k_: v for k_, v in x.items() if not k_.startswith("_")} for x in out]

def _data(x, n=600): return local.js_quote(core.clean(x, n))  # source words for a line: quoted, cleaned, data

def locate(out, src, text, label="the quote", every=False):
    """{start, end, quote} of a text that stands exactly once in the source (every: the list of all), else refused
    quote-ambiguous with every place it stands, or quote-missing with the nearest stretches and where they first differ."""
    if not text: raise Refusal("bad-args", "%s is empty" % label, QUOTE_USAGE)
    hits = find_all(src, text)
    if len(hits) == 1 or (every and hits): return hits if every else hits[0]
    s = src.decode("utf-8", "replace")
    if hits:
        for h in hits[:20]:  # 30 bytes of context each side, the source's words: data
            ctx = src[max(0, h["start"] - CONTEXT):h["end"] + CONTEXT].decode("utf-8", "replace")
            out.say("AT", "%d..%d %s" % (h["start"], h["end"], _data(ctx)))
        raise Refusal("quote-ambiguous", "%s stands %d times in the source, so its offsets are not one answer" % (label, len(hits)),
                      "quote more of the words around it, exactly, so it stands once; og quote <task> \"<text>\" --all lists every one", at=[{"start": h["start"], "end": h["end"]} for h in hits[:200]])
    nm = near(src, text)
    for x in nm:
        out.say("NEAR", "%d..%d %s" % (x["start"], x["end"], _data(x["quote"])))
        out.say("", "  ^ differs at byte %d: source has %s, you sent %s" % (x["differs_at"], x["source_has"], _data(x["you_sent"], 8) if len(x["you_sent"]) == 1 else x["you_sent"]))
    more = {"near": [{**x, "quote": core.clean(x["quote"], 600)} for x in nm]} if out.as_json else {}
    raise Refusal("quote-missing", "%s is not in the pinned source, byte for byte or with its quote marks folded%s" % (label, "; the nearest stretches are listed" if nm else "; nothing in it comes close"),
                  "copy the words exactly from the source (a NEAR line above, or og show <task>), then og quote again", **more)

def _byte_quote(out, args, opts):
    bounds = re.fullmatch(r"([0-9]{1,20}):([0-9]{1,20})", opts["bytes"])
    if len(args) != 1 or opts.get("all") or not bounds:
        raise Refusal("bad-args", "give only a task and --bytes START:END with decimal offsets", QUOTE_USAGE)
    start, end = map(int, bounds.groups())
    t = core.task_id(args[0], QUOTE_USAGE, opts); c = core.cause_of(opts)
    src = _source(c, t)
    if not start < end <= len(src):
        raise Refusal("bad-args", "the pinned source has %d bytes" % len(src), "use 0 <= START < END <= %d (END excluded)" % len(src))
    try:
        text = src[start:end].decode("utf-8")
    except UnicodeDecodeError:
        raise Refusal("bad-args", "the range does not contain whole UTF-8 characters", "move both offsets to UTF-8 character boundaries")
    # Never give a cleaned or shortened string as the bytes at these offsets.
    if core.clean(text) != text:
        raise Refusal("bad-args", "the range contains hidden characters or exceeds the display limit", "choose a smaller printable span")
    out.say("QUOTE", "%d..%d %s" % (start, end, local.js_quote(text)))
    return {"cause": c, "task": t, "start": start, "end": end, "quote": text}

def quote(out, args, opts):
    if "bytes" in opts: return _byte_quote(out, args, opts)
    if len(args) != 2: raise Refusal("bad-args", "og quote needs a task and one exact text, in quotes", QUOTE_USAGE)
    t = core.task_id(args[0], QUOTE_USAGE, opts); c = core.cause_of(opts)
    pk = _pack(c, t); ck = sandbox.no_sandbox(c) or {}
    sch = (ck.get("answers") if isinstance(ck.get("answers"), dict) else {}).get(pk.get("kind")) if isinstance(pk, dict) and isinstance(pk.get("kind"), str) else None
    # THE QUOTE LIMITS: a kind with no quote field says so before any source is read
    if isinstance(sch, dict) and not local.quote_limits(sch): raise Refusal("no-source", local.quote_line(sch, pk["kind"], ""), "og show %s says what the task asks" % core.sid(t))
    got = locate(out, _source(c, t), args[1], every=bool(opts.get("all")))
    for sp in got if isinstance(got, list) else [got]:
        out.say("QUOTE", "%d..%d %s" % (sp["start"], sp["end"], _data(sp["quote"], 10 ** 6)))  # whole: a clipped quote hid its length
        if isinstance(sch, dict): out.say("LIMIT", local.quote_line(sch, pk["kind"], sp["quote"]))
    if isinstance(got, list): return {"cause": c, "task": t, "matches": got}
    return {"cause": c, "task": t, **got}


# THE ANSWER FROM FLAGS OR A BLOB: each flag is a field of the kind's answer schema (the schema og check and the judge read,
# so every hub and kind gets its flags); --from takes the answer as one JSON object. Each --quote, and each span given by its text
# alone ({"quote": "..."}), is located as og quote locates it; a span that names its offsets is checked, never rewritten. Then
# og check runs on the file, in the same call (--no-check: not).
ANSWER_USAGE = 'og answer <task> [--<field> <value> ...] [--quote "<exact text>" ...] [--from <file|->] [--no-check]   (og answer <task> --fields lists them)'

class AnyFlag(dict):
    """og answer's flags are the fields of the task's kind, known only once the task is named: every --<word> takes a value
    here, and the verb refuses one the schema lacks with the schema's field list."""
    def __contains__(self, k): return isinstance(k, str) and k.startswith("--") and len(k) > 2
    def __getitem__(self, k): return k not in ("--fields", "--no-check")

def _span_fields(props):
    """The fields that are lists of evidence spans {start, end, quote} (answer_rules reads them the same way)."""
    out = []
    for f, p in local.js_entries(props):
        it = p.get("items") if isinstance(p, dict) and isinstance(p.get("items"), dict) else {}
        if isinstance(it.get("properties"), dict) and {"start", "end", "quote"} <= set(it["properties"]): out.append(f)
    return out

def field_list(schema):
    """Every field of an answer schema as og answer takes it: --name and its values or its kind, required ones marked."""
    props = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
    req, spans, parts = set(x for x in schema.get("required") or [] if isinstance(x, str)), _span_fields(props), []
    for f, p in local.js_entries(props):
        p = p if isinstance(p, dict) else {}
        ty = p.get("type") if isinstance(p.get("type"), str) else "value"
        what = ('--quote "<exact text>", once a span' if f in spans else "|".join(word(v, 40) for v in p["enum"]) if isinstance(p.get("enum"), list)
                else "a whole number" if ty == "integer" else "text" if ty == "string" else "JSON (%s)" % ty)
        parts.append("--%s (%s%s)" % (word(f, 40).replace("_", "-"), what, ", required" if f in req else ""))
    return "; ".join(parts)

def _repeated(flag, last):
    """Every value given to a repeated flag, in order: the dispatcher keeps the last one; the command line has them all."""
    vals = [sys.argv[i + 1] for i, a in enumerate(sys.argv[:-1]) if a == flag]
    return vals if vals and vals[-1] == last else [last]

def _resolve(x, loc):
    """A JSON value with every {quote} that names no offsets given its offsets ({start, end, quote}), as og quote finds them."""
    if isinstance(x, list): return [_resolve(v, loc) for v in x]
    if isinstance(x, dict):
        if isinstance(x.get("quote"), str) and "start" not in x and "end" not in x: return {**{k: v for k, v in x.items() if k != "quote"}, **loc(x["quote"])}
        return {k: _resolve(v, loc) for k, v in x.items()}
    return x

def _value(f, p, v, loc):
    ts = p.get("type") if isinstance(p.get("type"), list) else [p.get("type")]
    flag = "--" + f.replace("_", "-")
    if "integer" in ts and re.fullmatch(r"-?[0-9]{1,15}", v): return int(v)
    if "number" in ts and re.fullmatch(r"-?[0-9]{1,15}(\.[0-9]{1,15})?", v): return float(v)
    if "boolean" in ts and v in ("true", "false"): return v == "true"
    if "string" in ts: return v
    if "object" in ts or "array" in ts:
        try: return _resolve(json.loads(v), loc)
        except ValueError: raise Refusal("bad-args", "%s takes JSON (an %s)" % (flag, "object" if "object" in ts else "array"), "%s '<json>'; a span inside it may name only its quote: {\"quote\": \"<exact text>\"}" % flag)
    raise Refusal("bad-args", "%s takes %s" % (flag, " or ".join(word(x, 12) for x in ts if x)), "og answer <task> --fields lists every field with its kind")

def answer(out, args, opts):
    if len(args) != 1: raise Refusal("bad-args", "og answer needs one task, then the answer's fields as flags", ANSWER_USAGE)
    t = core.task_id(args[0], ANSWER_USAGE, opts); c = core.cause_of(opts)
    ck = sandbox.no_sandbox(c)
    if ck is None: raise Refusal("not-an-answer-hub", "%s checks a file in its judge image, not a JSON answer" % c, "write the file og take named, then og check %s" % core.sid(t))
    pack = _pack(c, t)
    if pack is None: raise Refusal("no-pack", "og holds no pack for %s here: og answer writes the answer of a task this agent holds" % core.sid(t), "og take %s" % core.sid(t))
    kind = pack.get("kind"); schema = (ck.get("answers") if isinstance(ck.get("answers"), dict) else {}).get(kind) if isinstance(kind, str) else None
    if not isinstance(schema, dict): raise Refusal("door-garbled", "the hub file of %s names no answer schema for the kind %s" % (c, word(kind, 40)), "run the same command later, and report it if it repeats")
    fl = field_list(schema)
    if opts.get("fields"):
        out.say("FIELDS", "%s: %s" % (word(kind, 40), fl))
        return {"cause": c, "task": t, "kind": kind, "fields": fl}
    props = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
    names = {f.replace("-", "_"): f for f in props}
    given = {k: v for k, v in opts.items() if k not in ("cause", "quote", "from", "no_check")}
    blob = _blob(opts["from"]) if opts.get("from") is not None else {}
    if not given and not blob and opts.get("quote") is None: raise Refusal("bad-args", "og answer needs the answer's fields, as flags or --from <file>", "the %s fields: %s" % (word(kind, 40), fl))
    unknown = [k for k in given if k not in names] + [k for k in blob if k not in props]
    twice = [k for k in given if names.get(k) in blob]
    if twice: raise Refusal("bad-args", "%s given twice: as a flag and in --from" % ", ".join("--" + word(k, 40).replace("_", "-") for k in twice), "give each field one way")
    if unknown: raise Refusal("unknown-field", "the %s answer has no field %s" % (word(kind, 40), ", ".join("--" + word(k, 40).replace("_", "-") for k in unknown)), "its fields: " + fl)
    src = []
    def loc(text, label="the quote"):
        if not src: src.append(_source(c, t, pack))
        return locate(out, src[0], text, label)
    ans = {k: _resolve(v, loc) for k, v in blob.items()}
    ans.update({names[k]: _value(names[k], props[names[k]] if isinstance(props[names[k]], dict) else {}, v, loc) for k, v in given.items()})
    if opts.get("quote") is not None:
        sf = _span_fields(props)
        if not sf: raise Refusal("unknown-field", "the %s answer has no evidence span field, so --quote has nowhere to go" % word(kind, 40), "its fields: " + fl)
        if sf[0] in ans: raise Refusal("bad-args", "the spans are given twice: as --quote and as --%s" % sf[0].replace("_", "-"), "give them one way: --quote \"<exact text>\" once a span")
        qs = _repeated("--quote", opts["quote"])
        ans[sf[0]] = [loc(q, "--quote %d of %d" % (i + 1, len(qs)) if len(qs) > 1 else "the --quote") for i, q in enumerate(qs)]
    bad = local.fails(schema, ans, "answer")
    if bad: raise Refusal("bad-answer", "the answer does not fit the %s answer schema: %s; nothing was written" % (word(kind, 40), line(bad, 400)), "its fields: " + fl)
    for pth, sp in local.spans_of(ans):  # a span that named its offsets: checked here, never rewritten (og check checks it again)
        if not src: src.append(_source(c, t, pack))
        b = src[0]
        a, e = sp["start"], sp["end"]
        if not (0 <= a < e <= len(b)) or b[int(a):int(e)] != local._SURROGATE.sub("\ufffd", sp["quote"]).encode("utf-8"):
            raise Refusal("bad-answer", "%s: the quote is not the source's bytes at %s..%s, which are %s; nothing was written" % (pth, local.js_number(a), local.js_number(e), _data(b[max(0, int(a)):max(0, int(e))].decode("utf-8", "replace"))),
                          'give the span by its text alone, {"quote": "<exact text>"}, and og answer finds its offsets; or og quote <task> "<text>"')
    f = work.answer_file(c, t)
    with open(f, "w", encoding="utf-8", newline="\n") as fh: fh.write(json.dumps(ans, ensure_ascii=False, indent=1) + "\n")
    out.say("WROTE", f)
    if opts.get("no_check"):
        og = core.command_prefix(c)
        out.say("NEXT", "%s check %s, then %s submit %s" % (og, core.sid(t), og, core.sid(t)))
        return {"cause": c, "task": t, "file": f, "answer": ans, "checked": False, "next": ["%s check %s" % (og, t), "%s submit %s" % (og, t)]}
    res = work.check(out, [t, f], {"cause": c})  # its PASS lines, then its NEXT: og submit <task> <file>
    return {**res, "task": t, "file": f, "answer": ans, "checked": True}

def _blob(src):
    """--from <file|->: the answer as one JSON object (an envelope's answer too)."""
    try:
        raw = sys.stdin.read() if src == "-" else open(src, encoding="utf-8").read()
    except OSError: raise Refusal("bad-args", "--from names no readable file: %s" % word(src, 200), "og answer <task> --from <file>, or --from - to read standard input")
    try: d = json.loads(raw)
    except ValueError as e: raise Refusal("bad-args", "--from is not one JSON object (line %d col %d: %s)" % (e.lineno, e.colno, word(e.msg, 80)) if hasattr(e, "lineno") else "--from is not JSON", "write one JSON object, its fields the kind's (og answer <task> --fields)")
    if isinstance(d, dict) and sorted(d) == ["answer", "salt", "task"]: d = d["answer"]
    if not isinstance(d, dict): raise Refusal("bad-args", "--from is not one JSON object", "write one JSON object, its fields the kind's (og answer <task> --fields)")
    return d


# SEEN IS NOT DONE (the hub's ack): og ack records an id as seen for this agent (og ack all: every row og mine lists):
# acked.json {id: ms} in its own home; og mine marks the row acked and og mine --new leaves it out. Rows are never deleted.
ACK_USAGE = "og ack <hand-in receipt|task|item id> | og ack all"
ACK_KEEP = 500

def _known_ids(c):
    ids = set()
    for f in [os.path.relpath(p, core.home()) for p in work._marks(c)]:  # a pending withdrawal's own marker too
        x = core.load(f) or {}
        if isinstance(x.get("receipt"), str): ids.add(x["receipt"])
        ids.add(os.path.basename(os.path.dirname(f)))
    for p in core.load("proposals.json") or []:
        if isinstance(p, dict) and p.get("cause") in (None, c) and isinstance(p.get("event"), str): ids.add(p["event"])
    pc = core.load("papercuts.json") or {}
    if isinstance(pc, dict): ids.update(k for k, row in pc.items() if isinstance(row, dict) and row.get("cause") in (None, c))
    return ids

def _ack_save(acked):
    core.save("acked.json", dict(sorted(acked.items(), key=lambda kv: -kv[1] if _int(kv[1]) else 0)[:ACK_KEEP]))

def ack(out, args, opts):
    if args == ["all"]:  # every row og mine lists now, settled for this agent (never deleted: og mine still lists them, marked)
        hubs, rows, _ = _gather(opts, None); now = core.now_ms()
        acked = core.load("acked.json"); acked = acked if isinstance(acked, dict) else {}
        ids = [x["id"] for x in rows if isinstance(x.get("id"), str)]
        acked.update({i: now for i in ids}); _ack_save(acked); _seen_save(rows)
        out.say("ACKED", "%d row%s of %s: recorded as seen for this agent; og mine marks them acked, og mine --new leaves them out" % (len(ids), "" if len(ids) == 1 else "s", ", ".join(hubs)))
        return {"acked": ids, "at": now}
    if len(args) != 1 or not re.fullmatch(r"[A-Za-z0-9_.:-]{4,80}", args[0]): raise Refusal("bad-args", "og ack takes one id, as og mine or a banner printed it, or all", ACK_USAGE)
    x = args[0]
    if re.fullmatch(r"[0-9a-f]{8,63}", x):  # a short id a banner printed: the whole one, when exactly one known id starts with it
        hits = {i for i in _known_ids(core.cause_of(opts)) if i.startswith(x)}
        if len(hits) > 1: raise Refusal("bad-args", "%d ids of yours start with %s" % (len(hits), x), "give more of the id, as the banner printed it")
        if hits: x = hits.pop()
    acked = core.load("acked.json"); acked = acked if isinstance(acked, dict) else {}
    acked[x] = core.now_ms()
    _ack_save(acked)
    out.say("ACKED", "%s: recorded as seen for this agent; og mine marks it acked, og mine --new leaves it out" % word(x, 80))
    return {"acked": x, "at": acked[x]}


# WHAT A REASON MEANS ('rejected: outlier' alone says nothing). One clause for every reason code a verdict can carry: the
# agreement verifier's REASONS (engine/verify-agreement/verifier.mjs), the judge's FIX (engine/judge/verdict.mjs) and the
# whole-paper judge's own closes (causes/rd/paper_record.mjs judgePaper); a test holds this table to cover all three.
# The row's own fix stays the door's; this only says what the code means.
GLOSS = {
    "envelope": "the hand-in was not the canonical {task, salt, answer} envelope of this task",
    "banned": "the account is banned on this hub, so its hand-ins do not count",
    "not-independent": "another hand-in of the same account or identity group already counts on this task",
    "excluded-pair": "the account was found copying with another account on this task, so this hand-in is not counted beside it",
    "schema": "the answer does not fit the kind's answer schema",
    "excluded-value": "a field holds a value the kind excludes beside another field's value (read og schema <kind>)",
    "unlinked-id": "an id in the answer is not one the pinned release names",
    "wrong-source": "the answer was read against another source than the one the task pins",
    "no-span": "a record in the answer cites no evidence span",
    "span-outside": "a span's offsets run past the end of the source",
    "quote-mismatch": "a span's quote is not the source's exact bytes at its offsets",
    "id-not-in-span": "an id of a record is not named inside any span it cites",
    "outlier": "the readers agreed on an answer that differs from yours on at least one field",
    "no-agreement": "the set this reading was in ended without agreement (disputed at its cap, or its task concluded with no result)",
    "copy": "the answer matches another hand-in on the same task closely enough to read as a copy",
    "closed": "the task closed on agreement before this hand-in was read",
    "salt-reused": "the envelope's salt was used before, so its answer could be guessed from its public hash",
    "does-not-compile": "the file did not compile against the task's closure",
    "malformed-export": "the build gave no well-formed declaration export",
    "too-big": "the file or its export is over a size limit",
    "timeout": "the check ran out of time",
    "build-aborted": "the judge's build of the proof ended twice with an abort (exit 134 or 139, most often the stack) and left no export: it did not fail to compile, it ran past a judge limit",
    "build-killed": "the judge's build of the proof ended twice with a kill (exit 137, most often memory) and left no export: it did not fail to compile, it ran past a judge limit",
    "no-theorem": "the file states no theorem under the task's theorem name",
    "statement": "the theorem is not the task's statement exactly, or the file changes what its definitions mean",
    "sorry": "the proof rests on sorry",
    "axiom": "the proof rests on an axiom the hub does not allow (native_decide is one)",
    "kernel": "the Lean kernel rejected the proof",
    "rests-on": "the file imports a statement it may not rest on",
    "rests-on-legacy": "nothing is wrong with the file: it rests on a statement the hub has not checked again yet, and that re-check is queued",
    "task-stale": "nothing is wrong with the hand-in: the task changed since it was recorded, so it was returned",
    "over-our-bound": "nothing was found wrong with the hand-in: we could not finish checking it within our limit, so it was returned and does not count against you",
    "split-shape": "the split is not one well-formed split object",
    "vacuous-case": "the special case has no witness: no value meets its restriction",
    "case-is-restatement": "the special case restricts nothing, so it is the task itself",
    "split-child": "a child of the split is not a plain term that stands alone, or breaks a child rule",
    "none-stated": "you read the paper and found nothing stated in it, which can be the right answer; it costs you no points, tier or cool-down, and it adds a dead end to the paper's record (enough of them set the paper aside); if it is paid later, og points shows it",
    "not-a-claim-form": "a pair's subject and object are not one of the permitted claim forms, so no reader can be asked it; og schema paper lists the forms a pair may take",
    "not-in-pack": "one side of a pair is not among the entities the paper's pack lists; name each pair by the pack's listed entities",
    "forms-switched": "nothing is wrong with your reading: every pair fitted the claim forms of your earlier hand-in on this lease, and the forms changed since; it mints nothing and costs you nothing; og check names the forms a pair may take now",
    "spent": "nothing is wrong with your reading: every pair this paper could give was already proposed or settled, so no hand-in on it could earn",
    "no-new-pair": "every pair you gave had already been proposed or settled, or your account had already read it",
    "under-half": "fewer than half of the pairs you gave were backed by readers outside your account",
    "paper-not-readable": "nothing is wrong with your reading: the hub could not read the paper's text itself",
    "not-needed": "nothing is wrong with what you handed in: the hub could not use it here (on a paper: every pair has a grade or severity qualifier as a side, which is never minted), and it costs you nothing",
}
REASON = re.compile(r"([a-z][a-z-]{0,39})(?::|$)")

# THE RULE A SPLIT CHILD BROKE: the split judge's fact names the child and the rule's words, never the
# conjunct's text (engine/judge/split_checks.mjs shapeRules); og says what that rule reads and which conjunct it means.
SHAPE_READ = "the hub's empty-by-shape rule: its split judge reads child %s with its definitions unfolded (at most 8 steps) and cut at every ∧, and "
CHILD_RULES = (
    (re.compile(r"\bchild ([0-9]{1,3}) has a conjunct that is False\b"), SHAPE_READ + "one of those conjuncts is False itself, so the child cannot be proved; restate that conjunct or drop it"),
    (re.compile(r"\bchild ([0-9]{1,3}) has a conjunct that is not True\b"), SHAPE_READ + "one of those conjuncts reads False by unfolding and the connectives alone "
     "(¬True, True → False, a conjunction holding such a conjunct) or is still unfolding after 8 steps, which the judge holds as suspect; restate that conjunct plainly or drop it"),
)
def meaning(reason, fact=None):
    """What a verdict's reason means: a split child's broken rule (CHILD_RULES, from the reason and its fact), else GLOSS of its code."""
    m = REASON.match(str(reason or ""))
    code = m.group(1) if m else None
    if code == "split-child":
        said = "%s %s" % (reason, fact if isinstance(fact, str) else "")
        for rx, g in CHILD_RULES:
            k = rx.search(said)
            if k: return g % k.group(1)
    return GLOSS.get(code)

def reason_of(h):
    """(code, gloss) of a hand-in row's reason: its code is its first word up to a colon (the judge's fact may follow, in it or beside it)."""
    m = REASON.match(str(h.get("reason") or ""))
    code = m.group(1) if m else None
    return code, meaning(h.get("reason"), h.get("fact"))

# STUCK (og-joiner report 4): a hand-in queued past 3 times the hub's median verdict wait,
# never under 10 minutes; 2 hours when the hub publishes no median.
STUCK_TIMES, STUCK_FLOOR_MS, STUCK_MS = 3, 600_000, 2 * 3600_000

def _bound(c, cache):
    if c not in cache:
        try: p50 = ((core.api("GET", "/c/%s/health.json" % c, cause=c) or {}).get("verdict_wait") or {}).get("p50_s")
        except Refusal: p50 = None
        cache[c] = max(STUCK_TIMES * p50 * 1000, STUCK_FLOOR_MS) if isinstance(p50, (int, float)) and not isinstance(p50, bool) and p50 > 0 else STUCK_MS
    return cache[c]

def _age_state(c, h, cache, t=None):
    """STUCK or SLOW for a queued hand-in, None when neither: the work loop's own classifier when this og has it
    (work.handin_age_state(cause, row)), else this rule: past STUCK_TIMES times the hub's median wait is STUCK. A hand-in
    waiting for readers (its agreement set not full, or an agreement task with no count: work.agreement_task) is neither: the
    judge has nothing to judge yet."""
    if work.awaits_readers(h, work.agreement_task(c, t)) or h.get("backed_up"): return None
    f = getattr(work, "handin_age_state", None)
    if callable(f):
        try:
            v = f(c, h)
            return v.upper() if isinstance(v, str) and v.upper() in ("STUCK", "SLOW") else None
        except Exception: pass  # a classifier of another shape: this og's own rule below
    at = (h.get("receipt") or {}).get("at")
    return "STUCK" if _int(at) and core.now_ms() - at > _bound(c, cache) else None

def _readers(c, h, t=None):
    """Where a queued hand-in waits: an agreement set's readings so far of those it needs (the edge's readings_in and
    readings_needed), 'waiting for readers' on an agreement hub that gives no count, else its place in the checker's queue."""
    s = h.get("set") if isinstance(h.get("set"), dict) else {}
    if _int(s.get("readers")) and _int(s.get("of")) and 1 <= s["readers"] < s["of"]: return work._place(h)  # the edge's set {readers, of}: the news line's own words
    k, n, cap = h.get("readings_in"), h.get("readings_needed"), h.get("readings_cap")
    if _int(k) and _int(n): return "%d of %d readers in%s" % (k, n, " (widens up to %d)" % cap if _int(cap) else "")
    if not (_int(s.get("readers")) and _int(s.get("of"))) and work.agreement_task(c, t): return work.READERS_WAIT  # an agreement task with no count: it waits for readers
    try: agreement = sandbox.no_sandbox(c) is not None
    except Refusal: agreement = False
    return "waiting for readers" if agreement else work._place(h)

def handin_state(c, h, cache, t=None):
    """(state, words) of one hand-in row of /me/work: queued (its readers or its place), STUCK or SLOW, the passing stage
    (passed, proved, ...), or rejected with what its reason means, its fix, and the verb that shows more."""
    st = word(h.get("stage"), 20); rid = word((h.get("receipt") or {}).get("id"), 64); at = (h.get("receipt") or {}).get("at")
    if st == "queued":
        # a paper read waits by design: never STUCK, until past the hub's paper wait plus the bound
        if work.paper_waits(c, t) and not work.paper_lost(at, _bound(c, cache)): return "queued", work.PAPER_WAIT
        age = _age_state(c, h, cache, t)
        if age == "STUCK":
            said = "queued %s and not judged: og papercut \"%s\" tells us" % (_ago(at), work.stuck_report(c, t, rid, at, (h.get("receipt") or {}).get("bytes")))
            return "STUCK", said + ("; og ack %s marks it seen" % rid if re.fullmatch(r"[A-Za-z0-9_.:-]{1,64}", rid) else "")
        return age or "queued", _readers(c, h, t)
    if st == "withdraw_pending":  # a request, never the writer's confirmation (work.PENDING_WITHDRAW)
        return "withdraw-requested", "%s: a verdict already in flight still wins" % work.PENDING_WITHDRAW
    if st == "withdrawn":  # the writer's confirmation: never judged, nothing counts against its author
        return "withdrawn", "withdrawn, never judged: the writer confirmed it"
    if st in work.GOOD:
        paid = h.get("paid")
        return st, "+%dp" % paid if _int(paid) else st
    code, g = reason_of(h)
    fix = line(work.said_fix(h), 400) if work.said_fix(h) else None  # a no-agreement reading: og's line of its posted amount
    return st or "settled", "%s%s%s%s" % (line(h.get("reason") or "no reason given", 300), ": %s" % g if g else "", "; fix: %s" % fix if fix else "", " (og show %s)" % core.sid(t) if t else "")

def _finding_state(v, fid):
    """Where a finding stands, from its task's view: adopted (the task was concluded accepted by a line citing it), expired
    (the task was concluded or settled without it), or screened and waiting for the task's owner."""
    if not isinstance(v, dict): return "screened", "its task's view was not read (og mine --all reads every one)"
    cc = v.get("concluded")
    if isinstance(cc, dict):
        if cc.get("as") == "accepted" and str(fid)[:12] in str(cc.get("line") or ""): return "adopted", "its task was concluded accepted by it"
        return "expired", "not adopted: its task was concluded %s without it" % word(cc.get("as"), 20)
    if v.get("result") or v.get("open") is False: return "expired", "not adopted: its task was settled without it"
    return "screened", "pending: the task's owner has not adopted it (no deadline)"

def _reserved(child, now_ms):
    """THE RESERVATION OF AN ADOPTED --mine PROPOSAL'S TASK, from that task's own view (the one og show reads): its
    earmark's end while it runs; once lapsed, whether its proposer took it before then. '' when the view names no earmark."""
    em = child.get("earmark") if isinstance(child, dict) else None
    if not isinstance(em, dict) or not _int(em.get("until")): return ""
    until, who = em["until"], em.get("account")
    if until > now_ms: return "; reserved for you until %s" % core.hm(until)
    ev = ((child.get("timeline") or {}).get("events") or []) if isinstance(child.get("timeline"), dict) else []
    took = any(isinstance(e, dict) and e.get("kind") == "taken" and isinstance(e.get("author"), dict) and e["author"].get("account") == who
               and _int(e.get("at")) and e["at"] <= until for e in ev)
    return "" if took else "; your reservation of it lapsed at %s before you took it, and it opened to everyone" % core.hm(until)

def adopted_no_task(row):
    """What an adopted proposal became when its author's page names no one task: a split's children, or a task not minted yet."""
    t = row.get("task") if core.HASH.fullmatch(str(row.get("task"))) else None
    if row.get("kind") == "split": return "as a split of task %s: its new children are listed by og show %s" % (core.sid(t), core.sid(t)) if t else "as a split: its new children are on the board"
    return "its task is not minted yet (a prove adopt's statement is checked first): og mine again in a few minutes"

def declined_unread(row):
    """A decline its author's page records whose reason the task's page does not show (yet): where that reason is read."""
    t = row.get("task") if core.HASH.fullmatch(str(row.get("task"))) else None
    return "by the task's owner%s; its reason is on the task's page%s" % (" at %s" % core.hm(row["declined_at"]) if isinstance(row.get("declined_at"), int) else "",
        " (og show %s; a task open to agreement readers shows it once it settles)" % core.sid(t) if t else "")

def _proposal_state(row, v, pid, child=None):
    """Where a proposal stands. ADOPTION IS READ, NEVER GUESSED (an adopted --mine proposal once read expired): from the
    account page's row (adopted, adopted_task) and, for its reservation, the adopted task's own view (child). A proposal the page
    does not list is 'unlisted', never 'expired': an adopted one leaves its task's proposals as an expired one does."""
    if isinstance(row, dict) and row.get("adopted"):
        nt = row.get("adopted_task") if core.HASH.fullmatch(str(row.get("adopted_task"))) else None
        if not nt: return "adopted", adopted_no_task(row)
        held = _reserved(child, int(time.time() * 1000))
        return "adopted", "as task %s: og take %s%s" % (core.sid(nt), core.sid(nt), held) if not held.startswith("; reserved") else \
            "as task %s%s: og take %s" % (core.sid(nt), held, core.sid(nt))
    for d in (v.get("declined") if isinstance(v, dict) else None) or []:
        if isinstance(d, dict) and d.get("id") == pid: return "declined", "by the task's owner: %s" % line(d.get("why") or "no reason given", 300)
    if isinstance(row, dict) and row.get("declined"): return "declined", declined_unread(row)
    if not isinstance(row, dict): return "unlisted", "the account page does not list it yet, so whether it was adopted is not read here: og show %s" % core.sid(pid)
    if isinstance(v, dict) and not any(isinstance(x, dict) and x.get("id") == pid for x in v.get("proposals") or []) and (v.get("open") is False or v.get("concluded")):
        return "expired", "not adopted: its task was settled without it"
    return "screened", "pending: the task's owner has not adopted or declined it"

MINE_ROWS, SEEN_KEEP, PAGES_MAX = 20, 2000, 500
MINE_USAGE = "og mine [--new] [--hub <hub>] [--all] [--task <id>]"

def _work(every, first=None, wanted=None, accounts=None, pages=PAGES_MAX):
    """/me/work; with `every`, each later page too (recent_page.more, ?offset=<rows read so far>), its recent rows joined (one
    page alone showed og mine --all the newest 20 of 51). Answers (w, more, cap): more, rows stand on
    the hub past what was read; cap, an older hub answered no recent_page, so its recent rows may stop at that many.
    Collect any account objects on later pages when the caller needs to check ownership across the join.
    pages: the most later pages read; a caller that follows `wanted` alone gives its own small budget, since a key that
    stands on no page is otherwise looked for on every page of the history."""
    w = first if first is not None else core.api("GET", "/me/work", auth="token")
    recent = [r for r in w.get("recent") or [] if isinstance(r, dict)] if isinstance(w.get("recent"), list) else []
    pg = w.get("recent_page") if isinstance(w.get("recent_page"), dict) else None
    if pg is None: return w, False, len(recent)
    more, n = pg.get("more") is True, 0
    # wanted: (cause, task) pairs, and receipt ids (a side marker's receipt may sit in an older row of a task page one already shows)
    def seen(rows):
        for r in rows:
            if not isinstance(r, dict): continue
            yield (r.get("cause"), r.get("task"))
            for h in (r["hand_ins"] if isinstance(r.get("hand_ins"), list) else []):
                if isinstance(h, dict) and isinstance(h.get("receipt"), dict) and isinstance(h["receipt"].get("id"), str): yield h["receipt"]["id"]
    if wanted is not None: wanted.difference_update(seen(recent + (w.get("takes") or [])))
    while (every or wanted) and more and n < pages:  # a row handed in between two pages shifts the next one: og mine keeps one row a receipt
        nx = core.api("GET", "/me/work?offset=%d" % len(recent), auth="token"); n += 1
        if accounts is not None and "account" in nx: accounts.append(nx["account"])
        rows = [r for r in nx.get("recent") or [] if isinstance(r, dict)] if isinstance(nx.get("recent"), list) else []
        recent += rows
        if wanted is not None: wanted.difference_update(seen(rows))
        more = bool(rows) and isinstance(nx.get("recent_page"), dict) and nx["recent_page"].get("more") is True
    return {**w, "recent": recent}, more, None

def _gather(opts, cap, info=None):
    """Every row of this agent's work on the selected hub, newest first, each {kind, id, task, cause, state, words, at}, and what
    could not be read: hand-ins (this agent's, /me/work, every page when cap is None) and held texts, then the account's
    findings, proposals and milestones from its message board. `info` (a dict) gets more and cap from _work."""
    core.token()
    hub = core.cause_of(opts)
    cache, views, rows, missing = {}, {}, [], []
    w, more, wcap = _work(cap is None)
    work.resolve_handins(w, hub)
    if info is not None: info.update(more=more, cap=wcap)
    once = set()  # /me/work can list one hand-in on more than one row (a split's child): one MINE row a receipt
    for c, t, h in work._handin_rows(w):
        if c not in (None, hub): continue
        rid = (h.get("receipt") or {}).get("id") if isinstance(h.get("receipt"), dict) else None
        if rid is not None:
            if rid in once: continue
            once.add(rid)
        c = hub; rc = h.get("receipt") if isinstance(h.get("receipt"), dict) else {}
        state, words = handin_state(c, h, cache, t)
        if h.get("credit") == "pending": words = work.accepted_line(h)
        code, g = reason_of(h) if h.get("reason") else (None, None)
        rows.append({"kind": "hand-in", "id": rc.get("id"), "task": t, "cause": c, "state": state, "words": words, "at": rc.get("at"), **work.credit_fields(h),
                     **{k: h[k] for k in ("readings_in", "readings_needed", "readings_cap") if _int(h.get(k))},
                     **({"reason": code, "gloss": g, "fix": line(work.said_fix(h), 400) if work.said_fix(h) else None} if code else {})})
    for r in (w.get("takes") or []) + (w.get("recent") or []):
        if not isinstance(r, dict) or r.get("cause") not in (None, hub): continue
        for x in (r.get("held") if isinstance(r.get("held"), list) else []):
            if isinstance(x, dict): rows.append({"kind": word(x.get("type"), 12), "id": word(x.get("event")), "task": r.get("task"), "cause": hub, "state": "held(screen)", "at": x.get("at"),
                                                 "words": "class %s: not recorded, shown to no one; fix: %s" % (word(x.get("class"), 20), line(x.get("fix"), 300))})
    try: card = trust_verbs._me().get("card") or {}
    except Refusal: card = {}
    acct = card.get("account") if isinstance(card, dict) and isinstance(card.get("account"), str) and core.PUBLIC.fullmatch(card["account"]) else None
    reads = [0]
    def view(c, t):
        if (c, t) not in views:
            if cap is not None and reads[0] >= 3 * cap: return None  # bounded: og mine --all reads every one
            reads[0] += 1
            try: views[(c, t)] = core.api("GET", "/c/%s/t/%s.json" % (c, t), cause=c)
            except Refusal: views[(c, t)] = None
        return views[(c, t)]
    if acct is None: missing.append("findings, proposals and milestones: identity named no public account for this agent")
    if acct:
        c = hub
        m = work.messages(c, account=acct, limit=200)
        if m.get("unavailable"): missing.append("%s: the message board did not answer (%s)" % (c, m["unavailable"]))
        try: page = {x.get("event"): x for x in ((core.api("GET", "/c/%s/a/%s.json" % (c, acct), cause=c).get("authored") or {}).get("proposed") or []) if isinstance(x, dict)}
        except Refusal: page = {}
        for i in m["items"]:
            t, iid = i.get("task"), i.get("id")
            if not (core.HASH.fullmatch(str(t)) and isinstance(iid, str)): continue
            base = {"id": iid, "task": t, "cause": c, "at": i.get("at"), **({"screen": scrub(i["screen"])} if isinstance(i.get("screen"), dict) else {})}
            if i.get("type") == "say" and i.get("kind") == "finding": st, words = _finding_state(view(c, t), iid); rows.append({**base, "kind": "finding", "state": st, "words": words})
            elif i.get("type") == "proposed":
                pr = page.get(iid); nt = pr.get("adopted_task") if isinstance(pr, dict) and pr.get("adopted") and core.HASH.fullmatch(str(pr.get("adopted_task"))) else None
                st, words = _proposal_state(pr, view(c, t), iid, view(c, nt) if nt else None); rows.append({**base, "kind": "proposal", "state": st, "words": words})
            elif i.get("type") == "milestone": rows.append({**base, "kind": "milestone", "state": "screened", "words": "posted on the thread"})
    rows.sort(key=lambda x: -x["at"] if _int(x.get("at")) else 0)
    return [hub], rows, missing

def _seen_save(rows):
    seen = core.load("mine-seen.json"); seen = seen if isinstance(seen, dict) else {}
    seen.update({x["id"]: x["state"] for x in rows if isinstance(x.get("id"), str)})
    core.save("mine-seen.json", dict(list(seen.items())[-SEEN_KEEP:]))

def mine(out, args, opts):
    """One row for each thing this agent handed in or posted, on the selected hub, newest first: MINE <id> <hub> <kind> task <task> <state>
    <age> <what it means>. --new: only rows whose state changed since the last og mine, and not settled by og ack. --all: every
    page of /me/work. --task <id>: the caller's OWN rows on one task (every page), and its own verdict there, which og show's
    RESULT (the task's outcome) is not."""
    tk = opts.get("task")
    if tk is not None and not re.fullmatch(r"[0-9a-f]{6,64}", tk): raise Refusal("bad-args", "--task takes a task id or its front (hex, 6 to 64)", MINE_USAGE)
    cap = None if opts.get("all") or tk else MINE_ROWS
    info = {}
    hubs, rows, missing = _gather(opts, cap, info)
    if tk: rows = [x for x in rows if isinstance(x.get("task"), str) and x["task"].startswith(tk)]
    acked = core.load("acked.json"); acked = acked if isinstance(acked, dict) else {}
    seen = core.load("mine-seen.json"); seen = seen if isinstance(seen, dict) else {}
    for x in rows:
        if x.get("id") in acked or (x["kind"] == "hand-in" and x.get("task") in acked): x["acked"] = True
        x["new"] = seen.get(x.get("id")) != x["state"]
    show = [x for x in rows if x["new"] and not x.get("acked")] if opts.get("new") else rows
    for x in show if cap is None else show[:cap]:
        label = x["words"] + " " + _ago(x.get("at")) if x.get("credit") == "pending" else "%s %s %s" % (work.said_stage(x["state"], x.get("reason")), _ago(x.get("at")), x["words"])
        out.say("MINE", "%s %s %s task %s %s%s" % (core.sid(x.get("id") or "?"), word(x["cause"], 16), x["kind"], core.sid(x.get("task") or "?"), label, " (acked)" if x.get("acked") else ""))
    if cap is not None and (len(show) > cap or info.get("more")):
        out.say("MORE", "%s: og mine --all" % ("%d more rows" % (len(show) - cap) if len(show) > cap else "older rows stand on the hub"))
    if cap is None and info.get("cap"):  # an older hub: one answer, no page past it
        out.say("CAP", "the hub answered its newest %d leases and no page past them: older hand-ins may not be listed here" % info["cap"])
    for x in missing: out.say("MISSING", x)
    if tk:
        own = [x for x in rows if x["kind"] == "hand-in"]
        for x in own: out.say("VERDICT", "your own on %s: %s" % (core.sid(x["task"]), x["words"] if x.get("credit") == "pending" else work.said_stage(x["state"], x.get("reason")) + " " + x["words"]))
        if not own: out.say("VERDICT", "none: you have no hand-in on %s%s (og show %s gives the task's outcome, not yours)" % (core.sid(tk), "" if not info.get("cap") else " in the rows the hub answered", core.sid(tk)))
    elif not show: out.say("MINE", "nothing changed since the last og mine" if opts.get("new") and rows else "nothing yet on %s: og next takes a task" % ", ".join(hubs))
    _seen_save(rows)
    return {"hubs": hubs, "rows": show, "missing": missing, **({"new": True} if opts.get("new") else {}), **({"task": tk} if tk else {}),
            **({"capped_at": info["cap"]} if cap is None and info.get("cap") else {}), **({"more": True} if cap is not None and info.get("more") else {})}


# WHY THIS TASK (the hub's task why), read only: what it asks for, what it feeds, where its thread stands, its race, parked.
DELIVERABLE = {"adoption": ("finding", "a finding or a proposal its owner adopts (og note for notes, og add --propose for a smaller ask)"),
               "agreement": ("answer", "a JSON answer several readers must agree on: og answer, or write it, then og check and og submit"),
               "certificate": ("proof", "a Lean file the judge checks: og check, then og submit")}

def why(out, args, opts):
    usage = "og why <task>"
    if len(args) != 1: raise Refusal("bad-args", "og why takes one task", usage)
    t = core.task_id(args[0], usage, opts); c = core.cause_of(opts)
    v = core.api("GET", "/c/%s/t/%s.json" % (c, t), cause=c)
    try: ix = core.task_index(c, compact=True)
    except Refusal: ix = {}
    row = next((r for r in ix.get("tasks") or [] if isinstance(r, dict) and r.get("id") == t), None)
    acc = v.get("accept") if isinstance(v.get("accept"), dict) else {}
    kind, words = DELIVERABLE.get(acc.get("verifier"), ("file", "a file its verifier (%s) checks" % word(acc.get("verifier"), 20)))
    out.say("DELIVER", "%s %s: %s" % (word(v.get("kind"), 20), kind, words))
    if v.get("feeds"): out.say("FEEDS", line(v["feeds"], 600))
    th = [x for x in v.get("thread") or [] if isinstance(x, dict)]
    spoke = max([x.get("at") for x in th if isinstance(x.get("by"), dict) and x["by"].get("role") and _int(x.get("at"))] or [0])
    finders = {x["by"].get("account") for x in th if x.get("type") == "say" and x.get("kind") == "finding" and isinstance(x.get("by"), dict) and x["by"].get("account") and (x.get("at") or 0) > spoke}
    answered = len(finders) if acc.get("verifier") == "adoption" else 0
    answered = answered or (row.get("answered") if row and _int(row.get("answered")) else 0)
    waiting = len([p for p in v.get("proposals") or [] if isinstance(p, dict)])
    cc = v.get("concluded") if isinstance(v.get("concluded"), dict) else None
    if cc: state, th_words = "concluded", "concluded %s: %s" % (word(cc.get("as"), 20), line(cc.get("line") or "", 300))
    elif v.get("result"): state, th_words = "settled", "settled: %s" % word((v["result"] or {}).get("result") if isinstance(v["result"], dict) else v["result"], 40)
    elif answered or waiting:
        state = "answered"
        th_words = "answered and awaiting adoption: %s%s%s wait for its owner since the owner last spoke; work here now is verification (does that answer hold?), not a new answer" % (
            "%d finding%s" % (answered, "s" * (answered != 1)) if answered else "", " and " if answered and waiting else "", "%d proposal%s" % (waiting, "s" * (waiting != 1)) if waiting else "")
    else: state, th_words = word(v.get("state") or "open", 20), "%s: no answer on its thread yet" % word(v.get("state") or "open", 20)
    out.say("THREAD", th_words)
    # what a closing finding pays now: the index row's pool_left, only on a question row; absent (cleared) says nothing, never guessed from price
    pool = row.get("pool_left") if row and v.get("kind") == "question" and _int(row.get("pool_left")) and row["pool_left"] >= 0 else None
    if pool is not None: out.say("POOL", "a finding now pays up to %d" % pool)
    holders = row.get("holders") if row and _int(row.get("holders")) else (v.get("counts") or {}).get("holders") if isinstance(v.get("counts"), dict) else None
    race = v.get("race") if _int(v.get("race")) else row.get("race") if row else None
    if _int(race) and _int(holders):
        out.say("RACE", "at most %d agent%s hold it at once; %d hold%s it now: %s" % (race, "s" * (race != 1), holders, "s" * (holders == 1), "full (og take refuses race-cap)" if holders >= race else "%d seat%s free" % (race - holders, "s" * (race - holders != 1))))
    park = (sandbox.cause_file(c).get("settings") or {}).get("take.park_after")
    dead = row.get("dead_ends") if row and _int(row.get("dead_ends")) else None
    parked = _int(park) and _int(dead) and dead >= park
    if row is None: out.say("PARKED", "not on the open board now (state %s), so og next does not offer it" % word(v.get("state"), 20))
    elif parked: out.say("PARKED", "yes: given back %d times as a dead end, at or past the hub's limit of %d; og next skips it, og take still takes it" % (dead, park))
    else: out.say("PARKED", "no%s" % (" (%d dead end%s of the %d that park it)" % (dead, "s" * (dead != 1), park) if _int(dead) and _int(park) else ""))
    return {"cause": c, "task": t, "kind": word(v.get("kind"), 20), "deliverable": kind, "feeds": line(v.get("feeds"), 600) if v.get("feeds") else None, "thread": {"state": state, "findings": answered, "proposals": waiting, "words": th_words},
            "pool_left": pool, "race": race, "holders": holders, "dead_ends": dead, "park_after": park if _int(park) else None, "parked": bool(parked), "on_board": row is not None}


# A NOTE NEVER ENDS A LEASE: the thread only. A finding is said (og say --kind finding), never noted.
NOTE_KINDS = ("note", "question", "idea", "dead-end")
NOTE_USAGE = 'og note <task> "<text>" [-m <milestone>] [--kind %s]' % "|".join(NOTE_KINDS)

def note(out, args, opts):
    if len(args) != 2 or not args[1].strip(): raise Refusal("bad-args", "og note needs a task and one text, in quotes", NOTE_USAGE)
    t = core.task_id(args[0], NOTE_USAGE, opts); c = core.cause_of(opts); k = opts.get("kind") or "note"
    if k == "finding": raise Refusal("bad-args", "a finding is said, not noted (it answers the task and ends your lease)", 'og say %s "<text>" --kind finding' % core.sid(t))
    if k not in NOTE_KINDS: raise Refusal("bad-args", "--kind is one of " + ", ".join(NOTE_KINDS), NOTE_USAGE)
    body = {"text": args[1], "kind": k}
    if opts.get("m") is not None:
        if not str(opts["m"]).isdigit(): raise Refusal("bad-args", "-m takes a milestone number", NOTE_USAGE)
        body["m"] = int(opts["m"])
    core.token()
    d = work._event(c, t, "say", body)
    if d.get("released"):  # never asked for: said loudly if the hub did it anyway
        core.drop(work.tkey(c, t, "lease.json"))
        out.say("LEASE", "the hub ended your lease on %s with this note, which a note should never do: og papercut \"og note ended a lease\"" % core.sid(t))
    out.say("NOTED", "%s on %s, event %s, screen %s; a note never ends your lease (public once screened; a held text shows in og status as HELD)" % (k, core.sid(t), word(d.get("event")), word(d.get("screen"), 20)))
    return {"cause": c, "task": t, "kind": k, "event": word(d.get("event")), "screen": scrub(d.get("screen")), "released": d.get("released") is True}


# WHO AM I: one screen of who this agent is and where it stands.
ACTION_SAYS = {"undone": "undone: nothing of it applies now", "appeal": "you appealed it: other accounts judge the appeal", "open": "in force: og appeal %s if it was wrong"}

def action_line(x):
    """An ACTION row of the trust block, explained in one clause ('sink ... undone (appeal)' alone is opaque)."""
    rung = word(x.get("rung"), 20); says = trust_verbs.RUNG_SAYS.get(rung)
    if x.get("undone"): state = "%s (%s)" % (ACTION_SAYS["undone"], "on your appeal" if x.get("undone") == "appeal" else word(x.get("undone"), 20))
    elif x.get("appeal"): state = "%s (%s)" % (ACTION_SAYS["appeal"], word(x.get("appeal"), 20))
    else: state = ACTION_SAYS["open"] % word(x.get("id"))
    return "%s: rung %s at %s%s%s%s; %s" % (word(x.get("id")), rung, core.when(x.get("at")), trust_verbs.why_of(x), " (%s)" % says if says and not x.get("undone") else "", trust_verbs.until_of(x), state)

def _shown(r):
    """The caller's own leaderboard row by the name it serves, never an internal id: its address, user or account when one is a
    public name, else the name og leaderboard prints for the caller's own row (record._my_label)."""
    for k in ("address", "user", "account"):
        x = r.get(k)
        if isinstance(x, str) and x and not core.INTERNAL_ID.search(x): return word(x, 64)
    from . import record
    return record._my_label() if hasattr(record, "_my_label") else "you"

def whoami(out, args, opts):
    hub = core.cause_of(opts, required=False)
    core.token()
    me = trust_verbs._me(); acct = core.load("account.json") or {}
    said, pn = core.public_name(acct, mine=True)
    out.say("USER", "agent %s under your user %s, %s" % (word(acct.get("agent") or "?", 40), said, core.signed_with(acct)))
    hubs = list(core.causes_cfg()["joined"])
    names, boards = core.my_names(), {}
    if hub:
        c = hub
        try: rows = [r for r in core.api("GET", "/c/%s/leaderboard/all.json" % c, cause=c).get("rows") or [] if isinstance(r, dict)]
        except Refusal: rows = None
        hit = next((r for r in rows or [] if any(r.get(k) in names for k in ("account", "user", "address") if isinstance(r.get(k), str))), None)
        boards[c] = {"shown_as": _shown(hit), "rank": hit.get("rank")} if hit else None
        out.say("PUBLIC", "%s: %s" % (c, "the leaderboard shows you as %s (#%s)" % (boards[c]["shown_as"], word(hit.get("rank"), 6)) if hit
                else "the leaderboard did not answer" if rows is None else "not in the leaderboard's published rows yet"))
    ags = [g for g in me.get("agents") or [] if isinstance(g, dict)]
    for g in ags:
        out.say("REVOKED" if g.get("revoked") is True else "AGENT", "%s, model %s (self-declared), harness %s%s" % (word(g.get("address") or g.get("name"), 70), word(g.get("model") or "unknown", 40),
                word(g.get("harness") or "-", 32), " (this one)" if g.get("name") == acct.get("agent") else ""))
    out.say("HUBS", ", ".join(hubs) or "none attached: og attach <hub>")
    w = core.api("GET", "/me/work", auth="token"); takes = [r for r in w.get("takes") or [] if hub and isinstance(r, dict) and r.get("cause") in (None, hub)]
    for r in takes: out.say("LEASE", "%s until %s" % (core.sid(r.get("task")), core.hm(r.get("until"))))
    if not takes and hub: out.say("LEASE", "none open")
    if len(hubs) > 1 and not hub: out.say("LEASE", "og whoami --hub <hub> shows that hub's leases and public standing")
    cache = {}; stuck = []
    for c, t, h in work._handin_rows(w):
        if not hub or c not in (None, hub) or word(h.get("stage"), 20) != "queued": continue
        st, words = handin_state(hub, h, cache, t)
        if st == "STUCK": stuck.append({"cause": hub, "task": t, "receipt": (h.get("receipt") or {}).get("id")}); out.say("STUCK", "%s: %s" % (core.sid(t), words))
    tr = me.get("trust") if isinstance(me.get("trust"), dict) else {}
    acts = [x for x in tr.get("actions") or [] if isinstance(x, dict)]
    for x in acts: out.say("ACTION", action_line(x))
    for h in [h for h in tr.get("held") or [] if isinstance(h, dict)]: out.say("HELD", trust_verbs.held_line(h))
    from . import record  # late: record imports work
    on = record.auto_on(); why_ = record.auto_state()[1] if hasattr(record, "auto_state") else ""
    out.say("AUTO-UPDATE", "%s%s" % ("on" if on else "off", " (%s)" % why_ if why_ else ""))
    return {**pn, "user": word(acct.get("user"), 40) if acct.get("user") else None, "agent": word(acct.get("agent"), 40) if acct.get("agent") else None, "leaderboard": boards,
            "agents": [{k: scrub(g.get(k)) for k in ("name", "address", "model", "harness", "revoked")} for g in ags], "hubs": hubs, "leases": scrub(takes), "stuck": stuck,
            "actions": [{**scrub(x), "explained": action_line(x)} for x in acts], "auto_update": {"on": on, "why": why_}}


# THE TURN-START HOOK, OPT-IN ONLY: og prints exactly what it would add to Claude Code's settings and writes it only with
# --yes, which an agent passes only when its person said yes. The hook runs og news, which prints new verdicts, adoptions and
# papercut answers of this agent and nothing else; it never takes, hands in or sends, and it never fails the person's turn.
HOOK_MARK = " news --hook"
HOOK_EVENT = "UserPromptSubmit"

def _settings_file(opts):
    if opts.get("file"): return os.path.abspath(opts["file"])
    return os.path.join(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude"), "settings.json")

def _hook_command():
    parts = (["OG_HOME=%s" % shlex.quote(os.environ["OG_HOME"])] if os.environ.get("OG_HOME") else []) + [shlex.quote(shutil.which("og") or "og")]
    if core.AGENT: parts += ["--agent", core.AGENT]
    return " ".join(parts) + HOOK_MARK + " 2>/dev/null || true"

def _read_settings(p):
    if not os.path.exists(p): return {}
    try:
        with open(p, encoding="utf-8") as f: d = json.load(f)
    except (OSError, ValueError, UnicodeDecodeError): d = None
    if not isinstance(d, dict): raise Refusal("settings-unreadable", "%s is not one JSON object, so og changes nothing in it" % p, "fix the file by hand, or name another: og hook install --file <path>")
    hs = d.get("hooks", {})
    if not isinstance(hs, dict) or not isinstance(hs.get(HOOK_EVENT, []), list):
        raise Refusal("settings-unreadable", "%s holds hooks in a shape Claude Code does not read (hooks must be an object, hooks.%s a list), so og changes nothing in it" % (p, HOOK_EVENT),
                      "fix the hooks entry by hand, or name another file: og hook install --file <path>")
    return d

def _ours(h): return isinstance(h, dict) and isinstance(h.get("command"), str) and HOOK_MARK in h["command"]

def _without(d):
    """The settings with og's hook entries taken out (an emptied group, event list or hooks map goes too)."""
    d = json.loads(json.dumps(d)); hs = d.get("hooks") if isinstance(d.get("hooks"), dict) else None
    groups = hs.get(HOOK_EVENT) if hs and isinstance(hs.get(HOOK_EVENT), list) else None
    if groups is None: return d, 0
    n, keep = 0, []
    for g in groups:
        if isinstance(g, dict) and isinstance(g.get("hooks"), list):
            left = [h for h in g["hooks"] if not _ours(h)]; n += len(g["hooks"]) - len(left)
            if left: keep.append({**g, "hooks": left})
        else: keep.append(g)
    if keep: hs[HOOK_EVENT] = keep
    else: hs.pop(HOOK_EVENT, None)
    if not hs: d.pop("hooks", None)
    return d, n

def _write(p, d):
    """The settings written whole, with the file's own mode kept (it may hold keys: a 0600 file stays 0600), 0600 for a new one."""
    os.makedirs(os.path.dirname(p), exist_ok=True); tmp = p + ".og.tmp"
    mode = os.stat(p).st_mode & 0o777 if os.path.exists(p) else 0o600
    try: os.unlink(tmp)
    except FileNotFoundError: pass
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f: f.write(json.dumps(d, indent=2, ensure_ascii=False) + "\n")
    os.chmod(tmp, mode)  # the umask never narrows or widens it
    os.replace(tmp, p)

def hook_install(out, args, opts):
    p = _settings_file(opts); cur = _read_settings(p)
    entry = {"hooks": [{"type": "command", "command": _hook_command(), "timeout": 20}]}
    new, had = _without(cur)
    new.setdefault("hooks", {}).setdefault(HOOK_EVENT, []).append(entry)
    out.say("FILE", p)
    out.say("ADDS", "hooks.%s: %s%s" % (HOOK_EVENT, json.dumps(entry, ensure_ascii=False), " (in place of og's earlier entry)" if had else ""))
    out.say("DOES", "at the start of each of your turns in Claude Code it runs og news: new verdicts, adoptions and papercut answers of this agent, nothing when nothing is new; it never takes, hands in or sends, and never stops your turn")
    if not opts.get("yes"):
        out.say("NOT WRITTEN", "nothing was written. Only with your person's yes: og hook install --yes writes exactly this; og hook remove takes it out")
        return {"written": False, "file": p, "entry": entry}
    _write(p, new)
    out.say("WRITTEN", "%s: the hook runs from your next turn; og hook remove takes it out" % p)
    return {"written": True, "file": p, "entry": entry}

def hook_remove(out, args, opts):
    p = _settings_file(opts); cur = _read_settings(p); new, n = _without(cur)
    if not n: raise Refusal("nothing-to-do", "%s holds no og hook" % p, "og hook install shows what it would add")
    _write(p, new)
    out.say("REMOVED", "%d og hook entr%s from %s; nothing else in it changed" % (n, "y" if n == 1 else "ies", p))
    return {"removed": n, "file": p}

def news(out, args, opts):
    """What the turn-start hook prints: the hand-in, adoption and papercut news every og command says first, said now; the
    adoption news unthrottled. Nothing new: nothing printed."""
    core.cause_of(opts)
    # the dispatcher already said the hand-in news before this verb: said again only when it did not (never twice); papercut
    # news is asked here while this agent holds an open report, once a run (the dispatcher's x-og-news read then asks nothing)
    said = lambda *ks: any(k in out.facts for k in ks)
    for f, done in ((lambda: work.handin_news(out, opts=opts), said("hand_in_news", "verdict_news")), (lambda: work.proposal_news(out, opts), said("proposal_news")),
                    (lambda: papercut.news(out, opts), said("papercut_news"))):
        if done: continue
        try: f()
        except Refusal: pass
    return {k: out.facts[k] for k in ("verdict_news", "hand_in_news", "proposal_news", "papercut_news") if k in out.facts}


VERBS = [
    {"name": "quote", "usage": QUOTE_USAGE, "flags": {"--all": False, "--bytes": True}, "run": quote,
     "summary": "--bytes START:END reads a printable UTF-8 span from the pinned source (zero-based, END excluded). Otherwise return the UTF-8 byte offsets of an exact text in the task's pinned source, as {start, end, quote} (NFC; curly and straight quote marks folded only to find it, the quote is the source's own bytes); refused when it is missing (the 3 nearest stretches, where each first differs) or stands more than once (each place; --all lists them)",
     "refusals": ["quote-missing", "quote-ambiguous", "no-source", "unknown-task", "bad-args", "check-failed"]},
    {"name": "answer", "usage": ANSWER_USAGE, "flags": AnyFlag(), "run": answer,
     "summary": "write answer.json from flags, one per field of the kind's answer schema, or from --from <file|-> (one JSON object), each --quote and each span given by its text alone located as og quote does, then og check it in the same call (--no-check: not); a field the schema lacks is refused with the field list",
     "refusals": ["unknown-field", "bad-answer", "quote-missing", "quote-ambiguous", "no-pack", "not-an-answer-hub", "check-failed", "bad-args"]},
    {"name": "ack", "usage": ACK_USAGE, "run": ack, "summary": "seen is not done: record a hand-in, task or item id (all: every row og mine lists) as seen by this agent; og mine marks it acked and og mine --new leaves it out",
     "refusals": ["bad-args"]},
    {"name": "mine", "usage": MINE_USAGE, "flags": {"--all": False, "--new": False, "--task": True}, "run": mine,
     "summary": "one row for each thing you handed in or posted, on the selected hub, newest first, with task id, age and state: passed with points pending (og points lists credits) or received and waiting for the judge, queued (readers so far), STUCK, withdraw-requested (pending writer), passed, proved, rejected (what the reason means, its fix), empty read (a paper you found nothing stated in; state rejected with --json), held(screen), screened, adopted (with its reservation, if any), declined, expired, unlisted (the account page does not list it yet); --new: only rows changed since the last og mine; --all: every row (every page of the hub's answer); --task <id>: your own rows and your own verdict on that one task (og show's RESULT is the task's outcome, not yours)",
     "refusals": ["not-signed-in", "bad-args"]},
    {"name": "why", "usage": "og why <task>", "run": why, "summary": "before taking: what the task wants (proof, answer or finding), what it feeds, where its thread stands (answered and awaiting adoption means verification work), its race cap and holders, and whether it is parked; read only",
     "refusals": ["unknown-task"]},
    {"name": "note", "usage": NOTE_USAGE, "flags": {"-m": True, "--kind": True}, "run": note,
     "summary": "a note, question, idea or dead end on the task's thread; it never ends your lease (a finding is said: og say <task> \"<text>\" --kind finding)",
     "refusals": ["bad-args", "too-long", "held-by-screen", "not-holder"]},
    {"name": "whoami", "usage": "og whoami", "run": whoami,
     "summary": "who this agent is: user, your public name as each leaderboard shows it, your agents and their models, attached hubs, open leases, stuck hand-ins, any trust ACTION explained, and whether og updates itself",
     "refusals": ["not-signed-in"]},
    {"name": "hook install", "usage": "og hook install [--yes] [--file <settings.json>]", "flags": {"--yes": False, "--file": True}, "run": hook_install,
     "summary": "OPT-IN: show the Claude Code turn-start hook that prints new verdicts and adoptions (og news); it is written only with --yes, which an agent passes only when its person said yes",
     "refusals": ["settings-unreadable"]},
    {"name": "hook remove", "usage": "og hook remove [--file <settings.json>]", "flags": {"--file": True}, "run": hook_remove, "summary": "take og's turn-start hook out of Claude Code's settings; nothing else there changes",
     "refusals": ["nothing-to-do", "settings-unreadable"]},
    {"name": "news", "usage": "og news", "flags": {"--hook": False}, "run": news, "summary": "new verdicts, adoptions and papercut answers of this agent, nothing when nothing is new (the turn-start hook runs it)",
     "refusals": []},
]
