"""The website has no app behind it, so everything a visitor can reach has to be among its files."""

import json
import re

import pytest
from build_site import build

from relnotes import app as web
from relnotes import demo


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    out = tmp_path_factory.mktemp("website") / "site"
    build(out)
    return out


def answer(site, name):
    return json.loads((site / "answers" / f"{name}.json").read_text())


def names(site):
    return answer(site, "index")["answers"]


def test_there_is_nowhere_to_enter_sign_in_details(site):
    page = (site / "index.html").read_text()
    assert "<form id=\"release-form\"" in page and "connect-form" not in page
    assert not re.search(r"password|api token|type=\"email\"", page, re.IGNORECASE)


def test_the_tour_can_be_skipped_and_played_again(site):
    page = (site / "index.html").read_text()
    assert (site / "tour.js").is_file()
    assert "Skip tour</button>" in page and "Show me around</button>" in page


def test_every_link_leads_to_a_file(site):
    checked = 0
    for file in site.rglob("*.html"):
        for url in re.findall(r'(?:href|src)="([^"]+)"', file.read_text()):
            if url.startswith(("https://github.com/", "#")):
                continue
            name, _, anchor = url.partition("#")
            target = (file.parent / name).resolve()
            assert not url.startswith("/") and target.is_file(), f"{file.name} links to {url}"
            assert not anchor or f'id="{anchor}"' in target.read_text(), f"{file.name} links to {url}"
            checked += 1
    assert checked > 500


def test_links_in_the_documents_lead_to_a_file(site):
    checked = 0
    for name in names(site):
        text = json.dumps(answer(site, name)).replace('\\"', '"')
        links = re.findall(r'href="([^"#]+)', text)
        assert all((site / link).is_file() for link in links), name
        assert '"/sample' not in text
        checked += len(links)
    assert checked > 300


def test_every_choice_has_an_answer(site):
    versions = {k: [v["name"] for v in vs] for k, vs in demo.FakeSite().versions.items()}
    expected = {f"incident_{demo.INCIDENT}"}
    for project, found in versions.items():
        expected |= {f"week_{project}_{demo.WEEK_ENDING}", f"auto_{project}_internal-only", f"auto_{project}_all"}
        for version in found:
            expected |= {f"change_{project}_{version}"}
            expected |= {f"release_{project}_{version}_{labels}" for labels in ("internal-only", "all")}
    for labels in ("internal-only", "all"):
        expected |= {f"release_SHELF_2.4.0_{labels}_{extra}" for extra in ("SHELF-198", "90104", "SHELF-198_90104")}
    assert set(names(site)) == expected


def test_no_other_label_changes_a_release():
    # website.js only looks for this one.
    released = [i["fields"]["labels"] for i in demo.FakeSite().issues if i["fields"]["fixVersions"]]
    assert {label for labels in released for label in labels} == {"internal-only"}


def test_answers_are_what_the_app_says(site):
    http = web.create_app().test_client()
    session = {"X-Session": http.post("/api/connect", json={"kind": "sample"}).json["session"]}

    def ask(path, **data):
        return http.post(f"/api/{path}", json=data, headers=session).json

    found = ask("collect", project="PAY", product="Fernway Payments", version="1.8.0", labels="internal-only")
    saved = answer(site, "release_PAY_1.8.0_internal-only")
    assert saved["found"] == found
    for audience in ("external", "internal"):
        notes = ask("write", audience=audience)
        assert {**saved["notes"][audience], "html": ""} == {**notes, "html": ""}
        plain = [re.sub(r"<[^>]+>", "", x["html"]) for x in (saved["notes"][audience], notes)]
        assert plain[0] == plain[1]
        assert (site / saved["drafts"][audience]).read_text().count("Unpublished draft") == 1


def test_customers_never_see_the_hidden_tickets(site):
    text = json.dumps(answer(site, "release_BOOK_3.2.0_internal-only")["notes"]["external"])
    assert "BOOK-44" not in text and "reminders_new_queue" not in text


def test_automatic_drafts_are_saved_too(site):
    for project, version in answer(site, "index")["can_release"].items():
        [found] = answer(site, f"auto_{project}_internal-only")["found"]
        assert (found["version"], found["problem"]) == (version, "")
        assert all((site / url).is_file() for url in found["created"].values()) and len(found["created"]) == 2


def test_building_twice_gives_the_same_website(site, tmp_path):
    build(tmp_path / "again")
    files = {f.relative_to(site) for f in site.rglob("*") if f.is_file()}
    assert files == {f.relative_to(tmp_path / "again") for f in (tmp_path / "again").rglob("*") if f.is_file()}
    assert all((site / f).read_bytes() == (tmp_path / "again" / f).read_bytes() for f in files)


def test_other_folders_are_not_replaced(tmp_path):
    (tmp_path / "notes.txt").write_text("mine")
    with pytest.raises(SystemExit):
        build(tmp_path)
    assert (tmp_path / "notes.txt").exists()
