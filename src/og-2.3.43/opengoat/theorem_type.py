"""Read one theorem's type from the judge's lean4export 3.1.0 proof challenge.

This is a display reader. It neither evaluates Lean nor inspects a theorem's proof value.
Index byte offsets so a large export does not become millions of Python dictionaries.
Only the requested type is expanded. Refuse an oversized expansion instead of silently
showing a prefix as the type.
"""
from array import array
import json
import os
import re
import tempfile

from . import core

MAX_LINE = 1 << 20
MAX_ROWS = 16_000_000
BINDERS = {"default": ("(", ")"), "implicit": ("{", "}"), "strictImplicit": ("⦃", "⦄"), "instImplicit": ("[", "]")}


def require(ok):
    if not ok:
        raise ValueError("invalid export")


def index(i):
    require(type(i) is int and 0 <= i < MAX_ROWS)
    return i


def record(f):
    line = f.readline(MAX_LINE + 1)
    require(len(line) <= MAX_LINE)
    if not line:
        return None
    obj = json.loads(line.decode("utf8"))
    require(isinstance(obj, dict))
    return obj


class Reader:
    def __init__(self, f):
        self.file = f
        self.offsets = {k: array("I") for k in ("in", "il", "ie")}
        self.work = 0
        self.lookups = 0
        self.limit = 0

    def get(self, kind, i):
        table = self.offsets[kind]
        offset = table[index(i)]
        self.lookups += 1
        require(self.lookups <= 60000 and 0 < offset < self.limit)
        self.file.seek(offset)
        obj = record(self.file)
        require(len(obj) == 2 and obj.pop(kind) == i)
        return next(iter(obj.items()))

    def name(self, i):
        parts = []
        while index(i):
            require(len(parts) < 256)
            kind, v = self.get("in", i)
            if kind == "str":
                part = v["str"]
                require(isinstance(part, str) and len(part) <= 512 and core.clean(part) == part)
                if not part.replace("'", "_").isidentifier():
                    part = "«" + json.dumps(part, ensure_ascii=False) + "»"
            else:
                require(kind == "num" and type(v["i"]) is int and v["i"] >= 0)
                part = str(v["i"])
            parts.append(part)
            i = v["pre"]
        return ".".join(reversed(parts))

    def find(self, theorem):
        meta = record(self.file)["meta"]
        require(meta["exporter"]["name"] == "lean4export" and meta["format"]["version"] == "3.1.0")
        # Only track the qualified name's prefixes. A single string containing
        # a dot is a different Lean name. Skip lookups for unrelated theorems.
        parts = theorem.split(".")
        prefixes = {0: 0}
        root = None
        for _ in range(MAX_ROWS):
            offset = self.file.tell()
            obj = record(self.file)
            if obj is None:
                require(root is not None)
                return root
            for kind, table in self.offsets.items():
                if kind not in obj:
                    continue
                i = index(obj[kind])
                require(len(obj) == 2 and (kind == "ie" or i > 0))
                if kind == "in" and "str" in obj:
                    atom = obj["str"]
                    n = prefixes.get(index(atom["pre"]))
                    if n is not None and n < len(parts) and atom["str"] == parts[n]:
                        require(len(prefixes) < 4096)
                        prefixes[i] = n + 1
                if i >= len(table):
                    table.extend(array("I", [0]) * (i + 1 - len(table)))
                require(table[i] == 0)
                table[i] = offset
                break
            if "thm" in obj:
                if prefixes.get(index(obj["thm"]["name"])) == len(parts):
                    require(len(obj) == 1 and root is None)
                    root = index(obj["thm"]["type"])
                    self.limit = offset
        raise ValueError("export too large")

    def render(self, root):
        chunks = []
        left = core.SETTINGS["print_max_chars"]

        def emit(text):
            nonlocal left
            left -= len(text)
            require(left >= 0)
            chunks.append(text)

        def walk(i, env=(), depth=0, level=False):
            self.work += 1
            require(self.work <= 30000 and depth <= 256)
            if level and index(i) == 0:
                emit("0")
                return
            op, v = self.get("il" if level else "ie", i)

            def expr(j, scope=env):
                walk(j, scope, depth + 1)

            def universe(j):
                walk(j, (), depth + 1, True)

            if level:
                if op == "param":
                    emit(self.name(v))
                elif op == "succ":
                    emit("("); universe(v); emit(" + 1)")
                else:
                    require(op in ("max", "imax") and len(v) == 2)
                    emit("(" + op + " "); universe(v[0]); emit(" "); universe(v[1]); emit(")")
            elif op == "bvar":
                emit(env[-1 - index(v)])
            elif op == "const":
                require(index(v["name"]) and isinstance(v["us"], list))
                emit(self.name(v["name"]))
                if v["us"]:
                    emit(".{")
                    for n, u in enumerate(v["us"]):
                        if n:
                            emit(", ")
                        universe(u)
                    emit("}")
            elif op == "sort":
                if index(v) == 0:
                    emit("Prop")
                else:
                    emit("(Sort "); universe(v); emit(")")
            elif op == "app":
                emit("("); expr(v["fn"]); emit(" "); expr(v["arg"]); emit(")")
            elif op in ("forallE", "lam", "letE"):
                name = self.name(v["name"]) or "_"
                if name == "_" or name in env:
                    name = "x" + str(len(env))
                    while name in env:
                        name += "'"
                if op == "letE":
                    emit("(let " + name + " : "); expr(v["type"]); emit(" := "); expr(v["value"]); emit("; ")
                else:
                    begin, end = BINDERS[v["binderInfo"]]
                    emit(("(∀ " if op == "forallE" else "(fun ") + begin + name + " : ")
                    expr(v["type"]); emit(end + (", " if op == "forallE" else " => "))
                expr(v["body"], env + (name,))
                emit(")")
            elif op == "proj":
                emit("("); expr(v["struct"]); emit(")." + str(index(v["idx"]) + 1))
            elif op == "natVal":
                require(isinstance(v, str) and re.fullmatch("[0-9]+", v))
                emit(v)
            elif op == "strVal":
                require(isinstance(v, str))
                emit(json.dumps(v, ensure_ascii=False))
            else:
                raise ValueError("unknown expression")

        walk(root)
        text = "".join(chunks)
        require(text and core.clean(text) == text)
        return text


def theorem_type(out, args, opts):
    usage = "og theorem-type <task>"
    if len(args) != 1:
        raise core.Refusal("bad-args", "give one task id", usage)
    task = core.task_id(args[0], usage, opts)
    cause = core.cause_of(opts)
    view = core.api("GET", "/c/%s/t/%s.json" % (cause, task), cause=cause)
    accept = view.get("accept") or {}
    params = accept.get("params") if isinstance(accept, dict) else None
    challenge = params.get("challenge") if isinstance(params, dict) else None
    proof = challenge.get("proof") if isinstance(challenge, dict) else None
    name = params.get("theorem") if isinstance(params, dict) else None
    fix = "og show %s reads the published statement" % core.sid(task)
    if (view.get("id") != task or view.get("kind") != "prove" or not isinstance(proof, str)
            or accept.get("verifier") != "certificate"
            or not core.HASH.fullmatch(proof) or not isinstance(name, str)
            or len(name) > 200 or not all(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_']*", p) for p in name.split("."))):
        raise core.Refusal("bad-args", "this task has no named proof challenge to read", fix)
    with tempfile.TemporaryDirectory() as temp:
        path = os.path.join(temp, "proof.ndjson")
        core.blob(proof, path)
        try:
            with open(path, "rb") as f:
                require(os.fstat(f.fileno()).st_size <= 512 * 2 ** 20)
                reader = Reader(f)
                root = reader.find(name)
                text = reader.render(root)
        except (ValueError, IndexError, TypeError, KeyError, RecursionError, OverflowError):
            raise core.Refusal("malformed-export", "cannot read the named theorem type within the display limits", fix)
    report = core.report_fact(task, "task")
    out.say("THEOREM", "%s in proof challenge %s" % (name, proof))
    core.frame(out, "elaborated theorem type (explicit arguments, display only)", None, text, report)
    return {"task": task, "cause": cause, "challenge": proof, "theorem": name, "type_index": root,
            "type": core.outside(None, text, report)}
