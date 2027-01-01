"""Lightweight vision helpers (pure Python parts).

Only the colour classification of the four-colour medicine boxes is pure
Python here; the ROS node uses OpenCV for the actual pixel work.
The HSV convention matches OpenCV: H in [0, 179], S in [0, 255], V in [0, 255].
"""
from __future__ import annotations

import colorsys
from typing import Iterable, List, Tuple

# Slot geometry comes from the nursing_home.world medicine counter:
# four slots at x = 1.62, 1.74, 1.86, 1.98 (spacing 0.12 m), left-to-right
# from top view: red, blue, green, yellow.
SLOT_X = (1.62, 1.74, 1.86, 1.98)
SLOT_COLORS = ("red", "blue", "green", "yellow")


def rgb_to_hsv_h180(r: int, g: int, b: int) -> Tuple[float, float, float]:
    """RGB (0-255) -> OpenCV-style HSV (H 0-179, S 0-255, V 0-255)."""
    h, s, v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
    return h * 180.0, s * 255.0, v * 255.0


def classify_medbox_hsv(h: float, s: float, v: float) -> str:
    """Classify one HSV pixel/mean into a medicine-box colour name."""
    if s < 60 or v < 40:
        return "unknown"
    if h <= 8 or h >= 170:
        return "red"
    if 20 <= h <= 38:
        return "yellow"
    if 40 <= h <= 85:
        return "green"
    if 95 <= h <= 130:
        return "blue"
    return "unknown"


def majority_color_with_confidence(
    pixels: Iterable[Tuple[float, float, float]],
) -> Tuple[str, float]:
    """Majority vote over HSV pixels, ignoring unknown ones.

    Returns ``(color, confidence)`` where confidence is the winning colour's
    share of the *classifiable* pixels (0.0 when nothing was classifiable).
    """
    counts = {"red": 0, "blue": 0, "green": 0, "yellow": 0}
    total = 0
    for h, s, v in pixels:
        c = classify_medbox_hsv(h, s, v)
        if c in counts:
            counts[c] += 1
            total += 1
    best = max(counts, key=lambda k: counts[k])
    if total == 0:
        return "unknown", 0.0
    return best, counts[best] / total


def majority_color(pixels: Iterable[Tuple[float, float, float]]) -> str:
    """Majority vote over HSV pixels, ignoring unknown ones."""
    color, _confidence = majority_color_with_confidence(pixels)
    return color


def slot_colors_from_strip(
    strip_pixels: Iterable[Iterable[Tuple[float, float, float]]],
) -> List[str]:
    """Classify one HSV pixel list per slot (left-to-right order)."""
    return [majority_color(pixels) for pixels in strip_pixels]


def verify_medbox_observation(observed_colors: List[str], expected_slot: int) -> dict:
    """Structured verification result for one observed 4-slot strip.

    ``observed_colors`` is indexed by slot (0..3, left-to-right).  The result
    tells the caller whether the box in the expected slot has the colour the
    medication task asked for.
    """
    expected = expected_color(expected_slot)
    observed = (
        observed_colors[expected_slot]
        if 0 <= expected_slot < len(observed_colors)
        else "unknown"
    )
    return {
        "expected_slot": expected_slot,
        "expected_color": expected,
        "observed_color": observed,
        "match": expected == observed and observed != "unknown",
        "observed_colors": list(observed_colors),
    }


def slot_index_for_x(x: float) -> int:
    """Return the nearest slot index (0-3) for a world x coordinate."""
    dists = [abs(x - sx) for sx in SLOT_X]
    return dists.index(min(dists))


def expected_color(slot_index: int) -> str:
    if 0 <= slot_index < len(SLOT_COLORS):
        return SLOT_COLORS[slot_index]
    return "unknown"


def verify_slot(slot_index: int, observed_color: str) -> bool:
    """True when the observed box colour matches the slot's expected colour."""
    return expected_color(slot_index) == observed_color
