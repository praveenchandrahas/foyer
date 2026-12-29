#!/bin/bash
# Install Foyer's scene search helper: a virtual environment with PyTorch (CPU only), Transformers and Pillow, and the
# image-and-text model (SigLIP 2 Base, Apache-2.0, about 1.4 GB; or CLIP ViT-B/32, MIT, about 600 MB, with "clip" as the
# second argument), under ~/.local/share/foyer/scenesearch (or the folder given first). Everything runs on this computer.
set -euo pipefail
DIR="${1:-$HOME/.local/share/foyer/scenesearch}"
MODEL="${2:-siglip2}"
HERE="$(cd "$(dirname "$0")" && pwd)"
echo "Installing Foyer's scene search helper into $DIR (model: $MODEL)"
mkdir -p "$DIR"
python3 -m venv "$DIR/venv"
"$DIR/venv/bin/pip" install -q --upgrade pip
"$DIR/venv/bin/pip" install -q torch --index-url https://download.pytorch.org/whl/cpu
"$DIR/venv/bin/pip" install -q transformers pillow numpy sentencepiece protobuf
echo "Fetching the model and checking it loads…"
echo '{"op": "hello"}' | "$DIR/venv/bin/python" -I "$HERE/foyer_scenesearch.py" "$DIR" 5 "$MODEL" 2>/dev/null
echo "Done. Restart Foyer (foyer restart), then time it on your thumbnails: foyer scenesearch bench"
[ "$MODEL" = "siglip2" ] || echo "Set scenesearch_model = $MODEL in foyer.ini."
