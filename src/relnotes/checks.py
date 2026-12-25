"""Check the written notes against their sources.

These checks are plain code, so they hold whatever the model does.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from urllib.parse import urlsplit

from pydantic import BaseModel

from relnotes.models import ExternalNotes, NoteItem, Release, Ticket


@dataclass(frozen=True)
class Coverage:
    unknown: tuple[str, ...]  # cited in the text but not among the tickets read
    missing: tuple[str, ...]  # should be in the text but isn't
    unsourced: tuple[str, ...]  # titles of items that cite no ticket


def coverage(
    sections: Iterable[tuple[str, Sequence[NoteItem]]],
    tickets: Sequence[Ticket],
    must_cover: Sequence[Ticket] | None = None,
) -> Coverage:
    items = [item for _, section in sections for item in section]
    cited = {key for item in items for key in item.tickets}
    known = {t.key for t in tickets}
    expected = tickets if must_cover is None else must_cover
    return Coverage(
        unknown=tuple(sorted(cited - known)),
        missing=tuple(t.key for t in expected if t.key not in cited),
        unsourced=tuple(item.title for item in items if not item.tickets),
    )


def new_numbers(written: BaseModel, source: str) -> list[str]:
    """Numbers in the text that aren't anywhere in the material it was written from."""
    known = {_plain(n) for n in NUMBER.findall(source)}
    text = "\n".join(_strings(written.model_dump()))
    return list(dict.fromkeys(n for n in NUMBER.findall(text) if _plain(n) not in known))


NUMBER = re.compile(r"\d+(?:\.\d+)?[kK]\b|\d+(?:[.,]\d+)*")


def _plain(number: str) -> str:
    """Write 1,340 and 1340 the same way, 50k and 50,000, and 09 and 9."""
    if number[-1] in "kK":
        return f"{float(number[:-1]) * 1000:.0f}"
    return re.sub(r",(?=\d{3}\b)", "", number).lstrip("0") or "0"


def _strings(value: object) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for name, inner in value.items():
            if name != "tickets":
                yield from _strings(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from _strings(inner)


def times_in(text: str) -> set[tuple[int, int]]:
    """Clock times, so that 2:05 pm and 14:05 count as the same."""
    found = set()
    for hour, minute, half in re.findall(r"(?<![\d:])(\d{1,2}):(\d{2})(?!\d)(?:\s*([ap])\.?m\b)?", text, re.IGNORECASE):
        h = int(hour)
        if half:
            h = h % 12 + (12 if half.lower() == "p" else 0)
        found.add((h, int(minute)))
    return found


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
