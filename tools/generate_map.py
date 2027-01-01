#!/usr/bin/env python3
"""Rasterise tools/layout.py into a Nav2 occupancy map (PGM + YAML).

Output (default):
    nursing_care_ws/src/nursing_care_gazebo/maps/nursing_map.pgm
    nursing_care_ws/src/nursing_care_gazebo/maps/nursing_map.yaml

Values follow the ROS map convention: 0 = occupied, 254 = free, 205 = unknown.
Outside the outer walls stays unknown; walls, static furniture and the elder
models are stamped as occupied.
"""
from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import layout  # noqa: E402

MAP_DIR = HERE.parent / "nursing_care_ws" / "src" / "nursing_care_gazebo" / "maps"

RESOLUTION = 0.05
MARGIN = 0.30
ORIGIN_X = layout.X_MIN - MARGIN      # -6.5
ORIGIN_Y = layout.Y_MIN - MARGIN      # -5.7
WIDTH = int(round((layout.X_MAX - layout.X_MIN + 2 * MARGIN) / RESOLUTION))    # 260
HEIGHT = int(round((layout.Y_MAX - layout.Y_MIN + 2 * MARGIN) / RESOLUTION))   # 228

OCCUPIED = 0
FREE = 254
UNKNOWN = 205


def world_to_cell(x, y):
    c = int(math.floor((x - ORIGIN_X) / RESOLUTION))
    r = HEIGHT - 1 - int(math.floor((y - ORIGIN_Y) / RESOLUTION))  # image row 0 = top (max y)
    return r, c


def cell_center(r, c):
    x = ORIGIN_X + (c + 0.5) * RESOLUTION
    y = ORIGIN_Y + (HEIGHT - 1 - r + 0.5) * RESOLUTION
    return x, y


def build_grid():
    grid = [[UNKNOWN] * WIDTH for _ in range(HEIGHT)]
    # interior -> free
    for r in range(HEIGHT):
        for c in range(WIDTH):
            x, y = cell_center(r, c)
            if layout.X_MIN <= x <= layout.X_MAX and layout.Y_MIN <= y <= layout.Y_MAX:
                grid[r][c] = FREE
    # stamp obstacles
    for xmin, ymin, xmax, ymax, _name in layout.obstacle_rects():
        r0, c0 = world_to_cell(xmin, ymax)
        r1, c1 = world_to_cell(xmax, ymin)
        for r in range(max(0, min(r0, r1)), min(HEIGHT - 1, max(r0, r1)) + 1):
            for c in range(max(0, min(c0, c1)), min(WIDTH - 1, max(c0, c1)) + 1):
                x, y = cell_center(r, c)
                if xmin <= x <= xmax and ymin <= y <= ymax:
                    grid[r][c] = OCCUPIED
    return grid


def write_pgm(path: Path, grid) -> None:
    data = bytearray()
    for row in grid:
        data.extend(row)
    header = f"P5\n{WIDTH} {HEIGHT}\n255\n".encode("ascii")
    path.write_bytes(header + bytes(data))


def write_yaml(path: Path, image_name: str) -> None:
    text = (
        f"image: {image_name}\n"
        f"resolution: {RESOLUTION}\n"
        f"origin: [{ORIGIN_X:.2f}, {ORIGIN_Y:.2f}, 0.0]\n"
        "negate: 0\n"
        "occupied_thresh: 0.65\n"
        "free_thresh: 0.196\n"
    )
    path.write_text(text, encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out-dir", default=str(MAP_DIR))
    args = ap.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    grid = build_grid()
    pgm = out_dir / "nursing_map.pgm"
    yml = out_dir / "nursing_map.yaml"
    write_pgm(pgm, grid)
    write_yaml(yml, pgm.name)

    occ = sum(row.count(OCCUPIED) for row in grid)
    free = sum(row.count(FREE) for row in grid)
    unk = sum(row.count(UNKNOWN) for row in grid)
    print(f"wrote {pgm} ({WIDTH}x{HEIGHT}) occupied={occ} free={free} unknown={unk}")
    print(f"wrote {yml}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
