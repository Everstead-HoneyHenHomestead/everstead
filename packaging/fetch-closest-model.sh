#!/bin/bash
# Downloads the plain-language matching model once, from its official Hugging
# Face repo at the pinned commit in horizon/assistant/closest_model.json, into
# build/models/<folder>, and checks every file's SHA-256. Run it on a fresh
# clone before packaging/build-deb.sh. Nothing is downloaded if it's there.
set -euo pipefail
PROJECT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
/usr/bin/python3 -I - "$PROJECT" <<'PY'
import hashlib, json, sys, urllib.request
from pathlib import Path
project = Path(sys.argv[1])
m = json.loads((project / "horizon/assistant/closest_model.json").read_text())
repo = m["source"].removeprefix("https://huggingface.co/")
folder = project / "build" / "models" / m["folder"]
folder.mkdir(parents=True, exist_ok=True)
def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
for info in m["files"].values():
    target = folder / info["name"]
    if target.is_file() and sha(target) == info["sha256"]:
        print("already here:", target.name); continue
    url = f"https://huggingface.co/{repo}/resolve/{m['commit']}/{info['from']}"
    print("downloading", url)
    with urllib.request.urlopen(url, timeout=120) as r:
        data = r.read()
    if hashlib.sha256(data).hexdigest() != info["sha256"]:
        sys.exit(f"{info['name']}: the checksum doesn't match. Not saved.")
    target.write_bytes(data)
card = folder / "README.md"
if not card.is_file():
    with urllib.request.urlopen(f"https://huggingface.co/{repo}/resolve/{m['commit']}/README.md", timeout=60) as r:
        card.write_bytes(r.read())
print("Model ready in", folder)
PY
