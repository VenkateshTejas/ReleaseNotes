"""Change approval record: what a release changes, the risk, and how to undo it."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import date
from html import escape
from typing import Literal

from pydantic import Field

from relnotes.atlassian import Atlassian
from relnotes.collect import collect
from relnotes.models import LeftOut, NoteItem, Page, Release, Ticket
from relnotes.render import bullets, section, source_pages, table, ticket_links, unfinished
from relnotes.reports.base import Report, Written, describe_page, describe_ticket, long_date

RISKS = ("low", "medium", "high")


class ChangeItem(NoteItem):
    risk: Literal["low", "medium", "high"]
    risk_reason: str = Field(description="What could go wrong and who would notice, in one or two sentences")
    undo: str = Field(description="How to undo this change. Empty if the material doesn't say")


class ChangeText(Written):
    changes: list[ChangeItem] = Field(description="Highest risk first")
    steps: list[str] = Field(description="Steps for putting the release live, in order")
    testing: list[str] = Field(description="Tests and checks that the material says were or must be done")

    def sections(self) -> list[tuple[str, list[NoteItem]]]:
        return [("What is changing", list(self.changes))]


@dataclass(frozen=True)
class Change(Report):
    project: str
    release: Release
    planned: date | None

    schema = ChangeText
    instructions = """
This document is a change approval record for one release. The readers decide whether it can go ahead. \
They need to know what is changing, what could go wrong and how to undo it.

- changes covers every ticket in the tickets list.
- Rate the risk from what the material says about the change. High means it could stop customers from \
using something they depend on, lose or expose data, move money wrongly, or can't be undone. Medium \
means a problem would be noticed but has a workaround or a quick way back. Low means little could go \
wrong. A person confirms the rating.
- In undo, give only a way back that the material describes. Leave it empty if there isn't one. Don't \
suggest one yourself, and don't assume that installing the earlier version again would work.
- steps and testing come from the material only. Leave them empty if it has none. Don't present \
planned testing as done.
- not_in_this_release lists parts that aren't finished or belong to another release. Don't present \
them as part of this change.
- The page already lists changes without a way back and tickets that aren't finished, so don't repeat \
those in open_questions."""

    @classmethod
    def collect(
        cls, client: Atlassian, *, project: str, product: str, version: str,
        extra_tickets: Sequence[str] = (), extra_pages: Sequence[str] = (),
    ) -> Change:
        planned = next((v["date"] for v in client.versions(project) if v["name"] == version), "")
        release = collect(
            client, project=project, product=product, version=version,
            extra_tickets=extra_tickets, extra_pages=extra_pages,
        )
        return cls(project, release, date.fromisoformat(planned) if planned else None)

    @property
    def product(self) -> str:
        return self.release.product

    @property
    def tickets(self) -> tuple[Ticket, ...]:
        return self.release.tickets

    @property
    def pages(self) -> tuple[Page, ...]:
        return self.release.pages

    @property
    def left_out(self) -> tuple[LeftOut, ...]:
        return self.release.left_out

    @property
    def warnings(self) -> tuple[str, ...]:
        return self.release.warnings

    @property
    def title(self) -> str:
        return f"{self.product} {self.release.version} change approval record (internal)"

    @property
    def file_name(self) -> str:
        return f"{self.project}-{self.release.version}-change"

    @property
    def nothing_to_write(self) -> str:
        return "" if self.tickets else "This release has no finished tickets yet."

    def about(self, ticket: Ticket) -> str:
        return ""

    def source(self) -> dict:
        keys = {t.key for t in self.tickets}
        return {
            "product": self.product,
            "version": self.release.version,
            "planned_date": long_date(self.planned) if self.planned else None,
            "tickets": [describe_ticket(t, keys) for t in self.tickets],
            "not_in_this_release": [
                {"key": x.ticket.key, "parent": x.ticket.parent, "summary": x.ticket.summary, "reason": x.reason}
                for x in self.left_out
            ],
            "pages": [describe_page(p) for p in self.pages],
        }

    def body(self, written: ChangeText, *, trace: bool) -> Iterator[str]:
        highest = max((c.risk for c in written.changes), key=RISKS.index, default="low")
        open_tickets = sum(x.kind == "unfinished" for x in self.left_out)
        no_way_back = [c.title for c in written.changes if not c.undo.strip()]
        yield table([
            ("Release", escape(f"{self.product} {self.release.version}")),
            ("Planned date", long_date(self.planned) if self.planned else "Not set in Jira"),
            ("Finished tickets", str(len(self.tickets))),
            ("Not finished", str(open_tickets)),
            ("Highest suggested risk", highest.capitalize()),
            ("Changes without a way to undo them", f"{len(no_way_back)} of {len(written.changes)}"),
        ])
        yield from bullets("Settle before approving: no way to undo these is written down", no_way_back)

        def risk_and_undo(change: ChangeItem) -> str:
            undo = escape(change.undo.strip()) or "The tickets and pages don't say."
            return (
                f"<p><strong>Suggested risk: {change.risk}.</strong> {escape(change.risk_reason)}</p>\n"
                f"<p><strong>To undo it:</strong> {undo}</p>"
            )

        for heading, items in written.sections():
            yield from section(heading, items, ticket_links(self.tickets), trace=trace, below=risk_and_undo)
        yield from bullets("Steps to put it live", written.steps, numbered=True)
        yield from bullets("Testing", written.testing)
        yield from unfinished("These tickets belong to this release but aren't done, so they aren't covered above.", self.left_out)
        yield from source_pages(self.pages)

    def render(self, written: ChangeText, *, trace: bool = False) -> str:
        # People fill this in. The tool never records an approval.
        blank = table([("&#160;",) * 4] * 3, ("Name", "Role", "Approved or rejected", "Date"))
        return "\n".join([super().render(written, trace=trace), "<h2>Approval</h2>", blank])
