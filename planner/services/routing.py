"""Routing via the OSRM HTTP API (public demo server by default, no API key).

Exactly one HTTP request per new origin/destination pair; results are cached.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import requests
from django.conf import settings
from django.core.cache import cache

from .exceptions import NoRouteFound, RoutingUnavailable
from .geo import METERS_PER_MILE

_session = requests.Session()


@dataclass
class Route:
    coordinates: np.ndarray   # (N, 2) [lon, lat]
    distance_miles: float
    duration_hours: float


def decode_polyline(encoded: str, precision: int = 6) -> np.ndarray:
    """Decode a Google encoded polyline into an (N, 2) [lon, lat] array."""
    coords, index, lat, lon = [], 0, 0, 0
    factor = 10 ** precision
    length = len(encoded)
    while index < length:
        deltas = []
        for _ in range(2):
            result, shift = 0, 0
            while True:
                b = ord(encoded[index]) - 63
                index += 1
                result |= (b & 0x1F) << shift
                shift += 5
                if b < 0x20:
                    break
            deltas.append(~(result >> 1) if result & 1 else result >> 1)
        lat += deltas[0]
        lon += deltas[1]
        coords.append((lon / factor, lat / factor))
    return np.array(coords, dtype=float)


def get_route(start_lat: float, start_lon: float, end_lat: float, end_lon: float) -> tuple[Route, bool]:
    """Return (route, from_cache)."""
    key = f'route:{start_lat:.5f},{start_lon:.5f}:{end_lat:.5f},{end_lon:.5f}'
    cached = cache.get(key)
    if cached is not None:
        return cached, True

    cfg = settings.FUEL_PLANNER
    url = (f"{cfg['OSRM_BASE_URL'].rstrip('/')}/route/v1/driving/"
           f'{start_lon:.6f},{start_lat:.6f};{end_lon:.6f},{end_lat:.6f}')
    try:
        resp = _session.get(
            url,
            params={'overview': 'full', 'geometries': 'polyline6', 'steps': 'false', 'alternatives': 'false'},
            headers={'User-Agent': cfg['HTTP_USER_AGENT']},
            timeout=cfg['OSRM_TIMEOUT_SECONDS'],
        )
    except requests.RequestException as exc:
        raise RoutingUnavailable(f'Routing service unreachable: {exc.__class__.__name__}') from exc

    try:
        payload = resp.json()
    except ValueError:
        payload = {}
    if payload.get('code') in ('NoRoute', 'NoSegment'):
        raise NoRouteFound('No drivable route between these locations.')
    if resp.status_code != 200 or payload.get('code') != 'Ok' or not payload.get('routes'):
        raise RoutingUnavailable(f'Routing service error (HTTP {resp.status_code}, {payload.get("code")}).')

    r = payload['routes'][0]
    route = Route(
        coordinates=decode_polyline(r['geometry'], precision=6),
        distance_miles=r['distance'] / METERS_PER_MILE,
        duration_hours=r['duration'] / 3600.0,
    )
    cache.set(key, route)
    return route, False
