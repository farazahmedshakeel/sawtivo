#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Brand geometry for Sawtivo.

The S mark is defined once, here, and drawn by three consumers: the app window,
the installer header, and tools/make_brand.py which renders the icon, monogram
and wordmark. Stdlib only, so the installer can use it without app dependencies.

Coded and developed by Faraz Ahmed Shakeel. Do not claim work that is not yours.
"""

from __future__ import annotations

import math
from typing import Any, List, Tuple

BRAND_INK = "#0E6B52"
BRAND_MINT = "#45D6A6"

# Two cubic Beziers per lobe of the S. Coordinates are 0..1.
MARK_CURVES: Tuple[Tuple[Tuple[float, float], ...], ...] = (
    ((0.748, 0.318), (0.748, 0.158), (0.598, 0.118), (0.478, 0.142)),
    ((0.478, 0.142), (0.292, 0.172), (0.208, 0.288), (0.238, 0.412)),
    ((0.238, 0.412), (0.268, 0.520), (0.382, 0.548), (0.502, 0.562)),
    ((0.502, 0.562), (0.642, 0.578), (0.756, 0.632), (0.776, 0.742)),
    ((0.776, 0.742), (0.796, 0.858), (0.682, 0.904), (0.522, 0.904)),
    ((0.522, 0.904), (0.368, 0.904), (0.262, 0.862), (0.242, 0.762)),
)

# Half stroke width, in the same 0..1 space. Constant weight keeps the letter
# crisp at 16 px and stops the mark from looking drawn by hand.
HALF_STROKE = 0.081


def mark_spine(samples: int = 26) -> List[Tuple[float, float]]:
    """Sample the S skeleton."""
    points: List[Tuple[float, float]] = []
    for start, c1, c2, end in MARK_CURVES:
        for step in range(samples):
            t = step / samples
            inverse = 1.0 - t
            a = inverse * inverse * inverse
            b = 3 * inverse * inverse * t
            c = 3 * inverse * t * t
            d = t * t * t
            points.append((
                a * start[0] + b * c1[0] + c * c2[0] + d * end[0],
                a * start[1] + b * c1[1] + c * c2[1] + d * end[1],
            ))
    points.append(MARK_CURVES[-1][-1])
    return points


def _ribbon(scale: float) -> List[Tuple[float, float]]:
    """Outline of the stroked S, as two offset edges around the spine."""
    points = [(x * scale, y * scale) for x, y in mark_spine()]
    count = len(points)
    left: List[Tuple[float, float]] = []
    right: List[Tuple[float, float]] = []
    reach = HALF_STROKE * scale
    for index, (x, y) in enumerate(points):
        before = points[max(0, index - 1)]
        after = points[min(count - 1, index + 1)]
        dx, dy = after[0] - before[0], after[1] - before[1]
        length = math.hypot(dx, dy) or 1.0
        left.append((x - dy / length * reach, y + dx / length * reach))
        right.append((x + dy / length * reach, y - dx / length * reach))
    return left + list(reversed(right))


def mark_geometry(size: float) -> Tuple[List[float], List[Tuple[float, float, float]]]:
    """Outline and rounded termini for the mark inside a size x size box."""
    raw = _ribbon(1.0)
    xs = [point[0] for point in raw]
    ys = [point[1] for point in raw]
    width, height = max(xs) - min(xs), max(ys) - min(ys)
    scale = size / max(width, height)
    offset_x = (size - width * scale) / 2 - min(xs) * scale
    offset_y = (size - height * scale) / 2 - min(ys) * scale
    outline: List[float] = []
    for x, y in raw:
        outline.extend((x * scale + offset_x, y * scale + offset_y))
    spine = mark_spine()
    termini: List[Tuple[float, float, float]] = []
    for point in (spine[0], spine[-1]):
        termini.append((
            point[0] * scale + offset_x,
            point[1] * scale + offset_y,
            HALF_STROKE * scale,
        ))
    return outline, termini


def mark_outline(size: float) -> List[float]:
    """The S ribbon scaled to fill a size x size box, centred."""
    return mark_geometry(size)[0]


def draw_mark(canvas: Any, x: float, y: float, size: float, color: str, tags: str = "brand-mark") -> int:
    """Draw the Sawtivo mark filling a size x size box at (x, y)."""
    outline, termini = mark_geometry(size)
    for cx, cy, reach in termini:
        canvas.create_oval(
            x + cx - reach, y + cy - reach, x + cx + reach, y + cy + reach,
            fill=color, outline="", tags=tags,
        )
    return canvas.create_polygon(
        [x + value for value in outline], fill=color, outline="", tags=tags,
    )
