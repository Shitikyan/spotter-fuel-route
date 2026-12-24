"""Offline US place gazetteer (built from GeoNames) for zero-API-call geocoding.

Used for two things:
  * geocoding the ~7k truck stops in the price file once, at load time;
  * resolving "City, ST" request inputs without calling any external API.
"""
from __future__ import annotations

import csv
import difflib
import gzip
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from django.conf import settings

GAZETTEER_FILE = 'us_places.csv.gz'

US_STATES = {
    'AL': 'Alabama', 'AK': 'Alaska', 'AZ': 'Arizona', 'AR': 'Arkansas', 'CA': 'California',
    'CO': 'Colorado', 'CT': 'Connecticut', 'DE': 'Delaware', 'DC': 'District of Columbia',
    'FL': 'Florida', 'GA': 'Georgia', 'HI': 'Hawaii', 'ID': 'Idaho', 'IL': 'Illinois',
    'IN': 'Indiana', 'IA': 'Iowa', 'KS': 'Kansas', 'KY': 'Kentucky', 'LA': 'Louisiana',
    'ME': 'Maine', 'MD': 'Maryland', 'MA': 'Massachusetts', 'MI': 'Michigan', 'MN': 'Minnesota',
    'MS': 'Mississippi', 'MO': 'Missouri', 'MT': 'Montana', 'NE': 'Nebraska', 'NV': 'Nevada',
    'NH': 'New Hampshire', 'NJ': 'New Jersey', 'NM': 'New Mexico', 'NY': 'New York',
    'NC': 'North Carolina', 'ND': 'North Dakota', 'OH': 'Ohio', 'OK': 'Oklahoma', 'OR': 'Oregon',
    'PA': 'Pennsylvania', 'RI': 'Rhode Island', 'SC': 'South Carolina', 'SD': 'South Dakota',
    'TN': 'Tennessee', 'TX': 'Texas', 'UT': 'Utah', 'VT': 'Vermont', 'VA': 'Virginia',
    'WA': 'Washington', 'WV': 'West Virginia', 'WI': 'Wisconsin', 'WY': 'Wyoming',
}
STATE_BY_NAME = {name.lower(): code for code, name in US_STATES.items()}

_ABBREVIATIONS = [
    (re.compile(r'\bst\b'), 'saint'),
    (re.compile(r'\bste\b'), 'sainte'),
    (re.compile(r'\bft\b'), 'fort'),
    (re.compile(r'\bmt\b'), 'mount'),
    (re.compile(r'\bpt\b'), 'point'),
    (re.compile(r'^n\b'), 'north'),
    (re.compile(r'^s\b'), 'south'),
    (re.compile(r'^e\b'), 'east'),
    (re.compile(r'^w\b'), 'west'),
    (re.compile(r'^the '), ''),
    (re.compile(r' national park$'), ''),
]

OVERRIDES_FILE = 'geocode_overrides.csv'


def normalize_place(name: str) -> str:
    """'St. Louis' / 'Saint Louis' / 'ST LOUIS' -> 'saint louis'."""
    s = name.lower().replace('&', ' and ')
    s = re.sub(r"[.'`]", '', s)
    s = re.sub(r'[^a-z0-9]+', ' ', s).strip()
    for pattern, repl in _ABBREVIATIONS:
        s = pattern.sub(repl, s)
    return s


@dataclass(frozen=True)
class Place:
    name: str
    state: str
    lat: float
    lon: float
    population: int
    rank: int = 0   # match priority: 3 populated place, 2 its "X City" -> "X" alias, 1 admin area


class Gazetteer:
    def __init__(self, places: dict[tuple[str, str], Place]):
        self._places = places
        self._names_by_state: dict[str, list[str]] = {}
        for norm, state in places:
            self._names_by_state.setdefault(state, []).append(norm)

    @classmethod
    def from_file(cls, path: Path) -> 'Gazetteer':
        places: dict[tuple[str, str], Place] = {}
        with gzip.open(path, 'rt', encoding='utf-8', newline='') as fh:
            for row in csv.DictReader(fh):
                is_place = row.get('kind', 'P') == 'P'
                place = Place(row['name'], row['state'], float(row['lat']), float(row['lon']),
                              int(row['population'] or 0), 3 if is_place else 1)
                names = {row['name'], row['ascii_name']}
                entries = [(name, place) for name in names]
                if is_place:
                    # "New York City" / "Oklahoma City" also answer to "New York" / "Oklahoma",
                    # at a lower priority than any place really called that.
                    alias = Place(place.name, place.state, place.lat, place.lon, place.population, 2)
                    entries += [(n[:-5], alias) for n in names if n.endswith(' City') and len(n) > 9]
                for name, candidate in entries:
                    key = (normalize_place(name), row['state'])
                    current = places.get(key)
                    # Several places can share a name within a state: prefer the highest
                    # priority, then the most populous.
                    if current is None or (candidate.rank, candidate.population) > (current.rank, current.population):
                        places[key] = candidate
        # Hand-checked fixes for the few towns GeoNames doesn't know by the CSV's spelling.
        overrides = path.parent / OVERRIDES_FILE
        if overrides.exists():
            with open(overrides, encoding='utf-8', newline='') as fh:
                for row in csv.DictReader(fh):
                    places[(normalize_place(row['city']), row['state'])] = Place(
                        row['city'], row['state'], float(row['lat']), float(row['lon']), 0, 4)
        return cls(places)

    def lookup(self, city: str, state: str, fuzzy: bool = True) -> Place | None:
        state = state.strip().upper()
        norm = normalize_place(city)
        place = self._places.get((norm, state))
        if place or not fuzzy:
            return place
        # Spelling variants in the source data ("Mc Lean" vs "McLean", typos ...).
        candidates = self._names_by_state.get(state, [])
        compact = norm.replace(' ', '')
        for cand in candidates:
            if cand.replace(' ', '') == compact:
                return self._places[(cand, state)]
        match = difflib.get_close_matches(norm, candidates, n=1, cutoff=0.88)
        return self._places[(match[0], state)] if match else None


@lru_cache(maxsize=1)
def get_gazetteer() -> Gazetteer:
    return Gazetteer.from_file(Path(settings.DATA_DIR) / GAZETTEER_FILE)
