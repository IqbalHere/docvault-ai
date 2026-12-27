"""Redis-backed sliding-window rate limiter for public demo profiles."""

import time
import uuid
from dataclasses import dataclass
from django.conf import settings
from django.core.cache import cache
import redis


@dataclass(frozen=True)
class RateLimitResult:
    allowed: bool
    remaining: int
    limit: int
    retry_after_seconds: int


def get_client_ip(request) -> str:
    """Extract client IP respecting X-Forwarded-For behind reverse proxies."""
    forwarded = request.META.get('HTTP_X_FORWARDED_FOR', '')
    if forwarded:
        return forwarded.split(',')[0].strip()
    return request.META.get('REMOTE_ADDR', '127.0.0.1') or '127.0.0.1'


def check_demo_rate_limit(request, user) -> RateLimitResult:
    """
    Enforce a sliding-window limit (default 20 queries/hour) per IP + session
    for demo accounts using Redis sorted sets.
    """
    limit = getattr(settings, 'DEMO_RATE_LIMIT_PER_HOUR', 20)
    if not user or not getattr(user, 'is_demo', False):
        return RateLimitResult(allowed=True, remaining=limit, limit=limit, retry_after_seconds=0)

    window_seconds = 3600
    now = time.time()
    window_start = now - window_seconds

    ip = get_client_ip(request)
    session_key = getattr(request.session, 'session_key', None) or str(user.id)
    redis_key = f"docvault:ratelimit:demo:{ip}:{session_key}"

    try:
        client = redis.Redis.from_url(settings.REDIS_URL, socket_connect_timeout=1.0)
        pipe = client.pipeline()
        pipe.zremrangebyscore(redis_key, '-inf', window_start)
        pipe.zcard(redis_key)
        _, current_count = pipe.execute()

        if current_count >= limit:
            oldest = client.zrange(redis_key, 0, 0, withscores=True)
            retry_after = int(max(1, window_seconds - (now - oldest[0][1]))) if oldest else window_seconds
            return RateLimitResult(
                allowed=False,
                remaining=0,
                limit=limit,
                retry_after_seconds=retry_after,
            )

        member = f"{now}:{uuid.uuid4().hex}"
        pipe = client.pipeline()
        pipe.zadd(redis_key, {member: now})
        pipe.expire(redis_key, window_seconds + 60)
        pipe.execute()

        remaining = max(0, limit - (current_count + 1))
        return RateLimitResult(
            allowed=True,
            remaining=remaining,
            limit=limit,
            retry_after_seconds=0,
        )
    except Exception:
        # Safe fallback using Django cache backend when Redis is unavailable in unit tests
        timestamps = [ts for ts in cache.get(redis_key, []) if ts > window_start]
        if len(timestamps) >= limit:
            retry_after = int(max(1, window_seconds - (now - timestamps[0])))
            return RateLimitResult(
                allowed=False,
                remaining=0,
                limit=limit,
                retry_after_seconds=retry_after,
            )
        timestamps.append(now)
        cache.set(redis_key, timestamps, timeout=window_seconds + 60)
        return RateLimitResult(
            allowed=True,
            remaining=max(0, limit - len(timestamps)),
            limit=limit,
            retry_after_seconds=0,
        )
