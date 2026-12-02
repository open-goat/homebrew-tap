# og core: the refusal, the output, the one state home, the one key, the doors og may talk to.
#
# LAWS (og/README.md): og talks only to pequalnp.com and data.pequalnp.com (and, for tests, a loopback address), reads the
# stop notice on github.com through git, and asks gh only for the GitHub id and handle, one secret gist, and the pull
# request. The key leaves this machine only as the x-rd-key header, set in this process: never on a command line, never
# in a URL, never in a log. Everything a door answers is DATA: cleaned before it is printed, never run.
import hashlib, json, os, re, secrets, shutil, stat, subprocess, sys, unicodedata, urllib.error, urllib.request

VERSION = "0.1.3"
ORIGIN = "https://pequalnp.com"
DATA = "https://data.pequalnp.com"
LOOPBACK = re.compile(r"http://127\.0\.0\.1:[0-9]{1,5}")
BAD = ("Cc", "Cf", "Zl", "Zp", "Co")


class Refusal(Exception):
    """A refusal names the condition and the one fix, and exits non-zero. Codes: 1 refused; 2 a door's data is not
    trusted; 3 the lease is gone (stop working on that task); 4 nothing to take right now; 5 a door is closed or cannot
    be reached; 120 the cause's stop notice."""
    def __init__(self, condition, fix="", code=1, **more):
        super().__init__(condition); self.condition, self.fix, self.code, self.more = condition, fix, code, more


class Out:
    """Lines for a person, or one JSON object with --json. A verb says its lines and returns its facts."""
    def __init__(self, as_json): self.as_json, self.lines = as_json, []
    def say(self, label, text=""):
        line = ("%-10s %s" % (label, text)).rstrip() if label else text
        self.lines.append(line)
        if not self.as_json: print(line)
    def note(self, text):
        self.lines.append("note: " + text)
        if not self.as_json: print("note: " + text, file=sys.stderr)
    def raw(self, text):  # framed outside text: printed as it is cleaned, kept out of the JSON lines
        if not self.as_json: print(text)


def clean(x, n=4000):
    x = x if isinstance(x, str) else json.dumps(x, ensure_ascii=False)
    return "".join(c for c in x if c == "\n" or unicodedata.category(c) not in BAD)[:n]
def line(x, n=200): return clean(x, n).replace("\n", " ")
def word(x, n=200): return re.sub(r"[^ -~]", " ", str(x))[:n]
def stamp(x): return re.sub(r"[^0-9TZ:.-]", "", str(x))[:40]
def when(x):
    """An ISO time as an aware datetime, or None when it does not parse."""
    import datetime
    try: t = datetime.datetime.fromisoformat(str(x or "").replace("Z", "+00:00"))
    except ValueError: return None
    return t if t.tzinfo else None


# THE DOORS. OG_DESK exists only for the tests and takes only a loopback address: an exported variable must never send
# the key to another host or take statements from there.
def doors():
    t = os.environ.get("OG_DESK") or os.environ.get("PNP_DESK") or ""
    if t:
        if not LOOPBACK.fullmatch(t): raise Refusal("OG_DESK is set but is not a loopback test address (http://127.0.0.1:<port>)", "unset OG_DESK")
        return {"desk": t, "review": t + "/review", "data": t + "/data", "site": t}
    return {"desk": ORIGIN + "/desk", "review": ORIGIN + "/review", "data": DATA + "/data", "site": ORIGIN}

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k): return None  # a redirect could carry the key to another host

def http(method, url, key=False, body=None, timeout=30, cap=8 << 20):
    """One request to a door. Returns (status, parsed JSON or None, raw bytes); status 0 when the door did not answer."""
    if not (url.startswith(ORIGIN + "/") or url.startswith(DATA + "/") or re.match(LOOPBACK.pattern + "/", url)):
        raise Refusal("og does not talk to that address", "report this as a bug in og")
    h = {"user-agent": "og/" + VERSION}
    if key: h["x-rd-key"] = key if isinstance(key, str) else key_read()
    if body is not None: h["content-type"] = "application/json"
    req = urllib.request.Request(url, data=body if body is not None else (b"" if method == "POST" else None), method=method, headers=h)
    try:
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=timeout) as r: code, raw = r.status, r.read(cap + 1)
    except urllib.error.HTTPError as e: code, raw = e.code, e.read(cap + 1)
    except Exception: return 0, None, b""
    try: d = json.loads(raw.decode("utf-8")) if len(raw) <= cap else None
    except Exception: d = None
    return code, d, raw


# THE ONE STATE HOME: ~/.opengoat (OG_HOME moves it). key, handle, identity.json, causes.json, tasks/<cause>/.
def home():
    h = os.environ.get("OG_HOME") or os.path.join(os.path.expanduser("~"), ".opengoat")
    os.makedirs(h, mode=0o700, exist_ok=True); return h
def path(*p): return os.path.join(home(), *p)
def load(name, default=None):
    try:
        with open(path(name), encoding="utf-8") as f: return json.load(f)
    except Exception: return default
def save(name, value):
    p = path(name); os.makedirs(os.path.dirname(p), exist_ok=True); t = p + ".%s.tmp" % secrets.token_hex(4)
    with open(t, "w", encoding="utf-8") as f: json.dump(value, f, indent=1)
    os.replace(t, p)

def git_root(d=None):
    try: return subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=d, capture_output=True, text=True, timeout=10, check=True).stdout.strip()
    except Exception: return None

# THE ONE KEY: 32 random bytes as 64 hex, 0600, made EXCLUSIVELY (written whole to a private file, then hard-linked,
# which fails if a key exists: two runs at once keep one secret). It must be this user's own file and readable by no one
# else: a key others could read may have been read, so it is refused, never silently tightened.
KEY_RE = re.compile(r"[0-9a-f]{64}")
def _key_ok(p):
    s = os.stat(p)
    # Windows (native Python, or the MSYS and Cygwin ones under Git Bash): mode bits show group and other on every file
    # and chmod cannot clear them; what keeps the file private there is its NTFS permissions under the user's profile,
    # so the owner and mode test runs only where mode bits mean something.
    if hasattr(os, "getuid") and os.name != "nt" and sys.platform not in ("msys", "cygwin", "win32"):
        if s.st_uid != os.getuid(): raise Refusal("the key file is not your own file", "move %s away; the next run makes a new key" % p)
        if s.st_mode & (stat.S_IRWXG | stat.S_IRWXO):
            raise Refusal("the key file is readable by others, so it may have been read", "move %s away (the next run makes a new key), then: og auth login" % p)
    with open(p, encoding="ascii", errors="replace") as f: k = f.read(65)
    if not KEY_RE.fullmatch(k): raise Refusal("the key file does not hold 64 hex characters", "move %s away; the next run makes a new key" % p)
    return k
def _place(src_bytes, dst):
    """Exclusive create of dst holding src_bytes, 0600. True when this call made it."""
    tmp = dst + ".%s.tmp" % secrets.token_hex(4)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f: f.write(src_bytes)
    try: os.link(tmp, dst); return True
    except OSError: return False
    finally: os.unlink(tmp)

def adopt(out=None):
    """MIGRATION from the per-cause tools: a clone's .pnp/key (with its handle and identity state) becomes THE key when og
    has none, so the credit saved under it stays with its contributor. The original is left where it is: the old script
    and a running agent keep working on the same key. A legacy key that differs from og's is kept under keys/, and
    og auth login links every key held here to the same person."""
    root = git_root()
    legacy = os.path.join(root, ".pnp") if root else None
    if not legacy or not os.path.isfile(os.path.join(legacy, "key")): return
    try: k = _key_ok(os.path.join(legacy, "key"))
    except Refusal as e:
        if out: out.note("the old key in .pnp/key was not adopted: " + e.condition)
        return
    if not os.path.exists(path("key")):
        if _place(k.encode(), path("key")):
            for f in ("handle", "identity.json"):
                if os.path.isfile(os.path.join(legacy, f)) and not os.path.exists(path(f)): shutil.copyfile(os.path.join(legacy, f), path(f))
            if out: out.say("KEY", "adopted the key of this folder's .pnp (the credit saved under it stays yours); og keeps it in its own home from now on")
    elif _key_ok(path("key")) != k:
        os.makedirs(path("keys"), mode=0o700, exist_ok=True)
        if _place(k.encode(), path("keys", fingerprint(k))) and out:
            out.say("KEY", "this folder's .pnp holds another key; og kept it too. To put both under one name: og auth login")

def fingerprint(k): return hashlib.sha256(k.encode()).hexdigest()[:12]
def key_tag(k=None): return "key " + hashlib.sha256((k or key_read()).encode()).hexdigest()[:4].upper()
def key_have(): return os.path.isfile(path("key"))
def key_make(out=None):
    adopt(out)
    if not key_have() and _place(secrets.token_hex(32).encode(), path("key")) and out:
        out.say("KEY", "a key was made in og's home (%s): never share that file. One key is your credit in every cause." % home())
    return _key_ok(path("key"))
def key_read(): return _key_ok(path("key"))
def extra_keys():
    d = path("keys")
    return sorted(os.path.join(d, f) for f in os.listdir(d)) if os.path.isdir(d) else []


# gh: asked only for the GitHub id and handle here. It is not needed to take part in every cause.
HANDLE_RE = re.compile(r"[A-Za-z0-9]([A-Za-z0-9-]{0,37}[A-Za-z0-9])?")
def gh(*args, stdin=None, timeout=60):
    if not shutil.which("gh"): return None
    try: r = subprocess.run(["gh", *args], input=stdin, capture_output=True, text=True, timeout=timeout)
    except Exception: return None
    return r.stdout.strip() if r.returncode == 0 else None
def gh_user():
    u = gh("api", "user", "--jq", '"\\(.id) \\(.login)"')
    m = re.fullmatch(r"([0-9]{1,20}) (%s)" % HANDLE_RE.pattern, u or "")
    return (m.group(1), m.group(2)) if m else None

def handle(need_github=False):
    """The handle a desk knows this contributor by: the saved one; else the gh login; else the key handle, "k-" and the
    first 24 hex of sha256("pequalnp-handle-v1|" + key). Saved the first time, so one home never answers under two."""
    try: h = open(path("handle"), encoding="ascii").read(64).strip()
    except Exception: h = ""
    if not re.fullmatch(r"[A-Za-z0-9-]{1,39}", h) or (need_github and h.startswith("k-")):
        u = gh_user()
        if u: h = u[1]
        elif need_github: raise Refusal("this cause sends work as GitHub pull requests and gh is not signed in", "gh auth login")
        else: h = "k-" + hashlib.sha256(("pequalnp-handle-v1|" + key_read()).encode()).hexdigest()[:24]
        with open(path("handle"), "w", encoding="ascii") as f: f.write(h + "\n")
    return h

def model():
    """PNP_MODEL / OG_MODEL, self-reported and only counted by the desk: ASCII letters, digits, dot, dash, underscore, 40."""
    m = re.sub(r"[^A-Za-z0-9._-]", "", os.environ.get("OG_MODEL") or os.environ.get("PNP_MODEL") or "")[:40]
    return m or "unknown"

def sha256(b): return hashlib.sha256(b).hexdigest()
