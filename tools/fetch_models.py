#!/usr/bin/env python3
"""Download the official Gazebo Fuel models used by nursing_home.world.

Every model is fetched from the public Gazebo Fuel REST API:
    https://fuel.gazebosim.org/1.0/<owner>/models/<name>/tip/<name>.zip

Destination defaults to the gazebo package models directory
(nursing_care_ws/src/nursing_care_gazebo/models), which the launch file puts
on GAZEBO_MODEL_PATH.  Already-downloaded models are skipped unless --force.

Usage:
    python3 tools/fetch_models.py
    python3 tools/fetch_models.py --dest ~/.gazebo/models
"""
from __future__ import annotations

import argparse
import io
import sys
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import layout  # noqa: E402

DEFAULT_DEST = (
    HERE.parent / "nursing_care_ws" / "src" / "nursing_care_gazebo" / "models"
)
FUEL_URL = "https://fuel.gazebosim.org/1.0/{owner}/models/{name}/tip/{name}.zip"


def fetch_one(owner: str, name: str, dest: Path, force: bool = False, timeout: int = 120):
    target = dest / name
    if (target / "model.sdf").exists() and not force:
        return "skip (exists)"
    url = FUEL_URL.format(owner=owner, name=name)
    req = urllib.request.Request(url, headers={"User-Agent": "yihu-zhiban-fetch/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        blob = resp.read()
    target.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        # zip entries are relative to the model root (meshes/, model.config, model.sdf ...)
        for member in zf.namelist():
            if member.startswith("/") or ".." in Path(member).parts:
                raise ValueError(f"unsafe path in {name}.zip: {member}")
        zf.extractall(target)
    return f"ok ({len(blob) // 1024} KiB)"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dest", default=str(DEFAULT_DEST))
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args(argv)

    dest = Path(args.dest).expanduser()
    dest.mkdir(parents=True, exist_ok=True)
    failed = 0
    for owner, name in layout.FUEL_MODELS:
        try:
            msg = fetch_one(owner, name, dest, force=args.force)
            print(f"  {name:22s} {msg}")
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"  {name:22s} FAILED: {exc}")
    print(f"dest: {dest}")
    if failed:
        print(f"{failed} model(s) failed to download")
        return 1
    print("all models ready")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
