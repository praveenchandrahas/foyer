#!/bin/bash
# Install orender for Foyer's rendered sound lanes: Omniphony's own renderer, run on a film's object track (Atmos, DTS:X)
# without playing it, to work out what each speaker of the measured layout would be sent.
#
# Takes the version the player already uses (the engine line of ~/.local/opt/mpv-object-audio/VERSIONS), downloads that
# release from github.com/mgth/Omniphony, checks it against the SHA-256 digest GitHub keeps for the asset, and copies
# only two files out of it: orender and its engine, liborender.so.0, into ~/.local/share/foyer/orender (or the folder
# given). The release's own install.sh is never run, nothing outside that folder is changed, and the player is left as
# it is. Omniphony is GPL-3.0; Foyer only runs the program.
#
#   bash tools/render/install.sh                 # the player's engine version
#   bash tools/render/install.sh v0.8.0 [DIR]    # a version of your own
#   bash tools/render/install.sh --dry-run       # say what would be fetched, and stop
set -euo pipefail
REPO=mgth/Omniphony
VERSIONS="${FOYER_PLAYER_VERSIONS:-$HOME/.local/opt/mpv-object-audio/VERSIONS}"
DRY=
if [ "${1:-}" = "--dry-run" ]; then DRY=1; shift; fi
VER="${1:-}"
DIR="${2:-$HOME/.local/share/foyer/orender}"

if [ -z "$VER" ]; then
    VER="$(sed -n 's/^engine ([^)]*) \(v[0-9][0-9A-Za-z.+-]*\).*$/\1/p' "$VERSIONS" 2>/dev/null | head -n1)"
    if [ -z "$VER" ]; then
        echo "No engine version in $VERSIONS: give one, as in  bash $0 v0.8.0" >&2
        exit 2
    fi
fi
case "$VER" in v[0-9]*) ;; *) echo "That doesn't look like a release tag: $VER" >&2; exit 2 ;; esac
ASSET="omniphony-$VER-linux-x86_64.tar.gz"
echo "orender $VER ($ASSET from $REPO) into $DIR"
[ -n "$DRY" ] && exit 0

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
curl -fsSL -H "Accept: application/vnd.github+json" "https://api.github.com/repos/$REPO/releases/tags/$VER" -o "$WORK/release.json"
read -r URL DIGEST < <(python3 -I - "$WORK/release.json" "$ASSET" <<'EOF'
import json, sys
rel = json.load(open(sys.argv[1]))
for a in rel.get("assets") or []:
    if a.get("name") == sys.argv[2]:
        print(a.get("browser_download_url") or "-", a.get("digest") or "-")
        break
else:
    print("- -")
EOF
)
if [ "$URL" = "-" ]; then echo "The release $VER has no $ASSET" >&2; exit 1; fi
case "$DIGEST" in sha256:*) ;; *) echo "GitHub gives no SHA-256 digest for $ASSET, so it can't be checked: not installing" >&2; exit 1 ;; esac
echo "Downloading (about 100 MB)…"
curl -fL --progress-bar "$URL" -o "$WORK/$ASSET"
echo "${DIGEST#sha256:}  $WORK/$ASSET" | sha256sum -c --quiet - || { echo "The download doesn't match GitHub's digest: not installing" >&2; exit 1; }
mkdir -p "$WORK/x"
tar -xzf "$WORK/$ASSET" -C "$WORK/x" --wildcards '*/payload/studio/orender' '*/payload/studio/engine/liborender.so.0'
BIN="$(find "$WORK/x" -path '*/payload/studio/orender' -type f | head -n1)"
LIB="$(find "$WORK/x" -path '*/payload/studio/engine/liborender.so.0' -type f | head -n1)"
if [ -z "$BIN" ] || [ -z "$LIB" ]; then echo "The release doesn't hold orender and its engine where expected" >&2; exit 1; fi
mkdir -p "$DIR"
install -m 755 "$BIN" "$DIR/orender.new" && mv -f "$DIR/orender.new" "$DIR/orender"
install -m 644 "$LIB" "$DIR/liborender.so.0.new" && mv -f "$DIR/liborender.so.0.new" "$DIR/liborender.so.0"
printf '%s\n%s\n' "$VER" "$DIGEST" > "$DIR/VERSION"
LD_LIBRARY_PATH="$DIR" "$DIR/orender" --version | head -n2
echo "Done. Restart Foyer (foyer restart). If you installed somewhere else, set orender_dir = $DIR in foyer.ini."
