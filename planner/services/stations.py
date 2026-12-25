"""In-memory station repository and spatial matching of stations to a route.

The ~6.6k stations are read from the database once per process into numpy arrays, so a
request never touches the database. ``get_station_repository()`` is the single, explicit
place where that happens; ``reset_station_repository()`` drops it (after reloading data,
or between tests).
"""
from __future__ import annotations

import threading
from dataclasses import dataclass

import numpy as np
from scipy.spatial import cKDTree

from .domain import Station
from .geo import chord_to_miles, densify, miles_to_chord, to_unit_xyz
from .routing import parse_highways


@dataclass(frozen=True)
class RouteStation:
    """A station matched to a route."""

    index: int             # position in the repository
    route_mile: float      # distance along the route of the closest route point
    offset_miles: float    # straight-line distance from the route
    route_lon: float       # the closest route point
    route_lat: float


class StationRepository:
    def __init__(self, stations: list[Station]):
        self.stations = stations
        self.lat = np.array([s.lat for s in stations], dtype=float)
        self.lon = np.array([s.lon for s in stations], dtype=float)
        self.price = np.array([s.price for s in stations], dtype=float)
        self._xyz = to_unit_xyz(self.lat, self.lon) if stations else np.empty((0, 3))
        # Interstate / US highways named in the address ("I-44, EXIT 283" -> {"I-44"}).
        self.highways = [parse_highways(s.address) for s in stations]

    @classmethod
    def from_db(cls) -> 'StationRepository':
        from planner.models import FuelStation

        rows = FuelStation.objects.values_list(
            'opis_id', 'name', 'address', 'city', 'state', 'latitude', 'longitude', 'price')
        return cls([Station(opis_id, name, address, city, state, lat, lon, float(price))
                    for opis_id, name, address, city, state, lat, lon, price in rows])

    def __len__(self) -> int:
        return len(self.stations)

    def __getitem__(self, index: int) -> Station:
        return self.stations[index]

    def along_route(self, route_lonlat: np.ndarray, max_offset_miles: float,
                    sample_step_miles: float = 0.5) -> tuple[list[RouteStation], float]:
        """Find stations within ``max_offset_miles`` of the route.

        The route is resampled every ``sample_step_miles`` and put in a KD-tree (3-D unit
        vectors, so chord distance is monotonic with great-circle distance); every station
        is then matched to its nearest route sample in one vectorised query.
        Returns (stations sorted by route mile, total route miles of the resampled line).
        """
        points, cum_miles = densify(route_lonlat, sample_step_miles)
        total = float(cum_miles[-1])
        if not len(self):
            return [], total

        # Cheap pre-filter: bounding box of the route plus a margin.
        margin_deg = max_offset_miles / 50.0 + 0.05
        lo_lon, lo_lat = points.min(axis=0) - margin_deg
        hi_lon, hi_lat = points.max(axis=0) + margin_deg
        candidates = np.nonzero((self.lat >= lo_lat) & (self.lat <= hi_lat)
                                & (self.lon >= lo_lon) & (self.lon <= hi_lon))[0]
        if not len(candidates):
            return [], total

        tree = cKDTree(to_unit_xyz(points[:, 1], points[:, 0]))
        chord, nearest = tree.query(self._xyz[candidates], k=1,
                                    distance_upper_bound=miles_to_chord(max_offset_miles))
        hit = np.isfinite(chord)
        result = [
            RouteStation(index=int(i), route_mile=float(cum_miles[n]), offset_miles=float(o),
                         route_lon=float(points[n, 0]), route_lat=float(points[n, 1]))
            for i, n, o in zip(candidates[hit], nearest[hit], chord_to_miles(chord[hit]), strict=True)
        ]
        result.sort(key=lambda s: (s.route_mile, self.price[s.index]))
        return result, total


_lock = threading.Lock()
_repository: StationRepository | None = None


def get_station_repository() -> StationRepository:
    global _repository
    if _repository is None:
        with _lock:
            if _repository is None:
                _repository = StationRepository.from_db()
    return _repository


def reset_station_repository() -> None:
    global _repository
    with _lock:
        _repository = None
