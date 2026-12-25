# Fuel Route Planner API

[![CI](https://github.com/Shitikyan/spotter-fuel-route/actions/workflows/ci.yml/badge.svg)](https://github.com/Shitikyan/spotter-fuel-route/actions/workflows/ci.yml)

A Django REST API that takes a start and finish location in the USA and returns:

* the driving route, as GeoJSON and as an interactive map page;
* the most cost-effective places to buy fuel along it, for a vehicle with a **500-mile range** at **10 MPG**;
* the **total money spent on fuel** for the trip.

```
GET /api/v1/route/?start=New York, NY&finish=Los Angeles, CA
```

![map](docs/map-screenshot.png)

## Highlights

| Requirement | How |
|---|---|
| Latest stable Django | Django 6.1, Django REST Framework 3.18 |
| One call to the routing API | **Exactly one** OSRM request per new origin and destination pair. Geocoding the inputs and the 6.6k stations uses an offline gazetteer (no API). Repeat requests make **zero** calls (cache). |
| Fast | About 25 ms of our own compute for a coast-to-coast trip. End-to-end cold is 0.3–1 s, almost all of it the OSRM round trip. Cached responses take about 10 ms. |
| Optimal fuel stops | An exact greedy solver for the fixed-route "gas station problem", **property-tested against a linear-programming optimum**. A DP layer weighs fuel savings against the cost of extra stops. |
| A map | `map` field: a GeoJSON FeatureCollection with the route and markers, which you can paste into geojson.io. `map_url`: an interactive Leaflet page for the same plan. |

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py load_stations      # ~2 s: dedupes, geocodes and loads 6,626 US stations
python manage.py runserver
```

Then try:

```bash
curl "http://127.0.0.1:8000/api/v1/route/?start=Chicago,%20IL&finish=Denver,%20CO"
open "http://127.0.0.1:8000/map/?start=Chicago,%20IL&finish=Denver,%20CO"
```

A Postman collection is in [`docs/postman_collection.json`](docs/postman_collection.json).

**API documentation** (OpenAPI 3, generated from the code with drf-spectacular):

* Swagger UI (try it out): `/api/docs/`
* ReDoc reference: `/api/redoc/`
* Raw schema: `/api/schema/`

Live versions are at https://spotter.shitikyan.com/api/docs/ and https://spotter.shitikyan.com/api/redoc/.

Run the tests with `python manage.py test`, the linter with `ruff check .` and the type checker with `mypy`. CI runs all three, plus OpenAPI schema validation and a Docker build, on every push.

### Docker

```bash
echo "DJANGO_SECRET_KEY=$(openssl rand -hex 32)" > .env
echo "DJANGO_ALLOWED_HOSTS=your.domain,localhost,127.0.0.1" >> .env
docker compose up -d --build     # serves on 127.0.0.1:8800; put nginx/Caddy in front for TLS
```

## API

### `GET /api/v1/route/` or `POST /api/v1/route/` (JSON body)

| Param | Required | Description |
|---|---|---|
| `start`, `finish` | yes | `"City, ST"` (`"Dallas, TX"`, `"St. Louis, Missouri"`), `"lat,lon"`, or a free-form US address |
| `start_fuel_percent` | no | Fuel already in the tank, 0–100. Default `0` (start empty). |
| `stop_cost_usd` | no | Cost in USD you assign to making one fuel stop (driver time). Default `5`. `0` gives the cheapest fuel no matter how many stops. |
| `include_geometry` | no | `false` drops the GeoJSON `map` for a small response. Default `true`. |

Response (abridged):

```jsonc
{
  "map_url": "http://…/map/?start=Chicago%2C+IL&finish=Denver%2C+CO",
  "start":  {"label": "Chicago, IL", "lat": 41.85, "lon": -87.65, "resolved_by": "gazetteer"},
  "finish": {"label": "Denver, CO", "lat": 39.739, "lon": -104.985, "resolved_by": "gazetteer"},
  "vehicle": {"max_range_miles": 500, "mpg": 10, "tank_gallons": 50, "start_fuel_percent": 0},
  "route": {"distance_miles": 1004.8, "duration_hours": 17.81},
  "fuel_stops": [
    {
      "stop_number": 1,
      "station": {"opis_id": 72438, "name": "QUIKTRIP #7208", "address": "I-290 EXIT 18A",
                  "city": "Bellwood", "state": "IL", "lat": 41.881, "lon": -87.883},
      "route_mile": 13.7, "distance_from_route_miles": 0.8,
      "detour_miles": 0.5, "highway": "I-290", "lat": 41.87043, "lon": -87.8787,
      "price_per_gallon": 3.079, "gallons": 18.9, "cost": 58.19,
      "fuel_on_arrival_gallons": 0.11, "fuel_on_departure_gallons": 19.0
    }
  ],
  "summary": {
    "total_fuel_cost_usd": 293.92,
    "total_gallons_used": 100.63,
    "detour_miles": 1.5,
    "gallons_purchased_at_stops": 99.13,
    "number_of_stops": 3,
    "average_price_paid": 2.921,
    "stations_considered": 169,
    "average_price_on_route": 3.364,
    "savings_vs_average_price_usd": 44.59
  },
  "map": {"type": "FeatureCollection", "features": ["route LineString", "start", "finish", "fuel stops"]},
  "meta": {"routing_api_calls": 1, "cached": false, "routing_ms": 228.8, "compute_ms": 262.4, "assumptions": ["…"]}
}
```

Every error, validation errors included, has the shape `{"error": {"code", "message", "field"?, "fields"?}}`. `field` says which input is wrong (`start` or `finish`), and the web form uses it to show the message under that field. The codes are:

* `validation_error` (400): for example a blank location, bad coordinates, or start = finish

* `location_not_found` (400)
* `location_outside_usa` (400)
* `same_location` (400): start and finish resolve to the same place
* `no_route_found` (422)
* `infeasible_trip` (422): a gap of more than 500 miles with no stations
* `routing_unavailable` (502): after one automatic retry
* `throttled` (429): more than 30 plans a minute from one client IP; a `Retry-After` header is set



### `GET /map/` (HTML)

Takes the same parameters and returns an HTML page with a Leaflet map and a list of stops. It reads the cached plan, so opening it costs no routing call. The old address, `/api/v1/route/map/`, redirects here.

### `GET /healthz`

Liveness probe for Docker and uptime monitors: `{"status": "ok", "stations": 6626}`, or 503 if no stations are loaded.

## How it works

```
request ─► resolve start/finish ─► OSRM route (1 HTTP call, cached)
           (offline gazetteer;      │
            Nominatim fallback      ▼
            for full addresses)  match stations to the route (KD-tree, ≤5 mi off-route)
                                    │
                                    ▼
                                 choose stops (DP: fuel cost + stop cost)
                                    │
                                    ▼
                                 exact purchase amounts (greedy, provably optimal)
```

### 1. Data loading (`manage.py load_stations`)

* The price file has 8,151 rows. 620 of them are Canadian and are skipped.
* Rows are deduplicated by `OPIS Truckstop ID`, keeping the **cheapest** rack price. That leaves 6,626 stations.
* The file has no coordinates. Each station is geocoded to its town using a bundled gazetteer: `data/us_places.csv.gz`, 213k US places built from GeoNames with `manage.py build_gazetteer`.
* Matching normalizes names (`St.` → `saint`, `Ft` → `fort`, `S Coffeyville` → `south coffeyville`), falls back to New England "Town of …" admin areas, then to fuzzy matching. 4 hand-checked overrides cover the rest.
* **All 6,626 stations are geocoded, with no API calls**, in about 2 s. Calling a free geocoding API for 6.6k addresses would take hours, because of rate limits.

### 2. Routing: one call

The app calls OSRM (`router.project-osrm.org`, free, no key) once, with `steps=true&overview=false&geometries=polyline6`. Joined together, the step geometries are the full route, so no separate overview is needed. Each step's `ref` (`"I 80; US 6"`) says which Interstate or US highway that stretch is on. The same single call therefore also tells the planner which highways the route uses, and where. The route is cached under its rounded coordinates, and so is the whole plan.

If the request hits a network error, HTTP 429 or a 5xx, it's retried once with a short backoff. Set `OSRM_BASE_URL` to use a self-hosted OSRM.

### 3. Stations along the route

The route is resampled every 0.5 mi into a KD-tree of 3-D unit vectors, so chord distance tracks great-circle distance. A bounding-box filter cuts down the candidate stations, and one vectorized `query()` then gives each station its nearest route point.

That nearest point gives the station's **mile along the route** and its **distance off the route**. This step takes a few milliseconds for a 35k-point route.

**Snapping to the highway.** 55% of the stations have an address like `I-44, EXIT 283 & US-69`, but they can only be geocoded to their town centre, which can be miles from the interstate. If the address names a highway that the route is on at that point (from the OSRM step refs), and the town centre is within `SNAP_RADIUS_MILES` (15), the station is **snapped onto the route**. It's an exit on the road we're driving, so its detour is just the ramp (0.5 mi). The response gives `"highway": "I-80"` and puts the map marker on the route.

**Detour cost.** Any other station within `MAX_DETOUR_MILES` (5) is eligible, with a detour of `2 × distance × 1.3` (there and back, with a road-circuity factor). Detours are driven, so their fuel is part of the optimization and of the total cost.

### 4. Optimal refuelling

**Exact greedy** (`optimizer.optimize_fuel_stops`). Fuel is measured in miles of range. At each station:

1. If a *cheaper* station is reachable on a full tank, buy only enough fuel to reach the first such station.
2. Otherwise, if the destination is reachable on a full tank, buy only enough to finish.
3. Otherwise this station is the cheapest within reach. Fill the tank and drive to the cheapest station in range.

This rule is optimal for linear prices on a fixed route. `test_matches_linear_programming_optimum_on_random_routes` checks it against `scipy.optimize.linprog` on 300 random instances.

**Stop cost and detours** (`optimizer.select_stops`, `optimizer.plan_purchases`). The strictly cheapest plan can stop to buy 0.9 gal and save $0.03. Detours also break the greedy, because a station's detour fuel is only burnt if you stop there.

A DP over (station, discretized fuel level in 0.1-gal steps) minimizes `fuel cost + stop_cost × stops`. Stopping at a station drives half its detour, buys fuel, then drives the other half back. The buy step for all fuel levels at once uses a running minimum (`min_{g≤h} dp[g] + (h−g)·p`), so each station costs O(levels) in numpy.

Fuel use is measured on an absolute grid along the route, so the rounding never accumulates from one station to the next. The DP only *chooses the stations*. `plan_purchases` lays the chosen stops and their detours out on one line, and the exact greedy sets the precise gallons. `prune_stops` then drops any stop whose detour and stop cost outweigh what it saves, checking each removal with the exact solver.

**Verified against exact solvers.** `DetourTests` compares the result with brute force over every subset of stations. `MilpComparisonTests` compares it with a mixed-integer LP (scipy/HiGHS) on random 60-station trips. On the real trips (NY→LA, Chicago→Denver, Miami→Seattle, Dallas→Atlanta, Boston→SF) with the default $5 stop cost, the plan equals the MILP optimum to the cent. With `stop_cost_usd=0` it's within $0.18. New York → Los Angeles: **7 stops, $856.00** (or 13 stops and $851.59 with `stop_cost_usd=0`).

## Assumptions

* The vehicle starts **empty** by default. It may drive up to 15 miles to its first station. That fuel is billed at the first station's price, so `total_fuel_cost_usd` covers every gallon the trip burns (`(distance + detours) / 10 mpg`).
* With `start_fuel_percent > 0`, the fuel already in the tank counts as paid for.
* The tank holds 50 gal (500 mi ÷ 10 MPG).
* Station positions are town centroids, because the source file only has highway and exit addresses. Stations at an exit of the route's highway are snapped onto the route (0.5 mi detour). Other stations within 5 mi pay a `2 × distance × 1.3` detour, which is included in fuel and cost.
* Distances come from OSRM's road distance. Station positions along the route are scaled to that distance.

## Project layout

The project has three Django apps with one-way dependencies: `web` → `api` → `planner`.

```
config/                       settings (FUEL_PLANNER block), urls, wsgi (warms caches at startup),
                              cache (Redis that fails soft), logging (JSON), middleware (request log + id)

planner/                      DOMAIN: no HTTP, no JSON
  models.py                   FuelStation
  management/commands/        load_stations (CSV → geocode → DB), build_gazetteer
  services/
    domain.py                 typed results: Location, Station, FuelStop, TripSummary, TripPlan, PlanResult
    planner.py                TripPlanner: orchestration only, dependencies injected
    optimizer.py              pure algorithms: exact greedy solver + stop-cost DP
    stations.py               StationRepository: in-memory stations + KD-tree route matching
    routing.py                RoutingProvider interface, OSRMProvider, CachedRouter
    locations.py, gazetteer.py  input → coordinates (offline gazetteer, Nominatim fallback)
    geo.py, exceptions.py     geometry helpers, typed errors
  tests/                      optimizer (vs. LP), planner (in-memory fakes), geo; fakes.py

api/                          REST layer
  views.py                    validate → TripPlanner → serialize
  serializers.py              request validation + response serializers (also the OpenAPI schema)
  geojson.py                  TripPlan → GeoJSON FeatureCollection
  schema.py                   OpenAPI annotations (examples, error responses)
  exception_handler.py        one error format for everything
  tests/

web/                          HTML pages (home form, Leaflet map), reusing the api serializers
  templates/web/, tests/

data/                         fuel prices CSV, gazetteer, geocode overrides
```

### Design notes

* **The domain returns typed objects.** `TripPlanner.plan()` returns a `PlanResult` of dataclasses. Rendering is the API's job, and the response serializers are the single definition of the JSON. They generate both the response and the OpenAPI docs, so the two cannot drift apart.
* **Pluggable routing.** The planner depends only on the `RoutingProvider` protocol, which has one method, `route()`. To swap OSRM for another provider, or add a fallback, write one class and set `ROUTING_PROVIDER`. Tests inject a `FakeProvider` with no network access.
* **Explicit in-memory data.** The station table lives in one `StationRepository`. It loads once per process (`get_station_repository()`), and you can reset it (`reset_station_repository()`) or build it directly in tests, with no database needed.
* **Why a database at all?** The stations are read into memory, but the DB is still the source of truth. `load_stations` writes it, and Django admin can inspect and edit it. Each request only reads memory.

## Configuration (env vars)

| Variable | Default |
|---|---|
| `OSRM_BASE_URL` | `https://router.project-osrm.org` |
| `NOMINATIM_URL` | `https://nominatim.openstreetmap.org/search` |
| `MAX_DETOUR_MILES` | `5` |
| `ROUTING_PROVIDER` | `planner.services.routing.OSRMProvider` |
| `OSRM_RETRIES` | `1` |
| `ROUTE_PLAN_RATE` | `30/min` per client IP |
| `NUM_PROXIES` | unset (proxies that append to `X-Forwarded-For`; `2` behind Cloudflare + nginx) |
| `REDIS_URL` | unset → in-process `LocMemCache`; set in `docker-compose.yml` |
| `WEB_CONCURRENCY` | `1` gunicorn worker (`2` in compose, since Redis shares the cache) |
| `LOG_FORMAT` | `text`; `json` in the Docker image |
| `DJANGO_SECRET_KEY`, `DJANGO_DEBUG`, `DJANGO_ALLOWED_HOSTS` | dev defaults |

**Cache.** Routes, plans and rate-limit counters live in Redis in production (`docker-compose.yml` runs a private `redis:7-alpine` with no persistence, 128 MB LRU). All workers share it, and it survives app restarts. Everything cached can be recomputed, so if Redis is unreachable `config.cache.ResilientRedisCache` logs a warning and treats it as a cache miss instead of failing the request.

**Logs.** In production every log line is one JSON object. `RequestLogMiddleware` logs each request with method, path, status, `duration_ms`, client IP and a `request_id`, which is also returned as the `X-Request-ID` header (an incoming one is reused). The planner logs a `trip_planned` event with distance, stops, cost and timings.

## Data credits

* Gazetteer: [GeoNames](https://www.geonames.org/) (CC BY 4.0).
* Routing: [OSRM](https://project-osrm.org/).
* Map tiles and Nominatim: © OpenStreetMap contributors.
