"""Write and check one document. The command line and the web app both use this."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Literal, Protocol

from relnotes.checks import Coverage, coverage, find_leaks, new_numbers
from relnotes.collect import draft_title
from relnotes.models import ExternalNotes, InternalNotes, Release
from relnotes.render import render_external, render_internal
from relnotes.reports import Report, Written

Audience = Literal["internal", "external"]


class NotesWriter(Protocol):
    def external(self, release: Release) -> ExternalNotes: ...
    def internal(self, release: Release) -> InternalNotes: ...
    def report(self, report: Report) -> Written: ...


@dataclass(frozen=True)
class Draft:
    audience: Audience
    title: str
    markup: str  # Confluence page body
    traced: str  # the same body, with each item marked with its ticket keys
    coverage: Coverage
    leaks: tuple[str, ...] = ()
    problems: tuple[str, ...] = ()  # for a person to check, but no reason to hold the draft back


def write_draft(
    writer: NotesWriter,
    release: Release,
    audience: Audience,
    *,
    internal_labels: frozenset[str],
    site: str,
) -> Draft:
    title = draft_title(release.product, release.version, audience)
    if audience == "internal":
        internal = writer.internal(release)
        return Draft(
            audience, title,
            markup=render_internal(internal, release),
            traced=render_internal(internal, release, trace=True),
            coverage=coverage(internal.sections(), release.tickets),
        )
    visible = release.without_labels(internal_labels)
    external = writer.external(visible)
    return Draft(
        audience, title,
        markup=render_external(external),
        traced=render_external(external, trace=True),
        coverage=coverage(external.sections(), visible.tickets),
        leaks=tuple(find_leaks(external, release, visible, site)),
    )


def write_report(writer: NotesWriter, report: Report) -> Draft:
    """Write one of the internal documents. There is no customer version of these."""
    written = writer.report(report)
    problems = report.problems(written)
    if numbers := new_numbers(written, json.dumps(report.source(), ensure_ascii=False)):
        problems.append(f"Numbers that aren't in the tickets or pages: {', '.join(numbers)}.")
    return Draft(
        "internal", report.title,
        markup=report.render(written),
        traced=report.render(written, trace=True),
        coverage=coverage(written.sections(), report.tickets, report.must_cover),
        problems=tuple(problems),
    )
