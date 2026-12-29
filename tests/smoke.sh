#!/usr/bin/env bash
# End-to-end check on the made-up demo library (tools/demo.py): scan it, serve it, and check the pages and API.
# Needs python3 with Pillow and the demo's fonts (see .github/workflows/ci.yml). Touches nothing outside a temporary folder.
set -euo pipefail
cd "$(dirname "$0")/.."
PORT="${PORT:-8697}"
ROOT=$(mktemp -d); PID=
cleanup() { [ -n "$PID" ] && kill "$PID" 2>/dev/null; wait 2>/dev/null; rm -rf "$ROOT"; }
trap cleanup EXIT
python3 tools/demo.py "$ROOT" >/dev/null
sed -i "s/^port = .*/port = $PORT/" "$ROOT/foyer.ini"
FOYER_CONFIG="$ROOT/foyer.ini" python3 ./foyer serve >"$ROOT/serve.log" 2>&1 &
PID=$!
for _ in $(seq 60); do curl -fs "http://127.0.0.1:$PORT/api/library" >/dev/null 2>&1 && break; sleep 0.5; done
python3 - "$PORT" <<'PY'
import json, sys, urllib.request, urllib.error
sys.path.insert(0, "tools")
base = f"http://127.0.0.1:{sys.argv[1]}"
fails = 0
def check(what, ok):
    global fails
    print(("PASS " if ok else "FAIL ") + what); fails += not ok
def get(p, raw=False):
    b = urllib.request.urlopen(base + p, timeout=20).read()
    return b if raw else json.loads(b)
lib = get("/api/library")
kinds = {}
for i in lib["items"]:
    kinds[i["k"]] = kinds.get(i["k"], 0) + 1
check(f"the demo library scans into films and series {kinds}", kinds.get("film", 0) >= 10 and kinds.get("series", 0) + kinds.get("show", 0) >= 1)
by = {i["t"]: i for i in lib["items"]}
t = get(f"/api/title/{by['Tidewater']['id']}")
rel = t["releases"]
check("a title page lists its releases, ranked from 1", rel and rel[0]["rank"] == 1 and len(rel) >= 2)
why = " ".join(rel[0].get("reasons") or [])
check("the original mix beats an added remix (Tidewater plays its original DTS-HD MA, the upmix ranks last)",
      "Original audio: DTS-HD MA" in why and "Upmix" in rel[-1]["name"])
check("the page is served", b"<html" in get("/", raw=True).lower())
check("the web app manifest is valid JSON with icons", bool(json.loads(get("/manifest.webmanifest", raw=True)).get("icons")))
check("the service worker is served", b"caches" in get("/sw.js", raw=True))
try:
    urllib.request.urlopen(urllib.request.Request(base + "/api/watchlist", data=b'{"id":"x"}', headers={"Content-Type": "application/json"}), timeout=10)
    refused = False
except urllib.error.HTTPError as e:
    refused = e.code == 403
check("a write without the X-Foyer header is refused", refused)
lanes = get(f"/api/lanes/{by['Tidewater']['id']}")
check("the demo's made-up picture lane and score are drawn on the film's page", bool(lanes["picture"] and lanes["sound"]))
ask = {q["id"]: q for q in get("/api/ask")["questions"]}
check("Ask the library answers from them", all(ask[q]["films"] for q in ("overhead", "jump", "bass", "bright", "colour", "dark")))
room = get("/api/room")
check("the room view reads the made-up Omniphony layout", not room["error"] and len(room["speakers"]) == 12)
check("the made-up blind tests are listed", len(get("/api/blind")["history"]) == 2)
tk = get("/api/tickets")
check("the ticket wall reads the made-up showings, with records", tk["total"] >= 10 and any(r["value"] is not None for r in tk["records"]))
check("the booth answers with nothing playing", get("/api/booth")["now"]["playing"] is False)
check("the booth finds a film's moments", len(get(f"/api/booth/{by['Tidewater']['id']}")["moments"]) > 0)
ss = get("/api/scenesearch")
check("scene search says how it is", ss["installed"] is False and ss["films"] == 0 and "thumbs" in ss)
tour = get("/api/tour")
check("the guest tour picks a stop per question from the made-up measurements", len(tour["stops"]) == 5 and len({s["tid"] for s in tour["stops"]}) == 5)
import demo
demo.seed(base)
lib = get("/api/library")
check("watchlist and scenes save through the API", len(lib.get("scenes", [])) == 5)
sys.exit(1 if fails else 0)
PY
