import numpy as np
from django.test import SimpleTestCase

from planner.services.gazetteer import normalize_place
from planner.services.geo import densify, haversine_miles
from planner.services.locations import _looks_non_us, _parse_city_state, in_usa
from planner.services.routing import decode_polyline


class GeoTests(SimpleTestCase):
    def test_haversine_known_distance(self):
        # Chicago -> New York is ~711 miles great-circle.
        self.assertAlmostEqual(float(haversine_miles(41.8781, -87.6298, 40.7128, -74.0060)), 711, delta=5)

    def test_densify_spacing_and_length(self):
        line = np.array([[-100.0, 40.0], [-90.0, 40.0]])
        pts, miles = densify(line, 0.5)
        self.assertLessEqual(np.diff(miles).max(), 0.5 + 1e-9)
        self.assertAlmostEqual(miles[-1], float(haversine_miles(40, -100, 40, -90)), places=6)
        np.testing.assert_allclose(pts[-1], line[-1])

    def test_decode_polyline6(self):
        # Encoded with precision 6: [(38.5, -120.2), (40.7, -120.95), (43.252, -126.453)]
        coords = decode_polyline('_izlhA~rlgdF_{geC~ywl@_kwzCn`{nI', precision=6)
        np.testing.assert_allclose(coords, [[-120.2, 38.5], [-120.95, 40.7], [-126.453, 43.252]])

    def test_normalize_place(self):
        self.assertEqual(normalize_place('St. Louis'), 'saint louis')
        self.assertEqual(normalize_place('Ft Worth'), 'fort worth')
        self.assertEqual(normalize_place('S Coffeyville'), 'south coffeyville')

    def test_parse_city_state(self):
        self.assertEqual(_parse_city_state('Dallas, TX'), ('Dallas', 'TX'))
        self.assertEqual(_parse_city_state('Dallas, Texas 75201'), ('Dallas', 'TX'))
        self.assertEqual(_parse_city_state('Dallas, TX, USA'), ('Dallas', 'TX'))
        self.assertIsNone(_parse_city_state('Toronto, ON'))

    def test_non_us_regions_detected(self):
        self.assertTrue(_looks_non_us('Toronto, ON'))
        self.assertTrue(_looks_non_us('Monterrey, Mexico'))
        self.assertFalse(_looks_non_us('Sacramento, CA'))

    def test_in_usa(self):
        self.assertTrue(in_usa(39.7, -104.99))
        self.assertTrue(in_usa(61.2, -149.9))    # Anchorage
        self.assertFalse(in_usa(51.5, -0.12))    # London
