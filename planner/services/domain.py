"""Typed domain objects produced by the planner.

The service layer only returns these; turning them into JSON / GeoJSON / HTML is the job
of the API and web layers (see ``api/serializers.py`` and ``api/geojson.py``).
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Location:
    query: str        # input as given
    label: str        # resolved display name
    lat: float
    lon: float
    source: str       # "coordinates" | "gazetteer" | "nominatim"


@dataclass(frozen=True)
class Station:
    opis_id: int
    name: str
    address: str
    city: str
    state: str
    lat: float
    lon: float
    price: float      # USD / gallon


@dataclass(frozen=True)
class Vehicle:
    max_range_miles: float
    mpg: float
    start_fuel_percent: float = 0.0

    @property
    def tank_gallons(self) -> float:
        return self.max_range_miles / self.mpg

    @property
    def start_fuel_miles(self) -> float:
        return self.max_range_miles * self.start_fuel_percent / 100.0


@dataclass(frozen=True)
class FuelStop:
    stop_number: int
    station: Station
    route_mile: float
    offset_miles: float              # straight-line distance from the route (town centre)
    detour_miles: float              # extra miles driven to reach it and come back
    highway: str | None              # set when snapped: the route's highway it sits on
    lat: float                       # where the stop is drawn: the route point if snapped,
    lon: float                       # otherwise the station's (town-centre) location
    gallons: float
    cost: float
    fuel_on_arrival_gallons: float
    fuel_on_departure_gallons: float

    @property
    def price_per_gallon(self) -> float:
        return self.station.price


@dataclass(frozen=True)
class TripSummary:
    total_fuel_cost_usd: float
    total_gallons_used: float
    detour_miles: float
    gallons_purchased_at_stops: float
    number_of_stops: int
    average_price_paid: float | None
    stations_considered: int
    average_price_on_route: float | None
    savings_vs_average_price_usd: float | None


@dataclass(frozen=True)
class TripPlan:
    """Everything about one planned trip. Cached as-is, so it holds no request-specific data."""

    start: Location
    finish: Location
    vehicle: Vehicle
    stop_cost_usd: float
    distance_miles: float
    duration_hours: float
    geometry: list[list[float]]      # route line as [lon, lat] pairs (thinned)
    stops: list[FuelStop]
    summary: TripSummary
    assumptions: list[str] = field(default_factory=list)

    objective = 'minimize fuel cost + stop_cost_usd per stop'


@dataclass(frozen=True)
class PlanResult:
    """A plan plus how this particular request obtained it."""

    plan: TripPlan
    routing_api_calls: int
    cached: bool
    routing_ms: float
    compute_ms: float
