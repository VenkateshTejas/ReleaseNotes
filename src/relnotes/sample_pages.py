"""Simple pages that stand in for Jira and Confluence, so the sample company can be explored."""

from __future__ import annotations

import re
from html import escape

from relnotes.demo import CONFIG, FakeSite
from relnotes.reports.base import day_of, long_date, long_time

FIRST_DRAFT = 95001  # FakeSite numbers created pages from here


def local_links(text: str) -> str:
    """Point links to the made-up site at the pages below."""
    site = re.escape(CONFIG.site)
    text = re.sub(rf"{site}/browse/([A-Z]+)-(\d+)", r"/sample/jira/\1#\1-\2", text)
    return re.sub(rf"{site}/wiki/(?:spaces/[^/]+/pages/|pages/edit/|pages/viewpage\.action\?pageId=)(\d+)[^\"'\s<]*",
                  r"/sample/confluence/\1", text)


def jira(site: FakeSite, project: str, release: str = "") -> str:
    """One product's tickets, all of them or those in one release."""
    everything = [i for i in site.issues if i["key"].startswith(f"{project}-")]
    everything.sort(key=lambda i: int(i["key"].rpartition("-")[2]))
    shown = [i for i in everything if not release or release in _versions(i)]
    tabs = [(f"/sample/jira/{k}", name, k == project) for k, name in site.projects.items()]
    filters = [(f"/sample/jira/{project}", f"All tickets ({len(everything)})", not release)]
    for v in site.versions[project]:
        count = sum(v["name"] in _versions(i) for i in everything)
        state = "released" if v["released"] else "not released"
        filters.append((f"/sample/jira/{project}?release={v['name']}", f"{v['name']}, {state} ({count})", v["name"] == release))
    rows = "".join(_ticket(i, site.comments.get(i["key"], [])) for i in shown)
    return _document(f"{site.projects[project]} tickets", "Sample Jira", f"""
{_nav("Products", tabs)}
<h1>{escape(site.projects[project])}</h1>
{_nav("Releases", filters)}
<div class="scroll"><table class="tickets">
<thead><tr><th>Key</th><th>Ticket</th><th>Type</th><th>Status</th><th>Release</th><th>Label</th></tr></thead>
<tbody>{rows}</tbody>
</table></div>""")


def confluence(site: FakeSite) -> str:
    """Every page: the drafts this app created, then the ones tickets link to."""
    drafts = [(f"/sample/confluence/{FIRST_DRAFT + n}", p["title"]) for n, p in enumerate(site.created)]
    pages = [(f"/sample/confluence/{id}", p["title"]) for id, p in site.pages.items()]
    none = "<p>None yet. Write something in the app, then create a draft.</p>"
    return _document("All pages", "Sample Confluence", f"""
<h1>All pages</h1>
<h2>Drafts created by the app</h2>
<div id="drafts">{_links(reversed(drafts)) if drafts else none}</div>
<h2>Pages the tickets link to</h2>
{_links(pages)}""")


def confluence_page(site: FakeSite, id: int) -> str | None:
    if 0 <= id - FIRST_DRAFT < len(site.created):
        page = site.created[id - FIRST_DRAFT]
        title, markup = page["title"], page["body"]["value"]
        note = '<p class="draft">Unpublished draft. In Confluence, a person reviews it and then publishes it.</p>'
    elif str(id) in site.pages:
        page = site.pages[str(id)]
        title, markup, note = page["title"], page["body"]["storage"]["value"], ""
    else:
        return None
    return _document(title, "Sample Confluence", f"""
<p><a href="/sample/confluence">All pages</a></p>
{note}<article><h1>{escape(title)}</h1>
{local_links(markup)}</article>""")


def missing(reason: str) -> str:
    return _document("Not found", "Sample company", f"<h1>Not found</h1>\n<p>{escape(reason)}</p>")


def _ticket(issue: dict, comments: list[dict]) -> str:
    f = issue["fields"]
    about = _text(f["description"])
    parent = (f.get("parent") or {}).get("key")
    under = f'<span class="muted">Part of <a href="#{parent}">{parent}</a></span>' if parent else ""
    linked = [other["key"] for x in f["issuelinks"] if (other := x.get("outwardIssue") or x.get("inwardIssue"))]
    if linked:
        links = ", ".join(f'<a href="#{key}">{key}</a>' for key in linked)
        under += f'<span class="muted">Relates to {links}</span>'
    if comments:
        rows = "".join(f"<li><strong>{long_time(c['created'])}</strong> {escape(_text(c['body']))}</li>" for c in comments)
        under += f"<details><summary>{len(comments)} comments</summary><ol>{rows}</ol></details>"
    since = {"new": "Created", "indeterminate": "Started", "done": "Finished"}
    category = f["status"]["statusCategory"]["key"]
    return (
        f'<tr id="{issue["key"]}"><td class="key">{issue["key"]}</td>'
        f'<td><strong>{escape(f["summary"])}</strong><span>{escape(about)}</span>{under}</td>'
        f'<td>{escape(f["issuetype"]["name"])}</td>'
        f'<td><span class="state {category}">{escape(f["status"]["name"])}</span>'
        f'<span class="muted">{since[category]} {long_date(day_of(f["statuscategorychangedate"]))}</span></td>'
        f'<td>{escape(", ".join(_versions(issue)))}</td><td>{escape(", ".join(f["labels"]))}</td></tr>'
    )


def _text(body: dict) -> str:
    return "".join(t.get("text", "") for p in body["content"] for t in p.get("content", []))


def _versions(issue: dict) -> list[str]:
    return [v["name"] for v in issue["fields"]["fixVersions"]]


def _nav(label: str, links: list[tuple[str, str, bool]]) -> str:
    current = ' aria-current="page"'
    items = "".join(
        f'<a href="{escape(url)}"{current if here else ""}>{escape(text)}</a>' for url, text, here in links
    )
    return f'<nav aria-label="{label}">{items}</nav>'


def _links(pages) -> str:
    return "<ul>" + "".join(f'<li><a href="{url}">{escape(title)}</a></li>' for url, title in pages) + "</ul>"


def _document(title: str, place: str, body: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)} - {place}</title>
<link rel="stylesheet" href="/sample.css">
</head>
<body>
<header><p><strong>{place}</strong> A stand-in for the real thing, with made-up data.</p>
<nav aria-label="Sample company"><a href="/sample/jira">Jira</a><a href="/sample/confluence">Confluence</a></nav></header>
<main>{body}
</main>
</body>
</html>
"""
