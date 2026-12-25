"""Fernway, a made-up company with its own Jira and Confluence, so the tool runs without accounts.

The fake site answers the same HTTP requests as Atlassian Cloud, so the demo and the tests exercise
the real client code.
"""

from __future__ import annotations

import csv
import json
import re
from dataclasses import replace
from datetime import date
from importlib.resources import files
from typing import TypeVar

import httpx2 as httpx

from relnotes.config import Config
from relnotes.models import ExternalNotes, InternalNotes, NoteItem, Release
from relnotes.reports import Report, Written
from relnotes.writer import WriterError

VERSION = "2.4.0"
EXTRA_TICKET = "SHELF-198"  # shipped in this release, but not in its fix version
EXTRA_PAGE = "https://fernway.example/wiki/spaces/SUP/pages/90104/Support+FAQ"
WEEK_ENDING = date(2026, 12, 18)  # "today" for the sample company
WEEK_VERSION = "3.2.0"  # the product the command line shows a week of is the one with this version
INCIDENT = "PAY-51"
CONFIG = Config(
    site="https://fernway.example",
    email="demo@fernway.example",
    api_token="demo",
    project="SHELF",
    space="PROD",
    product="Shelfmark",
)

Notes = TypeVar("Notes", bound=ExternalNotes)
SPACES = [
    {"id": "7001", "key": "PROD", "name": "Product"},
    {"id": "7002", "key": "SUP", "name": "Support"},
]


def _load(name: str) -> dict:
    return json.loads((files("relnotes") / "demo_data" / name).read_text(encoding="utf-8"))


def fernway() -> dict:
    """The versions and Confluence pages of the three Fernway products."""
    return _load("fernway.json")


def tickets(project: str) -> list[dict[str, str]]:
    """A Fernway product's tickets, as rows of the CSV file that Jira can import."""
    text = (files("relnotes") / "demo_data" / f"{project}.csv").read_text(encoding="utf-8")
    return list(csv.DictReader(text.splitlines()))


def config_for(version: str) -> Config:
    """Settings for whichever sample product has this version."""
    for key, project in fernway()["projects"].items():
        if version in (v["name"] for v in project["versions"]):
            return replace(CONFIG, project=key, product=project["name"])
    return CONFIG


class SavedWriter:
    """Returns sample notes stored with the project. They were not generated on this run."""

    def external(self, release: Release) -> ExternalNotes:
        return _saved("external", ExternalNotes, release)

    def internal(self, release: Release) -> InternalNotes:
        return _saved("internal", InternalNotes, release)

    def report(self, report: Report) -> Written:
        """The saved text covers one week, one incident and each release, without extra tickets."""
        try:
            written = report.schema.model_validate(_load(f"notes/{report.file_name}.json"))
        except FileNotFoundError as e:
            raise WriterError(
                f"The sample has saved text for the week ending {WEEK_ENDING:%B %d, %Y}, the incident {INCIDENT} "
                "and each release, but not for this. With your own site, Claude writes it."
            ) from e
        return written


def _saved(audience: str, schema: type[Notes], release: Release) -> Notes:
    """The notes for this set of tickets, without items about any that weren't collected."""
    keys = {t.key for t in release.tickets}
    project = release.tickets[0].key.rpartition("-")[0]
    extra = "-extra" if EXTRA_TICKET in keys else ""
    try:
        notes = schema.model_validate(_load(f"notes/{project}-{release.version}{extra}-{audience}.json"))
    except FileNotFoundError as e:
        raise WriterError(
            "The sample has no saved notes for these tickets. With your own site, Claude writes them."
        ) from e
    for name, value in notes:
        if isinstance(value, list):
            kept = [x for x in value if not isinstance(x, NoteItem) or keys.issuperset(x.tickets)]
            setattr(notes, name, kept)
    return notes


class FakeSite:
    """Just enough of the Jira and Confluence APIs. Keeps created pages in `created`."""

    def __init__(self) -> None:
        data = _load("site.json")
        incident = _load("incident.json")
        self.issues: list[dict] = data["issues"]
        self.comments: dict[str, list[dict]] = {incident["key"]: [_comment(c) for c in incident["comments"]]}
        self.remote_links: dict[str, list[dict]] = data["remote_links"]
        self.pages: dict[str, dict] = {p["id"]: p for p in data["pages"]}
        self.created: list[dict] = []
        self.projects = {k: p["name"] for k, p in fernway()["projects"].items()} | {"SHELF": "Shelfmark"}
        self.versions = {
            k: [_version(v, f"{n}{i}") for i, v in enumerate(p["versions"], 1)]
            for n, (k, p) in enumerate(fernway()["projects"].items(), 10)
        }
        self.versions["SHELF"] = [_version({"name": VERSION, "date": "2026-12-18", "released": False}, "4001")]
        for key in fernway()["projects"]:
            self.issues += _issues(tickets(key))
        self.issues += _issues(incident["tickets"])
        by_key = {i["key"]: i["fields"] for i in self.issues}
        for key, fields in by_key.items():
            project = key.rpartition("-")[0]
            fields |= {"project": {"key": project, "name": self.projects[project]}, "issuelinks": []}
        for key in incident["related"]:
            relates = {"name": "Relates", "inward": "relates to", "outward": "relates to"}
            by_key[incident["key"]]["issuelinks"].append({"type": relates, "outwardIssue": {"key": key}})
            by_key[key]["issuelinks"].append({"type": relates, "inwardIssue": {"key": incident["key"]}})
        by_summary = {i["fields"]["summary"]: i["key"] for i in self.issues}
        about_incident = incident["page"] | {"ticket": by_key[incident["key"]]["summary"]}
        for page in [*fernway()["pages"], about_incident]:
            url = f"/spaces/PROD/pages/{page['id']}"
            self.pages[page["id"]] = {
                "id": page["id"], "title": page["title"], "body": {"storage": {"value": page["body"]}},
                "_links": {"webui": url, "base": f"{CONFIG.site}/wiki"},
            }
            link = {"object": {"url": f"{CONFIG.site}/wiki{url}", "title": page["title"]}}
            self.remote_links[by_summary[page["ticket"]]] = [link]
        self._as_new = {v["id"]: v["released"] for vs in self.versions.values() for v in vs}

    def next_release(self, project: str) -> str | None:
        """The first version that isn't released yet."""
        return next((v["name"] for v in self.versions.get(project, []) if not v["released"]), None)

    def release(self, project: str) -> str | None:
        name = self.next_release(project)
        for version in self.versions.get(project, []):
            if version["name"] == name:
                version["released"] = True
        return name

    def undo_releases(self) -> None:
        for versions in self.versions.values():
            for version in versions:
                version["released"] = self._as_new[version["id"]]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "POST" and path == "/rest/api/3/search/jql":
            return self._search(json.loads(request.content))
        if match := re.fullmatch(r"/rest/api/3/issue/([^/]+)/remotelink", path):
            return httpx.Response(200, json=self.remote_links.get(match[1], []))
        if match := re.fullmatch(r"/rest/api/3/issue/([^/]+)/comment", path):
            found = self.comments.get(match[1], [])
            return httpx.Response(200, json={"comments": found, "startAt": 0, "total": len(found)})
        if match := re.fullmatch(r"/wiki/api/v2/pages/(\d+)", path):
            page = self.pages.get(match[1])
            return httpx.Response(200, json=page) if page else _error(404, "Not Found")
        if path == "/rest/api/3/myself":
            return httpx.Response(200, json={"displayName": "Demo"})
        if path == "/rest/api/3/project/search":
            found = [{"key": k, "name": name} for k, name in self.projects.items()]
            return httpx.Response(200, json={"values": found, "isLast": True})
        if match := re.fullmatch(r"/rest/api/3/project/([A-Z]+)/version", path):
            return httpx.Response(200, json={"values": self.versions.get(match[1], []), "isLast": True})
        if path == "/wiki/api/v2/spaces":
            wanted = request.url.params.get("keys")
            found = [s for s in SPACES if wanted in (None, s["key"])]
            return httpx.Response(200, json={"results": found})
        if request.method == "POST" and path == "/wiki/api/v2/pages":
            self.created.append(json.loads(request.content))
            id = str(95000 + len(self.created))
            links = {"editui": f"/pages/edit/{id}", "base": f"{CONFIG.site}/wiki"}
            return httpx.Response(200, json={"id": id, "_links": links})
        return _error(404, f"The demo site has no {request.method} {path}")

    def _search(self, body: dict) -> httpx.Response:
        jql = body["jql"]
        if "statusCategory" in jql:
            clauses = jql.removesuffix(" ORDER BY key").split(" AND ")
            found = [i for i in self.issues if all(_matches(i, c) for c in clauses)]
        elif match := re.search(r'fixVersion = "([^"]*)"', jql):
            versions = {v["name"] for i in self.issues for v in i["fields"]["fixVersions"]}
            if match[1] not in versions:
                message = f"The value '{match[1]}' does not exist for the field 'fixVersion'."
                return httpx.Response(400, json={"errorMessages": [message]})
            found = [
                i for i in self.issues
                if match[1] in {v["name"] for v in i["fields"]["fixVersions"]}
            ]
        elif jql.startswith("parent in"):
            parents = re.findall(r'"([^"]+)"', jql)
            found = [i for i in self.issues if (i["fields"].get("parent") or {}).get("key") in parents]
        else:
            keys = re.findall(r'"([^"]+)"', jql)
            by_key = {i["key"]: i for i in self.issues}
            for key in keys:
                if key not in by_key:
                    message = f"An issue with key '{key}' does not exist for field 'key'."
                    return httpx.Response(400, json={"errorMessages": [message]})
            found = [by_key[k] for k in keys]
        return httpx.Response(200, json={"issues": found, "isLast": True})


def _matches(issue: dict, clause: str) -> bool:
    """One condition of a search by status and date."""
    field, operator, value = re.fullmatch(r'(\w+) (=|>=|<) "([^"]*)"', clause).groups()
    f = issue["fields"]
    names = {"To Do": "new", "In Progress": "indeterminate", "Done": "done"}
    if field == "project":
        return f["project"]["key"] == value
    if field == "statusCategory":
        return f["status"]["statusCategory"]["key"] == names[value]
    day = f[{"created": "created", "statusCategoryChangedDate": "statuscategorychangedate"}[field]][:10]
    return day >= value if operator == ">=" else day < value


def _comment(comment: dict) -> dict:
    return {"created": comment["time"], "body": _adf(comment["text"]), "author": {"displayName": "Demo"}}


def _adf(text: str) -> dict:
    """Plain text in the format Jira keeps descriptions and comments in."""
    return {"type": "doc", "version": 1, "content": [{"type": "paragraph", "content": [{"type": "text", "text": text}]}]}


def _moment(value: str, time: str) -> str:
    """A Jira timestamp, from one or from only a day."""
    return value if "T" in value else f"{value}T{time}:00.000-0500"


def _version(version: dict, id: str) -> dict:
    dated = {"releaseDate": version["date"]} if version["date"] else {}
    return {"id": id, "name": version["name"], "released": version["released"], "archived": False} | dated


def _issues(rows: list[dict[str, str]]) -> list[dict]:
    """Tickets in the shape Jira's API returns them."""
    categories = {"Done": "done", "In Progress": "indeterminate", "To Do": "new"}
    keys = {row["Issue ID"]: row["Issue Key"] for row in rows}
    found = []
    for row in rows:
        fields = {
            "summary": row["Summary"],
            "issuetype": {"name": row["Issue Type"], "subtask": row["Issue Type"] == "Sub-task"},
            "status": {"name": row["Status"], "statusCategory": {"key": categories[row["Status"]]}},
            "priority": {"name": row["Priority"]},
            "labels": [row["Labels"]] if row["Labels"] else [],
            "components": [],
            "fixVersions": [{"name": row["Fix Version"]}] if row["Fix Version"] else [],
            "description": _adf(row["Description"]),
            "created": _moment(row["Created"], "09:00"),
            "statuscategorychangedate": _moment(row["Status Changed"], "15:00"),
            "resolution": {"name": "Done"} if row["Status"] == "Done" else None,
        }
        if row["Parent"]:
            fields["parent"] = {"key": keys[row["Parent"]]}
        found.append({"key": row["Issue Key"], "fields": fields})
    return found


def transport(site: FakeSite | None = None) -> httpx.MockTransport:
    return httpx.MockTransport(site or FakeSite())


def _error(status: int, title: str) -> httpx.Response:
    return httpx.Response(status, json={"errors": [{"status": status, "title": title}]})
