from unittest import mock

import numpy as np
from django.core.cache import cache
from django.test import TestCase
from django.urls import reverse

from planner.models import FuelStation
from planner.services.routing import Route
from planner.services.station_index import invalidate_station_index

# A straight east-west "route" along latitude 40 from Kansas to Illinois (~530 mi).
ROUTE = Route(
    coordinates=np.array([[-100.0 + i * 0.1, 40.0] for i in range(101)]),
    distance_miles=530.0,
    duration_hours=8.0,
)


class RouteApiTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        def station(i, lon, price, lat=40.0):
            FuelStation.objects.create(opis_id=i, name=f'Stop {i}', address='I-70', city='Town', state='KS',
                                       rack_id=1, price=price, latitude=lat, longitude=lon)
        station(1, -99.98, 3.50)          # at the origin
        station(2, -97.0, 3.00)           # cheaper, ~160 mi in
        station(3, -95.0, 3.40)
        station(4, -93.0, 3.80)
        station(5, -96.0, 1.00, lat=41.5)  # very cheap but ~100 mi off the route: must be ignored

    def setUp(self):
        cache.clear()
        invalidate_station_index()
        patcher = mock.patch('planner.services.planner.get_route', return_value=(ROUTE, False))
        self.get_route = patcher.start()
        self.addCleanup(patcher.stop)

    def get(self, **params):
        return self.client.get(reverse('route-plan'), {'start': '40.0,-100.0', 'finish': '40.0,-90.0', **params})

    def test_plan_structure_and_cost(self):
        resp = self.get(stop_cost_usd=0)
        self.assertEqual(resp.status_code, 200, resp.content)
        data = resp.json()
        self.assertEqual(data['route']['distance_miles'], 530.0)
        self.assertEqual(data['map']['type'], 'FeatureCollection')
        self.assertEqual(data['map']['features'][0]['geometry']['type'], 'LineString')
        self.assertIn('/api/v1/route/map/', data['map_url'])
        names = [s['station']['name'] for s in data['fuel_stops']]
        self.assertEqual(names[:2], ['Stop 1', 'Stop 2'])       # just enough at 1, then cheaper 2
        self.assertNotIn('Stop 5', names)
        total = sum(s['cost'] for s in data['fuel_stops'])
        # Starting empty, the 15 "grace" miles to the first station are billed at its price.
        self.assertAlmostEqual(data['summary']['total_fuel_cost_usd'], total + 1.5 * 3.50, delta=0.02)
        self.assertAlmostEqual(data['summary']['total_gallons_used'], 53.0)
        self.assertEqual(data['meta']['routing_api_calls'], 1)

    def test_second_request_is_cached_and_makes_no_routing_call(self):
        self.get()
        resp = self.get()
        self.assertTrue(resp.json()['meta']['cached'])
        self.assertEqual(resp.json()['meta']['routing_api_calls'], 0)
        self.assertEqual(self.get_route.call_count, 1)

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

    def test_map_view_renders_html(self):
        resp = self.client.get(reverse('route-map'), {'start': '40.0,-100.0', 'finish': '40.0,-90.0'})
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'leaflet')
        self.assertContains(resp, 'Stop 2')

    def test_home_page(self):
        resp = self.client.get('/')
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Fuel Route Planner')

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
