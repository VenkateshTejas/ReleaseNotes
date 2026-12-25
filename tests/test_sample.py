"""The sample company: every product and release has to work without Jira, Confluence or Claude."""

import re

import pytest

from relnotes import app as web
from relnotes import cli, demo

HIDDEN = frozenset({"internal-only"})
RELEASES = [  # project, version, tickets for the team, for customers, left out, pages
    ("BOOK", "3.1.0", 6, 6, 0, 0),
    ("BOOK", "3.2.0", 16, 14, 3, 2),
    ("PAY", "1.7.0", 6, 6, 0, 0),
    ("PAY", "1.8.0", 15, 13, 4, 2),
    ("MOB", "5.0.0", 6, 6, 0, 0),
    ("MOB", "5.1.0", 15, 13, 3, 2),
    ("SHELF", "2.4.0", 7, 6, 1, 3),
]


@pytest.fixture
def http():
    return web.create_app().test_client()


@pytest.fixture
def post(http):
    token = http.post("/api/connect", json={"kind": "sample"}).json["session"]
    return lambda path, **data: http.post(f"/api/{path}", json=data, headers={"X-Session": token})


def read(post, project, version):
    name = demo.FakeSite().projects[project]
    return post("collect", project=project, product=name, version=version, labels="internal-only").json


@pytest.mark.parametrize("project, version, team, customers, left_out, pages", RELEASES)
def test_every_release_is_written_and_saved(http, post, project, version, team, customers, left_out, pages):
    release = read(post, project, version)
    states = [t["state"] for t in release["tickets"]]
    assert (team, customers, left_out) == (len(states) - states.count("left out"), states.count("both"), states.count("left out"))
    assert len(release["pages"]) == pages and release["warnings"] == []
    for audience in ("external", "internal"):
        notes = post("write", audience=audience).json
        assert (notes["leaks"], notes["missing"], notes["unknown"], notes["unsourced"]) == ([], [], [], [])
        assert demo.CONFIG.site not in notes["html"]
        page = http.get(post("draft", audience=audience, space="7001").json["url"])
        assert page.status_code == 200 and "Unpublished draft" in page.text and version in page.text
        links = re.findall(r'href="(/sample/[^"#]+)', notes["html"] + page.text)
        assert all(http.get(link).status_code in (200, 302) for link in set(links))
        assert (f"{project}-" in page.text) == (audience == "internal")


@pytest.mark.parametrize("project, version", [("BOOK", "3.2.0"), ("PAY", "1.8.0"), ("MOB", "5.1.0")])
def test_each_product_can_be_released(post, project, version):
    settings = {"on": True, "project": project, "product": "Product", "space": "7001", "labels": "internal-only"}
    assert post("watch", **settings).json["can_release"] == version
    assert post("check").json == {"found": []}
    post("release-sample")
    [found] = post("check").json["found"]
    assert (found["version"], found["problem"], len(found["created"])) == (version, "", 2)


def test_tickets_without_saved_notes_are_explained(post):
    data = {"project": "BOOK", "product": "Fernway Booking", "labels": "internal-only"}
    post("collect", **data, version="3.3.0", tickets="BOOK-17")
    assert "no saved notes" in post("write", audience="internal").json["error"]
    post("collect", **data, version="3.2.0", tickets="BOOK-17")
    assert post("write", audience="internal").json["missing"] == ["BOOK-17"]


def test_sample_jira_lists_tickets(http):
    assert http.get("/sample/jira").headers["Location"] == "/sample/jira/BOOK"
    page = http.get("/sample/jira/PAY").text
    assert page.count("<tr id=") == 53 and "1.8.0, not released (15)" in page
    assert http.get("/sample/jira/PAY?release=1.8.0").text.count("<tr id=") == 15
    assert "<script" not in http.get("/sample/jira/PAY?release=<script>").text
    assert http.get("/sample/jira/NOPE").status_code == 404
    assert "8 comments" in page and "December 9, 2026, 09:52" in page


def test_sample_confluence_lists_pages_and_drafts(http, post):
    assert "None yet" in http.get("/sample/confluence").text
    read(post, "MOB", "5.1.0")
    post("write", audience="external")
    post("draft", audience="external", space="7001")
    page = http.get("/sample/confluence").text
    assert "Fernway Mobile 5.1.0 release notes" in page and "Offline mode: what works" in page
    assert http.get("/sample/confluence/95001").status_code == 200
    assert http.get("/sample/confluence/95002").status_code == 404


def test_drafts_can_still_be_opened_after_reconnecting(http, post):
    read(post, "MOB", "5.1.0")
    post("write", audience="internal")
    url = post("draft", audience="internal", space="7001").json["url"]
    http.post("/api/connect", json={"kind": "sample"})
    assert http.get(url).status_code == 200


def test_command_line_demo_works_for_each_product(tmp_path, capsys):
    for version in ("3.2.0", "1.8.0", "5.1.0"):
        assert cli.main([version, "--demo", "--out", str(tmp_path)]) == 0
    assert "Reading Fernway Payments 1.8.0" in capsys.readouterr().out


def test_a_missing_sample_page_is_shown_as_a_page(http) -> None:
    answer = http.get("/sample/confluence/95001")
    assert answer.status_code == 404
    assert answer.mimetype == "text/html" and "Drafts are gone once the app restarts" in answer.text
