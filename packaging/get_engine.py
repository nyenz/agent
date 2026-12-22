"""Put the local AI engine in dist-engine/ (checked against the fingerprint in engine.json)."""

from __future__ import annotations

import fnmatch
import hashlib
import io
import json
import shutil
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
info = json.loads((ROOT / "packaging" / "engine.json").read_text())
out = ROOT / "dist-engine"

with urllib.request.urlopen(info["url"], timeout=120) as response:
    data = response.read()
if hashlib.sha256(data).hexdigest() != info["sha256"]:
    sys.exit("The engine download does not match its fingerprint.")
shutil.rmtree(out, ignore_errors=True)
out.mkdir()
with zipfile.ZipFile(io.BytesIO(data)) as archive:
    for item in archive.infolist():
        name = Path(item.filename).name
        if item.is_dir() or not any(fnmatch.fnmatch(name, k) for k in info["keep"]) or any(fnmatch.fnmatch(name, d) for d in info["drop"]):
            continue
        (out / name).write_bytes(archive.read(item))
print("Engine files:", len(list(out.iterdir())), "MB:", round(sum(p.stat().st_size for p in out.iterdir()) / 1e6))
