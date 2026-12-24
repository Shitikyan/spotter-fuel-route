"""Orchestrates one trip plan: geocode -> route (1 API call) -> match stations -> optimise."""
from __future__ import annotations

import time

import numpy as np
from django.conf import settings
from django.core.cache import cache

from .exceptions import SameLocation
from .geo import haversine_miles
from .locations import resolve_location
from .optimizer import Candidate, optimize_fuel_stops, select_stops_with_stop_cost
from .routing import get_route
from .station_index import get_station_table, stations_along_route

PLAN_CACHE_VERSION = 1


def _thin_geometry(coords: np.ndarray, min_step_miles: float = 0.5) -> list[list[float]]:
    """Drop route vertices closer than ``min_step_miles`` to the previous kept one.

    Keeps real road vertices (so the shape stays exact) but shrinks the payload ~5-10x.
    """
    if len(coords) <= 2:
        return np.round(coords, 5).tolist()
    seg = haversine_miles(coords[:-1, 1], coords[:-1, 0], coords[1:, 1], coords[1:, 0])
    keep, acc = [0], 0.0
    for i, d in enumerate(seg, start=1):
        acc += d
        if acc >= min_step_miles:
            keep.append(i)
            acc = 0.0
    if keep[-1] != len(coords) - 1:
        keep.append(len(coords) - 1)
    return np.round(coords[keep], 5).tolist()


def _money(x: float) -> float:
    return round(x + 1e-9, 2)


def plan_trip(start: str, finish: str, start_fuel_percent: float = 0.0,
              stop_cost_usd: float | None = None, include_geometry: bool = True) -> dict:
    t0 = time.perf_counter()
    cfg = settings.FUEL_PLANNER
    range_miles, mpg = cfg['VEHICLE_RANGE_MILES'], cfg['MPG']
    if stop_cost_usd is None:
        stop_cost_usd = cfg['STOP_COST_USD']

    origin = resolve_location(start, 'start')
    destination = resolve_location(finish, 'finish')
    if haversine_miles(origin.lat, origin.lon, destination.lat, destination.lon) < 1.0:
        raise SameLocation('Start and finish resolve to the same place. Choose a different finish.', 'finish')

    cache_key = (f'plan:v{PLAN_CACHE_VERSION}:{origin.lat:.5f},{origin.lon:.5f}:'
                 f'{destination.lat:.5f},{destination.lon:.5f}:{start_fuel_percent:.2f}:{stop_cost_usd:.2f}')
    if (plan := cache.get(cache_key)) is not None:
        plan = {**plan, 'meta': {**plan['meta'], 'cached': True, 'routing_api_calls': 0,
                                 'compute_ms': round((time.perf_counter() - t0) * 1000, 1)}}
        return plan if include_geometry else _without_geometry(plan)

    route, route_cached = get_route(origin.lat, origin.lon, destination.lat, destination.lon)
    t_route = time.perf_counter()

    on_route, sampled_miles = stations_along_route(route.coordinates, cfg['MAX_DETOUR_MILES'])
    # Positions are measured on our resampled line; rescale to OSRM's road distance.
    scale = route.distance_miles / sampled_miles if sampled_miles > 0 else 1.0
    table = get_station_table()
    by_key = {rs.index: rs for rs in on_route}
    candidates = [Candidate(key=rs.index, mile=rs.route_mile * scale, price=float(table.price[rs.index]))
                  for rs in on_route]

    trip = dict(
        total_miles=route.distance_miles,
        range_miles=range_miles,
        mpg=mpg,
        start_fuel_miles=range_miles * start_fuel_percent / 100.0,
        origin_grace_miles=cfg['ORIGIN_GRACE_MILES'] if start_fuel_percent == 0 else 0.0,
    )
    # 1) pick which stations are worth stopping at (fuel price vs. cost of a stop),
    # 2) compute exact purchase amounts on those stations with the greedy solver.
    stop_set = (select_stops_with_stop_cost(candidates, stop_cost=stop_cost_usd, **trip)
                if stop_cost_usd > 0 else candidates)
    fuel_plan = optimize_fuel_stops(stop_set, **trip)

    stops = []
    for n, p in enumerate(fuel_plan.purchases, start=1):
        rec = table.records[p.candidate.key]
        stops.append({
            'stop_number': n,
            'station': {
                'opis_id': rec['opis_id'],
                'name': rec['name'],
                'address': rec['address'],
                'city': rec['city'],
                'state': rec['state'],
                'lat': rec['latitude'],
                'lon': rec['longitude'],
            },
            'route_mile': round(p.candidate.mile, 1),
            'distance_from_route_miles': round(by_key[p.candidate.key].offset_miles, 1),
            'price_per_gallon': round(p.candidate.price, 3),
            'gallons': round(p.gallons, 2),
            'cost': _money(p.cost),
            'fuel_on_arrival_gallons': round(p.fuel_on_arrival_miles / mpg, 2),
            'fuel_on_departure_gallons': round(p.fuel_on_departure_miles / mpg, 2),
        })

    trip_gallons = route.distance_miles / mpg
    prices_on_route = [c.price for c in candidates]
    avg_route_price = float(np.mean(prices_on_route)) if prices_on_route else None
    geometry = {'type': 'LineString', 'coordinates': _thin_geometry(route.coordinates)}

    plan = {
        'start': origin.as_dict(),
        'finish': destination.as_dict(),
        'vehicle': {'max_range_miles': range_miles, 'mpg': mpg, 'tank_gallons': range_miles / mpg,
                    'start_fuel_percent': start_fuel_percent},
        'optimization': {
            'objective': 'minimize fuel cost + stop_cost_usd per stop',
            'stop_cost_usd': stop_cost_usd,
        },
        'route': {
            'distance_miles': round(route.distance_miles, 1),
            'duration_hours': round(route.duration_hours, 2),
        },
        'fuel_stops': stops,
        'summary': {
            'total_fuel_cost_usd': _money(fuel_plan.total_cost),
            'total_gallons_used': round(trip_gallons, 2),
            'gallons_purchased_at_stops': round(fuel_plan.total_gallons, 2),
            'number_of_stops': len(stops),
            'average_price_paid': (round(fuel_plan.total_cost / fuel_plan.billed_gallons, 3)
                                   if fuel_plan.billed_gallons else None),
            'stations_considered': len(candidates),
            'average_price_on_route': round(avg_route_price, 3) if avg_route_price else None,
            # What the same gallons would cost at the average price of stations on this route.
            'savings_vs_average_price_usd': (
                _money(avg_route_price * fuel_plan.billed_gallons - fuel_plan.total_cost)
                if avg_route_price else None),
        },
        'map': _feature_collection(geometry, origin, destination, stops),
        'meta': {
            'routing_api_calls': 0 if route_cached else 1,
            'cached': False,
            'routing_ms': round((t_route - t0) * 1000, 1),
            'compute_ms': round((time.perf_counter() - t0) * 1000, 1),
            'assumptions': [
                f'Vehicle range {range_miles:.0f} mi at {mpg:.0f} MPG ({range_miles / mpg:.0f} gal tank).',
                ('Vehicle starts with an empty tank; fuel for the first few miles to the first '
                 'station is billed at that station\'s price.' if start_fuel_percent == 0 else
                 f'Vehicle starts with {start_fuel_percent:g}% of a tank (already paid for).'),
                f'Stations within {cfg["MAX_DETOUR_MILES"]:g} mi of the route are eligible; '
                'detour distance is not added to the trip.',
                'Stations are geocoded to their town centre (offline gazetteer).',
            ],
        },
    }
    cache.set(cache_key, plan)
    return plan if include_geometry else _without_geometry(plan)


def _without_geometry(plan: dict) -> dict:
    return {k: v for k, v in plan.items() if k != 'map'}


def _feature_collection(line: dict, origin, destination, stops: list[dict]) -> dict:
    """GeoJSON for the whole trip: paste it into geojson.io or any GIS tool to view."""
    features = [
        {'type': 'Feature', 'geometry': line, 'properties': {'kind': 'route'}},
        {'type': 'Feature', 'geometry': {'type': 'Point', 'coordinates': [origin.lon, origin.lat]},
         'properties': {'kind': 'start', 'label': origin.label, 'marker-color': '#2e7d32'}},
        {'type': 'Feature', 'geometry': {'type': 'Point', 'coordinates': [destination.lon, destination.lat]},
         'properties': {'kind': 'finish', 'label': destination.label, 'marker-color': '#c62828'}},
    ]
    for s in stops:
        st = s['station']
        features.append({
            'type': 'Feature',
            'geometry': {'type': 'Point', 'coordinates': [st['lon'], st['lat']]},
            'properties': {'kind': 'fuel_stop', 'stop_number': s['stop_number'], 'name': st['name'],
                           'city': st['city'], 'state': st['state'], 'price_per_gallon': s['price_per_gallon'],
                           'gallons': s['gallons'], 'cost': s['cost'], 'marker-color': '#1565c0'},
        })
    return {'type': 'FeatureCollection', 'features': features}
