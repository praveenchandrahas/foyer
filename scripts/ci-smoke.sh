#!/usr/bin/env bash
# Smoke test of the INSTALLED foyer package: a throw-away HOME, a three-second synthetic film (lossless and noisy, so it is over the 1 MB below which a file is taken for a stub) made with ffmpeg, the server on a free port on
# 127.0.0.1, nothing from the network (no TMDB key, subtitles, helpers, rig or renders).
#   scripts/ci-smoke.sh            (FOYER_SMOKE_BIN=/path/to/foyer tries a checkout instead of the installed command)
set -euo pipefail
H=$(mktemp -d); SRV=
cleanup() { if [ -n "$SRV" ]; then kill "$SRV" 2>/dev/null || true; fi; rm -rf "$H"; }
trap cleanup EXIT
export HOME=$H XDG_CONFIG_HOME=$H/.config XDG_RUNTIME_DIR=$H/run FOYER_CONFIG=$H/.config/foyer/foyer.ini
mkdir -p "$H/run" "$H/.config/foyer"
fail() { echo "SMOKE FAIL: $*" >&2; exit 1; }
FOYER=${FOYER_SMOKE_BIN:-foyer}
if [ -z "${FOYER_SMOKE_BIN:-}" ]; then
  [ "$(command -v foyer)" = /usr/bin/foyer ] || fail "foyer resolves to $(command -v foyer || echo nothing)"
  [ -f /usr/share/doc/foyer/examples/foyer.ini.example ] || fail "foyer.ini.example is not installed"
fi

echo "== no library set: a clear message, not a traceback"
set +e; "$FOYER" scan >"$H/nolib.txt" 2>&1; rc=$?; set -e
[ "$rc" = 2 ] && grep -q "doesn't know where your films are" "$H/nolib.txt" || { cat "$H/nolib.txt"; fail "without a library (exit $rc)"; }

LIB=$H/films
mkdir -p "$LIB/Smoke Film (2020)"
ffmpeg -v error -y -f lavfi -i testsrc2=s=640x360:r=12,noise=alls=60:allf=t -f lavfi -i sine=frequency=440:sample_rate=48000 -t 3 \
  -c:v libx264 -preset ultrafast -qp 0 -pix_fmt yuv420p -c:a aac "$LIB/Smoke Film (2020)/Smoke.Film.2020.1080p.mkv"
PORT=$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])')
cat > "$FOYER_CONFIG" <<INI
[foyer]
library = $LIB
port = $PORT
min_film_mb = 0
rig_url =
lab_url =
subs = no
faces = no
scenesearch = no
render = no
INI

echo "== scan"
"$FOYER" scan | tee "$H/scan.txt"
grep -q '^1 titles' "$H/scan.txt" || fail "the synthetic film wasn't found"

echo "== serve: the page, the API, the write guard, loopback only"
"$FOYER" serve >"$H/serve.txt" 2>&1 &
SRV=$!
for _ in $(seq 1 100); do python3 -c "import urllib.request,sys; urllib.request.urlopen('http://127.0.0.1:$PORT/api/status', timeout=1)" 2>/dev/null && break; sleep 0.2; done
python3 - "$PORT" <<'PY' || { cat "$H/serve.txt"; fail "the server"; }
import http.client, json, sys, time
port = int(sys.argv[1])
def req(method, path, body=None, headers=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    h = {"Host": f"127.0.0.1:{port}", **(headers or {})}
    c.request(method, path, body=body, headers=h); r = c.getresponse(); return r.status, r.read()
st, body = req("GET", "/"); assert st == 200 and b"Foyer" in body, ("page", st)
st, body = req("GET", "/app.js"); assert st == 200 and len(body) > 10000, ("script", st)
st, body = req("GET", "/api/status"); assert st == 200 and "now" in json.loads(body), ("status", st)
for _ in range(50):                                    # the scan runs in the background after start
    st, body = req("GET", "/api/library")
    items = json.loads(body).get("items") or json.loads(body).get("titles") or []
    if items: break
    time.sleep(0.2)
assert st == 200 and len(items) == 1, ("library", st, len(items))
st, _ = req("POST", "/api/watchlist", b"{}", {"Content-Type": "application/json"})
assert st == 403, ("a write without X-Foyer was not refused", st)
st, _ = req("GET", "/api/status", headers={"Host": "evil.example"})
assert st == 403, ("a foreign Host was accepted", st)
print("page, script, status and library ok; a write without X-Foyer refused; a foreign Host refused")
PY
python3 - "$SRV" <<'PY' || fail "the server listens on something other than loopback"
import os, sys
pid = sys.argv[1]
inodes = set()
for fd in os.listdir(f"/proc/{pid}/fd"):
    try: t = os.readlink(f"/proc/{pid}/fd/{fd}")
    except OSError: continue
    if t.startswith("socket:["): inodes.add(t[8:-1])
bad, seen = [], 0
for fn, loop in (("/proc/net/tcp", {"0100007F"}), ("/proc/net/tcp6", {"00000000000000000000000001000000", "0000000000000000FFFF00000100007F"})):
    try: lines = open(fn).read().splitlines()[1:]
    except OSError: continue
    for l in lines:
        f = l.split()
        if f[3] == "0A" and f[9] in inodes:
            seen += 1
            addr, port = f[1].split(":")
            if addr not in loop: bad.append((fn, addr, int(port, 16)))
if bad or not seen: print("listeners of the server:", seen, "non-loopback:", bad); sys.exit(1)
print(f"the server has {seen} listening socket(s), all on 127.0.0.1 or ::1")
PY
kill "$SRV"; wait "$SRV" 2>/dev/null || true; SRV=
! grep -q Traceback "$H/serve.txt" || { cat "$H/serve.txt"; fail "a traceback in the server's output"; }
echo "SMOKE OK (foyer)"
