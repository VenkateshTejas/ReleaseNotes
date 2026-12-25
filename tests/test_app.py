import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from relnotes import app as web
from relnotes import demo


@pytest.fixture(autouse=True)
def no_saved_settings(monkeypatch):
    for name in ("SITE", "EMAIL", "API_TOKEN"):
        monkeypatch.delenv(f"ATLASSIAN_{name}", raising=False)
    monkeypatch.delenv("INTERNAL_LABELS", raising=False)


@pytest.fixture
def http():
    return web.create_app().test_client()


@pytest.fixture
def post(http):
    """Send requests as a page connected to the sample company would."""
    site = http.post("/api/connect", json={"kind": "sample"}).json

    def send(path, **data):
        return http.post(f"/api/{path}", json=data, headers={"X-Session": site["session"]})

    send.site = site
    return send


RELEASE = {"project": "SHELF", "product": "Shelfmark", "version": demo.VERSION, "labels": "internal-only"}


def test_connecting_lists_what_can_be_picked(post):
    assert [p["key"] for p in post.site["projects"]] == ["BOOK", "PAY", "MOB", "SHELF"]
    assert [v["name"] for v in post("versions", project="BOOK").json["versions"]] == ["3.2.0", "3.3.0", "3.1.0"]
    assert [s["key"] for s in post.site["spaces"]] == ["PROD", "SUP"]
    assert post("versions", project="SHELF").json["versions"][0]["name"] == demo.VERSION


def test_full_run_with_the_sample_company(post):
    release = post("collect", **RELEASE, tickets=demo.EXTRA_TICKET, pages=demo.EXTRA_PAGE).json
    states = {t["key"]: t["state"] for t in release["tickets"]}
    assert (states["SHELF-201"], states["SHELF-207"], states["SHELF-208"]) == ("both", "internal", "left out")
    for audience in ("external", "internal"):
        notes = post("write", audience=audience).json
        assert (notes["leaks"], notes["missing"], notes["unknown"]) == ([], [], [])
        assert 'data-tickets="SHELF-201"' in notes["html"]
        assert post("draft", audience=audience, space="7001").json["url"].startswith("/sample/confluence/95")


def test_pages_sent_to_confluence_have_no_tracing_marks(post, monkeypatch):
    sent = []
    monkeypatch.setattr(web.Atlassian, "create_draft", lambda self, space, title, markup: sent.append(markup))
    post("collect", **RELEASE)
    post("write", audience="external")
    post("draft", audience="external", space="7001")
    assert "data-tickets" not in sent[0] and "SHELF-" not in sent[0]


def test_leaking_notes_cannot_become_a_draft(post, monkeypatch):
    monkeypatch.setattr("relnotes.pipeline.find_leaks", lambda *a: ["ticket keys"])
    post("collect", **RELEASE)
    assert post("write", audience="external").json["leaks"] == ["ticket keys"]
    assert post("draft", audience="external", space="7001").status_code == 400


def test_steps_out_of_order_are_refused(post):
    assert post("write", audience="external").status_code == 400
    assert post("draft", audience="external", space="7001").status_code == 400


def test_mistakes_are_explained(http, post):
    assert "not a Jira ticket" in post("collect", **RELEASE, tickets="hello").json["error"]
    assert "Fill in" in http.post("/api/connect", json={"kind": "new", "site": "x"}).json["error"]
    assert http.post("/api/versions", json={}).status_code == 401


def test_other_websites_cannot_use_the_app(http):
    assert http.get("/", headers={"Host": "evil.example"}).status_code == 403
    assert http.post("/api/connect", data={"kind": "sample"}).status_code == 415


def test_page_and_assets_are_served(http):
    for path in ("/", "/app.js", "/tour.js", "/app.css"):
        assert http.get(path).status_code == 200
    assert http.get("/..%2Fapp.py").status_code == 404


def test_children_are_listed_under_their_parent(post):
    tickets = post("collect", **RELEASE).json["tickets"]
    keys = [t["key"] for t in tickets]
    child = tickets[keys.index("SHELF-203")]
    assert keys[keys.index("SHELF-202") + 1] == "SHELF-203"
    assert (child["depth"], child["parent"]) == (1, "SHELF-202")


WATCH = {"on": True, "project": "SHELF", "product": "Shelfmark", "space": "7001", "labels": "internal-only"}


def test_automatic_drafts_are_off_until_turned_on(post):
    assert post("check").status_code == 400
    post("collect", **RELEASE)
    post("release-sample")
    assert post("check").status_code == 400


def test_automatic_drafts_with_the_sample_company(post):
    assert post("watch", **WATCH).json == {"on": True, "can_release": "2.4.0"}
    assert post("check").json == {"found": []}
    assert post("release-sample").json == {"released": "2.4.0"}
    [found] = post("check").json["found"]
    assert (found["version"], found["product"], found["problem"]) == ("2.4.0", "Shelfmark", "")
    assert set(found["created"].values()) == {"/sample/confluence/95001", "/sample/confluence/95002"}
    assert "SHELF-" not in found["notes"]["external"]["title"]
    assert found["notes"]["internal"]["missing"] == []
    assert {t["key"]: t["state"] for t in found["release"]["tickets"]}["SHELF-207"] == "internal"
    assert post("check").json == {"found": []}


def test_automatic_drafts_can_be_turned_off_and_shown_again(post):
    post("watch", **WATCH)
    post("release-sample")
    assert post("watch", on=False).json == {"on": False, "can_release": None}
    assert post("check").status_code == 400
    post("watch", **WATCH)  # the sample goes back to unreleased
    assert post("check").json == {"found": []}
    post("release-sample")
    assert len(post("check").json["found"]) == 1


@pytest.fixture
def real(monkeypatch):
    """Like `post`, but connected as a real site would be. The fake site stands in for Atlassian."""
    site, client = demo.FakeSite(), web.Atlassian
    monkeypatch.setattr(web, "Atlassian", lambda *a: client(*a[:3], demo.transport(site)))
    monkeypatch.setitem(web.WRITERS, "api", demo.SavedWriter)
    app = web.create_app()
    details = {"kind": "new", "site": "team.atlassian.net", "email": "a@b.example", "token": "test"}
    token = app.test_client().post("/api/connect", json=details).json["session"]

    def send(path, **data):
        return app.test_client().post(f"/api/{path}", json=data, headers={"X-Session": token})

    send.site = site
    return send


def test_automatic_drafts_with_a_real_site(real):
    assert real("watch", **WATCH).json == {"on": True, "can_release": None}
    assert real("release-sample").status_code == 400
    assert real("check").json == {"found": []}
    real.site.release("SHELF")
    [found] = real("check").json["found"]
    assert all(url.startswith("https://") for url in found["created"].values())
    assert {p["spaceId"] for p in real.site.created} == {"7001"} and len(real.site.created) == 2


def test_new_internal_labels_apply_while_it_is_on(real):
    real("watch", **WATCH)
    real.site.release("SHELF")  # released just before the settings change
    for issue in real.site.issues:
        issue["fields"]["labels"] = ["secret"]
    real("watch", **{**WATCH, "labels": "secret"})
    [found] = real("check").json["found"]
    assert list(found["created"]) == ["internal"]
    assert {t["state"] for t in found["release"]["tickets"]} <= {"internal", "left out"}


def test_overlapping_checks_create_each_draft_once(real, monkeypatch):
    write = demo.SavedWriter.external

    def slowly(self, release):
        time.sleep(0.2)
        return write(self, release)

    monkeypatch.setattr(demo.SavedWriter, "external", slowly)
    real("watch", **WATCH)
    real.site.release("SHELF")
    with ThreadPoolExecutor() as pool:
        first = pool.submit(real, "check")
        time.sleep(0.05)
        real("watch", **WATCH)
        second = pool.submit(real, "check")
    assert len(first.result().json["found"]) + len(second.result().json["found"]) == 1
    assert len(real.site.created) == 2
