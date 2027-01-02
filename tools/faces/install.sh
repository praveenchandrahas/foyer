#!/bin/bash
# Install Foyer's face helper ("who's on screen"): a virtual environment with InsightFace, ONNX Runtime and OpenCV, and
# InsightFace's buffalo_l models (about 330 MB), under ~/.local/share/foyer/faces (or the folder given).
#
# RESEARCH USE ONLY. InsightFace's pretrained models are licensed for non-commercial research use only. This feature is
# an experiment, not for production. Everything runs on this computer: no frame leaves it; only the cast's portraits
# are fetched from TMDB.
set -euo pipefail
DIR="${1:-$HOME/.local/share/foyer/faces}"
HERE="$(cd "$(dirname "$0")" && pwd)"
echo "Foyer's face helper: research use only (InsightFace's models are licensed for non-commercial research)."
echo "Installing into $DIR"
mkdir -p "$DIR"
python3 -m venv "$DIR/venv"
"$DIR/venv/bin/pip" install -q --upgrade pip
"$DIR/venv/bin/pip" install -q insightface onnxruntime opencv-python-headless numpy
echo "Fetching the models (about 330 MB) and checking they load…"
echo '{"op": "hello"}' | "$DIR/venv/bin/python" -I "$HERE/foyer_faces.py" "$DIR" 5 2>/dev/null
echo "Done. Restart Foyer (foyer restart). If you installed somewhere else, set faces_python = $DIR/venv/bin/python in foyer.ini."
