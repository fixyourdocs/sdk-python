"""Sync and async HTTP clients for the Docs Feedback Protocol v0."""

from __future__ import annotations

from types import TracebackType
from typing import Any, Optional, Union

import httpx

from fixyourdocs._discovery import (
    DISCOVERY_TIMEOUT_SECONDS,
    FetchOutcome,
    OptOutCache,
    check_cache,
    decide,
    host_from_doc_url,
    well_known_url,
)
from fixyourdocs._http import (
    REPORTS_PATH,
    _build_headers,
    is_retryable_status,
    parse_response,
)
from fixyourdocs._privacy import assert_public_doc_url
from fixyourdocs._results import SendResult
from fixyourdocs.models import Report


def _serialize(report: Report, *, include_transcript: bool) -> dict[str, Any]:
    """Pydantic-dump a report into the wire-format JSON object.

    When ``include_transcript`` is ``False`` (the default for both
    clients), ``task_context.transcript_excerpt`` is omitted from the
    wire body; if that leaves ``task_context`` with no populated field it
    is dropped entirely. The caller's :class:`Report` is never mutated.
    """
    body = report.model_dump(mode="json", exclude_none=True, by_alias=True)
    if not include_transcript:
        task_context = body.get("task_context")
        if isinstance(task_context, dict):
            task_context.pop("transcript_excerpt", None)
            if not task_context:
                body.pop("task_context", None)
    return body


def _reports_url(api_url: str) -> str:
    return f"{api_url.rstrip('/')}{REPORTS_PATH}"


class Client:
    """Synchronous client for ``POST /v1/reports``."""

    def __init__(
        self,
        api_url: str,
        *,
        token: Optional[str] = None,
        timeout: float = 10.0,
        transport: Optional[httpx.BaseTransport] = None,
        enforce_privacy: bool = True,
        include_transcript: bool = False,
        discover_opt_out: bool = True,
    ) -> None:
        self._api_url = api_url
        self._token = token
        self._timeout = timeout
        self._enforce_privacy = enforce_privacy
        self._include_transcript = include_transcript
        self._discover_opt_out = discover_opt_out
        self._opt_out_cache = OptOutCache()
        self._http = httpx.Client(timeout=timeout, transport=transport)

    def __enter__(self) -> Client:
        return self

    def __exit__(
        self,
        exc_type: Optional[type[BaseException]],
        exc: Optional[BaseException],
        tb: Optional[TracebackType],
    ) -> None:
        self.close()

    def close(self) -> None:
        self._http.close()

    def _discover(self, doc_url: str) -> None:
        """Raise ``OptedOutError`` if the doc host has opted out."""
        host = host_from_doc_url(doc_url)
        if not host:
            return
        if check_cache(self._opt_out_cache, host) is not None:
            return  # cache hit, proceed

        try:
            response = self._http.get(
                well_known_url(host),
                follow_redirects=True,
                timeout=DISCOVERY_TIMEOUT_SECONDS,
            )
        except httpx.HTTPError:
            decide(self._opt_out_cache, host, FetchOutcome(network_error=True))
            return

        outcome = _outcome_from_response(response)
        decide(self._opt_out_cache, host, outcome)

    def send(
        self,
        report: Report,
        *,
        idempotency_key: Optional[str] = None,
    ) -> SendResult:
        """Submit ``report``. Returns :class:`SendResult` on 200/201; raises on errors."""
        if self._enforce_privacy:
            assert_public_doc_url(report.doc_url)
        if self._discover_opt_out:
            self._discover(report.doc_url)

        url = _reports_url(self._api_url)
        body = _serialize(report, include_transcript=self._include_transcript)
        headers = _build_headers(self._token, idempotency_key)

        response = self._http.post(url, json=body, headers=headers)
        if is_retryable_status(response.status_code):
            response = self._http.post(url, json=body, headers=headers)
        return parse_response(response)


class AsyncClient:
    """Asynchronous client for ``POST /v1/reports``."""

    def __init__(
        self,
        api_url: str,
        *,
        token: Optional[str] = None,
        timeout: float = 10.0,
        transport: Optional[Union[httpx.AsyncBaseTransport, httpx.BaseTransport]] = None,
        enforce_privacy: bool = True,
        include_transcript: bool = False,
        discover_opt_out: bool = True,
    ) -> None:
        self._api_url = api_url
        self._token = token
        self._timeout = timeout
        self._enforce_privacy = enforce_privacy
        self._include_transcript = include_transcript
        self._discover_opt_out = discover_opt_out
        self._opt_out_cache = OptOutCache()
        # ``httpx.MockTransport`` satisfies both sync and async transport
        # protocols, which makes it convenient for tests; we just accept
        # either here and pass it through.
        self._http = httpx.AsyncClient(
            timeout=timeout,
            transport=transport,  # type: ignore[arg-type]
        )

    async def __aenter__(self) -> AsyncClient:
        return self

    async def __aexit__(
        self,
        exc_type: Optional[type[BaseException]],
        exc: Optional[BaseException],
        tb: Optional[TracebackType],
    ) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _discover(self, doc_url: str) -> None:
        """Raise ``OptedOutError`` if the doc host has opted out."""
        host = host_from_doc_url(doc_url)
        if not host:
            return
        if check_cache(self._opt_out_cache, host) is not None:
            return  # cache hit, proceed

        try:
            response = await self._http.get(
                well_known_url(host),
                follow_redirects=True,
                timeout=DISCOVERY_TIMEOUT_SECONDS,
            )
        except httpx.HTTPError:
            decide(self._opt_out_cache, host, FetchOutcome(network_error=True))
            return

        outcome = _outcome_from_response(response)
        decide(self._opt_out_cache, host, outcome)

    async def send(
        self,
        report: Report,
        *,
        idempotency_key: Optional[str] = None,
    ) -> SendResult:
        """Submit ``report``. Returns :class:`SendResult` on 200/201; raises on errors."""
        if self._enforce_privacy:
            assert_public_doc_url(report.doc_url)
        if self._discover_opt_out:
            await self._discover(report.doc_url)

        url = _reports_url(self._api_url)
        body = _serialize(report, include_transcript=self._include_transcript)
        headers = _build_headers(self._token, idempotency_key)

        response = await self._http.post(url, json=body, headers=headers)
        if is_retryable_status(response.status_code):
            response = await self._http.post(url, json=body, headers=headers)
        return parse_response(response)


def _outcome_from_response(response: httpx.Response) -> FetchOutcome:
    """Translate a discovery GET response into a :class:`FetchOutcome`."""
    data: Any = None
    json_ok = False
    if response.status_code == 200:
        try:
            data = response.json()
            json_ok = True
        except ValueError:
            json_ok = False
    return FetchOutcome(status=response.status_code, data=data, json_ok=json_ok)
