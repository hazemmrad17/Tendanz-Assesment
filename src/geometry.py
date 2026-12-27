"""Géométrie des boîtes englobantes.

Convention unique pour tout le JSON : coordonnées en points PDF (1/72 de pouce),
origine en haut à gauche de la page, format [x0, y0, x1, y1].
"""

from __future__ import annotations

from typing import Iterable, Sequence

Box = list[float]


def union(boxes: Iterable[Sequence[float] | None]) -> Box | None:
    """Plus petite boîte contenant toutes les boîtes données (None ignorés)."""
    kept = [b for b in boxes if b is not None]
    if not kept:
        return None
    return [
        round(min(b[0] for b in kept), 1),
        round(min(b[1] for b in kept), 1),
        round(max(b[2] for b in kept), 1),
        round(max(b[3] for b in kept), 1),
    ]


def iou(a: Sequence[float], b: Sequence[float]) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    area_a = (a[2] - a[0]) * (a[3] - a[1])
    area_b = (b[2] - b[0]) * (b[3] - b[1])
    union_area = area_a + area_b - inter
    return inter / union_area if union_area > 0 else 0.0


def px_to_points(box: Sequence[float], zoom: float) -> Box:
    """Convertit une boîte en pixels de rendu (zoom = pixels par point) en points PDF."""
    return [round(v / zoom, 1) for v in box]


def clamp_box(box: Sequence[float] | None, width: float, height: float) -> Box | None:
    """Ramène une boîte dans la page [0, width] x [0, height]."""
    if box is None:
        return None
    x0, x1 = sorted((float(box[0]), float(box[2])))
    y0, y1 = sorted((float(box[1]), float(box[3])))
    x0 = max(0.0, min(width, x0))
    x1 = max(0.0, min(width, x1))
    y0 = max(0.0, min(height, y0))
    y1 = max(0.0, min(height, y1))
    if x1 <= x0 or y1 <= y0:
        return None
    return [round(x0, 1), round(y0, 1), round(x1, 1), round(y1, 1)]
