# Changelog

## v0.3.1 — 2026-06-21

Vendored snippet refresh — no code or API change. Re-vendors the
canonical `## Documentation feedback` block from `agents-md-snippet` to
the new ask-first wording: an agent now **offers** to file a report,
**shows the developer the report it would send**, and POSTs **only after
they confirm** — instead of filing it automatically. Brings the
first-party (Mode A) block in line with the consumer-side (Mode B)
consent posture already shipped in v0.3.0. `init` writes the updated
block; the client `send()` path, privacy guard, and opt-out discovery
are unchanged.

## v0.3.0 — 2026-06-09

Consumer-side ("report anywhere") mode. New `Client` / `AsyncClient`
constructor options, all safe-by-default:

- **Client-side privacy guard** (`enforce_privacy=True`, default). Before
  any network call, `send()` validates `doc_url` and raises the new
  `PrivacyError` (no GET, no POST) when the URL is not a public
  `https://` doc page — rejecting non-`https` schemes, missing hosts,
  `localhost` / `.localhost` / `.local` / `.internal`, bare single-label
  hostnames, and IP literals in loopback / private / link-local /
  reserved ranges (including IPv4-mapped-IPv6 forms). Pass
  `enforce_privacy=False` to opt out for first-party / self-hosted use.
- **Transcript stripping** (`include_transcript=False`, default). The
  serialized body omits `task_context.transcript_excerpt`; if that leaves
  `task_context` empty it is dropped. Set `include_transcript=True` to
  send it. The caller's `Report` is never mutated.
- **`.well-known` opt-out discovery** (`discover_opt_out=True`, default).
  Before posting, `send()` checks
  `https://<host>/.well-known/docs-feedback.json` and raises
  `OptedOutError` when the host has opted out (`opt_in: false`). Results
  are cached per host with a 24h TTL (network errors are not cached);
  404 / non-2xx / invalid JSON is treated as opted-in. v0 honours the
  opt-out flag only — a custom endpoint advertised by the well-known is
  not yet followed.
- **`fixyourdocs init --global`** writes the consumer-side "report stale
  third-party docs" block to a global agent-config file (default
  `~/.claude/CLAUDE.md`, override with `--file`). Idempotent.

## v0.2.1 — 2026-06-03

- Publish the dropped `View:` CLI line: `fixyourdocs report` no longer
  prints a `View: https://hub.fixyourdocs.io/r/<id>` link (that route
  404s; the code change merged in 0.2.0 but was never released). The Hub
  also retired the public `GET /v1/reports/{id}` read endpoint — the SDK
  is POST-only (`Client.send()`), so this is a release-only change with
  no client API difference.

## v0.2.0 — 2026-05-26

- Add `fixyourdocs init` CLI (appends canonical snippet from `agents-md-snippet` to `AGENTS.md` / `CLAUDE.md` / `.cursor/rules` / `.github/copilot-instructions.md`; idempotent).
- Add `fixyourdocs report` CLI (sends a Docs Feedback Protocol v0 report; supports `--json`, exit codes 0/1/2).
- Embed canonical snippet from `agents-md-snippet`; CI fails on drift.

## v0.1.0 — initial release

- Typed client for Docs Feedback Protocol v0.
