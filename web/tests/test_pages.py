from django.urls import reverse

from api.tests.test_api import ApiTestCase


class PageTests(ApiTestCase):
    def test_home_page(self):
        resp = self.client.get(reverse('home'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Fuel Route Planner')
        self.assertContains(resp, reverse('api-docs'))

    def test_map_page_renders_plan(self):
        resp = self.client.get(reverse('route-map'), {'start': '40.0,-100.0', 'finish': '40.0,-90.0'})
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'leaflet')
        self.assertContains(resp, 'Stop 2')

    def test_map_page_shows_errors(self):
        resp = self.client.get(reverse('route-map'), {'start': '51.5,-0.12', 'finish': '40.0,-90.0'})
        self.assertEqual(resp.status_code, 400)
        self.assertContains(resp, 'outside the USA', status_code=400)
