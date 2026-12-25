"""A small client for the parts of Jira Cloud and Confluence Cloud this tool uses."""

from __future__ import annotations

import re
import time
from collections.abc import Iterable, Iterator
from typing import Any
from urllib.parse import parse_qs, quote, urlsplit

import httpx2 as httpx

from relnotes.models import Page, Ticket
from relnotes.text import adf_to_text, storage_to_text

FIELDS = [
    "summary", "issuetype", "status", "priority", "labels", "components", "description", "parent",
    "fixVersions",
]
KEYS_PER_SEARCH = 100
TICKET_KEY = re.compile(r"[A-Z][A-Z0-9_]+-\d+")


class AtlassianError(Exception):
    """Jira or Confluence refused a request, or could not be reached."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


def ticket_key(value: str) -> str:
    """Read a ticket key from `ABC-12` or a link to the ticket."""
    path = urlsplit(value).path if "://" in value else value
    candidate = path.rstrip("/").rsplit("/", 1)[-1].strip().upper()
    if not TICKET_KEY.fullmatch(candidate):
        raise ValueError(f"{value!r} is not a Jira ticket key or link")
    return candidate


def page_id(value: str, site: str) -> str | None:
    """Read a page ID from a Confluence link on `site`. Return None for any other link."""
    if value.isdigit():
        return value
    parts = urlsplit(value)
    if parts.netloc.lower() != urlsplit(site).netloc.lower() or not parts.path.startswith("/wiki/"):
        return None
    match = re.search(r"/pages/(?:edit-v2/)?(\d+)", parts.path)
    if match:
        return match.group(1)
    from_query = parse_qs(parts.query).get("pageId", [""])[0]
    return from_query if from_query.isdigit() else None


class Atlassian:
    def __init__(
        self,
        site: str,
        email: str,
        api_token: str,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.site = site
        self._http = httpx.Client(
            base_url=site,
            auth=(email, api_token),
            headers={"Accept": "application/json"},
            timeout=30,
            transport=transport,
        )

    def __enter__(self) -> Atlassian:
        return self

    def __exit__(self, *exc: object) -> None:
        self._http.close()

    def check_sign_in(self) -> None:
        """Fail if the sign-in is wrong. Other requests may just return nothing in that case."""
        self._request("GET", "/rest/api/3/myself")

    # --- Jira ---

    def projects(self) -> list[dict[str, str]]:
        found = self._pages_of("/rest/api/3/project/search")
        return [{"key": p["key"], "name": p["name"]} for p in found]

    def versions(self, project: str) -> list[dict[str, Any]]:
        """Fix versions, with unreleased ones first and then the most recent."""
        found = [
            v for v in self._pages_of(f"/rest/api/3/project/{quote(project)}/version")
            if not v.get("archived")
        ]
        found.sort(key=lambda v: v.get("releaseDate") or "", reverse=True)
        found.sort(key=lambda v: bool(v.get("released")))
        return [
            {"id": v["id"], "name": v["name"], "date": v.get("releaseDate") or "", "released": bool(v.get("released"))}
            for v in found
        ]

    def _pages_of(self, path: str) -> Iterator[dict]:
        start = 0
        while True:
            data = self._request("GET", path, params={"startAt": start, "maxResults": 50})
            values = data.get("values", [])
            yield from values
            start += len(values)
            if data.get("isLast", True) or not values:
                return

    def tickets_in_version(self, project: str, version: str) -> list[Ticket]:
        jql = f"project = {_quote(project)} AND fixVersion = {_quote(version)} ORDER BY key"
        return list(self._search(jql))

    def tickets_by_key(self, keys: Iterable[str]) -> list[Ticket]:
        return self._search_keys("key", keys)

    def children(self, keys: Iterable[str]) -> list[Ticket]:
        """Tickets directly below these ones: an epic's stories, or a story's sub-tasks."""
        return self._search_keys("parent", keys)

    def _search_keys(self, field: str, keys: Iterable[str]) -> list[Ticket]:
        keys, found = list(keys), []
        for i in range(0, len(keys), KEYS_PER_SEARCH):
            some = ", ".join(map(_quote, keys[i : i + KEYS_PER_SEARCH]))
            found += self._search(f"{field} in ({some}) ORDER BY key")
        return found

    def _search(self, jql: str) -> Iterator[Ticket]:
        body: dict = {"jql": jql, "fields": FIELDS, "maxResults": 100}
        while True:
            data = self._request("POST", "/rest/api/3/search/jql", json=body)
            for issue in data.get("issues", []):
                yield self._ticket(issue)
            token = data.get("nextPageToken")
            if data.get("isLast") or not token:
                return
            body["nextPageToken"] = token

    def _ticket(self, issue: dict) -> Ticket:
        f = issue["fields"]
        description, links = adf_to_text(f.get("description"))
        status = f.get("status") or {}
        return Ticket(
            key=issue["key"],
            summary=f.get("summary") or "",
            type=(f.get("issuetype") or {}).get("name", ""),
            status=status.get("name", ""),
            done=(status.get("statusCategory") or {}).get("key") == "done",
            url=f"{self.site}/browse/{issue['key']}",
            priority=(f.get("priority") or {}).get("name", ""),
            labels=tuple(f.get("labels") or ()),
            components=tuple(c["name"] for c in f.get("components") or ()),
            description=description,
            links=tuple(links),
            parent=(f.get("parent") or {}).get("key", ""),
            is_subtask=bool((f.get("issuetype") or {}).get("subtask")),
            versions=tuple(v["name"] for v in f.get("fixVersions") or ()),
        )

    def remote_links(self, key: str) -> list[str]:
        """URLs in the ticket's "Confluence content" and "web links" sections."""
        data = self._request("GET", f"/rest/api/3/issue/{quote(key)}/remotelink")
        return [url for link in data if (url := (link.get("object") or {}).get("url"))]

    # --- Confluence ---

    def page(self, id: str) -> Page:
        data = self._request("GET", f"/wiki/api/v2/pages/{id}", params={"body-format": "storage"})
        markup = ((data.get("body") or {}).get("storage") or {}).get("value", "")
        return Page(
            id=str(data["id"]),
            title=data.get("title") or "Untitled",
            url=self._page_url(data, "webui"),
            text=storage_to_text(markup),
        )

    def spaces(self) -> list[dict[str, str]]:
        found, path = [], "/wiki/api/v2/spaces?status=current&limit=250"
        while path:
            data = self._request("GET", path)
            found += [{"id": s["id"], "key": s["key"], "name": s["name"]} for s in data.get("results", [])]
            path = (data.get("_links") or {}).get("next")
        return sorted(found, key=lambda s: s["name"].lower())

    def space_id(self, key: str) -> str:
        data = self._request("GET", "/wiki/api/v2/spaces", params={"keys": key})
        for space in data.get("results", []):
            if space.get("key", "").lower() == key.lower():
                return space["id"]
        raise AtlassianError(f"No Confluence space with the key {key!r} that you can see")

    def create_draft(
        self, space_id: str, title: str, markup: str, parent_id: str | None = None
    ) -> str:
        """Create an unpublished page and return a link to edit it."""
        body = {
            "spaceId": space_id,
            "status": "draft",  # the API publishes straight away without this
            "title": title,
            "body": {"representation": "storage", "value": markup},
        }
        if parent_id:
            body["parentId"] = parent_id
        return self._page_url(self._request("POST", "/wiki/api/v2/pages", json=body), "editui")

    def _page_url(self, data: dict, kind: str) -> str:
        links = data.get("_links") or {}
        path = links.get(kind) or links.get("webui") or f"/pages/viewpage.action?pageId={data['id']}"
        return f"{links.get('base') or self.site + '/wiki'}{path}"

    # --- HTTP ---

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        for attempt in range(4):
            try:
                response = self._http.request(method, path, **kwargs)
            except httpx.HTTPError as e:
                raise AtlassianError(
                    f"Could not reach {self.site}. Check the site address and your internet connection."
                ) from e
            # A 429 was not processed, so repeating it can't create a second page.
            if response.status_code != 429 or attempt == 3:
                break
            wait = response.headers.get("Retry-After", "")
            time.sleep(min(int(wait), 60) if wait.isdigit() else 2**attempt)

        if response.is_success:
            try:
                return response.json()
            except ValueError as e:
                raise AtlassianError(f"{self.site} did not answer with JSON") from e
        if response.status_code == 401 and path.startswith("/wiki/"):
            # Jira is always asked first, so the email address and token are right.
            message = (
                f"Jira accepted the sign-in, but Confluence didn't. Check that {self.site} has Confluence "
                "and that this account can use it."
            )
        elif response.status_code == 401:
            message = "Atlassian rejected the sign-in. Check the email address and API token."
        else:
            product = "Confluence" if path.startswith("/wiki/") else "Jira"
            message = f"{product} refused the request ({response.status_code}): {_error_detail(response)}"
        raise AtlassianError(message, response.status_code)


def _quote(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _error_detail(response: httpx.Response) -> str:
    """Jira and Confluence describe errors in different shapes."""
    try:
        data = response.json()
    except ValueError:
        return response.reason_phrase or "no details given"
    if not isinstance(data, dict):
        return str(data)[:300]
    messages = list(data.get("errorMessages") or [])
    if isinstance(data.get("errors"), dict):
        messages += data["errors"].values()
    elif isinstance(data.get("errors"), list):
        messages += [e.get("title") or e.get("detail") or str(e) for e in data["errors"] if isinstance(e, dict)]
    if data.get("message"):
        messages.append(data["message"])
    return "; ".join(map(str, messages)) or "no details given"
