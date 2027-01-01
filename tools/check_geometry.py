#!/usr/bin/env python3
"""Check that every waypoint/route in waypoints.yaml is physically reachable.

Checks (all against the same layout that generates world + map):
  1. every waypoint has >= ROBOT_RADIUS clearance from walls/furniture/models;
  2. every patrol leg and every medication route can be planned with an
     A* search on the inflated occupancy grid;
  3. prints the route length in metres and the tightest clearance per leg.

Exit code 0 = all good, 1 = at least one failure.

Usage:
    python3 tools/check_geometry.py
"""
from __future__ import annotations

import argparse
import heapq
import math
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import layout  # noqa: E402
import generate_map as gm  # noqa: E402

DEFAULT_WAYPOINTS = (
    HERE.parent
    / "nursing_care_ws"
    / "src"
    / "nursing_care"
    / "config"
    / "waypoints.yaml"
)
CLEARANCE_TARGET = layout.ROBOT_RADIUS + 0.05  # recommended margin (0.27 m)


def distance_field(grid):
    """Chamfer (3-4) distance transform in cell units from OCCUPIED cells."""
    h, w = len(grid), len(grid[0])
    inf = 1e9
    d = [[0.0 if grid[r][c] == gm.OCCUPIED else inf for c in range(w)] for r in range(h)]
    for r in range(h):
        row = d[r]
        prev = d[r - 1] if r > 0 else None
        for c in range(w):
            v = row[c]
            if c > 0 and row[c - 1] + 1.0 < v:
                v = row[c - 1] + 1.0
            if prev is not None:
                if prev[c] + 1.0 < v:
                    v = prev[c] + 1.0
                if c > 0 and prev[c - 1] + 1.4142 < v:
                    v = prev[c - 1] + 1.4142
                if c < w - 1 and prev[c + 1] + 1.4142 < v:
                    v = prev[c + 1] + 1.4142
            row[c] = v
    for r in range(h - 1, -1, -1):
        row = d[r]
        nxt = d[r + 1] if r < h - 1 else None
        for c in range(w - 1, -1, -1):
            v = row[c]
            if c < w - 1 and row[c + 1] + 1.0 < v:
                v = row[c + 1] + 1.0
            if nxt is not None:
                if nxt[c] + 1.0 < v:
                    v = nxt[c] + 1.0
                if c < w - 1 and nxt[c + 1] + 1.4142 < v:
                    v = nxt[c + 1] + 1.4142
                if c > 0 and nxt[c - 1] + 1.4142 < v:
                    v = nxt[c - 1] + 1.4142
            row[c] = v
    return d


def astar(grid, dist, start, goal):
    """8-connected A* on cells with distance >= clearance threshold."""
    need = layout.ROBOT_RADIUS / gm.RESOLUTION
    h, w = len(grid), len(grid[0])
    sr, sc = gm.world_to_cell(*start)
    gr, gc = gm.world_to_cell(*goal)

    def ok(r, c):
        return 0 <= r < h and 0 <= c < w and dist[r][c] > need

    if not (ok(sr, sc) and ok(gr, gc)):
        return None
    moves = [
        (-1, 0, 1.0), (1, 0, 1.0), (0, -1, 1.0), (0, 1, 1.0),
        (-1, -1, 1.4142), (-1, 1, 1.4142), (1, -1, 1.4142), (1, 1, 1.4142),
    ]
    open_heap = [(math.hypot(gr - sr, gc - sc), 0.0, sr, sc)]
    g_score = {(sr, sc): 0.0}
    while open_heap:
        _f, g, r, c = heapq.heappop(open_heap)
        if (r, c) == (gr, gc):
            return g * gm.RESOLUTION
        if g > g_score.get((r, c), 1e18):
            continue
        for dr, dc, cost in moves:
            nr, nc = r + dr, c + dc
            if not ok(nr, nc):
                continue
            if dr != 0 and dc != 0 and not (ok(r + dr, c) and ok(r, c + dc)):
                continue  # no diagonal corner-cutting through a wall corner
            ng = g + cost
            if ng < g_score.get((nr, nc), 1e18):
                g_score[(nr, nc)] = ng
                heapq.heappush(open_heap, (ng + math.hypot(gr - nr, gc - nc), ng, nr, nc))
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--waypoints", default=str(DEFAULT_WAYPOINTS))
    args = ap.parse_args()

    data = yaml.safe_load(Path(args.waypoints).read_text(encoding="utf-8"))
    wps = {k: (float(v["x"]), float(v["y"]), float(v.get("yaw", 0.0))) for k, v in data["waypoints"].items()}
    route = list(data["patrol_route"])

    grid = gm.build_grid()
    dist = distance_field(grid)

    failures = []
    print("== waypoint clearance ==")
    for name, (x, y, _yaw) in wps.items():
        r, c = gm.world_to_cell(x, y)
        d_m = dist[r][c] * gm.RESOLUTION
        status = "OK" if d_m >= layout.ROBOT_RADIUS else "FAIL"
        if status == "FAIL":
            failures.append(f"waypoint {name} clearance {d_m:.2f} < {layout.ROBOT_RADIUS}")
        note = "" if d_m >= CLEARANCE_TARGET else "  (tight: below %.2f margin)" % CLEARANCE_TARGET
        print(f"  {name:14s} ({x:5.2f}, {y:5.2f}) clearance={d_m:.2f} m  {status}{note}")

    legs = []
    # the robot starts every patrol at home -> include that first leg too
    if route and route[0] != "home" and "home" in wps:
        legs.append(("patrol home->%s" % route[0], "home", route[0]))
    for a, b in zip(route, route[1:]):
        legs.append((f"patrol {a}->{b}", a, b))
    for elder, r in data.get("med_routes", {}).items():
        if r and r[0] != "home" and "home" in wps:
            legs.append((f"med[{elder}] home->{r[0]}", "home", r[0]))
        for a, b in zip(r, r[1:]):
            legs.append((f"med[{elder}] {a}->{b}", a, b))

    print("== route reachability (A*, clearance > %.2f m) ==" % layout.ROBOT_RADIUS)
    total = 0.0
    for label, a, b in legs:
        length = astar(grid, dist, wps[a][:2], wps[b][:2])
        if length is None:
            failures.append(f"{label} unreachable")
            print(f"  {label:38s} UNREACHABLE")
        else:
            total += length
            print(f"  {label:38s} {length:5.2f} m")
    print(f"  total planned length: {total:.2f} m")

    print("== doors ==")
    for name, cx, cy, width in layout.DOORS:
        need_w = 2 * (layout.ROBOT_RADIUS + 0.05)
        ok = width >= need_w
        if not ok:
            failures.append(f"{name} width {width:.2f} < {need_w:.2f}")
        print(f"  {name:16s} width={width:.2f} m  {'OK' if ok else 'FAIL'}")

    if failures:
        print("\nFAILED:")
        for f in failures:
            print("  -", f)
        return 1
    print("\nALL GEOMETRY CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
