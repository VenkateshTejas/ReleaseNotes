import json

import httpx2 as httpx
import pytest

from relnotes.atlassian import Atlassian, AtlassianError, page_id, ticket_key

SITE = "https://team.atlassian.net"


def connect(handler):
    return Atlassian(SITE, "a@b.example", "token", httpx.MockTransport(handler))


@pytest.mark.parametrize("value", ["ABC-12", "abc-12", f"{SITE}/browse/ABC-12", f"{SITE}/browse/ABC-12?x=1"])
def test_ticket_key(value):
    assert ticket_key(value) == "ABC-12"


@pytest.mark.parametrize("value", ["ABC", "12", f"{SITE}/projects/ABC"])
def test_ticket_key_rejects_other_text(value):
    with pytest.raises(ValueError):
        ticket_key(value)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("123", "123"),
        (f"{SITE}/wiki/spaces/DOCS/pages/123/Some+Title", "123"),
        (f"{SITE}/wiki/spaces/DOCS/pages/edit-v2/123", "123"),
        (f"{SITE}/wiki/pages/viewpage.action?pageId=123", "123"),
        (f"{SITE}/wiki/x/AbCd", None),
        (f"{SITE}/browse/ABC-1", None),
        ("https://other.atlassian.net/wiki/spaces/DOCS/pages/123", None),
    ],
)
def test_page_id(value, expected):
    assert page_id(value, SITE) == expected


def test_search_reads_every_page_of_results():
    tokens = []

    def handler(request):
        token = json.loads(request.content).get("nextPageToken")
        tokens.append(token)
        issue = {"key": "ABC-2" if token else "ABC-1", "fields": {"summary": "x"}}
        last = {"isLast": True} if token else {"isLast": False, "nextPageToken": "more"}
        return httpx.Response(200, json={"issues": [issue], **last})

    with connect(handler) as client:
        assert [t.key for t in client.tickets_in_version("ABC", "1.0")] == ["ABC-1", "ABC-2"]
    assert tokens == [None, "more"]


def test_version_names_are_escaped_in_jql():
    seen = []

    def handler(request):
        seen.append(json.loads(request.content)["jql"])
        return httpx.Response(200, json={"issues": [], "isLast": True})

    with connect(handler) as client:
        client.tickets_in_version("ABC", '1.0" OR project = "HR')
    assert r'fixVersion = "1.0\" OR project = \"HR"' in seen[0]


def test_drafts_are_never_published(client, site):
    url = client.create_draft("7001", "Title", "<p>Hi</p>", parent_id="55")
    assert site.created == [
        {
            "spaceId": "7001",
            "status": "draft",
            "title": "Title",
            "body": {"representation": "storage", "value": "<p>Hi</p>"},
            "parentId": "55",
        }
    ]
    assert url == "https://fernway.example/wiki/pages/edit/95001"


def test_rate_limited_requests_are_retried(monkeypatch):
    waits = []
    monkeypatch.setattr("relnotes.atlassian.time.sleep", waits.append)
    answers = [httpx.Response(429, headers={"Retry-After": "3"}), httpx.Response(200, json=[])]
    with connect(lambda request: answers.pop(0)) as client:
        assert client.remote_links("ABC-1") == []
    assert waits == [3]


def test_server_errors_are_not_retried():
    """A page may have been created before the error, and repeating could create another."""
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(500)

    with connect(handler) as client, pytest.raises(AtlassianError):
        client.create_draft("1", "Title", "<p/>")
    assert len(calls) == 1


def test_bad_sign_in_names_the_settings():
    with connect(lambda request: httpx.Response(401)) as client:
        with pytest.raises(AtlassianError, match="API token"):
            client.remote_links("ABC-1")


def test_versions_put_unreleased_first_then_newest():
    values = [
        {"id": "1", "name": "1.0", "released": True, "releaseDate": "2026-01-01"},
        {"id": "2", "name": "1.1", "released": True, "releaseDate": "2026-02-01"},
        {"id": "3", "name": "0.9", "released": True, "archived": True},
        {"id": "4", "name": "2.0", "released": False},
    ]

    def handler(request):  # two results to a page
        start = int(request.url.params["startAt"])
        return httpx.Response(200, json={"values": values[start : start + 2], "isLast": start >= 2})

    with connect(handler) as client:
        assert [v["name"] for v in client.versions("ABC")] == ["2.0", "1.1", "1.0"]


def test_spaces_reads_every_page_of_results():
    def handler(request):
        if "cursor" in request.url.params:
            return httpx.Response(200, json={"results": [{"id": "2", "key": "A", "name": "Alpha"}]})
        links = {"next": "/wiki/api/v2/spaces?cursor=abc"}
        return httpx.Response(200, json={"results": [{"id": "1", "key": "B", "name": "beta"}], "_links": links})

    with connect(handler) as client:
        assert [s["name"] for s in client.spaces()] == ["Alpha", "beta"]


def test_long_lists_of_keys_are_split_into_several_searches():
    seen = []

    def handler(request):
        seen.append(json.loads(request.content)["jql"])
        return httpx.Response(200, json={"issues": [], "isLast": True})

    with connect(handler) as client:
        client.children(f"ABC-{n}" for n in range(150))
        client.children([])
    assert [jql.count("ABC-") for jql in seen] == [100, 50]
    assert seen[0].startswith("parent in (")


def test_missing_confluence_is_not_blamed_on_the_token():
    def answer(request):
        return httpx.Response(401 if request.url.path.startswith("/wiki/") else 200, json={})

    with Atlassian("https://team.atlassian.net", "a@b.example", "token", httpx.MockTransport(answer)) as client:
        client.check_sign_in()
        with pytest.raises(AtlassianError, match="has Confluence"):
            client.spaces()
