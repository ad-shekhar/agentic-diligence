"""
Per-Tenant Sliding-Window Rate Limiting Middleware (Step 5).

Enforces configurable request quotas keyed by `(org_id, api_key_id)` across
ingestion endpoints, returning HTTP 429 with accurate `Retry-After` headers.
"""

from __future__ import annotations

from collections import defaultdict, deque
import math
import threading
import time
from typing import Deque, Dict, Optional, Tuple

from fastapi import HTTPException

from app.config import settings
from app.security.auth import AuthenticatedContext


class SlidingWindowRateLimiter:
    """Thread-safe in-memory sliding-window rate limiter keyed per tenant/credential."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._buckets: Dict[str, Deque[float]] = defaultdict(deque)

    def reset(self) -> None:
        """Clears all recorded request windows (for isolated testing)."""
        with self._lock:
            self._buckets.clear()

    def check_and_record(
        self,
        bucket_key: str,
        limit: Optional[int] = None,
        window_seconds: Optional[int] = None,
        now: Optional[float] = None,
    ) -> Tuple[bool, int]:
        """
        Records a request timestamp if under quota.
        Returns `(allowed, retry_after_seconds)`.
        """
        max_requests = settings.INGEST_RATE_LIMIT_REQUESTS if limit is None else limit
        window = settings.INGEST_RATE_LIMIT_WINDOW_SECONDS if window_seconds is None else window_seconds
        if max_requests <= 0 or window <= 0:
            return True, 0

        current = time.monotonic() if now is None else now
        cutoff = current - float(window)

        with self._lock:
            q = self._buckets[bucket_key]
            while q and q[0] <= cutoff:
                q.popleft()

            if len(q) >= max_requests:
                oldest = q[0]
                retry_after = max(1, int(math.ceil(oldest + float(window) - current)))
                return False, retry_after

            q.append(current)
            return True, 0


ingest_rate_limiter = SlidingWindowRateLimiter()


def check_ingest_rate_limit(ctx: AuthenticatedContext, endpoint_group: str = "ingest") -> None:
    """
    Checks sliding-window quota for the authenticated org/credential and raises
    HTTP 429 with `Retry-After` if exceeded.
    """
    bucket = f"{endpoint_group}:{ctx.org_id}:{ctx.api_key_id}"
    allowed, retry_after = ingest_rate_limiter.check_and_record(bucket)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=(
                f"Ingestion rate limit exceeded for organization '{ctx.org_id}'. "
                f"Retry after {retry_after} seconds."
            ),
            headers={"Retry-After": str(retry_after)},
        )
