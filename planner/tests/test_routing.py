from unittest import mock

import requests
from django.test import SimpleTestCase

from planner.services.exceptions import NoRouteFound, RoutingUnavailable
from planner.services.routing import OSRMProvider

OK_BODY = {'code': 'Ok', 'routes': [{'geometry': '_ibE_ibE_ibE_ibE', 'distance': 16093.44, 'duration': 3600}]}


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
        self.assertEqual(route.coordinates.shape, (2, 2))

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
