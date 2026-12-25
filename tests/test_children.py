"""Finding the tickets below a parent, and deciding which belong in the release."""

import json

import pytest

from relnotes.demo import SavedWriter
from relnotes.pipeline import write_draft
from relnotes.writer import build_source

INTERNAL = frozenset({"internal-only"})


@pytest.fixture
def add(site):
    def add_issue(key, parent=None, *, done=True, version=None, labels=(), subtask=False):
        status = {"name": "Done" if done else "In Progress"}
        status["statusCategory"] = {"key": "done" if done else "indeterminate"}
        site.issues.append({"key": key, "fields": {
            "summary": f"Summary of {key}",
            "issuetype": {"name": "Sub-task" if subtask else "Story", "subtask": subtask},
            "status": status,
            "labels": list(labels),
            "fixVersions": [{"name": version}] if version else [],
            "parent": {"key": parent} if parent else None,
        }})

    return add_issue


def covered(release):
    return {t.key for t in release.tickets}


def reasons(release):
    return {x.ticket.key: x.reason for x in release.left_out}


def test_children_are_found_at_every_level(gather, add):
    add("SHELF-300", version="2.4.0")
    add("SHELF-301", "SHELF-300")
    add("SHELF-302", "SHELF-301", subtask=True)
    assert {"SHELF-300", "SHELF-301", "SHELF-302"} <= covered(gather())


def test_a_parent_named_by_hand_brings_its_children(gather, add):
    add("SHELF-300")
    add("SHELF-301", "SHELF-300")
    assert "SHELF-301" not in covered(gather())
    assert "SHELF-301" in covered(gather(extra_tickets=["SHELF-300"]))


def test_a_child_in_another_release_is_left_out_with_everything_below_it(gather, add):
    add("SHELF-300", version="2.4.0")
    add("SHELF-301", "SHELF-300", version="2.3.0")
    add("SHELF-302", "SHELF-301", subtask=True)
    release = gather()
    assert reasons(release)["SHELF-301"] == "in release 2.3.0"
    assert "SHELF-302" not in covered(release) | reasons(release).keys()


def test_finished_stories_in_an_open_epic_are_covered(gather, add):
    add("SHELF-300", version="2.4.0", done=False)
    add("SHELF-301", "SHELF-300")
    release = gather()
    assert "SHELF-301" in covered(release)
    assert reasons(release)["SHELF-300"] == "status is In Progress"


def test_finished_steps_of_an_open_story_are_not(gather, add):
    add("SHELF-300", version="2.4.0", done=False)
    add("SHELF-301", "SHELF-300", subtask=True)
    assert reasons(gather())["SHELF-301"] == "part of SHELF-300, which isn't done"


def test_children_of_an_internal_ticket_are_internal(gather, add):
    add("SHELF-300", version="2.4.0", labels=["Internal-Only"])
    add("SHELF-301", "SHELF-300")
    add("SHELF-302", "SHELF-301", subtask=True)
    release = gather()
    assert {"SHELF-301", "SHELF-302"} <= covered(release)
    assert not {"SHELF-300", "SHELF-301", "SHELF-302"} & covered(release.without_labels(INTERNAL))


def test_an_internal_parent_outside_the_release_still_counts(gather, add):
    add("SHELF-300", labels=["internal-only"])
    add("SHELF-301", "SHELF-300", version="2.4.0")
    release = gather()
    assert "SHELF-300" not in covered(release)
    assert "SHELF-301" not in covered(release.without_labels(INTERNAL))


def test_a_parent_that_cannot_be_read_is_reported(gather, add):
    add("SHELF-300", labels=["internal-only"])
    add("SHELF-301", "SHELF-300", version="2.4.0")
    add("SHELF-302", "SECRET-1", version="2.4.0")
    release = gather()
    assert [w for w in release.warnings if "SECRET-1" in w and "SHELF-302" in w]
    assert "SHELF-301" not in covered(release.without_labels(INTERNAL))


def test_claude_is_told_which_parts_did_not_ship(gather, add):
    add("SHELF-300", version="2.4.0")
    add("SHELF-301", "SHELF-300", done=False)
    add("SHELF-302", "SHELF-300", done=False, labels=["internal-only"])
    release = gather()
    missing = {x["key"] for x in json.loads(build_source(release))["not_in_this_release"]}
    assert missing == {"SHELF-301", "SHELF-302"}
    source = build_source(release.without_labels(INTERNAL))
    assert "SHELF-301" in source and "SHELF-302" not in source


def test_unfinished_children_are_listed_for_the_team_only(gather, add):
    add("SHELF-300", version="2.4.0")
    add("SHELF-301", "SHELF-300", done=False)
    add("SHELF-302", "SHELF-300", version="2.3.0")
    release, options = gather(), {"internal_labels": INTERNAL, "site": "https://fernway.example"}
    team = write_draft(SavedWriter(), release, "internal", **options).markup
    assert "SHELF-301" in team and "SHELF-302" not in team
    assert "SHELF-301" not in write_draft(SavedWriter(), release, "external", **options).markup
