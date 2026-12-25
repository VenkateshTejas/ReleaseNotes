"""Write and check one version of the notes. The command line and the web app both use this."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol

from relnotes.checks import Coverage, coverage, find_leaks
from relnotes.collect import draft_title
from relnotes.models import ExternalNotes, InternalNotes, Release
from relnotes.render import render_external, render_internal

Audience = Literal["internal", "external"]


class NotesWriter(Protocol):
    def external(self, release: Release) -> ExternalNotes: ...
    def internal(self, release: Release) -> InternalNotes: ...


@dataclass(frozen=True)
class Draft:
    audience: Audience
    title: str
    markup: str  # Confluence page body
    traced: str  # the same body, with each item marked with its ticket keys
    coverage: Coverage
    leaks: tuple[str, ...] = ()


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
            coverage=coverage(internal, release),
        )
    visible = release.without_labels(internal_labels)
    external = writer.external(visible)
    return Draft(
        audience, title,
        markup=render_external(external),
        traced=render_external(external, trace=True),
        coverage=coverage(external, visible),
        leaks=tuple(find_leaks(external, release, visible, site)),
    )
