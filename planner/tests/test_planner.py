"""TripPlanner wired with in-memory parts: no database, no network, no mock.patch."""
from django.core.cache import cache
from django.test import SimpleTestCase

from planner.services.domain import Location, PlanResult, Station, TripPlan
from planner.services.exceptions import InfeasibleTrip, SameLocation
from planner.services.planner import PlannerConfig, TripPlanner
from planner.services.routing import CachedRouter
from planner.services.stations import StationRepository
from planner.tests.fakes import FakeProvider

CONFIG = PlannerConfig(range_miles=500, mpg=10, max_detour_miles=5, origin_grace_miles=15,
                       default_stop_cost_usd=0)
POINTS = {'A': (40.0, -100.0), 'B': (40.0, -90.0), 'A2': (40.0001, -100.0001)}


def resolve(text: str, field: str) -> Location:
    lat, lon = POINTS[text]
    return Location(text, text, lat, lon, 'coordinates')


def station(opis_id, lon, price, lat=40.0):
    return Station(opis_id, f'Stop {opis_id}', 'I-70', 'Town', 'KS', lat, lon, price)


class TripPlannerTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.provider = FakeProvider()
        self.stations = StationRepository([station(1, -99.98, 3.5), station(2, -97.0, 3.0),
                                           station(3, -95.0, 3.4), station(4, -93.0, 3.8)])
        self.planner = TripPlanner(CachedRouter(self.provider), self.stations, CONFIG, resolve=resolve)

    def test_returns_typed_plan(self):
        result = self.planner.plan('A', 'B')
        self.assertIsInstance(result, PlanResult)
        self.assertIsInstance(result.plan, TripPlan)
        self.assertEqual(result.routing_api_calls, 1)
        self.assertEqual([s.station.opis_id for s in result.plan.stops][:2], [1, 2])
        self.assertAlmostEqual(result.plan.summary.total_gallons_used, 53.0)
        billed = sum(s.cost for s in result.plan.stops) + 1.5 * 3.5   # + grace miles at stop 1
        self.assertAlmostEqual(result.plan.summary.total_fuel_cost_usd, billed, places=6)

    def test_second_plan_is_cached(self):
        self.planner.plan('A', 'B')
        again = self.planner.plan('A', 'B')
        self.assertTrue(again.cached)
        self.assertEqual(again.routing_api_calls, 0)
        self.assertEqual(self.provider.calls, 1)

    def test_same_place_rejected_before_routing(self):
        with self.assertRaises(SameLocation):
            self.planner.plan('A', 'A2')
        self.assertEqual(self.provider.calls, 0)

    def test_gap_longer_than_range(self):
        planner = TripPlanner(CachedRouter(self.provider), StationRepository([station(1, -99.98, 3.5)]),
                              CONFIG, resolve=resolve)
        with self.assertRaises(InfeasibleTrip):
            planner.plan('A', 'B')
