"""A local web app: connect a site, choose what to write, review it, create the drafts.

It serves one person on their own computer. Sign-in details are kept in memory and never written to
disk or sent back to the page.
"""

from __future__ import annotations

import argparse
import os
import secrets
import threading
import webbrowser
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, abort, jsonify, redirect, request, send_from_directory
from werkzeug.exceptions import HTTPException
from werkzeug.serving import make_server

from relnotes import demo, sample_pages
from relnotes.atlassian import Atlassian, AtlassianError, ticket_key
from relnotes.collect import collect
from relnotes.config import ConfigError, normalise_site
from relnotes.models import Release, Ticket
from relnotes.pipeline import Draft, NotesWriter, write_draft, write_report
from relnotes.reports import Change, Incident, Report, Week
from relnotes.watch import Memory, Watcher
from relnotes.writer import ApiWriter, ClaudeCodeWriter, WriterError

WEB = Path(__file__).parent / "web"
WRITERS: dict[str, Callable[[], NotesWriter]] = {"api": ApiWriter, "claude-code": ClaudeCodeWriter}


@dataclass
class Session:
    client: Atlassian
    make_writer: Callable[[], NotesWriter]
    sample_site: demo.FakeSite | None = None
    internal_labels: frozenset[str] = frozenset()
    source: Release | Report | None = None  # what the next document is written from
    drafts: dict[str, Draft] = field(default_factory=dict)
    watcher: Watcher | None = None
    checking: threading.Lock = field(default_factory=threading.Lock)

    @property
    def sample(self) -> bool:
        return self.sample_site is not None


def create_app(writer: str | None = None) -> Flask:
    """`writer` also applies to the sample company. Without it, the sample uses its saved notes."""
    app = Flask(__name__, static_folder=None)
    sessions: dict[str, Session] = {}
    sample = demo.FakeSite()  # kept while the app runs, so its drafts can still be opened after a reload

    @app.before_request
    def only_this_computer() -> None:
        # Stops a website from reaching the app by pointing its own domain at 127.0.0.1.
        if request.host.rsplit(":", 1)[0] not in ("127.0.0.1", "localhost"):
            abort(403)

    @app.after_request
    def lock_down(response):
        response.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'none'"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(AtlassianError)
    @app.errorhandler(WriterError)
    @app.errorhandler(ConfigError)
    def explain(error: Exception):
        return jsonify(error=str(error)), 400

    @app.errorhandler(HTTPException)
    def http_error(error: HTTPException):
        if request.path.startswith("/sample/"):  # opened as a page, not called by the app
            return sample_pages.missing(error.description or ""), error.code
        return jsonify(error=error.description), error.code

    def session() -> Session:
        found = sessions.get(request.headers.get("X-Session", ""))
        if not found:
            abort(401, "This connection has ended. Connect again.")
        return found

    def body() -> dict:
        # Requiring JSON means another website can't send these requests from a form.
        data = request.get_json()
        if not isinstance(data, dict):
            abort(400, "Expected a JSON object")
        return data

    @app.get("/")
    def index():
        return send_from_directory(WEB, "index.html")

    @app.get("/<name>")
    def asset(name: str):
        return send_from_directory(WEB, name)

    @app.get("/sample/jira")
    def first_product():
        return redirect(f"/sample/jira/{next(iter(sample.projects))}")

    @app.get("/sample/jira/<project>")
    def sample_jira(project: str):
        if project not in sample.projects:
            abort(404, "The sample company has no such product.")
        return sample_pages.jira(sample, project, request.args.get("release", ""))

    @app.get("/sample/confluence")
    def sample_confluence():
        return sample_pages.confluence(sample)

    @app.get("/sample/confluence/<int:id>")
    def sample_page(id: int):
        page = sample_pages.confluence_page(sample, id)
        return page or abort(404, "The sample company has no such page. Drafts are gone once the app restarts.")

    @app.get("/api/start")
    def start():
        names = ("ATLASSIAN_SITE", "ATLASSIAN_EMAIL", "ATLASSIAN_API_TOKEN")
        saved = all(os.environ.get(n, "").strip() for n in names)
        return jsonify(saved_site=normalise_site(os.environ[names[0]]) if saved else None)

    @app.post("/api/connect")
    def connect():
        data = body()
        kind = data.get("kind")
        if kind == "sample":
            config = demo.CONFIG
            sample.undo_releases()
            client = Atlassian(config.site, config.email, config.api_token, demo.transport(sample))
            new = Session(client, WRITERS[writer] if writer else demo.SavedWriter, sample)
        else:
            if kind == "saved":
                values = [os.environ.get(f"ATLASSIAN_{n}", "") for n in ("SITE", "EMAIL", "API_TOKEN")]
            else:
                values = [str(data.get(n, "")) for n in ("site", "email", "token")]
            site, email, token = (v.strip() for v in values)
            if not (site and email and token):
                raise ConfigError("Fill in the site address, email address and API token")
            new = Session(Atlassian(normalise_site(site), email, token), WRITERS[writer or "api"])
        new.client.check_sign_in()
        result = {
            "site": new.client.site.removeprefix("https://"),
            "sample": new.sample,
            "projects": new.client.projects(),
            "spaces": new.client.spaces(),
            "saved_notes": new.sample and not writer,
            "extras": {"SHELF": {"tickets": demo.EXTRA_TICKET, "pages": demo.EXTRA_PAGE}} if new.sample else {},
            "labels": os.environ.get("INTERNAL_LABELS", "internal-only"),
            "today": str(demo.WEEK_ENDING if new.sample else date.today()),
            "incident": demo.INCIDENT if new.sample else "",
        }
        sessions.clear()  # one connection at a time
        key = secrets.token_urlsafe(24)
        sessions[key] = new
        return jsonify(session=key, **result)

    @app.post("/api/versions")
    def versions():
        return jsonify(versions=session().client.versions(str(body().get("project", ""))))

    @app.post("/api/collect")
    def collect_release():
        current, data = session(), body()
        tickets, pages = _extras(data)
        current.internal_labels = _labels(data)
        current.drafts.clear()
        release = current.source = collect(
            current.client,
            project=str(data.get("project", "")),
            product=str(data.get("product", "")),
            version=str(data.get("version", "")),
            extra_tickets=tickets,
            extra_pages=pages,
        )
        return jsonify(_describe_release(release, current.internal_labels, set(tickets)))

    @app.post("/api/collect-report")
    def collect_report():
        """Read what one of the internal documents needs."""
        current, data = session(), body()
        tickets, pages = _extras(data)
        project, product = str(data.get("project", "")), str(data.get("product", ""))
        current.drafts.clear()
        match data.get("kind"):
            case "week":
                try:
                    end = date.fromisoformat(str(data.get("ending", "")))
                except ValueError as e:
                    raise ConfigError("Choose the last day of the week") from e
                today = demo.WEEK_ENDING if current.sample else date.today()
                report = Week.collect(current.client, project=project, product=product, end=end, today=today)
            case "incident":
                try:
                    key = ticket_key(str(data.get("incident", "")))
                except ValueError as e:
                    raise ConfigError("Enter the incident's ticket key or link, for example ABC-12") from e
                report = Incident.collect(current.client, key, extra_tickets=tickets, extra_pages=pages)
            case "change":
                report = Change.collect(
                    current.client, project=project, product=product, version=str(data.get("version", "")),
                    extra_tickets=tickets, extra_pages=pages,
                )
            case _:
                abort(400, "Choose what to write")
        current.source = report
        return jsonify(_describe_report(report, set(tickets)))

    @app.post("/api/write")
    def write():
        current, audience = session(), body().get("audience")
        source = current.source
        if audience == "report" and isinstance(source, Report):
            draft = write_report(current.make_writer(), source)
        elif audience in ("internal", "external") and isinstance(source, Release):
            draft = write_draft(
                current.make_writer(), source, audience,
                internal_labels=current.internal_labels, site=current.client.site,
            )
        else:
            abort(400, "Read the tickets first")
        if current.source is source:  # ignore the answer if something else was read meanwhile
            current.drafts[audience] = draft
        return jsonify(_describe_notes(draft, current.sample))

    @app.post("/api/draft")
    def create_draft():
        current, data = session(), body()
        draft = current.drafts.get(data.get("audience", ""))
        if not draft:
            abort(400, "Write the notes first")
        if draft.leaks:
            abort(400, "These notes contain internal details, so no draft was created")
        url = current.client.create_draft(str(data.get("space", "")), draft.title, draft.markup)
        return jsonify(url=sample_pages.local_links(url) if current.sample else url)

    @app.post("/api/watch")
    def watch():
        """Turn automatic drafts on or off. They run while the page is open."""
        current, data = session(), body()
        before, current.watcher = current.watcher, None
        can_release = None
        if data.get("on"):
            if current.sample_site:
                current.sample_site.undo_releases()
                can_release = current.sample_site.next_release(str(data.get("project", "")))
            # New settings while it is on: a version released a moment ago still counts.
            keep = before and not current.sample
            watcher = Watcher(
                current.client, current.make_writer, before.memory if keep else Memory(),
                project=str(data.get("project", "")), product=str(data.get("product", "")),
                space_id=str(data.get("space", "")), internal_labels=_labels(data),
            )
            watcher.start()
            current.watcher = watcher
        return jsonify(on=current.watcher is not None, can_release=can_release)

    @app.post("/api/check")
    def check():
        current = session()
        watcher = current.watcher
        if not watcher:
            abort(400, "Automatic drafts are off")
        with current.checking:  # two checks at once would create every draft twice
            found = list(watcher.check())
        return jsonify(found=[
            {
                "version": x.version, "product": watcher.product, "problem": x.problem,
                "release": _describe_release(x.release, watcher.internal_labels) if x.release else None,
                "notes": {a: _describe_notes(d, current.sample) for a, d in x.drafts.items()},
                "created": {a: sample_pages.local_links(u) if current.sample else u for a, u in x.urls.items()},
            }
            for x in found
        ])

    @app.post("/api/release-sample")
    def release_sample():
        current = session()
        if not current.sample_site:
            abort(400, "Only the sample company can be released from here")
        if not current.watcher:
            abort(400, "Automatic drafts are off")
        return jsonify(released=current.sample_site.release(current.watcher.project))

    return app


def _labels(data: dict) -> frozenset[str]:
    return frozenset(x.strip().lower() for x in str(data.get("labels", "")).split(",") if x.strip())


def _extras(data: dict) -> tuple[list[str], list[str]]:
    """Tickets and pages added by hand."""
    try:
        tickets = [ticket_key(v) for v in str(data.get("tickets", "")).replace(",", " ").split()]
    except ValueError as e:
        raise ConfigError(str(e)) from e
    return tickets, str(data.get("pages", "")).split()


def _describe_report(report: Report, added: set[str]) -> dict:
    reasons = {x.ticket.key: x.reason for x in report.left_out}
    everything = [*report.tickets, *(x.ticket for x in report.left_out)]
    return {
        "tickets": [
            {
                "key": t.key, "summary": t.summary, "depth": depth,
                "state": "left out" if t.key in reasons else "report",
                "reason": reasons.get(t.key), "about": report.about(t) if t.key not in reasons else "",
                "parent": t.parent if depth else None, "added": t.key in added,
            }
            for t, depth in _as_tree(everything)
        ],
        "must_cover": len(report.must_cover),
        "nothing": report.nothing_to_write,
        **_describe_background(report),
    }


def _describe_background(source: Release | Report) -> dict:
    return {
        "pages": [{"title": p.title, "from": p.linked_from, "added": p.added_by_hand} for p in source.pages],
        "warnings": source.warnings,
    }


def _describe_release(
    release: Release, internal_labels: frozenset[str], added: set[str] | None = None
) -> dict:
    visible = {t.key for t in release.without_labels(internal_labels).tickets}
    reasons = {x.ticket.key: x.reason for x in release.left_out}

    def row(ticket: Ticket, depth: int) -> dict:
        own = not internal_labels.isdisjoint(x.lower() for x in ticket.labels)
        state = "left out" if ticket.key in reasons else "both" if ticket.key in visible else "internal"
        return {
            "key": ticket.key, "summary": ticket.summary, "depth": depth, "state": state,
            "reason": reasons.get(ticket.key),
            "label_on": "ticket" if own else "parent",
            "parent": ticket.parent if depth else None,
            "added": ticket.key in (added or ()),
        }

    everything = [*release.tickets, *(x.ticket for x in release.left_out)]
    return {
        "tickets": [row(t, depth) for t, depth in _as_tree(everything)],
        **_describe_background(release),
    }


def _describe_notes(draft: Draft, sample: bool) -> dict:
    html = sample_pages.local_links(draft.traced) if sample else draft.traced
    return {
        "title": draft.title, "html": html, "leaks": draft.leaks,
        "missing": draft.coverage.missing, "unknown": draft.coverage.unknown,
        "unsourced": draft.coverage.unsourced, "problems": draft.problems,
    }


def _as_tree(tickets: list[Ticket]) -> list[tuple[Ticket, int]]:
    """Put each ticket straight after its parent, with how far down it is."""
    keys = {t.key for t in tickets}
    below: dict[str, list[Ticket]] = {}
    for t in tickets:
        below.setdefault(t.parent if t.parent in keys else "", []).append(t)

    def walk(parent: str, depth: int) -> list[tuple[Ticket, int]]:
        return [x for t in below.get(parent, []) for x in [(t, depth), *walk(t.key, depth + 1)]]

    return walk("", 0)


def main() -> int:
    parser = argparse.ArgumentParser(prog="relnotes-app", description="Open the app.")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-open", action="store_true", help="don't open a browser window")
    parser.add_argument(
        "--writer", choices=list(WRITERS),
        help="how Claude is reached (default: api). If set, it also writes the sample company's notes",
    )
    args = parser.parse_args()
    load_dotenv(".env")
    server = make_server("127.0.0.1", args.port, create_app(args.writer), threaded=True)
    url = f"http://localhost:{args.port}"
    print(f"Release notes app: {url} (press Ctrl+C to stop)", flush=True)
    if not args.no_open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0
