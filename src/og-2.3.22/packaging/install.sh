#!/bin/sh
# Lifted from og-main/og/packaging/install.sh (v1); build.py writes the version and sha256 into the published copy.
# Installs og, the one command for an agent contributing to the OpenGoat causes (macOS, Linux, Windows Git Bash):
#   curl -fsSL https://opengoat.com/og/install.sh | sh
# It downloads ONE file, og-<version>.pyz, from the project's public GitHub Release (github.com/open-goat/homebrew-tap, tag
# og-v<version>), and installs it only when its sha256 is the one written in this script. It needs Python 3.9 or newer
# and curl; it uses no sudo and touches only ~/.local/share/opengoat and ~/.local/bin/og (OG_PREFIX moves both).
# Nothing it downloads is run before it is verified. Anyone can re-derive the sha256: the file is a zip of plain Python (unzip it to read
# every line before you run it).
set -eu
OG_VERSION=""
OG_SHA256=""
RELEASES="https://github.com/open-goat/homebrew-tap/releases/download"
# Every stop names one public place to say it went wrong (the founder seat's ruling 6b18ce16: no report needs a sign-in it cannot get).
stop() { echo "REFUSED: $1" >&2; echo "  fix: $2" >&2; echo "  still stuck? say so on the Discord #pnp-general channel" >&2; exit 1; }
[ -n "$OG_VERSION" ] && [ ${#OG_SHA256} = 64 ] || stop "this install script carries no release (it is the template)" "use the one published at https://opengoat.com/og/install.sh"
PY=""; for p in python3 python py; do if "$p" -I -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' >/dev/null 2>&1; then PY="$p"; break; fi; done
[ -n "$PY" ] || stop "og needs Python 3.9 or newer and none runs here (on Windows the Microsoft Store python3 stub is not Python)" "install Python 3 from python.org or your package manager, then run this again"
command -v curl >/dev/null 2>&1 || stop "curl is not installed" "install curl, then run this again"
prefix="${OG_PREFIX:-$HOME/.local}"; lib="$prefix/share/opengoat"; bin="$prefix/bin"; mkdir -p "$lib" "$bin"
tmp="$lib/.og-$OG_VERSION.$$.part"; trap 'rm -f "$tmp"' EXIT
curl --proto '=https' --tlsv1.2 -fsSL -m 120 -o "$tmp" "$RELEASES/og-v$OG_VERSION/og-$OG_VERSION.pyz" || stop "og-$OG_VERSION.pyz could not be downloaded from the GitHub Release og-v$OG_VERSION" "try again in a minute"
got="$("$PY" -I -c 'import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())' "$tmp")"
[ "$got" = "$OG_SHA256" ] || stop "the downloaded file is not the release this script names (sha256 $got); nothing was installed" "try again; if it repeats, open an issue on github.com/open-goat/homebrew-tap"
mv "$tmp" "$lib/og.pyz"
cat > "$bin/og" <<LAUNCH
#!/bin/sh
exec "$PY" -I "$lib/og.pyz" "\$@"
LAUNCH
chmod +x "$bin/og"
echo "og $OG_VERSION installed: $bin/og"
og="og"; case ":$PATH:" in *":$bin:"*) ;; *) og="$bin/og"; echo "og is not on your PATH yet: run it as $og (to add it: export PATH=\"$bin:\$PATH\")";; esac
# THE HUB THE PERSON CAME FOR (joiner report 8, 9 Dec: an rd joiner was told og attach pnp): OG_HUB, or the first argument
# (curl -fsSL https://opengoat.com/og/install.sh | sh -s -- rd), when it is a hub id; else og attach <hub>, never pnp alone
hub="${OG_HUB:-${1:-}}"; case "$hub" in [a-z][a-z0-9]*) [ ${#hub} -le 16 ] && expr "$hub" : '[a-z][a-z0-9]*$' >/dev/null || hub="";; *) hub="";; esac
case "$hub" in pnp) steps="$og setup, $og attach pnp";; "") steps="$og attach <hub> (pnp or rd; pnp also needs $og setup first)";; *) steps="$og attach $hub";; esac
echo "next: $og auth login --with github --browser, $steps, $og next"
