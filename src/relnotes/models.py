"""The data that moves through the tool: what is read, and what Claude writes."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Literal

from pydantic import BaseModel, Field


# --- Read from Jira and Confluence -----------------------------------------


@dataclass(frozen=True)
class Ticket:
    key: str
    summary: str
    type: str
    status: str
    done: bool
    url: str
    priority: str = ""
    labels: tuple[str, ...] = ()
    components: tuple[str, ...] = ()
    description: str = ""
    links: tuple[str, ...] = ()  # URLs found in the description
    parent: str = ""
    is_subtask: bool = False
    versions: tuple[str, ...] = ()
    inherited_labels: tuple[str, ...] = ()  # labels on the tickets above this one
    project: str = ""  # the project's name
    created: str = ""  # Jira's timestamps, in the time zone of the account
    changed: str = ""  # when it last moved between to do, in progress and done
    resolution: str = ""
    related: tuple[tuple[str, str], ...] = ()  # how it relates to another ticket, and that ticket's key

    def has_label(self, labels: frozenset[str]) -> bool:
        return not labels.isdisjoint(x.lower() for x in (*self.labels, *self.inherited_labels))


@dataclass(frozen=True)
class Comment:
    time: str
    text: str  # without the author's name, so reports describe events and not people


@dataclass(frozen=True)
class LeftOut:
    """A ticket that was found but isn't covered by the notes."""

    ticket: Ticket
    kind: Literal["unfinished", "other release", "not done"]
    reason: str


@dataclass(frozen=True)
class Page:
    id: str
    title: str
    url: str
    text: str
    linked_from: tuple[str, ...] = ()  # ticket keys; empty if only added by hand
    added_by_hand: bool = False


@dataclass(frozen=True)
class Release:
    product: str
    version: str
    tickets: tuple[Ticket, ...]
    pages: tuple[Page, ...] = ()
    left_out: tuple[LeftOut, ...] = ()
    warnings: tuple[str, ...] = ()

    def without_labels(self, hidden: frozenset[str]) -> Release:
        """Drop tickets with a hidden label on them or on a ticket above them, and pages that only
        those tickets link to."""
        tickets = tuple(t for t in self.tickets if not t.has_label(hidden))
        kept = {t.key for t in tickets}
        pages = tuple(
            replace(p, linked_from=tuple(k for k in p.linked_from if k in kept))
            for p in self.pages
            if p.added_by_hand or kept & set(p.linked_from)
        )
        left_out = tuple(x for x in self.left_out if not x.ticket.has_label(hidden))
        return replace(self, tickets=tickets, pages=pages, left_out=left_out)


# --- Written by Claude ------------------------------------------------------


class NoteItem(BaseModel):
    title: str = Field(description="Short name of the change, without a ticket key")
    description: str = Field(description="One to three plain-text sentences")
    tickets: list[str] = Field(description="Keys of the source tickets this item is based on")


class ExternalNotes(BaseModel):
    """Release notes for customers."""

    summary: str = Field(description="Two or three sentences on what this release brings")
    new_features: list[NoteItem]
    improvements: list[NoteItem]
    bug_fixes: list[NoteItem]
    known_issues: list[NoteItem]

    def sections(self) -> list[tuple[str, list[NoteItem]]]:
        return [
            ("New features", self.new_features),
            ("Improvements", self.improvements),
            ("Bug fixes", self.bug_fixes),
            ("Known issues", self.known_issues),
        ]


class InternalNotes(ExternalNotes):
    """Release notes for support, sales, product, engineering and QA."""

    technical_changes: list[NoteItem] = Field(
        description="Changes under the hood, such as migrations and refactoring"
    )
    support_notes: list[str] = Field(description="What support and sales should know or expect")
    deployment_notes: list[str] = Field(description="Steps, order, flags and rollback details")

    def sections(self) -> list[tuple[str, list[NoteItem]]]:
        *changes, known_issues = super().sections()
        return [*changes, ("Technical changes", self.technical_changes), known_issues]
