"""Gather everything that belongs in a release."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import replace

from relnotes.atlassian import Atlassian, AtlassianError, page_id
from relnotes.models import LeftOut, Page, Release, Ticket


# Internal documents this tool wrote. Confluence links a published page back to the tickets it names.
OWN_TITLE = re.compile(
    r"(release notes|weekly status, .+|incident report .+|change approval record) \(internal\)", re.IGNORECASE
)


def draft_title(product: str, version: str, audience: str) -> str:
    """Customers see the external title as it is, so only the internal one is marked."""
    return f"{product} {version} release notes" + (" (internal)" if audience == "internal" else "")


def collect(
    client: Atlassian,
    *,
    project: str,
    product: str,
    version: str,
    extra_tickets: Sequence[str] = (),
    extra_pages: Sequence[str] = (),
) -> Release:
    warnings: list[str] = []

    in_version = client.tickets_in_version(project, version)
    found = {t.key for t in in_version}
    by_hand = client.tickets_by_key(k for k in dict.fromkeys(extra_tickets) if k not in found)

    # Finished work ships. A ticket named by hand is always included, whatever its status.
    named = set(extra_tickets)
    start = in_version + by_hand
    tickets = [t for t in start if t.done or t.key in named]
    left_out = [_unfinished(t) for t in start if not t.done and t.key not in named]
    _add_children(client, version, start, named, tickets, left_out)

    above = _labels_above(client, [*tickets, *(x.ticket for x in left_out)], warnings)
    tickets = [replace(t, inherited_labels=above[t.key]) for t in tickets]
    left_out = [replace(x, ticket=replace(x.ticket, inherited_labels=above[x.ticket.key])) for x in left_out]

    for t in tickets:
        if not t.done:
            warnings.append(f"{t.key} is included because you named it, but its status is {t.status}")

    pages = collect_pages(client, tickets, extra_pages, warnings)
    for_customers = draft_title(product, version, "external")
    return Release(
        product=product,
        version=version,
        tickets=tuple(tickets),
        pages=tuple(p for p in pages if p.title != for_customers),
        left_out=tuple(left_out),
        warnings=tuple(warnings),
    )


def _unfinished(ticket: Ticket) -> LeftOut:
    return LeftOut(ticket, "unfinished", f"status is {ticket.status}")


def _add_children(
    client: Atlassian,
    version: str,
    start: Sequence[Ticket],
    named: set[str],
    tickets: list[Ticket],
    left_out: list[LeftOut],
) -> None:
    """Sort every ticket below `start` into `tickets` or `left_out`.

    Teams often set the fix version only on the parent. Jira returns one level of children at a
    time, so this repeats until there are none left.
    """
    seen = {t.key: t for t in start}
    level = list(start)
    while level:
        below = []
        for child in client.children(t.key for t in level):
            if child.key in seen:
                continue
            seen[child.key] = child
            if child.versions and version not in child.versions:
                # An epic can span releases. Whatever is below this child went out with it.
                left_out.append(LeftOut(child, "other release", f"in release {', '.join(child.versions)}"))
                continue
            below.append(child)
            parent = seen.get(child.parent)
            if not child.done:
                left_out.append(_unfinished(child))
            elif child.is_subtask and parent and not parent.done and parent.key not in named:
                # A finished story in an open epic has shipped. A finished step of an open story hasn't.
                left_out.append(LeftOut(child, "unfinished", f"part of {parent.key}, which isn't done"))
            else:
                tickets.append(child)
        level = below


def _labels_above(
    client: Atlassian, tickets: Sequence[Ticket], warnings: list[str]
) -> dict[str, tuple[str, ...]]:
    """The labels on every ticket above each of these, including ones outside the release."""
    known = {t.key: t for t in tickets}
    unreadable: set[str] = set()
    while missing := {t.parent for t in known.values() if t.parent} - known.keys() - unreadable:
        found = read_visible(client, sorted(missing))
        known.update((t.key, t) for t in found)
        for key in sorted(missing - known.keys()):
            unreadable.add(key)
            below = ", ".join(t.key for t in known.values() if t.parent == key)
            warnings.append(f"Couldn't read {key}, the parent of {below}, so check whether it is internal")

    result = {}
    for ticket in tickets:
        labels: dict[str, None] = {}
        above = known.get(ticket.parent)
        while above:
            labels.update(dict.fromkeys(above.labels))
            above = known.get(above.parent)
        result[ticket.key] = tuple(labels)
    return result


def read_visible(client: Atlassian, keys: Sequence[str]) -> list[Ticket]:
    """Read tickets by key, leaving out any this account can't see."""
    try:
        return client.tickets_by_key(keys)
    except AtlassianError as e:
        if e.status != 400:
            raise
    # Jira refuses the whole search if one key can't be seen, so find out which.
    if len(keys) == 1:
        return []
    return [t for key in keys for t in read_visible(client, [key])]


def collect_pages(
    client: Atlassian, tickets: Sequence[Ticket], extra_pages: Sequence[str], warnings: list[str]
) -> list[Page]:
    """Pages the tickets link to and pages added by hand, without any this tool wrote."""
    linked_from: dict[str, list[str]] = {}
    for ticket in tickets:
        for url in dict.fromkeys([*client.remote_links(ticket.key), *ticket.links]):
            id = page_id(url, client.site)
            if id:
                linked_from.setdefault(id, []).append(ticket.key)

    by_hand: set[str] = set()
    for value in extra_pages:
        id = page_id(value, client.site)
        if id:
            by_hand.add(id)
            linked_from.setdefault(id, [])
        else:
            warnings.append(f"Skipped {value}: not a full link to a Confluence page on {client.site}")

    pages = []
    for id, keys in linked_from.items():
        try:
            page = client.page(id)
        except AtlassianError as e:
            if e.status not in (403, 404):
                raise
            source = f"linked from {', '.join(keys)}" if keys else "added by hand"
            warnings.append(f"Skipped page {id} ({source}): it doesn't exist or you can't view it")
            continue
        if OWN_TITLE.search(page.title):
            continue
        pages.append(
            replace(page, linked_from=tuple(dict.fromkeys(keys)), added_by_hand=id in by_hand)
        )
    return pages
