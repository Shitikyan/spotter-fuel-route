"""Shared test fixtures: a fake routing provider and a small station layout."""
import numpy as np

from planner.models import FuelStation
from planner.services.routing import Route

# A straight east-west "route" along latitude 40 from Kansas to Illinois (~530 mi).
STRAIGHT_ROUTE = Route(
    coordinates=np.array([[-100.0 + i * 0.1, 40.0] for i in range(101)]),
    distance_miles=530.0,
    duration_hours=8.0,
)


class FakeProvider:
    """Implements planner.services.routing.RoutingProvider without any network access."""

    name = 'fake'

    def __init__(self, route: Route = STRAIGHT_ROUTE, error: Exception | None = None):
        self._route = route
        self.error = error
        self.calls = 0

    def route(self, start_lat, start_lon, end_lat, end_lon) -> Route:
        self.calls += 1
        if self.error:
            raise self.error
        return self._route


def create_stations_along_route():
    def station(i, lon, price, lat=40.0):
        FuelStation.objects.create(opis_id=i, name=f'Stop {i}', address='I-70', city='Town', state='KS',
                                   rack_id=1, price=price, latitude=lat, longitude=lon)
    station(1, -99.98, 3.50)          # at the origin
    station(2, -97.0, 3.00)           # cheaper, ~160 mi in
    station(3, -95.0, 3.40)
    station(4, -93.0, 3.80)
    station(5, -96.0, 1.00, lat=41.5)  # very cheap but ~100 mi off the route: must be ignored
