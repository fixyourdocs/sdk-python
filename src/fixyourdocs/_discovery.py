"""``.well-known`` opt-out discovery (consumer-side mode).

Before posting a report, the SDK can check whether the doc host has
opted out of receiving feedback by publishing
``/.well-known/docs-feedback.json`` with ``opt_in: false`` (see §5 of the
protocol spec). This module holds the host-parsing, in-memory per-host
cache, and the decision logic that is shared between the sync and async
clients; only the actual HTTP GET differs (sync vs. ``await``), so each
client passes its already-fetched outcome into :func:`decide`.

v0 scope: opt-out check + default-hub fallback only. A custom
``endpoint`` advertised by an ``opt_in: true`` well-known is intentionally
NOT honoured yet.
# TODO(v0.x): honour custom endpoint from well-known
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Optional
from urllib.parse import urlsplit

from fixyourdocs.errors import OptedOutError

# 24h per-host cache TTL.
CACHE_TTL_SECONDS = 24 * 60 * 60

WELL_KNOWN_PATH = "/.well-known/docs-feedback.json"
# Short timeout for the discovery probe; it must not stall a report.
DISCOVERY_TIMEOUT_SECONDS = 3.0


def host_from_doc_url(doc_url: str) -> str:
    """Return the lower-cased host of ``doc_url`` (IPv6 brackets stripped)."""
    return urlsplit(doc_url).hostname or ""


def well_known_url(host: str) -> str:
    return f"https://{host}{WELL_KNOWN_PATH}"


@dataclass
class _CacheEntry:
    opt_in: bool
    since: Optional[str]
    stored_at: float


class OptOutCache:
    """In-memory per-host opt-out cache with a 24h TTL."""

    def __init__(self) -> None:
        self._entries: dict[str, _CacheEntry] = {}

    def get(self, host: str) -> Optional[_CacheEntry]:
        entry = self._entries.get(host)
        if entry is None:
            return None
        if time.monotonic() - entry.stored_at >= CACHE_TTL_SECONDS:
            del self._entries[host]
            return None
        return entry

    def store(self, host: str, *, opt_in: bool, since: Optional[str] = None) -> None:
        self._entries[host] = _CacheEntry(
            opt_in=opt_in, since=since, stored_at=time.monotonic()
        )


@dataclass
class FetchOutcome:
    """Result of the discovery GET (or the lack of one).

    ``status``/``data`` describe an HTTP response that was received;
    ``network_error`` is ``True`` when the GET could not complete (timeout
    / connection error) — that case is treated as "absent" but is NOT
    cached, per spec §5.2 step 5.
    """

    status: Optional[int] = None
    data: Optional[Any] = None
    json_ok: bool = False
    network_error: bool = False


def _opted_out_error(host: str, since: Optional[str]) -> OptedOutError:
    return OptedOutError(
        f"doc host {host} has opted out "
        f"({WELL_KNOWN_PATH} opt_in:false)",
        since=since,
    )


def check_cache(cache: OptOutCache, host: str) -> Optional[bool]:
    """Inspect the cache for ``host``.

    Returns ``True`` if a cached entry says proceed, ``None`` on a miss
    (caller must fetch). Raises :class:`OptedOutError` on a cached
    opt-out.
    """
    entry = cache.get(host)
    if entry is None:
        return None
    if entry.opt_in is False:
        raise _opted_out_error(host, entry.since)
    return True


def decide(cache: OptOutCache, host: str, outcome: FetchOutcome) -> None:
    """Apply a freshly-fetched ``outcome`` to the cache and decision.

    Caches the result (except on a network error) and raises
    :class:`OptedOutError` when the host has opted out. Returns ``None``
    to mean "proceed to POST".
    """
    if outcome.network_error:
        # Treat as absent, but do NOT cache (spec §5.2 step 5).
        return

    if outcome.status == 200 and outcome.json_ok and isinstance(outcome.data, dict):
        opt_in = outcome.data.get("opt_in")
        if opt_in is False:
            since = outcome.data.get("since")
            since_str = since if isinstance(since, str) else None
            cache.store(host, opt_in=False, since=since_str)
            raise _opted_out_error(host, since_str)
        # Valid JSON, not an explicit opt-out -> treat as opted in.
        cache.store(host, opt_in=True)
        return

    # 404 / non-2xx / invalid JSON -> absent, cache as opt_in true.
    cache.store(host, opt_in=True)
