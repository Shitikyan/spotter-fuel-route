"""Routing: a small provider interface, the OSRM implementation and a caching wrapper.

The planner only depends on ``Router.route()``. Swapping OSRM for another provider (or
adding a fallback) means writing one class with a ``route()`` method and pointing the
``ROUTING_PROVIDER`` setting at it; nothing else changes.
"""
from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Protocol

import numpy as np
import requests
from django.conf import settings
from django.core.cache import cache
from django.utils.module_loading import import_string

from .exceptions import NoRouteFound, RoutingUnavailable
from .geo import METERS_PER_MILE

logger = logging.getLogger(__name__)


_HIGHWAY_RE = re.compile(
    r'\b(?:(I|US)(?:[\s-]*(?:HWY|HIGHWAY|ROUTE|RTE))?|(INTERSTATE))[\s-]*(\d{1,3})\b', re.IGNORECASE)


def parse_highways(text: str | None) -> frozenset[str]:
    """Interstate / US highway numbers in free text: "I-44, EXIT 283 & US-69" -> {"I-44", "US-69"}.

    Works for station addresses and for OSRM road refs ("I 80; US 6", "I 80 Expr").
    """
    if not text:
        return frozenset()
    return frozenset(f'{(kind or "I").upper()}-{int(num)}' for kind, _, num in _HIGHWAY_RE.findall(text))


@dataclass(frozen=True)
class HighwaySegment:
    """A stretch of the route on numbered highways, in road miles from the start."""

    start_mile: float
    end_mile: float
    highways: frozenset[str]


@dataclass
class Route:
    coordinates: np.ndarray   # (N, 2) [lon, lat]
    distance_miles: float
    duration_hours: float
    # Which Interstate / US highways the route uses, and where. Empty if the provider can't tell.
    highway_segments: tuple[HighwaySegment, ...] = field(default=())

    def highways_near(self, mile: float, window_miles: float) -> frozenset[str]:
        """Highways the route is on within ``window_miles`` of ``mile``."""
        found: set[str] = set()
        for seg in self.highway_segments:
            if seg.start_mile - window_miles <= mile <= seg.end_mile + window_miles:
                found |= seg.highways
        return frozenset(found)


class RoutingProvider(Protocol):
    """Anything that can drive from A to B. Must raise NoRouteFound / RoutingUnavailable."""

    name: str

    def route(self, start_lat: float, start_lon: float, end_lat: float, end_lon: float) -> Route: ...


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


class OSRMProvider:
    """OSRM HTTP API (the public demo server needs no key). One request per route.

    The route is requested with ``steps=true`` and ``overview=false``: the step geometries
    joined together are the full route, and each step's ``ref`` ("I 80; US 6") says which
    highway that stretch is on, which lets the planner snap highway-exit stations onto it.

    A network error, HTTP 429 or 5xx is retried ``retries`` times with a short backoff; the
    public server occasionally drops a request under load.
    """

    name = 'osrm'
    RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})

    def __init__(self, base_url: str, timeout: float = 20, user_agent: str = 'fuel-route-planner',
                 session: requests.Session | None = None, retries: int = 1, backoff_seconds: float = 0.5):
        self.base_url = base_url.rstrip('/')
        self.timeout = timeout
        self.user_agent = user_agent
        self.session = session or requests.Session()
        self.retries = retries
        self.backoff_seconds = backoff_seconds

    def _get(self, url: str) -> requests.Response:
        for attempt in range(self.retries + 1):
            last = attempt == self.retries
            try:
                resp = self.session.get(
                    url,
                    # polyline6 is ~6x smaller on the wire than GeoJSON coordinates.
                    params={'overview': 'false', 'geometries': 'polyline6', 'steps': 'true',
                            'alternatives': 'false'},
                    headers={'User-Agent': self.user_agent},
                    timeout=self.timeout,
                )
            except requests.RequestException as exc:
                if last:
                    raise RoutingUnavailable(f'Routing service unreachable: {exc.__class__.__name__}') from exc
                logger.warning('OSRM request failed (%s), retrying', exc.__class__.__name__)
            else:
                if last or resp.status_code not in self.RETRY_STATUSES:
                    return resp
                logger.warning('OSRM returned HTTP %s, retrying', resp.status_code)
            time.sleep(self.backoff_seconds * (2 ** attempt))
        raise AssertionError('unreachable')

    def route(self, start_lat: float, start_lon: float, end_lat: float, end_lon: float) -> Route:
        url = f'{self.base_url}/route/v1/driving/{start_lon:.6f},{start_lat:.6f};{end_lon:.6f},{end_lat:.6f}'
        resp = self._get(url)

        try:
            payload = resp.json()
        except ValueError:
            payload = {}
        if payload.get('code') in ('NoRoute', 'NoSegment'):
            raise NoRouteFound('No drivable route between these locations.')
        if resp.status_code != 200 or payload.get('code') != 'Ok' or not payload.get('routes'):
            raise RoutingUnavailable(f'Routing service error (HTTP {resp.status_code}, {payload.get("code")}).')

        r = payload['routes'][0]
        coordinates, segments = self._from_steps([s for leg in r['legs'] for s in leg['steps']])
        return Route(
            coordinates=coordinates,
            distance_miles=r['distance'] / METERS_PER_MILE,
            duration_hours=r['duration'] / 3600.0,
            highway_segments=segments,
        )

    @staticmethod
    def _from_steps(steps: list[dict]) -> tuple[np.ndarray, tuple[HighwaySegment, ...]]:
        parts: list[np.ndarray] = []
        segments: list[HighwaySegment] = []
        mile = 0.0
        for step in steps:
            coords = decode_polyline(step['geometry'], precision=6)
            if len(coords):
                parts.append(coords if not parts else coords[1:])   # steps share end points
            length = step['distance'] / METERS_PER_MILE
            highways = parse_highways(step.get('ref'))
            if highways:
                if segments and segments[-1].highways == highways and abs(segments[-1].end_mile - mile) < 1e-6:
                    segments[-1] = HighwaySegment(segments[-1].start_mile, mile + length, highways)
                else:
                    segments.append(HighwaySegment(mile, mile + length, highways))
            mile += length
        coordinates = np.vstack(parts) if parts else np.empty((0, 2))
        return coordinates, tuple(segments)


class CachedRouter:
    """Wraps a provider with the Django cache so a given A->B pair is fetched only once."""

    def __init__(self, provider: RoutingProvider):
        self.provider = provider

    def route(self, start_lat: float, start_lon: float, end_lat: float, end_lon: float) -> tuple[Route, bool]:
        """Return (route, from_cache)."""
        key = (f'route:v2:{self.provider.name}:{start_lat:.5f},{start_lon:.5f}:'
               f'{end_lat:.5f},{end_lon:.5f}')
        if (cached := cache.get(key)) is not None:
            return cached, True
        route = self.provider.route(start_lat, start_lon, end_lat, end_lon)
        cache.set(key, route)
        return route, False


@lru_cache(maxsize=1)
def get_router() -> CachedRouter:
    """The configured provider (``FUEL_PLANNER['ROUTING_PROVIDER']``), wrapped in the cache."""
    cfg = settings.FUEL_PLANNER
    provider_cls = import_string(cfg['ROUTING_PROVIDER'])
    provider = provider_cls(base_url=cfg['OSRM_BASE_URL'], timeout=cfg['OSRM_TIMEOUT_SECONDS'],
                            user_agent=cfg['HTTP_USER_AGENT'], retries=cfg['OSRM_RETRIES'])
    return CachedRouter(provider)
