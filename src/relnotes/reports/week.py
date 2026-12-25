"""Weekly status update: what was finished, what is under way and what needs attention."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, timedelta
from html import escape

from pydantic import Field

from relnotes.atlassian import Atlassian
from relnotes.models import LeftOut, NoteItem, Page, Ticket
from relnotes.render import section, table, ticket_links
from relnotes.reports.base import Report, Written, day_of, describe_ticket, long_date

NOT_DONE = {"won't do", "won't fix", "duplicate", "cannot reproduce", "declined", "incomplete", "rejected"}
RELEASES_SHOWN = 3
SOON = timedelta(days=31)  # name the unstarted tickets of releases due by then


class WeekText(Written):
    needs_attention: list[NoteItem] = Field(
        description="Problems, delays, deadlines and decisions someone has to make"
    )
    finished: list[NoteItem]
    in_progress: list[NoteItem]

    def sections(self) -> list[tuple[str, list[NoteItem]]]:
        return [
            ("Needs attention", self.needs_attention),
            ("Finished", self.finished),
            ("In progress", self.in_progress),
        ]


@dataclass(frozen=True)
class Upcoming:
    version: str
    due: date
    done: int
    total: int
    not_started: tuple[Ticket, ...] = ()


@dataclass(frozen=True)
class Week(Report):
    project: str
    product: str
    start: date
    end: date
    finished: tuple[Ticket, ...]
    in_progress: tuple[Ticket, ...]
    reported: tuple[Ticket, ...]
    upcoming: tuple[Upcoming, ...]
    left_out: tuple[LeftOut, ...] = ()
    warnings: tuple[str, ...] = ()
    pages: tuple[Page, ...] = ()  # a week touches too many tickets to read every page behind them

    schema = WeekText
    instructions = """
This document is a weekly status update for one product. The readers don't follow the project day by \
day. Lead with what matters most to the business, not with ticket order.

- finished covers every ticket in the finished list. in_progress covers every ticket in the \
in_progress list. Combine small, similar pieces of work into one item.
- needs_attention is for what could slip, is stuck, has a deadline, or needs a decision, and why. \
Work that has been in progress for a long time, unfinished tickets in a release that is due soon, \
and serious new problems belong here. Say what the material shows, not how you feel about it. Leave \
it empty if nothing qualifies. An item here can repeat a ticket from another section.
- reported_this_week lists new tickets nobody has started. Mention one only in needs_attention, and \
only if its priority or its effect calls for it.
- not_started in upcoming_releases lists tickets of a release due soon that nobody has started. \
Name them where you write about that release.
- The page already shows a table with the number of tickets and the progress of each release, so \
don't list those figures again."""

    @classmethod
    def collect(cls, client: Atlassian, *, project: str, product: str, end: date, today: date) -> Week:
        start = end - timedelta(days=6)
        closed = client.tickets_finished(project, start, end)
        dropped = [t for t in closed if t.resolution.lower().replace("’", "'") in NOT_DONE]
        warnings = []
        if end < today:
            warnings.append(
                f"Work in progress is shown as it is today, not as it was on {long_date(end)}. Jira's "
                "search can't look back."
            )
        dated = sorted((v["date"], v["name"]) for v in client.versions(project) if not v["released"] and v["date"])
        in_progress = tuple(client.tickets_in_progress(project))
        reported = tuple(client.tickets_reported(project, start, end))
        listed = {t.key for t in in_progress + reported}
        upcoming = []
        for due, name in dated[:RELEASES_SHOWN]:
            tickets = client.tickets_in_version(project, name)
            if not tickets:
                continue
            day = date.fromisoformat(due)
            waiting = [t for t in tickets if not t.done and t.key not in listed] if day <= end + SOON else []
            listed.update(t.key for t in waiting)
            upcoming.append(Upcoming(name, day, sum(t.done for t in tickets), len(tickets), tuple(waiting)))
        return cls(
            project=project, product=product, start=start, end=end,
            finished=tuple(t for t in closed if t not in dropped),
            in_progress=in_progress,
            reported=reported,
            upcoming=tuple(upcoming),
            left_out=tuple(LeftOut(t, "not done", f"closed as {t.resolution}") for t in dropped),
            warnings=tuple(warnings),
        )

    @property
    def tickets(self) -> tuple[Ticket, ...]:
        return self.finished + self.in_progress + self.reported + tuple(t for u in self.upcoming for t in u.not_started)

    @property
    def must_cover(self) -> tuple[Ticket, ...]:
        return self.finished + self.in_progress

    @property
    def period(self) -> str:
        a, b = self.start, self.end
        if a.year != b.year:
            return f"{long_date(a)} to {long_date(b)}"
        return f"{a:%B} {a.day} to {b.day if a.month == b.month else f'{b:%B} {b.day}'}, {b.year}"

    @property
    def title(self) -> str:
        return f"{self.product} weekly status, {self.period} (internal)"

    @property
    def file_name(self) -> str:
        return f"{self.project}-week-{self.end}"

    @property
    def nothing_to_write(self) -> str:
        return "" if self.must_cover else "Nothing was finished in this week and nothing is in progress."

    def about(self, ticket: Ticket) -> str:
        day = day_of(ticket.created if ticket in self.reported else ticket.changed)
        when = f" on {day:%B} {day.day}" if day else ""
        if ticket in self.finished:
            return f"Finished{when}"
        if ticket in self.reported:
            return f"Reported{when}, not started"
        for u in self.upcoming:
            if ticket in u.not_started:
                return f"Not started, planned for {u.version}"
        return f"In progress since {day:%B} {day.day}" if day else "In progress"

    def source(self) -> dict:
        keys = {t.key for t in self.tickets}

        def started(ticket: Ticket) -> dict:
            day = day_of(ticket.changed)
            return {"in_progress_since": str(day), "days_in_progress": (self.end - day).days} if day else {}

        return {
            "product": self.product,
            "week": {"from": long_date(self.start), "to": long_date(self.end)},
            "upcoming_releases": [
                {
                    "version": u.version, "due": long_date(u.due), "days_until_due": (u.due - self.end).days,
                    "tickets_done": u.done, "tickets_in_total": u.total,
                    "not_started": [{"key": t.key, "summary": t.summary, "priority": t.priority} for t in u.not_started],
                }
                for u in self.upcoming
            ],
            "finished": [describe_ticket(t, keys) | {"release": t.versions} for t in self.finished],
            "in_progress": [describe_ticket(t, keys) | {"release": t.versions} | started(t) for t in self.in_progress],
            "reported_this_week": [describe_ticket(t, keys) | {"release": t.versions} for t in self.reported],
        }

    def body(self, written: WeekText, *, trace: bool) -> Iterator[str]:
        rows = [
            ("Finished", _tickets(len(self.finished))),
            ("In progress", _tickets(len(self.in_progress))),
            ("Reported, not started", _tickets(len(self.reported))),
        ]
        for u in self.upcoming:
            word = "was due" if u.due < self.end else "due"
            rows.append((escape(f"Release {u.version}"), f"{u.done} of {_tickets(u.total)} done, {word} {long_date(u.due)}"))
        yield table(rows)
        link_to = ticket_links(self.tickets)
        for heading, items in written.sections():
            yield from section(heading, items, link_to, trace=trace)


def _tickets(n: int) -> str:
    return f"{n} ticket{'' if n == 1 else 's'}"
