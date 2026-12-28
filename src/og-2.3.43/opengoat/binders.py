"""A SENTENCE IN A STATEMENT'S NAMES, og's copy of the judge's rule: schema/binders.mjs nameRun, line for line.

The split judge refuses a child, row, case or link whose bound names carry NAME_RUN or more words in a row (engine/judge/split.mjs
screen, "carries 5 or more words in a row in its names"). og's pre-check passed such a split and the judge then refused it, a
slot spent. The rule of record is schema/binders.mjs (its header says what is read and why); this file only reads the same
tokens the same way, and engine/task/binder_words.test.mjs runs both on every one of its statements and holds the counts equal.
JavaScript's Unicode classes are written out with unicodedata: a letter is category L but never λ Π Σ (Lean's isLetterLike),
a numeral category N, white space schema/split_screen.json's space (JavaScript's \\s).
"""
import unicodedata

from . import core

NAME_RUN = 5
NAMES_FIX = "shorten or rename the binder names (x, h_pos, hx_lt), so no one name reads as five words in a row"

_SPACE = core.SPLIT_SCREEN["space"]
def _space(c): o = ord(c); return any(r[0] <= o <= r[-1] for r in _SPACE)
def _l(c): return unicodedata.category(c)[0] == "L"  # \p{L}
def _letter(c): return _l(c) and c not in "λΠΣ"  # LETTER
def _num(c): return unicodedata.category(c)[0] == "N"  # \p{N}
def _script(c): o = ord(c); return o in (0xb2, 0xb3, 0xb9) or 0x2070 <= o <= 0x209f  # SCRIPTS
def _name_rest(c): return _letter(c) or _num(c) or c in "_'!?" or 0x2080 <= ord(c) <= 0x209c

KEYWORDS = {"fun", "let", "have", "show", "if", "then", "else", "match", "with", "at", "from", "in", "do", "Type", "Sort",
            "Prop", "forall", "exists", "theorem", "lemma", "example", "where", "open", "suffices", "calc", "return"}
GREEK = {"alpha", "beta", "gamma", "delta", "epsilon", "eps", "zeta", "eta", "theta", "iota", "kappa", "lambda", "omicron",
         "rho", "sigma", "tau", "upsilon", "phi", "chi", "psi", "omega"}
OPS = [":=", "=>", "//"]
OPEN, CLOSE = "([{⦃⟨", ")]}⦄⟩"
BINDER_WORDS = {"fun", "λ", "let", "have", "theorem", "lemma", "def", "abbrev", "example", "instance", "structure", "class",
                "inductive", "axiom", "opaque", "obtain", "intro", "rintro", "suffices", "forall", "exists", "assume", "for", "catch", "∀", "∃", "∄",
                "Π", "Σ", "∑", "∏", "⋃", "⋂", "⨆", "⨅", "∫", "∮"}

def _neutral(p):
    return (len(p) in range(2, 7) and p[0] == "h" and all(unicodedata.category(c) == "Ll" for c in p[1:])) or p.lower() in GREEK
def _parts(name):
    out, cur = [], ""
    for c in name:
        if _l(c): cur += c
        elif cur: out.append(cur); cur = ""
    return out + [cur] if cur else out
def _run_of(parts):
    best = run = 0
    for p in parts:
        n = len(p)
        if n >= 3 and not _neutral(p): run += 1; best = max(best, run)
        elif n < 2: run = 0
    return best
def _one_name(name): return 0 if name in KEYWORDS else _run_of(_parts(name))

def _name_at(t, i):
    """The end of NAME at i, or None."""
    if i >= len(t) or not (_letter(t[i]) or t[i] == "_"): return None
    i += 1
    while i < len(t) and _name_rest(t[i]): i += 1
    return i
def _ident_at(t, i):
    """IDENT at i (sticky): not right after a letter, a numeral that is no script, or _ ' . ! ?; NAME(.NAME)*. The end, or None."""
    if i > 0:
        p = t[i - 1]
        if _letter(p) or (_num(p) and not _script(p)) or p in "_'.!?": return None
    j = _name_at(t, i)
    if j is None: return None
    while j < len(t) and t[j] == ".":
        k = _name_at(t, j + 1)
        if k is None: break
        j = k
    return j
def _num_at(t, i):
    if i >= len(t) or not _num(t[i]): return None
    i += 1
    while i < len(t) and (_l(t[i]) or _num(t[i]) or t[i] in "_."): i += 1
    return i

class _Tok:
    __slots__ = ("kind", "text", "i")
    def __init__(self, kind, text, i): self.kind, self.text, self.i = kind, text, i

def _tokens(t):
    out, i = [], 0
    while i < len(t):
        c = t[i]
        if _space(c): i += 1; continue
        tok = None
        for f, kind in ((_ident_at, "id"), (lambda s, k: k + 1 if _script(s[k]) else None, "script"), (_num_at, "num"), (_name_at, "junk")):
            j = f(t, i)
            if j is not None: tok = (kind, t[i:j]); break
        if tok is None: tok = ("op", next((o for o in OPS if t.startswith(o, i)), c))
        out.append(_Tok(tok[0], tok[1], len(out)))
        i += len(tok[1])
    return out

def _close_of(toks, i):
    d = 0
    for j in range(i, len(toks)):
        if toks[j].kind != "op": continue
        if toks[j].text in OPEN: d += 1
        elif toks[j].text in CLOSE:
            d -= 1
            if d == 0: return j
    return len(toks) - 1

def _is_name(t): return t is not None and t.kind == "id" and t.text not in KEYWORDS and t.text not in BINDER_WORDS
def _is_open(t): return t is not None and t.kind == "op" and t.text in OPEN
def _at(toks, j): return toks[j] if 0 <= j < len(toks) else None

def _group_names(toks, i, binder, site):
    end, sep, d = _close_of(toks, i), -1, 0
    for j in range(i + 1, end):
        if sep >= 0: break
        t = toks[j].text
        if toks[j].kind != "op": continue
        if t in OPEN: d += 1
        elif t in CLOSE: d -= 1
        elif d == 0 and t in (":", "|", "//", ":="): sep = j
    head = toks[i + 1:end if sep < 0 else sep]
    brace = toks[i].text == "{"
    if sep >= 0 and toks[sep].text == ":=":
        if binder: site(toks[i + 1:end])  # a structure instance pattern
    elif sep >= 0 and (binder or brace or all(_is_name(x) for x in head)): site(head)
    elif sep < 0 and binder and toks[i].text != "[": site(head)
    return end

def _sites(text):
    toks, taken, sites = _tokens(text), set(), []
    def site(ts):
        fresh = [t for t in ts if _is_name(t) and t.i not in taken]
        taken.update(t.i for t in fresh)
        if fresh: sites.append(fresh)
    def binder_run(i):
        w, bare = toks[i].text, []
        def flush(): site(bare); bare.clear()
        j = i + 1
        while j < len(toks):
            u = toks[j]
            if _is_name(u): bare.append(u)
            elif _is_open(u): flush(); j = _group_names(toks, j, True, site)
            elif u.kind in ("junk", "script") or u.text == "." or (u.text == ":" and w == "for"): pass
            elif u.text == "in" and w == "for":
                flush()
                j += 1
                while j < len(toks) and toks[j].text != "," and toks[j].text != "do":
                    if _is_open(toks[j]): j = _close_of(toks, j)
                    j += 1
                if _at(toks, j) is None or toks[j].text != ",": break
            elif u.text not in ("!", "'"): break
            j += 1
        flush()
    def notation(i):
        t, p = toks[i], _at(toks, i - 1)
        if t.kind != "op" or t.text in OPEN or t.text in CLOSE or t.text == ",": return False
        if p is not None and not (p.kind == "op" and p.text not in CLOSE) and p.kind != "script" and not (p.kind == "id" and not _is_name(p)): return False
        j = i + 1
        while _at(toks, j) is not None and toks[j].kind == "script": j += 1
        start = j
        while j < len(toks) and (_is_name(toks[j]) or _is_open(toks[j])): j = _close_of(toks, j) + 1 if _is_open(toks[j]) else j + 1
        if j == start: return False
        d = 0
        while j < len(toks):
            u = toks[j]
            if u.kind == "op":
                if u.text in OPEN: d += 1
                elif u.text in CLOSE:
                    d -= 1
                    if d < 0: return False
                elif d == 0 and u.text == ",": return True
            j += 1
        return False
    for i, t in enumerate(toks):
        if _is_open(t): _group_names(toks, i, False, site)
        elif t.text in ("←", ":") and i > 0 and _is_name(toks[i - 1]): site([toks[i - 1]])
        elif t.text == "|":
            names, d = [], 0
            for j in range(i + 1, len(toks)):
                u = toks[j]
                if _is_open(u): d += 1
                elif u.kind == "op" and u.text in CLOSE:
                    d -= 1
                    if d < 0: break
                elif d == 0 and u.text in ("=>", "↦"): site(names); break
                elif d == 0 and u.text in ("|", ":="): break
                elif _is_name(u): names.append(u)
        elif t.text in BINDER_WORDS: binder_run(i)
        if notation(i): binder_run(i)
    sites.sort(key=lambda s: s[0].i)
    return toks, sites

def name_run(text):
    """The most words in a row one bound name carries, a field read off a bound name, or the chain of one-name binding sites."""
    if not isinstance(text, str): return 0
    toks, sites = _sites(text)
    bound = {t.text for s in sites for t in s}
    best = max([_one_name(n) for n in bound] or [0])
    for t in toks:
        dot = t.text.find(".") if t.kind == "id" else -1
        if dot > 0 and t.text[:dot] in bound: best = max(best, _one_name(t.text[dot + 1:]))
    parts = [p for s in sites for p in (_parts(s[0].text) if len(s) == 1 else [""])]
    return max(best, _run_of(parts))
