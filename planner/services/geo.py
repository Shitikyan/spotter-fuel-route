"""Small, dependency-free geodesy helpers (miles, WGS84 sphere approximation)."""
from __future__ import annotations

import numpy as np

EARTH_RADIUS_MILES = 3958.7613
METERS_PER_MILE = 1609.344


def to_unit_xyz(lat_deg, lon_deg) -> np.ndarray:
    """Convert lat/lon (scalars or arrays, degrees) to 3D unit vectors.

    Euclidean (chord) distance between unit vectors is monotonic with great-circle
    distance, which lets us use a plain KD-tree for radius queries on the sphere.
    """
    lat = np.radians(np.asarray(lat_deg, dtype=float))
    lon = np.radians(np.asarray(lon_deg, dtype=float))
    cos_lat = np.cos(lat)
    return np.stack([cos_lat * np.cos(lon), cos_lat * np.sin(lon), np.sin(lat)], axis=-1)


def miles_to_chord(miles: float) -> float:
    """Great-circle distance in miles -> chord length on the unit sphere."""
    return 2.0 * np.sin(miles / (2.0 * EARTH_RADIUS_MILES))


def chord_to_miles(chord):
    return 2.0 * EARTH_RADIUS_MILES * np.arcsin(np.clip(np.asarray(chord) / 2.0, 0.0, 1.0))


def haversine_miles(lat1, lon1, lat2, lon2):
    lat1, lon1, lat2, lon2 = map(np.radians, (lat1, lon1, lat2, lon2))
    a = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    return 2 * EARTH_RADIUS_MILES * np.arcsin(np.sqrt(a))


def densify(coords: np.ndarray, step_miles: float) -> tuple[np.ndarray, np.ndarray]:
    """Resample a polyline so consecutive points are at most ``step_miles`` apart.

    ``coords`` is an (N, 2) array of [lon, lat]. Returns (points [lon, lat], cumulative miles).
    Linear interpolation in lon/lat is fine at this step size.
    """
    coords = np.asarray(coords, dtype=float)
    if len(coords) < 2:
        return coords.copy(), np.zeros(len(coords))
    seg = haversine_miles(coords[:-1, 1], coords[:-1, 0], coords[1:, 1], coords[1:, 0])
    n_sub = np.maximum(1, np.ceil(seg / step_miles).astype(int))
    seg_idx = np.repeat(np.arange(len(seg)), n_sub)
    first = np.concatenate([[0], np.cumsum(n_sub)[:-1]])
    t = (np.arange(len(seg_idx)) - first[seg_idx] + 1) / n_sub[seg_idx]
    pts = coords[seg_idx] + t[:, None] * (coords[seg_idx + 1] - coords[seg_idx])
    cum = np.concatenate([[0.0], np.cumsum(seg)])
    miles = cum[seg_idx] + t * seg[seg_idx]
    return np.vstack([coords[:1], pts]), np.concatenate([[0.0], miles])


def thin_polyline(coords: np.ndarray, min_step_miles: float = 0.5) -> np.ndarray:
    """Drop vertices closer than ``min_step_miles`` to the previously kept one.

    Keeps real road vertices (so the shape stays exact) but shrinks a route ~5-10x.
    """
    coords = np.asarray(coords, dtype=float)
    if len(coords) <= 2:
        return coords
    seg = haversine_miles(coords[:-1, 1], coords[:-1, 0], coords[1:, 1], coords[1:, 0])
    keep, acc = [0], 0.0
    for i, d in enumerate(seg, start=1):
        acc += d
        if acc >= min_step_miles:
            keep.append(i)
            acc = 0.0
    if keep[-1] != len(coords) - 1:
        keep.append(len(coords) - 1)
    return coords[keep]
