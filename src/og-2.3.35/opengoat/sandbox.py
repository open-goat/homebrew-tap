# og sandbox: the container runtime and the judge image. The image belongs to the judge area (engine/judge/) and its
# interface may move, so the exact container command line is ONE function, check_argv. The verdict is one JSON object
# on the container's stdout: {verdict: "pass"|"fail", fingerprint, fact?, fix?}. Nothing the container prints is run.
import io, json, os, platform, re, shutil, signal, stat, subprocess, sys, tarfile, tempfile
from contextlib import ExitStack
from pathlib import Path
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

# THE RUNTIME'S MEMORY (one passing level 1 proof checked in 65 s cold with the
# runtime's VM at 8 GB and 753 s at 4 GB, og saying only 'compiling and checking').
# ONE CAP, THE JUDGE'S: check_memory and check_cpus are the
# hub judge's own limits for the same check (causes/pnp/checker/adapter.mjs `limits`; og.test.mjs fails on any drift), so a
# proof never dies here of a cap the hub does not have, and a bigger cap here would only pass what the hub refuses. The
# runtime set to N GB reports a little less (a 24 GiB colima VM read 23.4 GiB), so one that reads 15/16 of the cap HOLDS it.
# UNDER IT, NEVER CUT (a proof that may pass on the hub is still worth handing in): from the floor runtime_memory_min_bytes (7.5
# GiB, a runtime set to 8 GB) up, og checks with the runtime's own room (its memory minus RUNTIME_OVERHEAD, one slot) and says
# so: a proof needing more may die here and still pass on the hub. Under the floor it is refused; an unread total never is.
def _bytes(v): return int(v[:-1]) * (2 ** 30 if v[-1] == "g" else 2 ** 20)
CHECK_BYTES = _bytes(SETTINGS["check_memory"]); CHECK_GB = CHECK_BYTES // 2 ** 30; HOLDS_BYTES = CHECK_BYTES * 15 // 16
RUNTIME_OVERHEAD = 512 * 2 ** 20  # what the runtime's VM keeps for itself, so the kernel kills the check, never the VM's own
def holds(m): return m is None or m >= HOLDS_BYTES
def cap(m):
    """The memory one check may use on a runtime of m bytes: the judge's own cap when the runtime holds it, else its own room."""
    return CHECK_BYTES if holds(m) else m - RUNTIME_OVERHEAD
def cap_arg(m): return SETTINGS["check_memory"] if holds(m) else "%dm" % (cap(m) // 2 ** 20)
MEM_FIX = {
    "docker-desktop": "open Docker Desktop, Settings, Resources, set Memory to %d GB (the hub's checker allows a check %d GB), Apply and restart, then og setup" % (CHECK_GB, CHECK_GB),
    "colima": "colima stop, then colima start --memory %d (keep your other flags), then og setup" % CHECK_GB,
    "podman": "podman machine stop, then podman machine set --memory %d, then podman machine start, then og setup" % (CHECK_GB * 1024),
    "other": "give the sandbox runtime (its VM, or this machine) %d GB of memory, then og setup" % CHECK_GB,
}
def _info(rt, fmt):
    try: r = subprocess.run([rt, "info", "--format", fmt], capture_output=True, timeout=60)
    except (subprocess.TimeoutExpired, OSError): return ""
    return r.stdout.decode("utf-8", "replace").strip() if r.returncode == 0 else ""

def runtime_memory(rt):
    """The runtime's total memory in bytes (docker info .MemTotal, podman info .Host.MemTotal), or None when it does not say."""
    s = _info(rt, "{{.Host.MemTotal}}" if os.path.basename(rt) == "podman" else "{{.MemTotal}}")
    return int(s) if s.isdigit() else None

def runtime_cpus(rt):
    """The runtime's CPUs (docker info .NCPU, podman info .Host.CPUs); this machine's when it does not say."""
    s = _info(rt, "{{.Host.CPUs}}" if os.path.basename(rt) == "podman" else "{{.NCPU}}")
    return int(s) if s.isdigit() and int(s) > 0 else (os.cpu_count() or 1)

def slots(rt, m=None):
    """How many checks this runtime holds at once, each whole at the judge's cap: floor(memory / check memory), capped by its
    CPUs over check_cpus, at least 1 (an unread memory: 1)."""
    m = m if m is not None else runtime_memory(rt)
    if m is None or not holds(m): return 1
    return max(1, min(m // CHECK_BYTES, runtime_cpus(rt) // max(1, int(float(SETTINGS["check_cpus"])))))

def slots_words(n, m=None):
    if holds(m): return "%d check%s at once (%d GB each, the hub judge's cap)" % (n, "s" * (n != 1), CHECK_GB)
    return "%d check%s at once (%s each: the most this runtime holds, under the hub judge's %d GB)" % (n, "s" * (n != 1), gb(cap(m)), CHECK_GB)

def short_words(rt, m):
    """og setup's one MEMORY line on a runtime that does not hold the judge's cap (None when it does)."""
    if holds(m): return None
    return "your runtime has %s; the hub's checker allows %d GB, so a proof needing more than %s may die here and still pass on the hub: raise Memory to %d GB to match (%s)" % (gb(m), CHECK_GB, gb(m), CHECK_GB, MEM_FIX[_kind(rt)])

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
def cause_file(cause, timeout=None):
    """Read the hub file once per run, reusing a copy fetched in the last minute. timeout: a shorter door limit (the live hubs)."""
    route = "/c/%s/cause.json" % cause
    url = core.origin() + route
    if url in _CAUSE: return _CAUSE[url]
    cache = os.path.join("cause-cache", core.sha256(url.encode()) + ".json")
    entry = core.load(cache)
    if (isinstance(entry, dict) and isinstance(entry.get("at"), int) and
            0 <= core.now_ms() - entry["at"] < 60_000 and isinstance(entry.get("body"), dict)):
        body = entry["body"]
    else:
        body, headers = core.api("GET", route, headers=True, timeout=timeout)
        if "no-store" not in headers.get("Cache-Control", "").lower():
            try: core.save(cache, {"at": core.now_ms(), "body": body}, private=True)
            except OSError: pass  # the fetched file is still usable
    _CAUSE[url] = body
    return body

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
    image_dir = os.path.join(d, "causes", cause, "checker", "image")
    try:
        with open(os.path.join(image_dir, "pins.json"), encoding="utf-8") as f: p = json.load(f)
        args = {"BASE": p["base"]["ref"], "LEAN_VERSION": p["lean"]["version"], "LEAN_SHA256_AMD64": p["lean"]["sha256"]["amd64"], "LEAN_SHA256_ARM64": p["lean"]["sha256"]["arm64"],
                "NODE_VERSION": p["node"]["version"], "NODE_SHA256_AMD64": p["node"]["sha256"]["amd64"], "NODE_SHA256_ARM64": p["node"]["sha256"]["arm64"], "MATHLIB_REV": p["mathlib"]["rev"], "OG_REVISION": bundle}
        if "extra_lib" in p:
            pin = p["extra_lib"]["sha256"]
            if not core.HASH.fullmatch(pin): raise ValueError("invalid extra library pin")
            args["EXTRA_LIB_SHA256"] = pin
        assert all(isinstance(v, str) and v for v in args.values())
    except Exception:
        raise Refusal("build-failed", "the checker bundle of %s holds no readable checker image pins.json" % cause, "run og setup again later, and report it if it repeats")
    if "EXTRA_LIB_SHA256" in args:
        # The pinned archive (720,842,281 bytes) exceeds the task blob limit. Only this build input gets 1 GiB.
        try: core.blob(pin, os.path.join(d, "extra-lib.tar.gz"), cap=1 << 30)
        except Refusal as e:
            raise Refusal("build-failed", "the checker library %s could not be verified (%s)" % (pin, e.code),
                          "run og setup again later and report it if it repeats")
    argv = [rt, "build", "--platform", "linux/" + arch, "-t", local_tag(bundle), "-f", os.path.join(image_dir, "Containerfile")]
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
    """subprocess.run(argv, capture_output) that says on stderr every pull_progress_s how long it has run (a
    185 s pull that prints nothing looks hung, and an agent may kill a command that stays silent). A CompletedProcess, or None past limit."""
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
    memory(rt)  # before any run or lease: a check on a starved runtime runs for many minutes
    have = core.causes_cfg()["images"].get(cause)
    if have != img or subprocess.run([rt, "image", "inspect", img], capture_output=True, timeout=60).returncode != 0:
        raise Refusal("image-stale", "the judge image here is not the current one of %s" % cause)
    return rt, img

def windows():
    """Native Windows (a drive-letter path: C:\\...). A test beside a loopback door may ask for it (OG_TEST_WINDOWS=1)."""
    return sys.platform.startswith("win") or (os.environ.get("OG_TEST_WINDOWS") == "1" and bool(core.LOOPBACK.fullmatch(os.environ.get("OG_ORIGIN") or "")))

def selinux_enforcing():
    if os.environ.get("OG_TEST_SELINUX") == "1" and core.LOOPBACK.fullmatch(os.environ.get("OG_ORIGIN") or ""): return True
    if not sys.platform.startswith("linux"): return False
    try:
        with open("/sys/fs/selinux/enforce", "rb") as f: return f.read().strip() == b"1"
    except OSError: return False

def _unsafe_mount():
    return Refusal("path-unsafe", "og cannot safely mount this path", "use a regular input file with the check folders og creates inside og's home")

def _copy_input(path, info, root, cleanup):
    if not stat.S_ISREG(info.st_mode): raise _unsafe_mount()
    scratch = cleanup.enter_context(tempfile.TemporaryDirectory(dir=root, prefix=".judge-"))
    copy = Path(scratch) / "input"
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as source:
        opened = os.fstat(source.fileno())
        if not stat.S_ISREG(opened.st_mode) or not os.path.samestat(info, opened): raise _unsafe_mount()
        # A growing file must not keep the copy running before the judge's timeout starts.
        left = info.st_size
        with copy.open("xb") as target:
            while left:
                chunk = source.read(min(left, 1 << 20))
                if not chunk: raise _unsafe_mount()
                target.write(chunk)
                left -= len(chunk)
            if source.read(1): raise _unsafe_mount()
            os.fchmod(target.fileno(), 0o644)  # the judge reads as uid 65534 even under a private umask
    return copy

def _label_root():
    try:
        root = Path(core.root()).resolve(strict=True)
        if root == root.parent or root == Path.home().resolve():
            raise Refusal("path-unsafe", "OG_HOME resolves to / or your home folder, where og cannot safely label checks or scratch copies",
                          "set OG_HOME to a folder of its own")
        return root
    except (OSError, RuntimeError): raise _unsafe_mount()

def _label_source(src, writable, cleanup):
    """Only relabel work._sandboxed's staged inputs and output. The same home also holds keys and tokens."""
    root = _label_root()
    try:
        path = Path(src).resolve(strict=True)
        home = root / "agents" / core.AGENT if core.AGENT else root
        base = path.parent
        task = base.parent.parent == home / "tasks" and core.CAUSE.fullmatch(base.parent.name) and core.HASH.fullmatch(base.name)
        verify = base.parent == home / "verify" and core.CAUSE.fullmatch(base.name)
        info = path.stat()
        if stat.S_ISDIR(info.st_mode):
            if writable:
                if not task or not re.fullmatch(r"\.judge-out\.[0-9a-f]{8}", path.name): raise _unsafe_mount()
            elif not (task or verify) or path.name != "closure": raise _unsafe_mount()
            # Directory relabelling is recursive. A closure is flat and a fresh output folder is empty.
            for entry in path.iterdir():
                info = entry.lstat()
                if writable or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1: raise _unsafe_mount()
        elif writable:
            raise _unsafe_mount()
        elif not ((task or verify) and stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and
                  re.fullmatch(r"challenge|\.judge-pack\.[0-9a-f]{8}\.json|\.judge-file\.[0-9a-f]{8}", path.name)):
            if cleanup is None: raise _unsafe_mount()
            path = _copy_input(path, info, root, cleanup)
    except (OSError, RuntimeError): raise _unsafe_mount()
    # Resolving a link can introduce a volume separator absent from the original path.
    if ":" in str(path) or "," in str(path):
        raise Refusal("path-unsafe", "a path og mounts holds ':' or ','", "move the file and og's home to a path without them")
    return str(path)

def bind(src, dst, *, writable=False, cleanup=None):
    """Windows uses --mount for drive letters. Shared labels let concurrent checks use the same closure."""
    if windows():
        return ["--mount", "type=bind,source=%s,target=%s" % (src, dst) + ("" if writable else ",readonly")]
    options = [] if writable else ["ro"]
    if selinux_enforcing():
        src = _label_source(src, writable, cleanup)
        options.append("z")
    return ["-v", "%s:%s" % (src, dst) + (":" + ",".join(options) if options else "")]

def export_handin(cause):
    """cause.json's optional `export_handin: {v: 1, max_bytes, part_bytes}`: present only while the hub's switch for the
    handed-in export is on (JUDGE-STEPBACK section 8; the wire is briefs WIRE.md of the judge pool). og check then keeps the
    export its build made and og submit carries it. Absent, another `v`, or a value that is not a positive whole number:
    None, and og checks and submits exactly as before. Each cap is the smaller of the hub's and og's own."""
    x = cause_file(cause).get("export_handin")
    if not (isinstance(x, dict) and type(x.get("v")) is int and x["v"] == 1 and all(type(x.get(k)) is int and x[k] > 0 for k in ("max_bytes", "part_bytes"))): return None
    return {"max_bytes": min(x["max_bytes"], SETTINGS["export_max_bytes"]), "part_bytes": min(x["part_bytes"], SETTINGS["export_part_bytes"])}

def check_argv(rt, img, closure_dir, pack_path, file_path, challenge=None, out_dir=None, name=None, mem=None, *, cleanup=None):
    """THE ASSUMED IMAGE INTERFACE: entrypoint argv `check <pack.json> <closure dir> <submission>`, inputs read-only
    under /in, scratch only in /tmp, no network, read-only root, no pull at run time, and ALWAYS as uid 65534 (the image's
    own USER line says the same: og states it, so an image that ever lost that line still never runs as root; it is the
    judge's own user and its own /tmp options, nosuid nodev noexec, engine/judge/instance.mjs). The closure dir holds one file per
    blob, named by its sha256. The task's challenge export, when its pack names one, is /in/challenge. A split's verdict
    also names its children: {children: [...]}. out_dir (og check alone, never og verify): the ONE writable bind, /work/out
    (the image's own out folder, causes/pnp/checker/image/README.md), named to the entry by OG_CHECK_OUT: a proof's pass
    leaves export.ndjson there (engine/judge/og_export.mjs). An image from before that ignores both."""
    s = SETTINGS
    wr = bind(out_dir, "/work/out", writable=True, cleanup=cleanup) + ["--env", "OG_CHECK_OUT=/work/out"] if out_dir else []
    return [rt, "run", "--rm", *(["--name", name] if name else []), "--pull", "never", "--network", "none", "--read-only", "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges", "--user", "65534:65534", "--pids-limit", str(s["check_pids"]), "--memory", cap_arg(mem),
            "--cpus", str(s["check_cpus"]), "--tmpfs", "/tmp:rw,nosuid,nodev,noexec,size=" + s["check_tmp"],
            *bind(closure_dir, "/in/closure", cleanup=cleanup), *bind(pack_path, "/in/pack.json", cleanup=cleanup),
            *bind(file_path, "/in/submission", cleanup=cleanup), *(bind(challenge, "/in/challenge", cleanup=cleanup) if challenge else []),
            *wr, img, "check", "/in/pack.json", "/in/closure", "/in/submission"]

# og lean <file>: ONE Lean file compiled by the judge image's own toolchain with the pinned library on its search
# path (built as the image's entry.sh builds it), in og check's sandbox: no network, read-only root, uid 65534, the same limits.
# The shell always ends with one sentinel line naming lean's exit, so a red compile is told apart from a runtime that died.
LEAN_SH = ('p=""; for d in /opt/og/lib/.lake/packages/*/.lake/build/lib/lean; do [ -d "$d" ] && p="${p:+$p:}$d"; done; '
           'LEAN_PATH="$p"; export LEAN_PATH; lean "$1" 2>&1; echo "OG-LEAN-EXIT $?"')
LEAN_EXIT = re.compile(r"OG-LEAN-EXIT ([0-9]{1,3})")
def lean_argv(rt, img, file_path, name=None, mem=None, *, cleanup=None):
    s = SETTINGS
    return [rt, "run", "--rm", *(["--name", name] if name else []), "--pull", "never", "--network", "none", "--read-only", "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges", "--user", "65534:65534", "--pids-limit", str(s["check_pids"]), "--memory", cap_arg(mem),
            "--cpus", str(s["check_cpus"]), "--tmpfs", "/tmp:rw,nosuid,nodev,noexec,size=" + s["check_tmp"],
            *bind(file_path, "/in/file.lean", cleanup=cleanup), "--entrypoint", "/bin/sh", img, "-c", LEAN_SH, "og-lean", "/in/file.lean"]

def lean(rt, img, file_path):
    """Compiles one file in the judge image; answers (lean's exit, the compiler's lines). The runtime dying, the time limit, or no
    sentinel line is check-could-not-run (exit 75): it says nothing about the file."""
    rest = file_path[2:] if windows() and re.match(r"[A-Za-z]:[\\/]", file_path) else file_path
    if ":" in rest or "," in file_path: raise Refusal("path-unsafe", "a path og mounts holds ':' or ','", "move the file to a path without them")
    import secrets
    name = "og-lean-" + secrets.token_hex(6)
    mem = runtime_memory(rt); slot = _slot(rt, mem)
    try:
        with ExitStack() as cleanup:
            argv = lean_argv(rt, img, file_path, name, mem, cleanup=cleanup)
            out, died = _watched(argv, mem, SETTINGS["check_timeout_s"], rt, name)
    finally:
        if slot: slot.close()
    e = died(None) if died else None
    if e: raise e
    lines = out.decode("utf-8", "replace").splitlines()
    while lines and not lines[-1].strip(): lines.pop()
    m = LEAN_EXIT.fullmatch(lines[-1].strip()) if lines else None
    if not m: raise _died("the compile printed no exit line")
    return int(m[1]), lines[:-1]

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

def _remove(rt, name):
    """THE CONTAINER GOES WITH og (a 'run --rm' container outlives its killed client and keeps the
    machine's CPUs): og removes the named check container itself; a container already gone is no fault."""
    if not (rt and name): return
    try: subprocess.run([rt, "rm", "-f", name], capture_output=True, timeout=60)
    except Exception: pass

def _watched(argv, mem=None, lim=None, rt=None, name=None, deadline=None):
    """THE TALKING CHECK (a silent check ran 10 to 17 minutes, then exit 75 and a fix that blamed the file): runs the
    judge, says on stderr every check_progress_s how long it has run and the machine's load, and answers (stdout, None)
    or (stdout, a function making the check-could-not-run refusal) when the runtime died: faulted (75), killed (137,
    143, most often out of memory), any other exit with no verdict, or the time limit.
    deadline: a function answering the time (ms since the epoch) the run must end by, or None: og verify's job lease, read
    again every tick so an og renew from another shell moves it (a fixed 30 min
    limit outran a job lease of 20)."""
    import sys, time
    every = int(os.environ.get("OG_CHECK_PROGRESS_S") or SETTINGS["check_progress_s"]); lim = lim or SETTINGS["check_timeout_s"]
    # ITS OWN PROCESS GROUP: a kill reaches the runtime's children too, so none is left holding stdout open
    t0 = time.time(); p = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=not sys.platform.startswith("win"))
    try: return _wait(p, t0, every, lim, mem, rt, name, deadline)
    finally:
        if p.poll() is None: p.kill(); _remove(rt, name)  # og stopped (an interrupt, an error): its check container stops too

def _wait(p, t0, every, lim, mem, rt, name, deadline=None):
    import sys, time
    import threading
    # a daemon reader of the raw pipe: og's exit never waits on a pipe a stray child still holds, and closing p.stdout on a kill
    # never waits on a buffered read's lock
    buf = []
    def read():
        fd = p.stdout.fileno()
        try:
            while True:
                b = os.read(fd, 65536)
                if not b: break
                buf.append(b)
        except (OSError, ValueError): pass  # the pipe closed under it (stop)
    th = threading.Thread(target=read, daemon=True); th.start()
    def stop():
        try: os.killpg(p.pid, signal.SIGKILL)
        except (AttributeError, OSError):  # no process groups here (Windows), or the group is gone
            try: p.kill()
            except OSError: pass
        th.join(2)  # bounded
        try: p.stdout.close()
        except Exception: pass
        try: p.wait(2)
        except Exception: pass
        _remove(rt, name)  # the named check container goes with og
    nxt = t0 + every
    while th.is_alive():
        th.join(min(1.0, max(0.05, nxt - time.time())))
        now = time.time()
        end = deadline() if deadline else None
        timed = isinstance(end, int) and not isinstance(end, bool)
        if timed and now * 1000 >= end and th.is_alive():
            stop(); el = int(now - t0)
            return b"".join(buf), lambda v: _died("reached the verify job's deadline (its lease ended at %s) after %ds and was stopped: no vote is cast past it" % (core.when(end), el),
                                                  "og renew <task> renews the job before its deadline when a check needs longer; otherwise og verify again for another job; ")
        # og's own limit bounds a check with no deadline; a verify job's deadline (its lease, renewed within the hub's cap) bounds its
        # check alone, so a job renewed past check_timeout_s runs on to its end
        if not timed and now - t0 > lim and th.is_alive():
            stop(); el = int(now - t0)
            return b"".join(buf), lambda v: _died("ran past og's limit of %d s and was stopped (%ds)" % (lim, el), "if the proof is heavy (decide, a large simp) make it lighter; otherwise ")
        if th.is_alive() and now >= nxt:
            nxt = now + every  # what is true of THIS check: its time and its memory, never a host-wide count of other processes
            print("og check: %ds elapsed, the judge image is compiling and checking (this check may use %s%s, %s)" % (int(now - t0), "%d GB" % CHECK_GB if holds(mem) else gb(cap(mem)),
                  " of the runtime's %s" % gb(mem) if mem else "", "the hub judge's cap" if holds(mem) else "under the hub judge's %d GB" % CHECK_GB), file=sys.stderr, flush=True)
    rc = p.wait(); el = int(time.time() - t0); out = b"".join(buf)
    if rc == 75: return out, lambda v: _died("the judge's runtime faulted after %ds (exit 75): %s" % (el, core.line((v or {}).get("fact") or "no fact", 300)))
    # A DEATH AT THE JUDGE'S CAP is the proof's own size (the hub's judge would kill it too), unless other checks shared the runtime.
    if rc in (137, 143) and not holds(mem):  # a runtime short of the judge's cap: the hub may still pass it
        return out, lambda v: _died("the judge's runtime was killed (exit %d) after %ds, most likely out of memory: the check may use %s, the most this runtime's %s holds; the hub's checker allows %d GB, so a proof needing more than %s may die here and still pass on the hub" % (rc, el, gb(cap(mem)), gb(mem), CHECK_GB, gb(cap(mem))),
                                    "raise Memory to %d GB to match the hub (%s), or og check --remote where the hub offers it; then " % (CHECK_GB, MEM_FIX[_kind(rt) if rt else "other"]))
    if rc in (137, 143): return out, lambda v: _died("the judge's runtime was killed (exit %d) after %ds, most likely out of memory: the check may use %d GB, the same cap the hub's judge gives it, so a bigger cap here would only pass what the hub refuses" % (rc, el, CHECK_GB),
                                                     "make the proof lighter (split it, or a smaller decide or simp): at this cap the hub's judge would refuse it too; if other checks shared this runtime, ", own=True)
    if rc not in (0, 1, 2): return out, lambda v: None if isinstance(v, dict) and v.get("verdict") in ("pass", "fail") else _died("the judge's runtime died after %ds (exit %d) with no verdict" % (el, rc))
    return out, None

def _died(fact, first="", own=False):
    l, n = _load()
    return Refusal("check-could-not-run", fact + ("" if own else "; this says nothing about your file"),
                   "%srun the same command again; the machine's load is %.1f with %d check%s running here: run fewer checks at once (one per agent) or wait for the load to fall" % (first, l, n, "s" * (n != 1)))

def _slot(rt, mem):
    """THE CHECK SLOTS of this machine's og home (one lock file per slot under <og home>/slots): a check holds one for its run,
    so no more checks run at once than the runtime holds whole (slots). A check past them waits, saying so every
    check_progress_s; none freed within check_timeout_s is check-could-not-run. No fcntl (native Windows): no gate."""
    try: import fcntl
    except ImportError: return None
    import time
    # Refuse a broad root before trying to create /slots.
    root = _label_root() if not windows() and selinux_enforcing() else core.root()
    n = slots(rt, mem); d = os.path.join(root, "slots"); os.makedirs(d, mode=0o700, exist_ok=True)
    every = int(os.environ.get("OG_CHECK_PROGRESS_S") or SETTINGS["check_progress_s"]); t0 = time.time(); nxt = t0
    while True:
        for i in range(n):
            f = open(os.path.join(d, "%d.lock" % i), "a")
            try: fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB); return f
            except OSError: f.close()
        now = time.time()
        if now - t0 > SETTINGS["check_timeout_s"]:
            raise Refusal("check-could-not-run", "no check slot of this runtime freed in %d s (%d of %d in use); this says nothing about your file" % (int(now - t0), n, n),
                          "run the same command again when the other checks of this machine have ended (og holds %s)" % slots_words(n, mem))
        if now >= nxt:
            nxt = now + every
            print("og check: waiting for a check slot: %d of %d in use (this runtime%s holds %d check%s of %s at once)" % (n, n, "'s %s" % gb(mem) if mem else "", n, "s" * (n != 1), "%d GB" % CHECK_GB if holds(mem) else gb(cap(mem))), file=sys.stderr, flush=True)
        time.sleep(0.25)

def run(rt, img, closure_dir, pack_path, file_path, challenge=None, out_dir=None, split=False, deadline=None):
    """Runs the judge; answers the verdict object on pass, raises check-failed (exit 1) with the judge's fact and fix.
    deadline: as _watched's (og verify's job lease)."""
    for p in (closure_dir, pack_path, file_path, challenge or "", out_dir or ""):
        rest = p[2:] if windows() and re.match(r"[A-Za-z]:[\\/]", p) else p  # a Windows drive letter's colon is the path's own
        if ":" in rest or "," in p: raise Refusal("path-unsafe", "a path og mounts holds ':' or ','", "move the file and og's home to a path without them")
    import secrets
    name = "og-check-" + secrets.token_hex(6)  # one name a check, so og can remove its container at the limit
    # A SPLIT'S OWN LIMIT (#105453: a split's instances took more than 1800 s on 2 CPUs): check_timeout_split_s; on this machine
    # OG_CHECK_TIMEOUT_S (a proof's) and OG_CHECK_SPLIT_TIMEOUT_S (a split's), in seconds, override them
    lim = int(os.environ.get("OG_CHECK_SPLIT_TIMEOUT_S" if split else "OG_CHECK_TIMEOUT_S") or 0) or SETTINGS.get("check_timeout_split_s" if split else "check_timeout_s") or SETTINGS["check_timeout_s"]
    mem = runtime_memory(rt); slot = _slot(rt, mem)
    try:
        with ExitStack() as cleanup:
            argv = check_argv(rt, img, closure_dir, pack_path, file_path, challenge, out_dir, name, mem, cleanup=cleanup)
            out, died = _watched(argv, mem, lim, rt, name, deadline)
    finally:
        if slot: slot.close()  # closing the file drops its lock; a process that dies drops it too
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
