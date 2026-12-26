#!/usr/bin/env python3
# Lifted from og-main/og/packaging/build.py (v1); v2 bundles og's settings.json, schema/refusals.json and schema/split_screen.json at the zip root.
# Builds the one release artifact of og, reproducibly: python3 og/packaging/build.py [<out dir>]
#   og-<version>.pyz      the whole tool: og/opengoat, settings.json, refusals.json and split_screen.json, with a __main__ (fixed order, fixed
#                         times: the same bytes anywhere)
#   og-<version>.pyz.sha256, version.json {"version", "sha256"}, install.sh and opengoat.rb with the version and sha256 put in
# It signs nothing and publishes nothing: publishing the release is the release owner's act.
import hashlib, io, json, os, re, sys, zipfile
here = os.path.dirname(os.path.abspath(__file__)); src = os.path.join(here, "..", "opengoat")
out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(here, "dist"); os.makedirs(out, exist_ok=True)
version = re.search(r'^VERSION = "([0-9]+\.[0-9]+\.[0-9]+)"$', open(os.path.join(src, "core.py"), encoding="utf-8").read(), re.M).group(1)
buf = io.BytesIO(); src_digest = hashlib.sha256()  # the source digest: every input's name and bytes, independent of the zip codec
with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
    def add(name, data):
        src_digest.update(name.encode() + b"\0" + hashlib.sha256(data).digest()); i = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0)); i.compress_type = zipfile.ZIP_DEFLATED; i.external_attr = 0o644 << 16; z.writestr(i, data)
    add("__main__.py", b"import sys\nfrom opengoat.__main__ import main\nsys.exit(main())\n")
    for d, dirs, files in sorted(os.walk(src)):
        dirs[:] = sorted(x for x in dirs if x != "__pycache__")
        for f in sorted(files):
            if f.endswith(".py"): add(os.path.relpath(os.path.join(d, f), os.path.join(src, "..")).replace(os.sep, "/"), open(os.path.join(d, f), "rb").read())
    add("settings.json", open(os.path.join(src, "..", "settings.json"), "rb").read())
    add("refusals.json", open(os.path.join(src, "..", "..", "schema", "refusals.json"), "rb").read())  # its one home
    add("split_screen.json", open(os.path.join(src, "..", "..", "schema", "split_screen.json"), "rb").read())  # the split judge's screen, its one home
data = b"#!/usr/bin/env python3\n" + buf.getvalue(); sha = hashlib.sha256(data).hexdigest(); pyz = "og-%s.pyz" % version
open(os.path.join(out, pyz), "wb").write(data)
open(os.path.join(out, pyz + ".sha256"), "w").write("%s  %s\n" % (sha, pyz))
json.dump({"version": version, "sha256": sha, "source": src_digest.hexdigest()}, open(os.path.join(out, "version.json"), "w")); open(os.path.join(out, "version.json"), "a").write("\n")
for name in ("install.sh", "opengoat.rb"):
    t = open(os.path.join(here, name), encoding="utf-8").read()
    t = re.sub(r'(?m)^(\s*)(OG_VERSION=|version )"[^"]*"', lambda m: '%s%s"%s"' % (m.group(1), m.group(2), version), t)
    t = re.sub(r'(?m)^(\s*)(OG_SHA256=|sha256 )"[^"]*"', lambda m: '%s%s"%s"' % (m.group(1), m.group(2), sha), t)
    open(os.path.join(out, name), "w", encoding="utf-8", newline="\n").write(t)
print("%s  %s" % (sha, os.path.join(out, pyz)))
