from unittest import mock

import requests
from django.test import SimpleTestCase

from planner.services.exceptions import NoRouteFound, RoutingUnavailable
from planner.services.routing import OSRMProvider, parse_highways

STEP = '_ibE_ibE_ibE_ibE'   # (0.1, 0.1) -> (0.2, 0.2)
OK_BODY = {'code': 'Ok', 'routes': [{'distance': 16093.44, 'duration': 3600, 'legs': [{'steps': [
    {'geometry': STEP, 'distance': 1609.344, 'ref': None},
    {'geometry': STEP, 'distance': 8046.72, 'ref': 'I 70; US 40'},
    {'geometry': STEP, 'distance': 4828.032, 'ref': 'I 70; US 40 Bus'},
    {'geometry': STEP, 'distance': 1609.344, 'ref': 'I 435'},
]}]}]}


def response(status, body):
    resp = mock.Mock(status_code=status)
    resp.json.return_value = body
    return resp


class OSRMProviderTests(SimpleTestCase):
    def provider(self, *outcomes, retries=1):
        session = mock.Mock()
        session.get.side_effect = list(outcomes)
        return OSRMProvider('https://osrm.test', session=session, retries=retries, backoff_seconds=0), session

    def test_parses_route(self):
        provider, _ = self.provider(response(200, OK_BODY))
        route = provider.route(40, -100, 40, -99)
        self.assertAlmostEqual(route.distance_miles, 10.0)
        self.assertAlmostEqual(route.duration_hours, 1.0)
        self.assertEqual(route.coordinates.shape, (5, 2))   # 4 steps, shared end points dropped
        # Consecutive steps on the same highways are merged into one segment.
        segs = [(round(s.start_mile), round(s.end_mile), sorted(s.highways)) for s in route.highway_segments]
        self.assertEqual(segs, [(1, 9, ['I-70', 'US-40']), (9, 10, ['I-435'])])
        self.assertEqual(route.highways_near(4, 0.5), {'I-70', 'US-40'})
        self.assertEqual(route.highways_near(20, 2), frozenset())

    def test_retries_network_error_then_succeeds(self):
        provider, session = self.provider(requests.ConnectionError(), response(200, OK_BODY))
        provider.route(40, -100, 40, -99)
        self.assertEqual(session.get.call_count, 2)

    def test_retries_server_error_then_succeeds(self):
        provider, session = self.provider(response(503, {}), response(200, OK_BODY))
        provider.route(40, -100, 40, -99)
        self.assertEqual(session.get.call_count, 2)

    def test_gives_up_after_retries(self):
        provider, session = self.provider(requests.Timeout(), requests.Timeout())
        with self.assertRaises(RoutingUnavailable):
            provider.route(40, -100, 40, -99)
        self.assertEqual(session.get.call_count, 2)

    def test_no_route_is_not_retried(self):
        provider, session = self.provider(response(400, {'code': 'NoRoute'}))
        with self.assertRaises(NoRouteFound):
            provider.route(40, -100, 40, -99)
        self.assertEqual(session.get.call_count, 1)


class ParseHighwaysTests(SimpleTestCase):
    def test_station_addresses_and_osrm_refs(self):
        cases = {
            'I-44, EXIT 283 & US-69': {'I-44', 'US-69'},
            'I-69 EXIT357': {'I-69'},
            'US HWY 50': {'US-50'},
            'Interstate 95': {'I-95'},
            'I 80 Expr': {'I-80'},
            'I 80; US 6': {'I-80', 'US-6'},
            'SR-21 & MAIN ST': set(),
            None: set(),
        }
        for text, expected in cases.items():
            self.assertEqual(parse_highways(text), expected, text)
