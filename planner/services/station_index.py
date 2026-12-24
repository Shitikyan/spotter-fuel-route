"""In-memory station table + spatial matching of stations to a route.

All stations (~6.7k rows) are loaded from the DB once per process into numpy arrays,
so a request never touches the database.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass

import numpy as np
from scipy.spatial import cKDTree

from .geo import chord_to_miles, densify, miles_to_chord, to_unit_xyz


@dataclass
class StationTable:
    ids: np.ndarray        # FuelStation.pk
    lat: np.ndarray
    lon: np.ndarray
    price: np.ndarray      # float USD/gal
    xyz: np.ndarray        # unit vectors
    records: list[dict]    # display fields, same order as the arrays

    def __len__(self) -> int:
        return len(self.ids)


@dataclass(frozen=True)
class RouteStation:
    index: int             # row in StationTable
    route_mile: float      # distance along the route of the closest route point
    offset_miles: float    # straight-line distance from the route


_lock = threading.Lock()
_table: StationTable | None = None


def _load_table() -> StationTable:
    from planner.models import FuelStation

    rows = list(FuelStation.objects.values(
        'id', 'opis_id', 'name', 'address', 'city', 'state', 'price', 'latitude', 'longitude'))
    lat = np.array([r['latitude'] for r in rows], dtype=float)
    lon = np.array([r['longitude'] for r in rows], dtype=float)
    return StationTable(
        ids=np.array([r['id'] for r in rows], dtype=np.int64),
        lat=lat,
        lon=lon,
        price=np.array([float(r['price']) for r in rows], dtype=float),
        xyz=to_unit_xyz(lat, lon) if rows else np.empty((0, 3)),
        records=rows,
    )


def get_station_table() -> StationTable:
    global _table
    if _table is None:
        with _lock:
            if _table is None:
                _table = _load_table()
    return _table


def invalidate_station_index() -> None:
    global _table
    with _lock:
        _table = None


def stations_along_route(route_lonlat: np.ndarray, max_offset_miles: float,
                         sample_step_miles: float = 0.5) -> tuple[list[RouteStation], float]:
    """Find stations within ``max_offset_miles`` of the route.

    The route is resampled every ``sample_step_miles`` and put in a KD-tree (on the unit
    sphere); every station is then matched to its nearest route sample in one vectorised
    query. Returns (stations sorted by route mile, total route miles).
    """
    table = get_station_table()
    points, cum_miles = densify(route_lonlat, sample_step_miles)
    total = float(cum_miles[-1])
    if not len(table):
        return [], total

    # Cheap pre-filter: bounding box of the route plus a margin.
    margin_deg = max_offset_miles / 50.0 + 0.05
    lo_lon, lo_lat = points.min(axis=0) - margin_deg
    hi_lon, hi_lat = points.max(axis=0) + margin_deg
    candidates = np.nonzero((table.lat >= lo_lat) & (table.lat <= hi_lat)
                            & (table.lon >= lo_lon) & (table.lon <= hi_lon))[0]
    if not len(candidates):
        return [], total

    tree = cKDTree(to_unit_xyz(points[:, 1], points[:, 0]))
    chord, nearest = tree.query(table.xyz[candidates], k=1,
                                distance_upper_bound=miles_to_chord(max_offset_miles))
    hit = np.isfinite(chord)
    offsets = chord_to_miles(chord[hit])
    result = [
        RouteStation(index=int(i), route_mile=float(cum_miles[n]), offset_miles=float(o))
        for i, n, o in zip(candidates[hit], nearest[hit], offsets)
    ]
    result.sort(key=lambda s: (s.route_mile, table.price[s.index]))
    return result, total
