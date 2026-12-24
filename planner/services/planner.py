"""Plans one trip: resolve locations -> route (1 API call) -> match stations -> optimise.

``TripPlanner`` only orchestrates; each step lives in its own module and every dependency
(router, station repository, location resolver) is injected, so tests can pass fakes.
It returns typed domain objects (``domain.PlanResult``); formatting them as JSON, GeoJSON
or HTML is done by the API and web layers.
"""
from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
from django.conf import settings
from django.core.cache import cache

from .domain import FuelStop, Location, PlanResult, TripPlan, TripSummary, Vehicle
from .exceptions import SameLocation
from .geo import haversine_miles, thin_polyline
from .locations import resolve_location
from .optimizer import Candidate, FuelPlan, optimize_fuel_stops, select_stops_with_stop_cost
from .routing import CachedRouter, Route, get_router
from .stations import RouteStation, StationRepository, get_station_repository

PLAN_CACHE_VERSION = 2
SAME_PLACE_MILES = 1.0


@dataclass(frozen=True)
class PlannerConfig:
    range_miles: float
    mpg: float
    max_detour_miles: float
    origin_grace_miles: float
    default_stop_cost_usd: float

    @classmethod
    def from_settings(cls) -> 'PlannerConfig':
        cfg = settings.FUEL_PLANNER
        return cls(range_miles=cfg['VEHICLE_RANGE_MILES'], mpg=cfg['MPG'],
                   max_detour_miles=cfg['MAX_DETOUR_MILES'], origin_grace_miles=cfg['ORIGIN_GRACE_MILES'],
                   default_stop_cost_usd=cfg['STOP_COST_USD'])


class TripPlanner:
    def __init__(self, router: CachedRouter, stations: StationRepository, config: PlannerConfig,
                 resolve: Callable[[str, str], Location] = resolve_location):
        self.router = router
        self.stations = stations
        self.config = config
        self.resolve = resolve

    def plan(self, start: str, finish: str, start_fuel_percent: float = 0.0,
             stop_cost_usd: float | None = None) -> PlanResult:
        t0 = time.perf_counter()
        stop_cost = self.config.default_stop_cost_usd if stop_cost_usd is None else stop_cost_usd
        vehicle = Vehicle(self.config.range_miles, self.config.mpg, start_fuel_percent)

        origin = self.resolve(start, 'start')
        destination = self.resolve(finish, 'finish')
        if haversine_miles(origin.lat, origin.lon, destination.lat, destination.lon) < SAME_PLACE_MILES:
            raise SameLocation('Start and finish resolve to the same place. Choose a different finish.', 'finish')

        key = (f'plan:v{PLAN_CACHE_VERSION}:{origin.lat:.5f},{origin.lon:.5f}:'
               f'{destination.lat:.5f},{destination.lon:.5f}:{start_fuel_percent:.2f}:{stop_cost:.2f}')
        if (cached := cache.get(key)) is not None:
            return PlanResult(cached, routing_api_calls=0, cached=True, routing_ms=0.0,
                              compute_ms=_ms_since(t0))

        route, route_from_cache = self.router.route(origin.lat, origin.lon, destination.lat, destination.lon)
        routing_ms = _ms_since(t0)

        on_route, candidates = self._candidates(route)
        fuel_plan = self._optimize(candidates, route.distance_miles, vehicle, stop_cost)
        plan = self._build_plan(origin, destination, vehicle, stop_cost, route, on_route, candidates, fuel_plan)

        cache.set(key, plan)
        return PlanResult(plan, routing_api_calls=0 if route_from_cache else 1, cached=False,
                          routing_ms=routing_ms, compute_ms=_ms_since(t0))

    # -- steps ------------------------------------------------------------------------------

    def _candidates(self, route: Route) -> tuple[dict[int, RouteStation], list[Candidate]]:
        """Stations near the route, positioned in road miles."""
        matched, sampled_miles = self.stations.along_route(route.coordinates, self.config.max_detour_miles)
        # Positions are measured on our resampled line; rescale to the provider's road distance.
        scale = route.distance_miles / sampled_miles if sampled_miles > 0 else 1.0
        candidates = [Candidate(key=rs.index, mile=rs.route_mile * scale, price=float(self.stations.price[rs.index]))
                      for rs in matched]
        return {rs.index: rs for rs in matched}, candidates

    def _optimize(self, candidates: list[Candidate], total_miles: float, vehicle: Vehicle,
                  stop_cost: float) -> FuelPlan:
        trip = dict(
            total_miles=total_miles,
            range_miles=vehicle.max_range_miles,
            mpg=vehicle.mpg,
            start_fuel_miles=vehicle.start_fuel_miles,
            origin_grace_miles=self.config.origin_grace_miles if vehicle.start_fuel_percent == 0 else 0.0,
        )
        # 1) choose which stations are worth a stop (fuel price vs. cost of stopping),
        # 2) compute exact purchase amounts on those stations with the greedy solver.
        stop_set = (select_stops_with_stop_cost(candidates, stop_cost=stop_cost, **trip)
                    if stop_cost > 0 else candidates)
        return optimize_fuel_stops(stop_set, **trip)

    def _build_plan(self, origin: Location, destination: Location, vehicle: Vehicle, stop_cost: float,
                    route: Route, on_route: dict[int, RouteStation], candidates: list[Candidate],
                    fuel_plan: FuelPlan) -> TripPlan:
        mpg = vehicle.mpg
        stops = [
            FuelStop(
                stop_number=n,
                station=self.stations[p.candidate.key],
                route_mile=p.candidate.mile,
                offset_miles=on_route[p.candidate.key].offset_miles,
                gallons=p.gallons,
                cost=p.cost,
                fuel_on_arrival_gallons=p.fuel_on_arrival_miles / mpg,
                fuel_on_departure_gallons=p.fuel_on_departure_miles / mpg,
            )
            for n, p in enumerate(fuel_plan.purchases, start=1)
        ]
        avg_route_price = float(np.mean([c.price for c in candidates])) if candidates else None
        summary = TripSummary(
            total_fuel_cost_usd=fuel_plan.total_cost,
            total_gallons_used=route.distance_miles / mpg,
            gallons_purchased_at_stops=fuel_plan.total_gallons,
            number_of_stops=len(stops),
            average_price_paid=(fuel_plan.total_cost / fuel_plan.billed_gallons
                                if fuel_plan.billed_gallons else None),
            stations_considered=len(candidates),
            average_price_on_route=avg_route_price,
            # What the same gallons would cost at the average price of stations on this route.
            savings_vs_average_price_usd=(avg_route_price * fuel_plan.billed_gallons - fuel_plan.total_cost
                                          if avg_route_price else None),
        )
        return TripPlan(
            start=origin,
            finish=destination,
            vehicle=vehicle,
            stop_cost_usd=stop_cost,
            distance_miles=route.distance_miles,
            duration_hours=route.duration_hours,
            geometry=np.round(thin_polyline(route.coordinates), 5).tolist(),
            stops=stops,
            summary=summary,
            assumptions=self._assumptions(vehicle),
        )

    def _assumptions(self, vehicle: Vehicle) -> list[str]:
        return [
            f'Vehicle range {vehicle.max_range_miles:.0f} mi at {vehicle.mpg:.0f} MPG '
            f'({vehicle.tank_gallons:.0f} gal tank).',
            ('Vehicle starts with an empty tank; fuel for the first few miles to the first '
             "station is billed at that station's price." if vehicle.start_fuel_percent == 0 else
             f'Vehicle starts with {vehicle.start_fuel_percent:g}% of a tank (already paid for).'),
            f'Stations within {self.config.max_detour_miles:g} mi of the route are eligible; '
            'detour distance is not added to the trip.',
            'Stations are geocoded to their town centre (offline gazetteer).',
        ]


def _ms_since(t0: float) -> float:
    return (time.perf_counter() - t0) * 1000


def get_trip_planner() -> TripPlanner:
    """The planner wired with the configured router and the process-wide station repository."""
    return TripPlanner(router=get_router(), stations=get_station_repository(),
                       config=PlannerConfig.from_settings())
