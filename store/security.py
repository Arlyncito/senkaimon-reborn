import hashlib
from django.conf import settings
from django.core.cache import cache


def client_ip_hash(request) -> str:
    remote_addr = str(request.META.get("REMOTE_ADDR", "") or "")
    if getattr(settings, "USE_X_FORWARDED_HOST", False):
        forwarded_for = str(request.META.get("HTTP_X_FORWARDED_FOR", "") or "")
        if forwarded_for:
            candidate = forwarded_for.split(",")[0].strip()
            if candidate:
                remote_addr = candidate
    remote_addr = remote_addr or "unknown"
    return hashlib.sha256(remote_addr.encode("utf-8")).hexdigest()


def consume_rate_limit(
    scope: str,
    request,
    *,
    limit: int,
    window_seconds: int,
    extra_key: str = "",
) -> bool:
    """Return True if the request is allowed, False when the rate limit is exceeded."""
    ip_hash = client_ip_hash(request)
    suffix = (
        f":{hashlib.sha256(extra_key.encode('utf-8')).hexdigest()[:16]}"
        if extra_key else ""
    )
    key = f"rl:{scope}:{ip_hash}{suffix}"
    if cache.add(key, 1, timeout=window_seconds):
        return True
    try:
        current = cache.incr(key)
    except ValueError:
        cache.set(key, 1, timeout=window_seconds)
        return True
    return current <= limit
