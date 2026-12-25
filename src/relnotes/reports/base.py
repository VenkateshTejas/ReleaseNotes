"""What the internal documents have in common."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator
from datetime import date, datetime
from typing import ClassVar

from pydantic import BaseModel, Field

from relnotes.models import LeftOut, NoteItem, Page, Ticket
from relnotes.render import bullets, paragraph

NOTICE = "<p><strong>For internal stakeholders only.</strong> Don't share this outside the company.</p>"


class Written(BaseModel):
    """What Claude writes for any of these documents."""

    summary: str = Field(description="Two to four sentences a busy reader could stop after")
    open_questions: list[str] = Field(
        description="What readers will want to know but the material doesn't say, as questions"
    )

    def sections(self) -> list[tuple[str, list[NoteItem]]]:
        """The parts made of items that name their source tickets."""
        raise NotImplementedError


class Report(ABC):
    """One document's source material."""

    schema: ClassVar[type[Written]]
    instructions: ClassVar[str]

    product: str
    tickets: tuple[Ticket, ...]
    pages: tuple[Page, ...]
    left_out: tuple[LeftOut, ...]
    warnings: tuple[str, ...]

    @property
    @abstractmethod
    def title(self) -> str:
        """The page title. It always ends with "(internal)"."""

    @property
    @abstractmethod
    def file_name(self) -> str: ...

    @property
    @abstractmethod
    def nothing_to_write(self) -> str:
        """Why there is nothing to write about, or an empty string."""

    @property
    def must_cover(self) -> tuple[Ticket, ...]:
        """Tickets the text has to deal with."""
        return self.tickets

    @abstractmethod
    def about(self, ticket: Ticket) -> str:
        """Why a ticket is included, for the list beside the text."""

    @abstractmethod
    def source(self) -> dict:
        """The material Claude sees. Everything the text may rely on is in here."""

    @abstractmethod
    def body(self, written: Written, *, trace: bool) -> Iterator[str]:
        """The page, after the notice and the summary."""

    def problems(self, written: Written) -> list[str]:
        """Things about the text that a person should check, beyond the checks every document gets."""
        return []

    def render(self, written: Written, *, trace: bool = False) -> str:
        parts = [NOTICE, paragraph(written.summary), *self.body(written, trace=trace)]
        parts += bullets("Open questions", written.open_questions)
        return "\n".join(parts)


def describe_ticket(ticket: Ticket, others: set[str]) -> dict:
    return {
        "key": ticket.key,
        "parent": ticket.parent if ticket.parent in others else None,
        "type": ticket.type,
        "summary": ticket.summary,
        "status": ticket.status,
        "priority": ticket.priority,
        "components": ticket.components,
        "labels": ticket.labels,
        "description": ticket.description,
    }


def describe_page(page: Page) -> dict:
    return {"title": page.title, "linked_from_tickets": page.linked_from, "text": page.text}


def long_date(day: date) -> str:
    return f"{day:%B} {day.day}, {day.year}"


def day_of(timestamp: str) -> date | None:
    """The day in one of Jira's timestamps."""
    try:
        return date.fromisoformat(timestamp[:10])
    except ValueError:
        return None


def long_time(timestamp: str) -> str:
    try:
        moment = datetime.fromisoformat(timestamp[:19])
    except ValueError:
        return ""
    return f"{long_date(moment.date())}, {moment:%H:%M}"
