"""Configurable in-memory rate limiting for public FastAPI analysis endpoints."""

from __future__ import annotations

import math
import os
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, Optional

from fastapi import HTTPException, Request, Response

UnknownClientPolicy = Literal["shared", "allow", "reject"]


@dataclass(frozen=True)
class RateLimitConfig:
    """Configuration for sliding-window request rate limiting."""

    enabled: bool = True
    max_requests: int = 60
    window_seconds: int = 60
    trust_proxy: bool = False
    unknown_client_policy: UnknownClientPolicy = "shared"

    @classmethod
    def from_env(cls) -> "RateLimitConfig":
        """Load rate-limit settings from environment variables."""
        enabled = os.getenv("DEVFABRIC_RATE_LIMIT_ENABLED", "true").strip().lower() in {
            "1",
            "true",
            "yes",
            "on",
        }
        max_requests = _parse_positive_int(
            os.getenv("DEVFABRIC_RATE_LIMIT_REQUESTS", "60"),
            default=60,
        )
        window_seconds = _parse_positive_int(
            os.getenv("DEVFABRIC_RATE_LIMIT_WINDOW_SECONDS", "60"),
            default=60,
        )
        trust_proxy = os.getenv("DEVFABRIC_RATE_LIMIT_TRUST_PROXY", "false").strip().lower() in {
            "1",
            "true",
            "yes",
            "on",
        }
        raw_policy = os.getenv("DEVFABRIC_RATE_LIMIT_UNKNOWN_CLIENT_POLICY", "shared").strip().lower()
        policy: UnknownClientPolicy = raw_policy if raw_policy in {"shared", "allow", "reject"} else "shared"

        return cls(
            enabled=enabled,
            max_requests=max_requests,
            window_seconds=window_seconds,
            trust_proxy=trust_proxy,
            unknown_client_policy=policy,
        )


def _parse_positive_int(raw_value: str, *, default: int) -> int:
    """Parse a positive integer string, falling back to default on invalid input."""
    try:
        parsed = int(raw_value.strip())
        return parsed if parsed > 0 else default
    except ValueError:
        return default


def _parse_ratio(raw_value: str, *, default: float) -> float:
    """Parse a warning threshold strictly inside ``(0, 1]``, falling back to default."""
    try:
        parsed = float(raw_value.strip())
        return parsed if 0.0 < parsed <= 1.0 else default
    except ValueError:
        return default


@dataclass(frozen=True)
class QuotaConfig:
    """Configuration for per-client request quota tracking and notifications."""

    enabled: bool = True
    max_requests: int = 1000
    window_seconds: int = 86_400
    warning_threshold: float = 0.8

    @classmethod
    def from_env(cls) -> "QuotaConfig":
        """Load quota settings from environment variables."""
        enabled = os.getenv("DEVFABRIC_QUOTA_ENABLED", "true").strip().lower() in {
            "1",
            "true",
            "yes",
            "on",
        }
        max_requests = _parse_positive_int(
            os.getenv("DEVFABRIC_QUOTA_REQUESTS", "1000"),
            default=1000,
        )
        window_seconds = _parse_positive_int(
            os.getenv("DEVFABRIC_QUOTA_WINDOW_SECONDS", "86400"),
            default=86_400,
        )
        warning_threshold = _parse_ratio(
            os.getenv("DEVFABRIC_QUOTA_WARNING_THRESHOLD", "0.8"),
            default=0.8,
        )
        return cls(
            enabled=enabled,
            max_requests=max_requests,
            window_seconds=window_seconds,
            warning_threshold=warning_threshold,
        )


@dataclass(frozen=True)
class QuotaStatus:
    """Snapshot of a client's current quota consumption and notification state."""

    allowed: bool
    limit: int
    used: int
    remaining: int
    reset_seconds: int
    usage_ratio: float
    warning: bool
    exceeded: bool
    notification: Optional[str] = None
    retry_after: int = 0

    def to_dict(self) -> dict[str, object]:
        """Serialize quota status for JSON API responses."""
        return {
            "limit": self.limit,
            "used": self.used,
            "remaining": self.remaining,
            "reset_seconds": self.reset_seconds,
            "usage_ratio": round(self.usage_ratio, 4),
            "warning": self.warning,
            "exceeded": self.exceeded,
            "notification": self.notification,
        }


class QuotaManager:
    """Thread-safe in-memory quota tracker with threshold notifications."""

    def __init__(self, time_fn: Callable[[], float] = time.monotonic) -> None:
        self._time_fn = time_fn
        self._lock = threading.Lock()
        self._windows: dict[str, tuple[float, int]] = {}

    def reset(self) -> None:
        """Clear all tracked client quota counters."""
        with self._lock:
            self._windows.clear()

    def _build_status(
        self,
        *,
        used: int,
        reset_seconds: int,
        config: QuotaConfig,
        allowed: bool,
        retry_after: int,
    ) -> QuotaStatus:
        remaining = max(0, config.max_requests - used)
        ratio = used / config.max_requests if config.max_requests > 0 else 1.0
        exceeded = not allowed or used >= config.max_requests
        warning = not allowed or ratio >= config.warning_threshold

        notification: Optional[str] = None
        if not allowed:
            notification = (
                f"API quota exceeded ({used}/{config.max_requests} used). "
                f"Retry after {retry_after} seconds."
            )
        elif warning:
            pct = int(round(ratio * 100))
            notification = (
                f"Quota warning: {pct}% of your API quota is used "
                f"({remaining} remaining, resets in {reset_seconds} seconds)."
            )

        return QuotaStatus(
            allowed=allowed,
            limit=config.max_requests,
            used=used,
            remaining=remaining,
            reset_seconds=reset_seconds,
            usage_ratio=ratio,
            warning=warning,
            exceeded=exceeded,
            notification=notification,
            retry_after=retry_after,
        )

    def inspect(self, key: str, config: QuotaConfig) -> QuotaStatus:
        """Return current quota status for ``key`` without consuming a slot."""
        now = self._time_fn()
        with self._lock:
            entry = self._windows.get(key)
            if entry is None or now - entry[0] >= config.window_seconds:
                return self._build_status(
                    used=0,
                    reset_seconds=config.window_seconds,
                    config=config,
                    allowed=True,
                    retry_after=0,
                )
            start, used = entry
            reset_seconds = max(1, math.ceil((start + config.window_seconds) - now))
            return self._build_status(
                used=used,
                reset_seconds=reset_seconds,
                config=config,
                allowed=used < config.max_requests,
                retry_after=reset_seconds if used >= config.max_requests else 0,
            )

    def consume(self, key: str, config: QuotaConfig) -> QuotaStatus:
        """Record one request against ``key``'s quota if allowed."""
        now = self._time_fn()
        with self._lock:
            entry = self._windows.get(key)
            if entry is None or now - entry[0] >= config.window_seconds:
                start, used = now, 0
            else:
                start, used = entry

            reset_seconds = max(1, math.ceil((start + config.window_seconds) - now))
            if used >= config.max_requests:
                return self._build_status(
                    used=used,
                    reset_seconds=reset_seconds,
                    config=config,
                    allowed=False,
                    retry_after=reset_seconds,
                )

            used += 1
            self._windows[key] = (start, used)
            return self._build_status(
                used=used,
                reset_seconds=reset_seconds,
                config=config,
                allowed=True,
                retry_after=0,
            )


@dataclass(frozen=True)
class RateLimitDecision:
    """Outcome of evaluating a single request against the rate limiter."""

    allowed: bool
    limit: int
    remaining: int
    reset_seconds: int
    retry_after: int = 0


class SlidingWindowRateLimiter:
    """Thread-safe in-memory sliding-window rate limiter."""

    def __init__(self, time_fn: Callable[[], float] = time.monotonic) -> None:
        self._time_fn = time_fn
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = {}

    def reset(self) -> None:
        """Clear all tracked client request timestamps."""
        with self._lock:
            self._buckets.clear()

    def check(self, key: str, config: RateLimitConfig) -> RateLimitDecision:
        """Record a request for ``key`` if allowed, or return a 429-ready decision."""
        now = self._time_fn()
        cutoff = now - config.window_seconds

        with self._lock:
            timestamps = self._buckets.setdefault(key, deque())
            while timestamps and timestamps[0] <= cutoff:
                timestamps.popleft()

            if len(timestamps) >= config.max_requests:
                oldest = timestamps[0]
                wait_seconds = max(1, math.ceil((oldest + config.window_seconds) - now))
                return RateLimitDecision(
                    allowed=False,
                    limit=config.max_requests,
                    remaining=0,
                    reset_seconds=wait_seconds,
                    retry_after=wait_seconds,
                )

            timestamps.append(now)
            remaining = max(0, config.max_requests - len(timestamps))
            oldest = timestamps[0]
            reset_seconds = max(1, math.ceil((oldest + config.window_seconds) - now))
            return RateLimitDecision(
                allowed=True,
                limit=config.max_requests,
                remaining=remaining,
                reset_seconds=reset_seconds,
                retry_after=0,
            )


def resolve_client_identity(request: Request, *, trust_proxy: bool = False) -> Optional[str]:
    """Extract a stable client identifier from the incoming request, if available."""
    if trust_proxy:
        forwarded_for = request.headers.get("x-forwarded-for", "").strip()
        if forwarded_for:
            first_ip = forwarded_for.split(",")[0].strip()
            if first_ip:
                return f"ip:{first_ip}"
        real_ip = request.headers.get("x-real-ip", "").strip()
        if real_ip:
            return f"ip:{real_ip}"

    if request.client and request.client.host and request.client.host.strip():
        return f"ip:{request.client.host.strip()}"

    return None


_default_limiter = SlidingWindowRateLimiter()
_default_quota_manager = QuotaManager()


def get_rate_limiter() -> SlidingWindowRateLimiter:
    """Return the shared SlidingWindowRateLimiter instance."""
    return _default_limiter


def get_quota_manager() -> QuotaManager:
    """Return the shared QuotaManager instance."""
    return _default_quota_manager


def reset_rate_limiter() -> None:
    """Reset shared rate-limiter and quota state (useful in tests)."""
    _default_limiter.reset()
    _default_quota_manager.reset()


def reset_quota_manager() -> None:
    """Reset the shared quota manager state (useful in tests)."""
    _default_quota_manager.reset()


def _quota_headers(status: QuotaStatus) -> dict[str, str]:
    headers = {
        "X-Quota-Limit": str(status.limit),
        "X-Quota-Used": str(status.used),
        "X-Quota-Remaining": str(status.remaining),
        "X-Quota-Reset": str(status.reset_seconds),
    }
    if status.notification:
        headers["X-Quota-Warning"] = status.notification
    return headers


def get_quota_snapshot(request: Request) -> dict[str, object]:
    """Return current rate-limit and quota status for the calling client without consuming."""
    rate_config = RateLimitConfig.from_env()
    quota_config = QuotaConfig.from_env()
    client_key = resolve_client_identity(request, trust_proxy=rate_config.trust_proxy) or "anonymous"
    quota_status = _default_quota_manager.inspect(client_key, quota_config)
    return {
        "client": client_key,
        "rate_limit": {
            "enabled": rate_config.enabled,
            "limit": rate_config.max_requests,
            "window_seconds": rate_config.window_seconds,
        },
        "quota": {
            "enabled": quota_config.enabled,
            "window_seconds": quota_config.window_seconds,
            "warning_threshold": quota_config.warning_threshold,
            **quota_status.to_dict(),
        },
    }


def enforce_rate_limit(request: Request, response: Response) -> None:
    """FastAPI dependency enforcing configurable rate limits and quotas on analysis endpoints."""
    config = RateLimitConfig.from_env()
    quota_config = QuotaConfig.from_env()
    if not config.enabled and not quota_config.enabled:
        return

    client_key = resolve_client_identity(request, trust_proxy=config.trust_proxy)
    if client_key is None:
        if config.unknown_client_policy == "allow":
            return
        if config.unknown_client_policy == "reject":
            raise HTTPException(
                status_code=429,
                detail="Client identity could not be determined; request rejected by rate-limit policy.",
                headers={"Retry-After": str(config.window_seconds)},
            )
        client_key = "anonymous"

    # Check quota first when enabled so clients receive quota notifications clearly.
    if quota_config.enabled:
        quota_status = _default_quota_manager.consume(client_key, quota_config)
        q_headers = _quota_headers(quota_status)
        if not quota_status.allowed:
            raise HTTPException(
                status_code=429,
                detail=quota_status.notification or "API quota exceeded.",
                headers={**q_headers, "Retry-After": str(quota_status.retry_after)},
            )
        for header_name, header_value in q_headers.items():
            response.headers[header_name] = header_value

    if not config.enabled:
        return

    decision = _default_limiter.check(client_key, config)
    rate_headers = {
        "X-RateLimit-Limit": str(decision.limit),
        "X-RateLimit-Remaining": str(decision.remaining),
        "X-RateLimit-Reset": str(decision.reset_seconds),
    }

    if not decision.allowed:
        raise HTTPException(
            status_code=429,
            detail=f"Rate limit exceeded. Retry after {decision.retry_after} seconds.",
            headers={**rate_headers, "Retry-After": str(decision.retry_after)},
        )

    for header_name, header_value in rate_headers.items():
        response.headers[header_name] = header_value
