"""GeoJSON rendering of a TripPlan (paste the output into geojson.io or any GIS tool)."""
from planner.services.domain import TripPlan

START_COLOR, FINISH_COLOR, STOP_COLOR = '#2e7d32', '#c62828', '#1565c0'


def _money(x: float) -> float:
    return round(x + 1e-9, 2)


def _point(lon: float, lat: float, **properties) -> dict:
    return {'type': 'Feature', 'geometry': {'type': 'Point', 'coordinates': [lon, lat]}, 'properties': properties}


def feature_collection(plan: TripPlan) -> dict:
    features = [
        {'type': 'Feature', 'geometry': {'type': 'LineString', 'coordinates': plan.geometry},
         'properties': {'kind': 'route'}},
        _point(plan.start.lon, plan.start.lat, kind='start', label=plan.start.label, **{'marker-color': START_COLOR}),
        _point(plan.finish.lon, plan.finish.lat, kind='finish', label=plan.finish.label,
               **{'marker-color': FINISH_COLOR}),
    ]
    for stop in plan.stops:
        st = stop.station
        features.append(_point(
            stop.lon, stop.lat, kind='fuel_stop', stop_number=stop.stop_number,
            highway=stop.highway, detour_miles=round(stop.detour_miles, 1), name=st.name, city=st.city,
            state=st.state, price_per_gallon=round(stop.price_per_gallon, 3), gallons=round(stop.gallons, 2),
            cost=_money(stop.cost), **{'marker-color': STOP_COLOR}))
    return {'type': 'FeatureCollection', 'features': features}
