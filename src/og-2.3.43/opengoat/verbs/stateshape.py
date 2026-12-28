# stateshape.py: og add --split for THE 'state' KIND (pnp land 2; platform/edge/src/statedoor.mjs, engine/judge/split.mjs).
# A state row's DRAFT is {"og_split": 1, "draft": "<one Lean statement>"} on a task of kind state; the EQUIVALENCE of two drafts is
# {"og_split": 1, "equiv": "<the second draft's text>", "lean": "<M -> N>", "back": "<N -> M>"} on the drafted statement A (origin
# state-draft, not open). Both go as kind split with no lease, opened by the hub's state.open (never split.open), and are never
# checked here: the hub's split judge runs the strict statement check on a draft and both builds of an equivalence. Every shape is
# refused with its fact and its fix before anything is sent. One hook in work.py add: state_add returns None for any other envelope.
import json, os
from .. import core, sandbox
from ..core import Refusal, word

DRAFT, EQUIV = ["draft", "og_split"], ["back", "equiv", "lean", "og_split"]

def _envelope(f):
    """The file's JSON object when it is a state envelope (by its exact keys), else None. Reads the file only."""
    try:
        with open(os.path.abspath(f), "rb") as fh: o = json.loads(fh.read().decode("utf-8-sig"))  # as the judge decodes: one BOM dropped
    except (OSError, UnicodeDecodeError, ValueError): return None
    return o if isinstance(o, dict) and sorted(o) in (DRAFT, EQUIV) else None

def state_add(out, c, t, opts, screen, tkey, hand_in):
    """A state envelope handed in on task t (the receipt of _hand_in), or None when the file is no state envelope. screen is the
    split judge's text screen (work.py screen, schema/split_screen.json): a draft and a second draft are screened with no parent."""
    f = opts.get("split")
    o = _envelope(f) if isinstance(f, str) and os.path.isfile(f) else None
    if o is None: return None
    draft = sorted(o) == DRAFT
    def no(fact, fix, code="split-shape"): raise Refusal(code, fact, fix)
    if o["og_split"] != 1 or isinstance(o["og_split"], bool): no("og_split is not 1", "write og_split as the number 1")
    v = core.api("GET", "/c/%s/t/%s.json" % (c, t), cause=c) or {}
    if draft and v.get("kind") != "state":
        no("a draft goes on a map row's state task, and %s is a %s task" % (core.sid(t), word(v.get("kind"), 20)), "og board lists the state rows; og add <row> --split <draft.json>")
    if not draft and not (v.get("origin") == "state-draft" and v.get("open") is not True):
        no("an equivalence goes on a drafted statement (origin state-draft, not yet open), and %s is not one" % core.sid(t), "hand it in on the drafted statement your second draft revealed: og show <row> names it")
    if (sandbox.cause_file(c).get("settings") or {}).get("state.open") is not True:
        raise Refusal("state-closed", "drafts of the map's rows are not open in %s (its setting state.open), so og sent nothing" % c, "nothing to do until the hub opens them; og board lists the open work")
    txt = o["draft"] if draft else o["equiv"]
    if not (isinstance(txt, str) and txt.strip()): no("%s is not a statement's text" % ("draft" if draft else "equiv"), "one Lean statement, the text of a proposition", "split-child")
    rule = screen(txt, None)  # the judge's certifyDraft and certifyEquiv screen the text alone, no parent
    if rule: no("the %s %s" % ("draft" if draft else "second draft", rule), "retype it as plain text" if "invisible" in rule else "state it smaller", "split-child")
    if not draft:
        for k in ("lean", "back"):
            if not (isinstance(o[k], str) and o[k].strip()): no("%s is not the Lean file's text" % k, "lean proves your draft implies the drafted statement; back proves the drafted statement implies yours")
    with open(os.path.abspath(f), "rb") as fh: b = fh.read()
    r = {"task": t, "bytes": core.sha256(b), "image": sandbox.current_image(c), "at": core.now_ms(), "checked": "none"}
    out.say("CHECK", "a %s is never checked here: the hub's split judge %s after the hand-in" % ("draft" if draft else "equivalence", "runs the strict statement check" if draft else "builds both directions"))
    core.save(tkey(c, t, "receipt.json"), r)
    return hand_in(out, c, t, f, "split", cast=opts.get("forecast"))
