"""Check the written notes against their sources.

These checks are plain code, so they hold whatever the model does.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from relnotes.models import ExternalNotes, Release


@dataclass(frozen=True)
class Coverage:
    unknown: tuple[str, ...]  # cited in the notes but not in the release
    missing: tuple[str, ...]  # in the release but not in the notes
    unsourced: tuple[str, ...]  # titles of items that cite no ticket


def coverage(notes: ExternalNotes, release: Release) -> Coverage:
    items = [item for _, section in notes.sections() for item in section]
    cited = {key for item in items for key in item.tickets}
    known = {t.key for t in release.tickets}
    return Coverage(
        unknown=tuple(sorted(cited - known)),
        missing=tuple(t.key for t in release.tickets if t.key not in cited),
        unsourced=tuple(item.title for item in items if not item.tickets),
    )


def find_leaks(notes: ExternalNotes, full_release: Release, visible: Release, site: str) -> list[str]:
    """Reasons the external notes are not safe to send on. An empty list means none were found."""
    text = "\n".join(
        [notes.summary]
        + [f"{i.title}\n{i.description}" for _, section in notes.sections() for i in section]
    )
    problems = []
    every = (*full_release.tickets, *(x.ticket for x in full_release.left_out))

    # Match this Jira's own project prefixes, so terms like UTF-8 and SHA-256 are left alone.
    prefixes = {t.key.rsplit("-", 1)[0] for t in every}
    if prefixes:
        pattern = rf"\b(?:{'|'.join(map(re.escape, sorted(prefixes)))})-\d+\b"
        keys = sorted(set(re.findall(pattern, text, re.IGNORECASE)))
        if keys:
            problems.append(f"ticket keys in the text: {', '.join(keys)}")

    host = urlsplit(site).netloc
    if host.lower() in text.lower():
        problems.append(f"a link or reference to {host}")

    hidden = {t.key for t in full_release.tickets} - {t.key for t in visible.tickets}
    cited = {key for _, section in notes.sections() for i in section for key in i.tickets}
    if hidden & cited:
        problems.append(f"items based on internal tickets: {', '.join(sorted(hidden & cited))}")
    return problems
