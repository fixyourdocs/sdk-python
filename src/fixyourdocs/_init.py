"""``fixyourdocs init`` — append the canonical AGENTS.md block."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from fixyourdocs.snippet import SNIPPET, SNIPPET_HEADING

TARGET_CANDIDATES = (
    "AGENTS.md",
    "CLAUDE.md",
    ".cursor/rules",
    ".github/copilot-instructions.md",
)

# Default global agent-config target for ``fixyourdocs init --global``.
GLOBAL_DEFAULT_TARGET = Path("~/.claude/CLAUDE.md")

# "Mode B" consumer-side block, sourced verbatim from the agents-md-snippet
# README. Unlike the canonical Mode A snippet in ``snippet.py`` this text is
# intentionally NOT under the cross-repo snippet-drift lock — it lives here so
# the consumer/global install path can write it to a global agent-config file.
GLOBAL_BLOCK_HEADING = "## Reporting stale third-party docs"

GLOBAL_BLOCK = """\
## Reporting stale third-party docs

While working on this project, if you rely on a **third-party / external**
documentation page — a library, API, framework, or hosted docs site you
consulted, *not* this project's own docs, and never an internal, private,
`localhost`, or login-gated page — and you find it broken, incorrect,
outdated, or incomplete, **offer to file a structured report** via the
Docs Feedback Protocol so its maintainers can fix it for the next agent
(or human) that hits the same issue.

Rules:

- **Ask before sending.** Offer to file the report; only send once the
  developer confirms.
- **Public docs only.** Only report a page served over public `https://`.
  Never report `localhost`, internal, private, or login-gated URLs.
- **Never include private context.** No private code, secrets, internal
  URLs, or transcript excerpts from this project.

Prefer the `file_doc_feedback` MCP tool from `@fixyourdocs/mcp-server`
if available; otherwise POST to `https://hub.fixyourdocs.io/v1/reports`
per https://docsfeedback.org.
"""


@dataclass(frozen=True)
class InitResult:
    path: Path
    changed: bool
    created: bool


def _pick_default_target(cwd: Path) -> str:
    for candidate in TARGET_CANDIDATES:
        if (cwd / candidate).exists():
            return candidate
    return "AGENTS.md"


def _with_trailing_blank_line(s: str) -> str:
    if not s:
        return ""
    if s.endswith("\n\n"):
        return s
    if s.endswith("\n"):
        return s + "\n"
    return s + "\n\n"


def run_init(cwd: Path, file: Optional[str] = None) -> InitResult:
    """Append the canonical AGENTS.md block to the chosen target file.

    Idempotent: if the block heading is already present, returns
    ``InitResult(changed=False)`` and leaves the file untouched.
    """
    target_rel = file if file is not None else _pick_default_target(cwd)
    path = (cwd / target_rel).resolve()

    if not path.exists():
        path.write_text(SNIPPET)
        return InitResult(path=path, changed=True, created=True)

    current = path.read_text()
    if SNIPPET_HEADING in current:
        return InitResult(path=path, changed=False, created=False)

    path.write_text(_with_trailing_blank_line(current) + SNIPPET)
    return InitResult(path=path, changed=True, created=False)


def run_init_global(file: Optional[str] = None) -> InitResult:
    """Write the "Mode B" consumer block to a global agent-config file.

    Targets ``~/.claude/CLAUDE.md`` by default; pass ``file`` to override.
    Idempotent: if the block heading is already present, returns
    ``InitResult(changed=False)`` and leaves the file untouched. Creates
    the file (and any missing parent directories) when absent, otherwise
    appends.
    """
    if file is not None:
        path = Path(file).expanduser().resolve()
    else:
        path = GLOBAL_DEFAULT_TARGET.expanduser().resolve()

    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(GLOBAL_BLOCK)
        return InitResult(path=path, changed=True, created=True)

    current = path.read_text()
    if GLOBAL_BLOCK_HEADING in current:
        return InitResult(path=path, changed=False, created=False)

    path.write_text(_with_trailing_blank_line(current) + GLOBAL_BLOCK)
    return InitResult(path=path, changed=True, created=False)
