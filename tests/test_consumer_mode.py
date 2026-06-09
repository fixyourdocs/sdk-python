"""Consumer-side mode: privacy guard, transcript stripping, opt-out discovery.

These cover the sync ``Client`` and the async ``AsyncClient`` (where the
existing suite covers both). The transport is an ``httpx.MockTransport``
that records every request and raises if the report POST is reached when
it should not be — so a guard or opt-out refusal that still hit the
network would fail the test.
"""

from __future__ import annotations

import json
from typing import Any, Optional

import httpx
import pytest

from fixyourdocs import AsyncClient, Client, OptedOutError, PrivacyError, Report

API_URL = "https://hub.example.test"
WELL_KNOWN_PATH = "/.well-known/docs-feedback.json"


def _report(doc_url: str, *, transcript: Optional[str] = None) -> Report:
    return Report.create(
        doc_url=doc_url,
        summary="The page does not document the API_KEY env var.",
        kind="missing",
        agent_name="claude-code",
        task_summary="Wiring up auth from the quickstart.",
        transcript_excerpt=transcript,
    )


def _ack() -> httpx.Response:
    return httpx.Response(
        201,
        json={
            "id": "rep_consumer_01",
            "received_at": "2026-06-09T00:00:00Z",
            "protocol_version": "0",
            "server_capabilities": [],
        },
    )


class _Recorder:
    """A MockTransport handler that records requests and serves responses.

    ``well_known`` maps a host -> the response to return for its discovery
    GET. Any POST to ``/v1/reports`` returns an ack (and is recorded). A
    GET for an unconfigured well-known returns 404.
    """

    def __init__(self, well_known: Optional[dict[str, httpx.Response]] = None) -> None:
        self.requests: list[httpx.Request] = []
        self._well_known = well_known or {}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.url.path == WELL_KNOWN_PATH and request.method == "GET":
            resp = self._well_known.get(request.url.host)
            if resp is not None:
                return resp
            return httpx.Response(404)
        if request.url.path.endswith("/v1/reports"):
            return _ack()
        raise AssertionError(f"unexpected request: {request.method} {request.url}")

    @property
    def posts(self) -> list[httpx.Request]:
        return [r for r in self.requests if r.url.path.endswith("/v1/reports")]

    @property
    def gets(self) -> list[httpx.Request]:
        return [r for r in self.requests if r.method == "GET"]


# --------------------------------------------------------------------------
# Privacy guard
# --------------------------------------------------------------------------

REFUSED_URLS = [
    "https://localhost/docs",
    "https://127.0.0.1/docs",
    "https://10.0.0.1/docs",
    "https://[::1]/docs",
    "http://docs.example.com/page",  # non-https
    "https://intranet/docs",  # bare single-label
    "https://service.internal/docs",
    "https://printer.local/docs",
    "https://192.168.1.1/docs",
    "https://169.254.1.1/docs",
]


@pytest.mark.parametrize("doc_url", REFUSED_URLS)
def test_privacy_guard_refuses_non_public(doc_url: str) -> None:
    rec = _Recorder()
    transport = httpx.MockTransport(rec)
    with Client(API_URL, transport=transport) as client:
        with pytest.raises(PrivacyError):
            client.send(_report(doc_url))
    assert rec.requests == []  # no network call at all


def test_privacy_guard_allows_public_https() -> None:
    rec = _Recorder()
    transport = httpx.MockTransport(rec)
    with Client(API_URL, transport=transport) as client:
        result = client.send(_report("https://docs.example.com/guide"))
    assert result.id == "rep_consumer_01"
    assert len(rec.posts) == 1


def test_privacy_guard_disabled_allows_localhost() -> None:
    rec = _Recorder()
    transport = httpx.MockTransport(rec)
    with Client(
        API_URL, transport=transport, enforce_privacy=False, discover_opt_out=False
    ) as client:
        result = client.send(_report("http://localhost:8000/docs"))
    assert result.id == "rep_consumer_01"
    assert len(rec.posts) == 1


@pytest.mark.parametrize("doc_url", ["https://localhost/docs", "http://docs.example.com/x"])
async def test_async_privacy_guard_refuses(doc_url: str) -> None:
    rec = _Recorder()
    transport = httpx.MockTransport(rec)
    async with AsyncClient(API_URL, transport=transport) as client:
        with pytest.raises(PrivacyError):
            await client.send(_report(doc_url))
    assert rec.requests == []


# --------------------------------------------------------------------------
# Transcript stripping
# --------------------------------------------------------------------------


def _sent_body(rec: _Recorder) -> dict[str, Any]:
    return json.loads(rec.posts[-1].content)


def test_transcript_stripped_by_default() -> None:
    rec = _Recorder()
    transport = httpx.MockTransport(rec)
    report = _report("https://docs.example.com/guide", transcript="secret transcript")
    with Client(API_URL, transport=transport) as client:
        client.send(report)
    body = _sent_body(rec)
    # task_context still present (has task_summary) but transcript gone.
    assert "transcript_excerpt" not in body.get("task_context", {})
    assert body["task_context"]["task_summary"]
    # the caller's Report object is not mutated.
    assert report.task_context is not None
    assert report.task_context.transcript_excerpt == "secret transcript"


def test_transcript_included_when_opted_in() -> None:
    rec = _Recorder()
    transport = httpx.MockTransport(rec)
    report = _report("https://docs.example.com/guide", transcript="keep me")
    with Client(API_URL, transport=transport, include_transcript=True) as client:
        client.send(report)
    body = _sent_body(rec)
    assert body["task_context"]["transcript_excerpt"] == "keep me"


def test_task_context_dropped_when_only_transcript() -> None:
    rec = _Recorder()
    transport = httpx.MockTransport(rec)
    report = Report.create(
        doc_url="https://docs.example.com/guide",
        summary="missing env var docs",
        kind="missing",
        agent_name="claude-code",
        transcript_excerpt="only this",
    )
    with Client(API_URL, transport=transport) as client:
        client.send(report)
    body = _sent_body(rec)
    assert "task_context" not in body


# --------------------------------------------------------------------------
# Opt-out discovery
# --------------------------------------------------------------------------


def _opt_out_response(since: Optional[str] = None) -> httpx.Response:
    payload: dict[str, Any] = {"opt_in": False}
    if since is not None:
        payload["since"] = since
    return httpx.Response(200, json=payload)


def test_discovery_opt_out_refuses_post() -> None:
    rec = _Recorder(
        {"docs.example.com": _opt_out_response(since="2026-01-01T00:00:00Z")}
    )
    transport = httpx.MockTransport(rec)
    with Client(API_URL, transport=transport) as client:
        with pytest.raises(OptedOutError) as exc_info:
            client.send(_report("https://docs.example.com/guide"))
    assert exc_info.value.since == "2026-01-01T00:00:00Z"
    assert "docs.example.com" in str(exc_info.value)
    assert rec.posts == []  # never posted
    assert len(rec.gets) == 1  # only the discovery GET


def test_discovery_opt_in_allows_post() -> None:
    rec = _Recorder(
        {"docs.example.com": httpx.Response(200, json={"opt_in": True})}
    )
    transport = httpx.MockTransport(rec)
    with Client(API_URL, transport=transport) as client:
        result = client.send(_report("https://docs.example.com/guide"))
    assert result.id == "rep_consumer_01"
    assert len(rec.posts) == 1


def test_discovery_absent_404_allows_post() -> None:
    rec = _Recorder()  # no well-known configured -> 404
    transport = httpx.MockTransport(rec)
    with Client(API_URL, transport=transport) as client:
        result = client.send(_report("https://docs.example.com/guide"))
    assert result.id == "rep_consumer_01"
    assert len(rec.posts) == 1


def test_discovery_cache_avoids_refetch() -> None:
    rec = _Recorder(
        {"docs.example.com": _opt_out_response(since="2026-01-01T00:00:00Z")}
    )
    transport = httpx.MockTransport(rec)
    with Client(API_URL, transport=transport) as client:
        with pytest.raises(OptedOutError):
            client.send(_report("https://docs.example.com/guide"))
        with pytest.raises(OptedOutError):
            client.send(_report("https://docs.example.com/other"))
    # Only one discovery GET despite two sends to the same host.
    assert len(rec.gets) == 1
    assert rec.posts == []


def test_discovery_disabled_skips_fetch() -> None:
    rec = _Recorder(
        {"docs.example.com": _opt_out_response()}
    )
    transport = httpx.MockTransport(rec)
    with Client(API_URL, transport=transport, discover_opt_out=False) as client:
        result = client.send(_report("https://docs.example.com/guide"))
    assert result.id == "rep_consumer_01"
    assert rec.gets == []  # no discovery GET
    assert len(rec.posts) == 1


async def test_async_discovery_opt_out_refuses() -> None:
    rec = _Recorder({"docs.example.com": _opt_out_response()})
    transport = httpx.MockTransport(rec)
    async with AsyncClient(API_URL, transport=transport) as client:
        with pytest.raises(OptedOutError):
            await client.send(_report("https://docs.example.com/guide"))
    assert rec.posts == []
    assert len(rec.gets) == 1


async def test_async_discovery_opt_in_allows() -> None:
    rec = _Recorder({"docs.example.com": httpx.Response(200, json={"opt_in": True})})
    transport = httpx.MockTransport(rec)
    async with AsyncClient(API_URL, transport=transport) as client:
        result = await client.send(_report("https://docs.example.com/guide"))
    assert result.id == "rep_consumer_01"
    assert len(rec.posts) == 1
