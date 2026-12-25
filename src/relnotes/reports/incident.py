"""Incident report: what happened, why, what fixed it and what is left to do."""

from __future__ import annotations

import json
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from html import escape

from pydantic import BaseModel, Field

from relnotes.atlassian import Atlassian
from relnotes.checks import times_in
from relnotes.collect import collect_pages, read_visible
from relnotes.models import Comment, LeftOut, NoteItem, Page, Ticket
from relnotes.render import bullets, link, paragraph, section, source_pages, table, ticket_links
from relnotes.reports.base import Report, Written, describe_page, describe_ticket, long_time

TITLE_LIMIT = 255  # Confluence's


class Moment(BaseModel):
    time: str = Field(description="Date and time as the material gives them, for example December 9, 09:05")
    event: str = Field(description="One sentence")


class IncidentText(Written):
    impact: list[str] = Field(description="Who was affected, how, for how long, and who wasn't")
    timeline: list[Moment] = Field(description="Oldest first")
    cause: str = Field(description="The root cause in plain words. Empty if the material doesn't give it")
    contributing: list[str] = Field(description="What let it happen, or made it last longer")
    fix: list[NoteItem] = Field(description="What ended the incident")
    went_well: list[str]
    to_improve: list[str]
    follow_up: list[NoteItem] = Field(description="Work that stops it from happening again")

    def sections(self) -> list[tuple[str, list[NoteItem]]]:
        return [("What fixed it", self.fix), ("Follow-up work", self.follow_up)]


@dataclass(frozen=True)
class Incident(Report):
    product: str
    tickets: tuple[Ticket, ...]  # the incident comes first
    comments: dict[str, tuple[Comment, ...]] = field(default_factory=dict)
    pages: tuple[Page, ...] = ()
    left_out: tuple[LeftOut, ...] = ()
    warnings: tuple[str, ...] = ()
    named: frozenset[str] = frozenset()  # tickets added by hand

    schema = IncidentText
    instructions = """
This document is an incident report. The first ticket is the incident. The others are linked to it, \
are part of it, or were added by hand. Comments are in the order they were written.

- Write without blame. Describe what systems and processes did, not what a person did wrong.
- In timeline, give each event the time the material gives for it. A comment's own text is more exact \
than the time it was posted. Don't work out or round times. Leave out an event that has no time.
- Keep the cause apart from what made it worse or slower to fix.
- follow_up covers every ticket about preventing this from happening again, whatever its status. The \
page shows each ticket's status, so don't repeat it. Work that the material asks for but that has no \
ticket goes in open_questions, as a question about who will do it.
- went_well and to_improve only hold what the material says or directly shows. Either can be empty."""

    @classmethod
    def collect(
        cls, client: Atlassian, key: str, *, extra_tickets: Sequence[str] = (), extra_pages: Sequence[str] = ()
    ) -> Incident:
        main = client.tickets_by_key([key])[0]
        named = [k for k in dict.fromkeys(extra_tickets) if k != key]
        found = {main.key: main}
        found |= {t.key: t for t in client.tickets_by_key(named)}
        found |= {t.key: t for t in client.children([key]) if t.key not in found}
        warnings = []
        if linked := [k for k in dict.fromkeys(k for _, k in main.related) if k not in found]:
            visible = read_visible(client, linked)
            found |= {t.key: t for t in visible}
            for missing in sorted(set(linked) - {t.key for t in visible}):
                warnings.append(f"Couldn't read {missing}, which is linked to {key}")

        # The discussion is on the incident and its parts. A linked ticket's comments are about other work.
        comments, skipped = {}, 0
        for ticket in found.values():
            if ticket.key == key or ticket.key in named or ticket.parent == key:
                comments[ticket.key], restricted = client.comments(ticket.key)
                skipped += restricted
        if skipped:
            warnings.append(
                f"Skipped {skipped} comment{'' if skipped == 1 else 's'} that only a group or role can see"
            )
        return cls(
            product=main.project,
            tickets=tuple(found.values()),
            comments={k: tuple(v) for k, v in comments.items() if v},
            pages=tuple(collect_pages(client, list(found.values()), extra_pages, warnings)),
            warnings=tuple(warnings),
            named=frozenset(named),
        )

    @property
    def incident(self) -> Ticket:
        return self.tickets[0]

    @property
    def must_cover(self) -> tuple[Ticket, ...]:
        return self.tickets[1:]

    @property
    def title(self) -> str:
        start, end = f"Incident report {self.incident.key}: ", " (internal)"
        room = TITLE_LIMIT - len(start) - len(end)
        summary = self.incident.summary
        return start + (summary if len(summary) <= room else summary[: room - 1].rstrip() + "…") + end

    @property
    def file_name(self) -> str:
        return f"{self.incident.key}-incident"

    @property
    def nothing_to_write(self) -> str:
        return ""

    def about(self, ticket: Ticket) -> str:
        if ticket == self.incident:
            n = len(self.comments.get(ticket.key, ()))
            return f"The incident, with {n} comment{'' if n == 1 else 's'}" if n else "The incident"
        if ticket.key in self.named:
            return "Added by you"
        if ticket.parent == self.incident.key:
            return f"Part of {self.incident.key}"
        relation = next((r for r, k in self.incident.related if k == ticket.key), "relates to")
        return f"{self.incident.key} {relation} this"

    def source(self) -> dict:
        keys = {t.key for t in self.tickets}
        return {
            "product": self.product,
            "tickets": [
                describe_ticket(t, keys)
                | {"how_it_belongs": self.about(t), "created": t.created, "comments": [
                    {"posted": c.time, "text": c.text} for c in self.comments.get(t.key, ())
                ]}
                for t in self.tickets
            ],
            "pages": [describe_page(p) for p in self.pages],
        }

    def problems(self, written: IncidentText) -> list[str]:
        known = times_in(json.dumps(self.source(), ensure_ascii=False))
        wrong = [m.time for m in written.timeline if not times_in(m.time) <= known]
        problems = []
        if wrong:
            problems.append(f"Times that aren't in the tickets or pages: {', '.join(wrong)}.")
        if not written.cause.strip():
            problems.append("The tickets and pages don't give a cause.")
        return problems

    def body(self, written: IncidentText, *, trace: bool) -> Iterator[str]:
        t = self.incident
        yield table([
            ("Incident", f"{link(t.url, t.key)}: {escape(t.summary)}"),
            ("Product", escape(self.product)),
            ("Priority", escape(t.priority or "Not set")),
            ("Status", escape(t.status)),
            ("Reported", long_time(t.created) or "Not known"),
        ])
        yield from bullets("Impact", written.impact)
        if written.timeline:
            yield "<h2>Timeline</h2>"
            yield table([(escape(m.time), escape(m.event)) for m in written.timeline], ("Time", "What happened"))
        yield "<h2>Cause</h2>"
        yield paragraph(written.cause.strip() or "The tickets and pages don't say what caused this.")
        yield from bullets("What made it possible or slower to fix", written.contributing)
        fix, follow_up = written.sections()
        yield from section(*fix, ticket_links(self.tickets), trace=trace)
        yield from bullets("What went well", written.went_well)
        yield from bullets("What to improve", written.to_improve)
        yield from section(*follow_up, ticket_links(self.tickets, status=True), trace=trace)
        yield from source_pages(self.pages)
