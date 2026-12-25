from unittest import mock

from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from planner.services.exceptions import NoRouteFound, RoutingUnavailable
from planner.services.routing import CachedRouter
from planner.services.stations import reset_station_repository
from planner.tests.fakes import FakeProvider, create_stations_along_route


class ApiTestCase(TestCase):
    """Routing goes through FakeProvider (via the RoutingProvider interface): no network."""

    @classmethod
    def setUpTestData(cls):
        create_stations_along_route()

    def setUp(self):
        cache.clear()
        reset_station_repository()
        self.provider = FakeProvider()
        patcher = mock.patch('planner.services.planner.get_router', return_value=CachedRouter(self.provider))
        patcher.start()
        self.addCleanup(patcher.stop)


class RouteApiTests(ApiTestCase):
    def get(self, **params):
        return self.client.get(reverse('route-plan'), {'start': '40.0,-100.0', 'finish': '40.0,-90.0', **params})

    def test_plan_structure_and_cost(self):
        resp = self.get(stop_cost_usd=0)
        self.assertEqual(resp.status_code, 200, resp.content)
        data = resp.json()
        self.assertEqual(data['route']['distance_miles'], 530.0)
        self.assertEqual(data['map']['type'], 'FeatureCollection')
        self.assertEqual(data['map']['features'][0]['geometry']['type'], 'LineString')
        self.assertIn('/map/?start=', data['map_url'])
        names = [s['station']['name'] for s in data['fuel_stops']]
        self.assertEqual(names[:2], ['Stop 1', 'Stop 2'])       # just enough at 1, then cheaper 2
        self.assertNotIn('Stop 5', names)
        total = sum(s['cost'] for s in data['fuel_stops'])
        # Starting empty, the 15 "grace" miles to the first station are billed at its price.
        self.assertAlmostEqual(data['summary']['total_fuel_cost_usd'], total + 1.5 * 3.50, delta=0.02)
        self.assertAlmostEqual(data['summary']['total_gallons_used'],
                               (530 + data['summary']['detour_miles']) / 10, delta=0.01)
        stop = data['fuel_stops'][0]
        self.assertIsNone(stop['highway'])          # the fake route has no highway info
        self.assertIn('detour_miles', stop)
        self.assertEqual(data['meta']['routing_api_calls'], 1)

    def test_second_request_is_cached_and_makes_no_routing_call(self):
        self.get()
        resp = self.get()
        self.assertTrue(resp.json()['meta']['cached'])
        self.assertEqual(resp.json()['meta']['routing_api_calls'], 0)
        self.assertEqual(self.provider.calls, 1)

    def test_post_and_without_geometry(self):
        resp = self.client.post(reverse('route-plan'), {'start': '40.0,-100.0', 'finish': '40.0,-90.0',
                                                        'include_geometry': False}, content_type='application/json')
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn('map', resp.json())

    def test_validation_errors(self):
        self.assertEqual(self.client.get(reverse('route-plan'), {'start': 'x'}).status_code, 400)
        resp = self.get(start='51.5,-0.12')
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.json()['error']['code'], 'location_outside_usa')

    def test_validation_error_shape(self):
        resp = self.client.get(reverse('route-plan'), {'start': 'Dallas, TX', 'finish': 'dallas,  tx'})
        self.assertEqual(resp.status_code, 400)
        err = resp.json()['error']
        self.assertEqual(err['code'], 'validation_error')
        self.assertEqual(err['field'], 'finish')
        self.assertIn('finish', err['fields'])

        resp = self.client.get(reverse('route-plan'), {'start': '95,10', 'finish': 'Denver, CO'})
        self.assertEqual(resp.json()['error']['field'], 'start')

        resp = self.client.get(reverse('route-plan'), {'start': '40.0,-100.0'})
        self.assertEqual(resp.json()['error']['fields']['finish'][0], 'This field is required.')

    def test_same_resolved_location_rejected(self):
        resp = self.get(finish='40.001,-100.001')
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.json()['error']['code'], 'same_location')

    def test_planner_errors_carry_field(self):
        resp = self.get(finish='51.5,-0.12')
        self.assertEqual(resp.json()['error'], {
            'code': 'location_outside_usa', 'field': 'finish',
            'message': '"51.5,-0.12" resolves outside the USA (51.5000, -0.1200).'})

    def test_api_docs(self):
        schema = self.client.get('/api/schema/', HTTP_ACCEPT='application/vnd.oai.openapi+json')
        self.assertEqual(schema.status_code, 200)
        self.assertIn('/api/v1/route/', schema.json()['paths'])
        self.assertEqual(self.client.get('/api/docs/').status_code, 200)
        self.assertEqual(self.client.get('/api/redoc/').status_code, 200)

    def test_routing_errors_are_reported(self):
        self.provider.error = RoutingUnavailable('Routing service unreachable: ConnectTimeout')
        resp = self.get()
        self.assertEqual(resp.status_code, 502)
        self.assertEqual(resp.json()['error']['code'], 'routing_unavailable')

        cache.clear()
        self.provider.error = NoRouteFound('No drivable route between these locations.')
        self.assertEqual(self.get().json()['error']['code'], 'no_route_found')

    def test_old_map_url_redirects(self):
        resp = self.client.get('/api/v1/route/map/', {'start': 'A, TX', 'finish': 'B, TX'})
        self.assertEqual(resp.status_code, 301)
        self.assertTrue(resp['Location'].startswith('/map/?'))


class HealthTests(ApiTestCase):
    def test_healthz_reports_stations(self):
        resp = self.client.get(reverse('healthz'))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()['status'], 'ok')
        self.assertGreater(resp.json()['stations'], 0)


class ThrottleTests(ApiTestCase):
    def test_route_plan_is_rate_limited_per_client(self):
        params = {'start': '40.0,-100.0', 'finish': '40.0,-90.0'}
        with mock.patch('api.views.RoutePlanThrottle.get_rate', return_value='2/min'):
            codes = [self.client.get(reverse('route-plan'), params).status_code for _ in range(3)]
            resp = self.client.get(reverse('route-plan'), params)
        self.assertEqual(codes, [200, 200, 429])
        self.assertEqual(resp.json()['error']['code'], 'throttled')
        self.assertIn('Retry-After', resp.headers)
