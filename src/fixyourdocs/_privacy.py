"""Client-side privacy guard for ``doc_url`` (consumer-side mode).

A single entry point, :func:`assert_public_doc_url`, that refuses to let
the SDK report against anything other than a public ``https://`` doc
page. It runs *before* any network call, so a rejection means no GET and
no POST happen. The clients call it when ``enforce_privacy=True`` (the
default); passing ``enforce_privacy=False`` skips it entirely (the
escape hatch for first-party / self-hosted / internal use).
"""

from __future__ import annotations

import ipaddress
from urllib.parse import urlsplit

from fixyourdocs.errors import PrivacyError

# Host suffixes that always denote a non-public name.
_PRIVATE_SUFFIXES = (".localhost", ".local", ".internal")


def _host_from_doc_url(doc_url: str) -> str:
    """Return the lower-cased host of ``doc_url`` (IPv6 brackets stripped)."""
    host = urlsplit(doc_url).hostname  # already lower-cased, brackets stripped
    return host or ""


def _is_non_public_ip(host: str) -> bool:
    """Return ``True`` if ``host`` is an IP literal in a non-public range.

    Returns ``False`` when ``host`` is not an IP literal at all (callers
    fall back to hostname-based rules in that case).
    """
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        # IPv4-mapped IPv6 (e.g. ``::ffff:127.0.0.1``) parses fine above;
        # but normalise just in case a caller passed a mapped form that
        # ``ip_address`` exposes via ``.ipv4_mapped``.
        return False

    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped is not None:
        ip = mapped

    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_unspecified
    )


def assert_public_doc_url(doc_url: str) -> None:
    """Raise :class:`PrivacyError` unless ``doc_url`` is a public ``https`` page.

    Rejection rules (any one triggers a refusal):

    * scheme is not ``https``;
    * host is empty / missing;
    * host is ``localhost`` or ends with ``.localhost`` / ``.local`` /
      ``.internal``;
    * host is a bare single-label hostname (no dot) and not an IP literal;
    * host is an IP literal in a non-public range (loopback, private,
      link-local, reserved, unspecified, including IPv4-mapped-IPv6
      forms).
    """
    parts = urlsplit(doc_url)
    scheme = (parts.scheme or "").lower()
    if scheme != "https":
        raise PrivacyError(
            f"doc_url scheme {scheme or '(none)'!r} is not allowed; "
            "only public https:// doc pages may be reported "
            "(set enforce_privacy=False to override)"
        )

    host = _host_from_doc_url(doc_url)
    if not host:
        raise PrivacyError(
            f"doc_url {doc_url!r} has no host; only public https:// doc "
            "pages may be reported (set enforce_privacy=False to override)"
        )

    # IP literals: classify with the stdlib.
    try:
        ipaddress.ip_address(host)
        is_ip = True
    except ValueError:
        is_ip = False

    if is_ip:
        if _is_non_public_ip(host):
            raise PrivacyError(
                f"doc host {host} is a non-public IP address; only public "
                "https:// doc pages may be reported "
                "(set enforce_privacy=False to override)"
            )
        return

    if host == "localhost" or host.endswith(_PRIVATE_SUFFIXES):
        raise PrivacyError(
            f"doc host {host} is a local/internal name; only public "
            "https:// doc pages may be reported "
            "(set enforce_privacy=False to override)"
        )

    if "." not in host:
        raise PrivacyError(
            f"doc host {host} is a bare single-label hostname; only public "
            "https:// doc pages may be reported "
            "(set enforce_privacy=False to override)"
        )
