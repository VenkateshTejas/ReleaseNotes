"""Fill a new Atlassian site with the made-up Fernway company, to try the tool on.

    .venv/bin/python test-site/fill_site.py            look at the site, change nothing
    .venv/bin/python test-site/fill_site.py --create   add the projects, tickets and pages

Reads the site address, email address and API token from .env. If it stops halfway, run it again: it
carries on and doesn't repeat what is already there.
"""

from __future__ import annotations

import os
import sys
import time

import httpx2 as httpx
from dotenv import load_dotenv

from relnotes import demo
from relnotes.config import ConfigError, normalise_site

SCRUM = "com.pyxis.greenhopper.jira:gh-simplified-scrum-classic"  # company-managed
PROJECTS = demo.fernway()["projects"]
PAGES = demo.fernway()["pages"]
SPACE = ("FERN", "Fernway Product")


class Failed(Exception):
    pass


class Site:
    def __init__(self, address: str, email: str, token: str, transport: httpx.BaseTransport | None = None) -> None:
        self.address = address
        self._http = httpx.Client(base_url=address, auth=(email, token), timeout=60, transport=transport)

    def call(self, method: str, path: str, body: dict | None = None, **params: object) -> dict:
        for attempt in range(6):
            try:
                answer = self._http.request(method, path, json=body, params=params or None)
            except httpx.HTTPError as e:
                raise Failed(f"Lost the connection to {self.address}. Run this again to carry on.") from e
            if answer.status_code != 429:
                break
            wait = answer.headers.get("Retry-After", "")
            time.sleep(min(int(wait), 60) if wait.isdigit() else 2**attempt)
        if answer.status_code == 401 and not path.startswith("/wiki/"):
            raise Failed("Atlassian rejected the sign-in. Check the email address and API token in .env.")
        if not answer.is_success:
            raise Failed(f"{method} {path} failed ({answer.status_code}): {answer.text[:400]}")
        return answer.json() if answer.content else {}

    def search(self, jql: str) -> list[dict]:
        body: dict = {"jql": jql, "fields": ["summary", "status"], "maxResults": 100}
        found: list[dict] = []
        while True:
            data = self.call("POST", "/rest/api/3/search/jql", body)
            found += data.get("issues", [])
            if data.get("isLast") or not data.get("nextPageToken"):
                return found
            body["nextPageToken"] = data["nextPageToken"]

    def projects(self) -> dict[str, dict]:
        return {p["key"]: p for p in self.call("GET", "/rest/api/3/project/search", maxResults=50)["values"]}

    def spaces(self) -> dict[str, dict]:
        try:
            return {s["key"]: s for s in self.call("GET", "/wiki/api/v2/spaces", limit=250)["results"]}
        except Failed as e:
            if any(code in str(e) for code in ("(401)", "(403)", "(404)")):
                raise Failed(f"Confluence isn't on {self.address} yet, or this account can't use it.") from e
            raise


def look(site: Site) -> dict:
    """Report what is on the site. Stops if it can't be filled safely."""
    me = site.call("GET", "/rest/api/3/myself")
    allowed = site.call("GET", "/rest/api/3/mypermissions", permissions="ADMINISTER")
    projects = site.projects()
    print(f"Site: {site.address}")
    print("Jira projects:", ", ".join(f"{p['name']} ({k})" for k, p in projects.items()) or "none")
    try:
        spaces = ", ".join(f"{s['name']} ({k})" for k, s in site.spaces().items()) or "none"
    except Failed as e:  # Jira can still be filled. Run this again for the pages.
        spaces = str(e)
    print("Confluence spaces:", spaces)
    if not allowed["permissions"]["ADMINISTER"]["havePermission"]:
        raise Failed("This account isn't a Jira admin on the site, so it can't create projects.")
    for key, project in PROJECTS.items():
        if key in projects and projects[key]["name"] != project["name"]:
            raise Failed(f"The site already has another project with the key {key}. Use a new, empty site.")
    return me


def fill(site: Site, account: str) -> None:
    tickets = {key: fill_project(site, key, account) for key in PROJECTS}
    add_pages(site, tickets)


def fill_project(site: Site, key: str, account: str) -> dict[str, str]:
    """Create one project with its versions and tickets. Returns ticket keys by summary."""
    name = PROJECTS[key]["name"]
    if key not in site.projects():
        site.call("POST", "/rest/api/3/project", {
            "key": key, "name": name, "projectTypeKey": "software", "projectTemplateKey": SCRUM,
            "leadAccountId": account, "assigneeType": "UNASSIGNED",
        })
    project = site.call("GET", f"/rest/api/3/project/{key}")
    versions = {v["name"]: v for v in site.call("GET", f"/rest/api/3/project/{key}/versions")}
    for v in PROJECTS[key]["versions"]:
        if v["name"] not in versions:
            body = {"name": v["name"], "projectId": int(project["id"])}
            if v["date"]:
                body["releaseDate"] = v["date"]
            versions[v["name"]] = site.call("POST", "/rest/api/3/version", body)

    rows = demo.tickets(key)
    there = {i["fields"]["summary"]: i for i in site.search(f'project = "{key}"')}
    keys = {summary: i["key"] for summary, i in there.items()}
    by_id: dict[str, str] = {}
    moves: dict[tuple[str, str], str] = {}
    for n, row in enumerate(rows, 1):
        summary = row["Summary"]
        if summary not in keys:
            keys[summary] = site.call("POST", "/rest/api/3/issue", {"fields": _fields(key, row, by_id)})["key"]
        by_id[row["Issue ID"]] = keys[summary]
        now = there[summary]["fields"]["status"]["name"] if summary in there else "To Do"
        if row["Status"] != now:
            _move(site, keys[summary], row, moves)
        print(f"\r{name}: {n} of {len(rows)} tickets", end="", flush=True)
    print()
    for v in PROJECTS[key]["versions"]:
        if v["released"] and not versions[v["name"]].get("released"):
            site.call("PUT", f"/rest/api/3/version/{versions[v['name']]['id']}", {"released": True})
    return keys


def _fields(project: str, row: dict[str, str], by_id: dict[str, str]) -> dict:
    text = {"type": "text", "text": row["Description"]}
    fields: dict = {
        "project": {"key": project},
        "issuetype": {"name": row["Issue Type"]},
        "summary": row["Summary"],
        "description": {"type": "doc", "version": 1, "content": [{"type": "paragraph", "content": [text]}]},
        "priority": {"name": row["Priority"]},
    }
    if row["Labels"]:
        fields["labels"] = [row["Labels"]]
    if row["Fix Version"]:
        fields["fixVersions"] = [{"name": row["Fix Version"]}]
    if row["Parent"]:
        fields["parent"] = {"key": by_id[row["Parent"]]}
    return fields


def _move(site: Site, key: str, row: dict[str, str], moves: dict[tuple[str, str], str]) -> None:
    """Change a ticket's status. Tickets of one type share a workflow, so look its steps up once."""
    step = (row["Issue Type"], row["Status"])
    if step not in moves:
        for t in site.call("GET", f"/rest/api/3/issue/{key}/transitions")["transitions"]:
            moves[(row["Issue Type"], t["to"]["name"])] = t["id"]
    if step not in moves:
        raise Failed(f"{key} can't be moved to {row['Status']}. The project may use another workflow.")
    site.call("POST", f"/rest/api/3/issue/{key}/transitions", {"transition": {"id": moves[step]}})


def add_pages(site: Site, tickets: dict[str, dict[str, str]]) -> None:
    key, name = SPACE
    if key not in site.spaces():
        site.call("POST", "/wiki/rest/api/space", {"key": key, "name": name})
    space = site.spaces()[key]["id"]
    for p in PAGES:
        title = p["title"]
        found = site.call("GET", "/wiki/api/v2/pages", title=title, **{"space-id": space})["results"]
        page = found[0] if found else site.call("POST", "/wiki/api/v2/pages", {
            "spaceId": space, "status": "current", "title": title,
            "body": {"representation": "storage", "value": p["body"]},
        })
        url = f"{site.address}/wiki/spaces/{key}/pages/{page['id']}"
        # The global ID makes Jira update the link instead of adding a second one.
        site.call("POST", f"/rest/api/3/issue/{tickets[p['project']][p['ticket']]}/remotelink",
                  {"globalId": url, "object": {"url": url, "title": title}})
    print(f"{name}: {len(PAGES)} pages, each linked to its ticket")


def check(site: Site) -> bool:
    good = True
    for key, project in PROJECTS.items():
        target = next(v["name"] for v in project["versions"] if not v["released"])
        for _ in range(10):  # Jira's search can lag behind by a few seconds
            total = len(site.search(f'project = "{key}"'))
            linked = len(site.search(f'project = "{key}" AND fixVersion = "{target}"'))
            if (total, linked) == (50, 15):
                break
            time.sleep(3)
        good = good and (total, linked) == (50, 15)
        print(f"{project['name']}: {total} tickets, {linked} in {target}")
    return good


def main(argv: list[str]) -> int:
    if argv not in ([], ["--create"]):
        print(__doc__)
        return 2
    load_dotenv(".env")
    values = [os.environ.get(f"ATLASSIAN_{n}", "").strip() for n in ("SITE", "EMAIL", "API_TOKEN")]
    try:
        if not all(values):
            raise Failed("Fill in ATLASSIAN_SITE, ATLASSIAN_EMAIL and ATLASSIAN_API_TOKEN in .env")
        site = Site(normalise_site(values[0]), *values[1:])
        me = look(site)
        if not argv:
            print("Nothing was changed. Add --create to fill this site.")
            return 0
        fill(site, me["accountId"])
        return 0 if check(site) else 1
    except (Failed, ConfigError) as e:
        print(f"\nStopped: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
