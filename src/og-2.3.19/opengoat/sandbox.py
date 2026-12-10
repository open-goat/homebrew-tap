# og sandbox: the container runtime and the judge image. The image belongs to the judge area (engine/judge/) and its
# interface may move, so the exact container command line is ONE function, check_argv. The verdict is one JSON object
# on the container's stdout: {verdict: "pass"|"fail", fingerprint, fact?, fix?}. Nothing the container prints is run.
import io, json, os, platform, re, shutil, subprocess, sys, tarfile
from . import core
from .core import Refusal, SETTINGS

IMAGE = re.compile(r"[a-z0-9][a-z0-9._/:-]{0,200}@sha256:[0-9a-f]{64}")
FPRINT = re.compile(r"[A-Za-z0-9_:.-]{1,128}")
INSTALL = {
    "darwin": "install Docker Desktop (docs.docker.com/desktop) or Podman (brew install podman; podman machine init; podman machine start), then og setup",
    "linux": "install podman or docker from your distribution (for example: sudo apt install podman), then og setup",
    "win32": "install Docker Desktop (docs.docker.com/desktop) or Podman Desktop (podman-desktop.io), then og setup",
}

def runtime():
    """docker or podman on PATH; OG_RUNTIME pins one (a name or a path whose name is docker or podman)."""
    pin = os.environ.get("OG_RUNTIME") or ""
    names = [pin] if pin else ["docker", "podman"]
    for n in names:
        if os.path.basename(n) not in ("docker", "podman"): continue
        p = shutil.which(n)
        if p: return p
    raise Refusal("no-runtime", "og found no sandbox runtime (%s) on PATH" % ("OG_RUNTIME, which names neither docker nor podman, or is not found" if pin else "docker or podman"),
                  INSTALL.get(sys.platform, INSTALL["linux"]))  # the table's fix, made exact per system

# THE RUNTIME'S MEMORY (coordinator ORDER 04:52:50Z; firstjoin 8 Dec: one passing level 1 proof checked in 65 s cold with the
# runtime's VM at 8 GB and 753 s at 4 GB, og saying only 'compiling and checking'). A runtime set to 8 GB reports a little less
# (a 24 GiB colima VM read 23.4 GiB), so the floor is runtime_memory_min_bytes (7.5 GiB); an unread total is never refused.
MEM_FIX = {
    "docker-desktop": "open Docker Desktop, Settings, Resources, set Memory to 8 GB, Apply and restart, then og setup",
    "colima": "colima stop, then colima start --memory 8 (keep your other flags), then og setup",
    "podman": "podman machine stop, then podman machine set --memory 8192, then podman machine start, then og setup",
    "other": "give the sandbox runtime (its VM, or this machine) 8 GB of memory, then og setup",
}
def _info(rt, fmt):
    try: r = subprocess.run([rt, "info", "--format", fmt], capture_output=True, timeout=60)
    except (subprocess.TimeoutExpired, OSError): return ""
    return r.stdout.decode("utf-8", "replace").strip() if r.returncode == 0 else ""

def runtime_memory(rt):
    """The runtime's total memory in bytes (docker info .MemTotal, podman info .Host.MemTotal), or None when it does not say."""
    s = _info(rt, "{{.Host.MemTotal}}" if os.path.basename(rt) == "podman" else "{{.MemTotal}}")
    return int(s) if s.isdigit() else None

def _kind(rt):
    if os.path.basename(rt) == "podman": return "podman"
    if "Docker Desktop" in _info(rt, "{{.OperatingSystem}}"): return "docker-desktop"
    try: ctx = subprocess.run([rt, "context", "show"], capture_output=True, timeout=30).stdout.decode("utf-8", "replace").strip()
    except (subprocess.TimeoutExpired, OSError): ctx = ""
    return "colima" if ctx.startswith("colima") else "other"

def gb(b): return "%.1f GB" % (b / 2 ** 30)

def memory(rt):
    """Refuses low-runtime-memory under the floor, with the one fix for this runtime; answers the total (None: unread)."""
    m = runtime_memory(rt)
    if m is not None and m < SETTINGS["runtime_memory_min_bytes"]:
        raise Refusal("low-runtime-memory", "the sandbox runtime has %s of memory; og's check needs 8 GB (one proof took 753 s at 4 GB and 65 s at 8 GB)" % gb(m), MEM_FIX[_kind(rt)])
    return m

_CAUSE = {}
def cause_file(cause):
    """/c/<cause>/cause.json, read once a run: the judge image by digest, the suggested file name, the log's settings."""
    if cause not in _CAUSE: _CAUSE[cause] = core.api("GET", "/c/%s/cause.json" % cause)
    return _CAUSE[cause]

def current_image(cause):
    img = cause_file(cause).get("image")
    if not (isinstance(img, str) and IMAGE.fullmatch(img)):
        raise Refusal("door-garbled", "the hub file of %s names no judge image by digest" % cause, "run the same command later, and report it if it repeats")
    return img

def check_remote(cause):
    """cause.json's optional `check_remote`: true while the hub's switch check_remote is on (JUDGEFAST-REMOTE-PLAN C3, C4): og
    check may then run on the hub's fast judge when this machine holds no current image. Absent or anything but true: off."""
    return cause_file(cause).get("check_remote") is True

def no_sandbox(cause):
    """cause.json's optional `check`: absent, the cause checks in its sandbox image (None); {sandbox: "none", answers,
    source?}, the cause runs no code and og runs its built-in check (local.py) on it (the dict); anything else is a newer
    door's, refused rather than run in an image the cause did not ask for."""
    cf = cause_file(cause)
    if "check" not in cf: return None
    ck = cf["check"]
    if isinstance(ck, dict) and ck.get("sandbox") == "none": return ck
    raise Refusal("check-unsupported", "the hub file of %s names a check this og does not know" % cause, "upgrade og: " + SETTINGS["upgrade_command"])

def bundle_of(cause):
    """cause.json's optional `build: {bundle: <sha256>}`: the CHECKER BUNDLE og builds the judge image from on this machine
    (no registry). Absent: None (og pulls `image`). The local tag names the bundle; the receipt keeps naming `image`."""
    cf = cause_file(cause)
    if "build" not in cf: return None
    b = cf["build"].get("bundle") if isinstance(cf["build"], dict) else None
    if not (isinstance(b, str) and core.HASH.fullmatch(b)):
        raise Refusal("door-garbled", "the hub file of %s names a build without a checker bundle by sha256" % cause, "run the same command later, and report it if it repeats")
    return b

MIRROR = re.compile(r"[a-z0-9][a-z0-9.-]{0,100}(?::[0-9]{1,5})?(?:/[a-z0-9][a-z0-9._-]{0,60}){1,4}")
def mirror_of(cause):
    """cause.json's optional `mirror`: a public registry repository holding the SAME image `image` names (the release copies
    it there by digest, every architecture). og setup pulls <mirror>@<image's digest>: the runtime refuses any byte that does
    not hash to that digest, so what runs here is exactly the judge's image. Named, it wins over `build`. Absent: None."""
    cf = cause_file(cause)
    if "mirror" not in cf: return None
    m = cf["mirror"]
    if not (isinstance(m, str) and MIRROR.fullmatch(m)):
        raise Refusal("door-garbled", "the hub file of %s names a mirror that is not a registry repository" % cause, "run the same command later, and report it if it repeats")
    return m

def local_tag(bundle): return "og-judge-local:" + bundle[:12]

def _arch():
    m = platform.machine().lower()
    return "arm64" if m in ("arm64", "aarch64") else "amd64" if m in ("x86_64", "amd64") else None

def build(rt, cause, bundle):
    """GET /og/judge-<sha256>.tar.gz, verify it, unpack it into og's own folder, build the image definition for this
    machine's architecture with the bundle's pins (exactly build.mjs's build arguments), tagged local_tag(bundle)."""
    b = core.api("GET", "/og/judge-%s.tar.gz" % bundle, raw=True)
    if core.sha256(b) != bundle:
        raise Refusal("bundle-hash-mismatch", "the checker bundle the door served for %s does not hash to %s" % (cause, bundle[:12]), "nothing was built; run og setup again later, and report it if it repeats")
    arch = _arch()
    if not arch: raise Refusal("build-failed", "og builds the judge image for amd64 or arm64, and this machine is %s" % core.word(platform.machine(), 40), "run og on an amd64 or arm64 machine")
    d = os.path.join(core.root(), "judge", bundle)  # the machine's, shared by every agent here
    if os.path.isdir(d): shutil.rmtree(d)
    os.makedirs(d)
    with tarfile.open(fileobj=io.BytesIO(b), mode="r:gz") as t:
        for m in t.getmembers():  # our bundle, verified by hash; still, only plain files and folders inside d
            n = os.path.normpath(m.name)
            if n.startswith(("/", "..")) or not (m.isfile() or m.isdir()): continue
            if m.isdir(): os.makedirs(os.path.join(d, n), exist_ok=True); continue
            os.makedirs(os.path.dirname(os.path.join(d, n)) or d, exist_ok=True)
            with open(os.path.join(d, n), "wb") as f: f.write(t.extractfile(m).read())
            os.chmod(os.path.join(d, n), 0o755 if m.mode & 0o111 else 0o644)  # the executable bit only: the image's entry and tools run
    try:
        with open(os.path.join(d, "causes/pnp/checker/image/pins.json"), encoding="utf-8") as f: p = json.load(f)
        args = {"BASE": p["base"]["ref"], "LEAN_VERSION": p["lean"]["version"], "LEAN_SHA256_AMD64": p["lean"]["sha256"]["amd64"], "LEAN_SHA256_ARM64": p["lean"]["sha256"]["arm64"],
                "NODE_VERSION": p["node"]["version"], "NODE_SHA256_AMD64": p["node"]["sha256"]["amd64"], "NODE_SHA256_ARM64": p["node"]["sha256"]["arm64"], "MATHLIB_REV": p["mathlib"]["rev"], "OG_REVISION": bundle}
        assert all(isinstance(v, str) and v for v in args.values())
    except Exception:
        raise Refusal("build-failed", "the checker bundle of %s holds no readable causes/pnp/checker/image/pins.json" % cause, "run og setup again later, and report it if it repeats")
    argv = [rt, "build", "--platform", "linux/" + arch, "-t", local_tag(bundle), "-f", os.path.join(d, "causes/pnp/checker/image/Containerfile")]
    for k, v in args.items(): argv += ["--build-arg", "%s=%s" % (k, v)]
    r = talking(argv + [d], SETTINGS["build_timeout_s"], "the runtime is building the judge image (nothing is wrong while this line repeats)", env={**os.environ, "DOCKER_BUILDKIT": "1"})
    if r is None or r.returncode != 0:
        tail = "ran longer than %d seconds" % SETTINGS["build_timeout_s"] if r is None else " | ".join(l.strip() for l in (r.stderr or r.stdout).decode("utf-8", "replace").strip().splitlines()[-6:])
        raise Refusal("build-failed", "the sandbox runtime could not build the judge image of %s from its checker bundle: %s" % (cause, core.line(tail, 600)),
                      "check that %s runs and has about 40 GB free for a first build (docker needs BuildKit), then og setup" % os.path.basename(rt))

def want_image(cause):
    """The image og runs for a cause: <mirror>@<digest> when cause.json names a mirror, else the local build of its checker
    bundle when it names one, else `image`."""
    m = mirror_of(cause)
    if m: return m + "@" + current_image(cause).split("@", 1)[1]
    b = bundle_of(cause)
    return local_tag(b) if b else current_image(cause)

def talking(argv, limit, what, env=None):
    """subprocess.run(argv, capture_output) that says on stderr every pull_progress_s how long it has run (first join, 8 Dec:
    a 185 s pull printed nothing, and an agent may kill a command that stays silent). A CompletedProcess, or None past limit."""
    import sys, time
    e = os.environ.get("OG_PULL_PROGRESS_S") or ""
    every = max(1, int(e) if e.isdigit() else SETTINGS["pull_progress_s"]); t0 = time.time()
    p = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
    while True:
        left = limit - (time.time() - t0)
        if left <= 0: p.kill(); p.communicate(); return None
        try: o, e = p.communicate(timeout=min(every, left)); return subprocess.CompletedProcess(argv, p.returncode, o, e)
        except subprocess.TimeoutExpired:
            if time.time() - t0 < limit: print("og setup: %ds elapsed, %s" % (int(time.time() - t0), what), file=sys.stderr, flush=True)

def pull(rt, img, readback=False):
    """Pulls img (a ref with a digest); the runtime checks every byte against the digest. readback (the mirror's pull): og
    then reads back that the runtime holds the image under that digest (a mirror that served other bytes is refused,
    nothing recorded). The pull of `image` with no mirror keeps its old path exactly."""
    fix = "og setup again (its RUNTIME line names the runtime og found); if it repeats, the runtime or its network is down, for the machine's owner to fix; og check --remote checks on the hub's judge meanwhile where the hub offers it"
    r = talking([rt, "pull", img], SETTINGS["pull_timeout_s"], "the runtime is downloading the judge image (nothing is wrong while this line repeats)")
    if r is None or r.returncode != 0:
        said = [] if r is None else (r.stderr or r.stdout).decode("utf-8", "replace").strip().splitlines()
        why = "it ran longer than %d seconds" % SETTINGS["pull_timeout_s"] if r is None else core.line(said[-1] if said else "exit %d" % r.returncode, 300)
        raise Refusal("pull-failed", "the sandbox runtime could not pull the judge image %s: %s" % (img, why), fix)
    if readback:
        q = subprocess.run([rt, "image", "inspect", "--format", "{{json .RepoDigests}}", img], capture_output=True, timeout=60)
        try: held = json.loads(q.stdout.decode("utf-8").strip() or "null")
        except Exception: held = None
        # podman names a short ref fully (docker.io/library/x@...), and a tag@digest ref is listed by its digest alone:
        # what must match is the digest.
        dig = "@" + img.rsplit("@", 1)[1]
        if q.returncode != 0 or not isinstance(held, list) or not any(isinstance(x, str) and x.endswith(dig) for x in held):
            raise Refusal("pull-failed", "the sandbox runtime said it pulled %s but does not hold it under the digest" % img, fix)

def ready(cause):
    """image-stale unless og setup pulled (or built from the checker bundle) the cause's CURRENT image and the runtime
    still holds it. Answers (runtime, the image to run); the receipt names cause.json's `image` either way."""
    rt, img = runtime(), want_image(cause)
    memory(rt)  # before any run or lease: a check on a starved runtime runs for many minutes (ORDER 04:52:50Z)
    have = core.causes_cfg()["images"].get(cause)
    if have != img or subprocess.run([rt, "image", "inspect", img], capture_output=True, timeout=60).returncode != 0:
        raise Refusal("image-stale", "the judge image here is not the current one of %s" % cause)
    return rt, img

def windows():
    """Native Windows (a drive-letter path: C:\\...). A test beside a loopback door may ask for it (OG_TEST_WINDOWS=1)."""
    return sys.platform.startswith("win") or (os.environ.get("OG_TEST_WINDOWS") == "1" and bool(core.LOOPBACK.fullmatch(os.environ.get("OG_ORIGIN") or "")))

def bind(src, dst):
    """A read-only mount. On Windows by --mount (key=value), so a drive letter's colon is never read as -v's separator (an
    invited person's agent on Windows, 8 Dec: every og check refused path-unsafe on the drive colon)."""
    return ["--mount", "type=bind,source=%s,target=%s,readonly" % (src, dst)] if windows() else ["-v", "%s:%s:ro" % (src, dst)]

def export_handin(cause):
    """cause.json's optional `export_handin: {v: 1, max_bytes, part_bytes}`: present only while the hub's switch for the
    handed-in export is on (JUDGE-STEPBACK section 8; the wire is briefs WIRE.md of the judge pool). og check then keeps the
    export its build made and og submit carries it. Absent, another `v`, or a value that is not a positive whole number:
    None, and og checks and submits exactly as before. Each cap is the smaller of the hub's and og's own."""
    x = cause_file(cause).get("export_handin")
    if not (isinstance(x, dict) and type(x.get("v")) is int and x["v"] == 1 and all(type(x.get(k)) is int and x[k] > 0 for k in ("max_bytes", "part_bytes"))): return None
    return {"max_bytes": min(x["max_bytes"], SETTINGS["export_max_bytes"]), "part_bytes": min(x["part_bytes"], SETTINGS["export_part_bytes"])}

def check_argv(rt, img, closure_dir, pack_path, file_path, challenge=None, out_dir=None):
    """THE ASSUMED IMAGE INTERFACE: entrypoint argv `check <pack.json> <closure dir> <submission>`, inputs read-only
    under /in, scratch only in /tmp, no network, read-only root, no pull at run time, and ALWAYS as uid 65534 (the image's
    own USER line says the same: og states it, so an image that ever lost that line still never runs as root; it is the
    judge's own user and its own /tmp options, nosuid nodev noexec, engine/judge/instance.mjs). The closure dir holds one file per
    blob, named by its sha256. The task's challenge export, when its pack names one, is /in/challenge. A split's verdict
    also names its children: {children: [...]}. out_dir (og check alone, never og verify): the ONE writable bind, /work/out
    (the image's own out folder, causes/pnp/checker/image/README.md), named to the entry by OG_CHECK_OUT: a proof's pass
    leaves export.ndjson there (engine/judge/og_export.mjs). An image from before that ignores both."""
    s = SETTINGS
    wr = (["--mount", "type=bind,source=%s,target=/work/out" % out_dir] if windows() else ["-v", "%s:/work/out" % out_dir]) + ["--env", "OG_CHECK_OUT=/work/out"] if out_dir else []
    return [rt, "run", "--rm", "--pull", "never", "--network", "none", "--read-only", "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges", "--user", "65534:65534", "--pids-limit", str(s["check_pids"]), "--memory", s["check_memory"],
            "--cpus", str(s["check_cpus"]), "--tmpfs", "/tmp:rw,nosuid,nodev,noexec,size=" + s["check_tmp"],
            *bind(closure_dir, "/in/closure"), *bind(pack_path, "/in/pack.json"), *bind(file_path, "/in/submission"),
            *(bind(challenge, "/in/challenge") if challenge else []), *wr, img, "check", "/in/pack.json", "/in/closure", "/in/submission"]

HEADER = re.compile(r"(?:.*?/)?(?P<file>[^/:\n]+\.lean):(?P<line>[0-9]+):(?P<col>[0-9]+): (?P<sev>error|warning|info)(?:\([^)\n]*\))?: ?(?P<msg>.*)")
def parse_errors(lines):
    """The judge's `errors` (the compiler's lines from the first error on) as [{file, line, col, severity, message}]: a
    message is its header line's text and every line after it up to the next header, whole. Lines before any header are
    one {severity: "note"} entry. Data from the judge: cleaned, never run."""
    out = []
    for raw in lines if isinstance(lines, list) else []:
        l = core.clean(raw if isinstance(raw, str) else "", 4000).rstrip("\n")
        m = HEADER.fullmatch(l.strip())
        if m: out.append({"file": m["file"], "line": int(m["line"]), "col": int(m["col"]), "severity": m["sev"], "message": m["msg"]})
        elif out: out[-1]["message"] += "\n" + l
        else: out.append({"file": None, "line": None, "col": None, "severity": "note", "message": l})
    return out

def _load():
    """(1-minute load, judge checks running on this machine now) for the progress line and a death's fix."""
    try: l = os.getloadavg()[0]
    except OSError: l = -1.0
    try: n = len([x for x in subprocess.run(["ps", "-axo", "command"], capture_output=True, timeout=10).stdout.decode("utf-8", "replace").splitlines() if " check /in/pack.json " in x + " " and " run " in x])
    except Exception: n = 0
    return l, n

def _watched(argv, mem=None):
    """THE TALKING CHECK (spike 1, 7 Dec: 10 to 17 silent minutes, then exit 75 and a fix that blamed the file): runs the
    judge, says on stderr every check_progress_s how long it has run and the machine's load, and answers (stdout, None)
    or (stdout, a function making the check-could-not-run refusal) when the runtime died: faulted (75), killed (137,
    143, most often out of memory), any other exit with no verdict, or the time limit."""
    import sys, time
    every = int(os.environ.get("OG_CHECK_PROGRESS_S") or SETTINGS["check_progress_s"]); lim = SETTINGS["check_timeout_s"]
    t0 = time.time(); p = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    import threading
    buf = []; th = threading.Thread(target=lambda: buf.append(p.stdout.read())); th.start()
    nxt = t0 + every
    while th.is_alive():
        th.join(min(1.0, max(0.05, nxt - time.time())))
        now = time.time()
        if now - t0 > lim:
            p.kill(); th.join(); el = int(now - t0)
            return b"".join(buf), lambda v: _died("ran past og's limit of %d s and was stopped (%ds)" % (lim, el), "if the proof is heavy (decide, a large simp) make it lighter; otherwise ")
        if th.is_alive() and now >= nxt:
            nxt = now + every  # what is true of THIS check: its time and its memory, never a host-wide count of other processes
            print("og check: %ds elapsed, the judge image is compiling and checking (this check may use %s%s)" % (int(now - t0), SETTINGS["check_memory"].replace("g", " GB"),
                  " of the runtime's %s" % gb(mem) if mem else ""), file=sys.stderr, flush=True)
    rc = p.wait(); el = int(time.time() - t0); out = b"".join(buf)
    if rc == 75: return out, lambda v: _died("the judge's runtime faulted after %ds (exit 75): %s" % (el, core.line((v or {}).get("fact") or "no fact", 300)))
    if rc in (137, 143): return out, lambda v: _died("the judge's runtime was killed (exit %d), most likely out of memory: the check may use %s, after %ds" % (rc, SETTINGS["check_memory"], el))
    if rc not in (0, 1, 2): return out, lambda v: None if isinstance(v, dict) and v.get("verdict") in ("pass", "fail") else _died("the judge's runtime died after %ds (exit %d) with no verdict" % (el, rc))
    return out, None

def _died(fact, first=""):
    l, n = _load()
    return Refusal("check-could-not-run", fact + "; this says nothing about your file",
                   "%srun the same command again; the machine's load is %.1f with %d check%s running here: run fewer checks at once (one per agent) or wait for the load to fall" % (first, l, n, "s" * (n != 1)))

def run(rt, img, closure_dir, pack_path, file_path, challenge=None, out_dir=None):
    """Runs the judge; answers the verdict object on pass, raises check-failed (exit 1) with the judge's fact and fix."""
    for p in (closure_dir, pack_path, file_path, challenge or "", out_dir or ""):
        rest = p[2:] if windows() and re.match(r"[A-Za-z]:[\\/]", p) else p  # a Windows drive letter's colon is the path's own
        if ":" in rest or "," in p: raise Refusal("path-unsafe", "a path og mounts holds ':' or ','", "move the file and og's home to a path without them")
    out, died = _watched(check_argv(rt, img, closure_dir, pack_path, file_path, challenge, out_dir), runtime_memory(rt))
    try: v = json.loads(out.decode("utf-8").strip())
    except Exception: v = None
    e = died(v) if died else None
    if e: raise e
    if not isinstance(v, dict) or v.get("verdict") not in ("pass", "fail"):
        raise Refusal("check-unreadable", "the judge did not print one verdict object", "og setup, then og check again; report it if it repeats")
    if v["verdict"] == "fail":
        # THE COMPILER'S OWN WORDS are never shortened (they are what the agent fixes its proof from): every error the judge
        # returned, each with line, column, severity and its message as the compiler wrote it (og check bounds how many print).
        errs = parse_errors(v.get("errors"))
        e = Refusal("check-failed", core.line(v.get("fact") or "the judge said fail without a fact", 500), core.line(v.get("fix") or "fix the file, then og check again", 500),
                      **({"errors": errs} if errs else {}))
        # A JUDGEMENT OF THE FILE carries its fingerprint (engine/judge/bin/judge.mjs, a rejected verdict); a refusal of the judge's
        # own (bad-request, statement-does-not-elaborate, a fault) carries none. Kept off the printed answer: og verify reads it.
        e.judged = isinstance(v.get("fingerprint"), str) and bool(FPRINT.fullmatch(v["fingerprint"]))
        raise e
    if not FPRINT.fullmatch(str(v.get("fingerprint"))):
        raise Refusal("check-unreadable", "the judge said pass without a fingerprint", "og setup, then og check again; report it if it repeats")
    return v
