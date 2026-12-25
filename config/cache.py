"""Redis cache that degrades to "cache miss" instead of failing requests when Redis is down.

Everything this app caches (routes, plans, throttle counters) can be recomputed, so an
unavailable Redis should cost speed, not availability.
"""
import logging

from django.core.cache.backends.base import DEFAULT_TIMEOUT
from django.core.cache.backends.redis import RedisCache
from redis.exceptions import RedisError

logger = logging.getLogger(__name__)


class ResilientRedisCache(RedisCache):
    def get(self, key, default=None, version=None):
        try:
            return super().get(key, default, version)
        except RedisError as exc:
            logger.warning('cache get failed: %s', exc)
            return default

    def set(self, key, value, timeout=DEFAULT_TIMEOUT, version=None):
        try:
            super().set(key, value, timeout, version)
        except RedisError as exc:
            logger.warning('cache set failed: %s', exc)
