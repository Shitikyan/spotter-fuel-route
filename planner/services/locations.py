"""Resolve request inputs ("Chicago, IL", "41.88,-87.63", "1600 Pennsylvania Ave ...")."""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

import requests
from django.conf import settings
from django.core.cache import cache

from .exceptions import LocationNotFound, LocationOutsideUSA
from .gazetteer import STATE_BY_NAME, US_STATES, get_gazetteer

_LATLON_RE = re.compile(r'^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$')
_ZIP_RE = re.compile(r'\s+\d{5}(?:-\d{4})?$')

# Generous boxes around the contiguous US, Alaska and Hawaii.
_US_BOXES = [
    (24.0, 50.0, -125.5, -66.5),
    (51.0, 71.6, -170.0, -129.9),
    (18.8, 22.4, -160.5, -154.7),
]


@dataclass(frozen=True)
class Location:
    query: str
    label: str
    lat: float
    lon: float
    source: str  # "coordinates" | "gazetteer" | "nominatim"

    def as_dict(self) -> dict:
        return {'query': self.query, 'label': self.label, 'lat': round(self.lat, 6),
                'lon': round(self.lon, 6), 'resolved_by': self.source}


def in_usa(lat: float, lon: float) -> bool:
    return any(a <= lat <= b and c <= lon <= d for a, b, c, d in _US_BOXES)


_NON_US_REGIONS = {
    # Canadian provinces/territories and Mexico (the only countries with road links).
    'AB', 'BC', 'MB', 'NB', 'NL', 'NS', 'NT', 'NU', 'ON', 'PE', 'QC', 'SK', 'YT',
    'ALBERTA', 'BRITISH COLUMBIA', 'MANITOBA', 'NEW BRUNSWICK', 'NEWFOUNDLAND AND LABRADOR',
    'NOVA SCOTIA', 'ONTARIO', 'QUEBEC', 'SASKATCHEWAN', 'YUKON',
    'CANADA', 'MEXICO', 'MX', 'CA, CANADA',
}


def _looks_non_us(text: str) -> bool:
    last = text.rsplit(',', 1)[-1].strip().upper() if ',' in text else ''
    return last in _NON_US_REGIONS


def _parse_city_state(text: str) -> tuple[str, str] | None:
    parts = [p.strip() for p in text.split(',') if p.strip()]
    if len(parts) < 2:
        return None
    if parts[-1].upper() in {'USA', 'US', 'UNITED STATES'} and len(parts) >= 3:
        parts = parts[:-1]
    state_raw = _ZIP_RE.sub('', parts[-1]).strip()
    state = state_raw.upper() if state_raw.upper() in US_STATES else STATE_BY_NAME.get(state_raw.lower())
    if not state:
        return None
    return parts[-2], state


def _nominatim(text: str) -> Location | None:
    cfg = settings.FUEL_PLANNER
    try:
        resp = requests.get(
            cfg['NOMINATIM_URL'],
            params={'q': text, 'format': 'jsonv2', 'countrycodes': 'us', 'limit': 1},
            headers={'User-Agent': cfg['HTTP_USER_AGENT']},
            timeout=10,
        )
        resp.raise_for_status()
        results = resp.json()
    except (requests.RequestException, ValueError):
        return None
    if not results:
        return None
    hit = results[0]
    return Location(text, hit.get('display_name', text), float(hit['lat']), float(hit['lon']), 'nominatim')


def resolve_location(text: str, field: str | None = None) -> Location:
    text = (text or '').strip()
    if not text:
        raise LocationNotFound('Location must not be empty.', field)

    if m := _LATLON_RE.match(text):
        lat, lon = float(m.group(1)), float(m.group(2))
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise LocationNotFound(f'Invalid coordinates "{text}". Use "lat,lon".', field)
        loc = Location(text, f'{lat:.5f},{lon:.5f}', lat, lon, 'coordinates')
    elif _looks_non_us(text):
        raise LocationOutsideUSA(f'"{text}" is outside the USA. Start and finish must be in the USA.', field)
    else:
        loc = None
        if parsed := _parse_city_state(text):
            if place := get_gazetteer().lookup(*parsed):
                loc = Location(text, f'{place.name}, {place.state}', place.lat, place.lon, 'gazetteer')
        if loc is None:
            cache_key = 'geocode:' + hashlib.sha1(text.lower().encode()).hexdigest()
            loc = cache.get(cache_key)
            if loc is None:
                loc = _nominatim(text)
                if loc is None:
                    raise LocationNotFound(
                        f'Could not find "{text}". Try "City, ST" (e.g. "Dallas, TX") or "lat,lon".', field)
                cache.set(cache_key, loc, None)

    if not in_usa(loc.lat, loc.lon):
        raise LocationOutsideUSA(f'"{text}" resolves outside the USA ({loc.lat:.4f}, {loc.lon:.4f}).', field)
    return loc
