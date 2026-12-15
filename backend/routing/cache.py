"""A Redis cache that treats a Redis failure as a cache miss instead of a failed request."""

import logging
from time import monotonic

from django.core.cache.backends.base import DEFAULT_TIMEOUT
from django.core.cache.backends.redis import RedisCache
from redis.exceptions import RedisError

logger = logging.getLogger(__name__)

PAUSE_AFTER_FAILURE_S = 30.0
MAX_ERROR_CHARS = 200

# Shared by every cache object in the process: Django makes one per thread.
_paused_until = 0.0


class SafeRedisCache(RedisCache):
    """Django's Redis cache, made safe for the four calls this app makes.

    Everything cached here can be fetched again: weather, routes, place searches and heatmaps.
    So when Redis fails, a read is a miss and a write is skipped, and the request still succeeds.
    After a failure the process leaves Redis alone for PAUSE_AFTER_FAILURE_S, so one request does
    not wait out the timeout on every call. Rate-limit counts are not kept during that time.
    Errors other than Redis errors, such as a value that cannot be pickled, still raise.
    """

    def get(self, key, default=None, version=None):
        return self._safely("get", default, super().get, key, default, version)

    def get_many(self, keys, version=None):
        return self._safely("get_many", {}, super().get_many, keys, version)

    def set(self, key, value, timeout=DEFAULT_TIMEOUT, version=None):
        self._safely("set", None, super().set, key, value, timeout, version)

    def set_many(self, data, timeout=DEFAULT_TIMEOUT, version=None):
        # Django's contract: return the keys that were not stored.
        return self._safely("set_many", list(data), super().set_many, data, timeout, version)

    def _safely(self, operation, fallback, call, *args):
        global _paused_until
        if monotonic() < _paused_until:
            return fallback
        try:
            return call(*args)
        except RedisError as error:
            _paused_until = monotonic() + PAUSE_AFTER_FAILURE_S
            # redis-py's messages name the host at most, never the password in REDIS_URL.
            message = " ".join(str(error).split())[:MAX_ERROR_CHARS]
            logger.warning(
                "Redis %s failed (%s: %s); using no cache for %.0f s",
                operation,
                type(error).__name__,
                message,
                PAUSE_AFTER_FAILURE_S,
            )
            return fallback
