"""Turn notes into page markup.

Confluence's storage format is XHTML. These pages use only standard tags, so the same markup works
as a Confluence page and as a local preview.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from html import escape

from relnotes.models import ExternalNotes, InternalNotes, LeftOut, NoteItem, Page, Release, Ticket


def render_external(notes: ExternalNotes, *, trace: bool = False) -> str:
    parts = [paragraph(notes.summary)]
    for heading, items in notes.sections():
        parts += section(heading, items, trace=trace)
    return "\n".join(parts)


def render_internal(notes: InternalNotes, release: Release, *, trace: bool = False) -> str:
    link_to = ticket_links(release.tickets)
    parts = [paragraph(notes.summary)]
    for heading, items in notes.sections():
        parts += section(heading, items, link_to, trace=trace)
    parts += bullets("Support and sales notes", notes.support_notes)
    parts += bullets("Deployment notes", notes.deployment_notes)
    parts += unfinished("These tickets belong to this release but aren't done, so they aren't covered above.", release.left_out)
    parts += source_pages(release.pages)
    return "\n".join(parts)


def preview(title: str, markup: str) -> str:
    """Wrap page markup in a document that opens in a browser."""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)}</title>
<style>
body {{ font: 16px/1.6 system-ui, sans-serif; max-width: 46rem; margin: 3rem auto; padding: 0 1.25rem; color: #1f2328; }}
h1 {{ font-size: 1.75rem; line-height: 1.25; }}
h2 {{ font-size: 1.25rem; margin-top: 2.25rem; }}
h3 {{ font-size: 1rem; margin-bottom: 0; }}
h3 + p {{ margin-top: .25rem; }}
table {{ border-collapse: collapse; }}
th, td {{ padding: .375rem .75rem; border: 1px solid #d0d7de; text-align: left; vertical-align: top; }}
a {{ color: #0b57d0; }}
</style>
</head>
<body>
<h1>{escape(title)}</h1>
{markup}
</body>
</html>
"""


# --- Parts of a page. Text is escaped here; "markup" arguments must already be safe. ---


def ticket_links(tickets: Iterable[Ticket], *, status: bool = False) -> Callable[[str], str]:
    """A function that links a ticket key, or returns nothing for a key that isn't one of these."""
    known = {t.key: t for t in tickets}

    def link_to(key: str) -> str:
        if key not in known:
            return ""
        return link(known[key].url, key) + (f", {escape(known[key].status)}" if status else "")

    return link_to


def section(
    heading: str,
    items: Sequence[NoteItem],
    link_to: Callable[[str], str] | None = None,
    *,
    trace: bool = False,
    below: Callable[[NoteItem], str] | None = None,
) -> list[str]:
    """A heading and its items. `below` gives markup to add under an item."""
    if not items:
        return []
    parts = [f"<h2>{escape(heading)}</h2>"]
    for item in items:
        links = [found for k in item.tickets if (found := link_to(k))] if link_to else []
        suffix = f" ({'; '.join(links) if any(',' in x for x in links) else ', '.join(links)})" if links else ""
        block = f"<h3>{escape(item.title)}</h3>\n<p>{escape(item.description)}{suffix}</p>"
        if below:
            block += "\n" + below(item)
        if trace:
            block = f'<div data-tickets="{escape(" ".join(item.tickets))}">{block}</div>'
        parts.append(block)
    return parts


def unfinished(lead: str, left_out: Iterable[LeftOut]) -> list[str]:
    rows = [
        f"{link(x.ticket.url, x.ticket.key)}: {escape(x.ticket.summary)} ({escape(x.reason)})"
        for x in left_out if x.kind == "unfinished"
    ]
    return ["<h2>Not finished</h2>", paragraph(lead), listing(rows)] if rows else []


def source_pages(pages: Sequence[Page]) -> list[str]:
    return ["<h2>Source pages</h2>", listing(link(p.url, p.title) for p in pages)] if pages else []


def bullets(heading: str, lines: Sequence[str], *, numbered: bool = False) -> list[str]:
    return [f"<h2>{escape(heading)}</h2>", listing(map(escape, lines), "ol" if numbered else "ul")] if lines else []


def table(rows: Iterable[Sequence[str]], head: Sequence[str] = ()) -> str:
    """Cells are markup. Without a head, the first cell of each row is its heading."""
    top = "<tr>" + "".join(f"<th>{escape(x)}</th>" for x in head) + "</tr>" if head else ""
    first = "td" if head else "th"
    body = "".join(
        "<tr>" + "".join(f"<{first if i == 0 else 'td'}>{cell}</{first if i == 0 else 'td'}>" for i, cell in enumerate(row)) + "</tr>"
        for row in rows
    )
    return f"<table><tbody>{top}{body}</tbody></table>"


def listing(rows: Iterable[str], tag: str = "ul") -> str:
    return f"<{tag}>" + "".join(f"<li>{row}</li>" for row in rows) + f"</{tag}>"


def paragraph(text: str) -> str:
    return f"<p>{escape(text)}</p>"


def link(url: str, label: str) -> str:
    return f'<a href="{escape(url)}">{escape(label)}</a>'
