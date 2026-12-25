"""Turn notes into page markup.

Confluence's storage format is XHTML. These pages use only standard tags, so the same markup works
as a Confluence page and as a local preview.
"""

from __future__ import annotations

from html import escape

from relnotes.models import ExternalNotes, InternalNotes, NoteItem, Release


def render_external(notes: ExternalNotes, *, trace: bool = False) -> str:
    parts = [_p(notes.summary)]
    for heading, items in notes.sections():
        parts += _section(heading, items, trace=trace)
    return "\n".join(parts)


def render_internal(notes: InternalNotes, release: Release, *, trace: bool = False) -> str:
    urls = {t.key: t.url for t in release.tickets}
    parts = [_p(notes.summary)]
    for heading, items in notes.sections():
        parts += _section(heading, items, urls, trace=trace)
    parts += _bullets("Support and sales notes", notes.support_notes)
    parts += _bullets("Deployment notes", notes.deployment_notes)
    unfinished = [x for x in release.left_out if x.kind == "unfinished"]
    if unfinished:
        parts.append("<h2>Not finished</h2>")
        parts.append(_p("These tickets belong to this release but aren't done, so they aren't covered above."))
        parts.append(
            _list(
                f"{_a(x.ticket.url, x.ticket.key)}: {escape(x.ticket.summary)} ({escape(x.reason)})"
                for x in unfinished
            )
        )
    if release.pages:
        parts.append("<h2>Source pages</h2>")
        parts.append(_list(_a(p.url, p.title) for p in release.pages))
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
a {{ color: #0b57d0; }}
</style>
</head>
<body>
<h1>{escape(title)}</h1>
{markup}
</body>
</html>
"""


def _section(
    heading: str, items: list[NoteItem], urls: dict[str, str] | None = None, *, trace: bool = False
) -> list[str]:
    if not items:
        return []
    parts = [f"<h2>{escape(heading)}</h2>"]
    for item in items:
        links = [_a(urls[k], k) for k in item.tickets if k in urls] if urls else []
        suffix = f" ({', '.join(links)})" if links else ""
        block = f"<h3>{escape(item.title)}</h3>\n<p>{escape(item.description)}{suffix}</p>"
        if trace:
            block = f'<div data-tickets="{escape(" ".join(item.tickets))}">{block}</div>'
        parts.append(block)
    return parts


def _bullets(heading: str, lines: list[str]) -> list[str]:
    return [f"<h2>{escape(heading)}</h2>", _list(map(escape, lines))] if lines else []


def _list(rows) -> str:
    return "<ul>" + "".join(f"<li>{row}</li>" for row in rows) + "</ul>"


def _p(text: str) -> str:
    return f"<p>{escape(text)}</p>"


def _a(url: str, label: str) -> str:
    return f'<a href="{escape(url)}">{escape(label)}</a>'
