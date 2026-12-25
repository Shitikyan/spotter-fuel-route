import json
import logging

from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from config.cache import ResilientRedisCache
from config.logging import JsonFormatter


class JsonFormatterTests(SimpleTestCase):
    def test_extra_fields_become_json_keys(self):
        record = logging.LogRecord('planner', logging.INFO, __file__, 1, 'trip %s', ('planned',), None)
        record.event, record.stops = 'trip_planned', 3
        line = json.loads(JsonFormatter().format(record))
        self.assertEqual(line['message'], 'trip planned')
        self.assertEqual((line['level'], line['event'], line['stops']), ('INFO', 'trip_planned', 3))


class RequestIdTests(TestCase):
    def test_generated_and_passed_through(self):
        self.assertRegex(self.client.get(reverse('home')).headers['X-Request-ID'], r'^[0-9a-f]{16}$')
        resp = self.client.get(reverse('home'), headers={'X-Request-ID': 'trace-42'})
        self.assertEqual(resp.headers['X-Request-ID'], 'trace-42')
        resp = self.client.get(reverse('home'), headers={'X-Request-ID': 'bad id\n'})
        self.assertNotEqual(resp.headers['X-Request-ID'], 'bad id\n')


class ResilientRedisCacheTests(SimpleTestCase):
    def test_unreachable_redis_is_a_cache_miss(self):
        cache = ResilientRedisCache('redis://127.0.0.1:1/0', {'OPTIONS': {'socket_connect_timeout': 0.2}})
        with self.assertLogs('config.cache', 'WARNING'):
            cache.set('k', 'v')
            self.assertEqual(cache.get('k', 'default'), 'default')
