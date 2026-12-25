"""TripPlanner wired with in-memory parts: no database, no network, no mock.patch."""
from django.core.cache import cache
from django.test import SimpleTestCase

from planner.services.domain import Location, PlanResult, Station, TripPlan
from planner.services.exceptions import InfeasibleTrip, SameLocation
from planner.services.planner import PlannerConfig, TripPlanner
from planner.services.routing import CachedRouter, HighwaySegment, Route
from planner.services.stations import StationRepository
from planner.tests.fakes import STRAIGHT_ROUTE, FakeProvider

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
        summary = result.plan.summary
        # Stations sit on the route (< 0.25 mi off), so detours are tiny but still driven and paid.
        self.assertLess(summary.detour_miles, 2.0)
        self.assertAlmostEqual(summary.total_gallons_used, (530 + summary.detour_miles) / 10)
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


class SnappingTests(SimpleTestCase):
    """Stations at an exit of the route's highway are snapped onto it; others pay a detour."""

    def setUp(self):
        cache.clear()
        route = Route(STRAIGHT_ROUTE.coordinates, STRAIGHT_ROUTE.distance_miles, STRAIGHT_ROUTE.duration_hours,
                      highway_segments=(HighwaySegment(0.0, 530.0, frozenset({'I-70'})),))
        self.provider = FakeProvider(route=route)

    def plan(self, stations, **kwargs):
        planner = TripPlanner(CachedRouter(self.provider), StationRepository(stations), CONFIG, resolve=resolve)
        return planner.plan('A', 'B', **kwargs).plan

    def test_highway_exit_station_is_snapped(self):
        # ~8 mi north of the route (town centre), address on I-70: snapped, 0.5 mi detour.
        far = Station(7, 'Exit stop', 'I-70, EXIT 200', 'Town', 'KS', 40.115, -97.0, 2.0)
        plan = self.plan([station(1, -99.98, 3.5), far, station(3, -95.0, 3.4)])
        stop = next(s for s in plan.stops if s.station.opis_id == 7)
        self.assertEqual(stop.highway, 'I-70')
        self.assertEqual(stop.detour_miles, 0.5)
        self.assertAlmostEqual(stop.lat, 40.0, places=3)        # drawn on the route
        self.assertGreater(stop.offset_miles, 7)

    def test_other_highway_is_not_snapped(self):
        far = Station(7, 'Elsewhere', 'US-81, EXIT 200', 'Town', 'KS', 40.115, -97.0, 2.0)
        plan = self.plan([station(1, -99.98, 3.5), far, station(3, -95.0, 3.4)])
        self.assertNotIn(7, [s.station.opis_id for s in plan.stops])

    def test_off_route_station_pays_its_detour(self):
        # 3 mi off the route, no highway in the address: detour = 2 x 3 x 1.3 = 7.8 mi.
        near = Station(7, 'Town stop', 'MAIN ST', 'Town', 'KS', 40.0434, -97.0, 2.0)
        plan = self.plan([station(1, -99.98, 3.5), near, station(3, -95.0, 3.4)], stop_cost_usd=0)
        stop = next(s for s in plan.stops if s.station.opis_id == 7)
        self.assertIsNone(stop.highway)
        self.assertAlmostEqual(stop.detour_miles, 7.8, delta=0.2)
        self.assertAlmostEqual(plan.summary.total_gallons_used, (530 + plan.summary.detour_miles) / 10)
        self.assertGreaterEqual(plan.summary.detour_miles, stop.detour_miles)
