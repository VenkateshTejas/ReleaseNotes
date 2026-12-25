import json

import httpx2 as httpx
import pytest

from relnotes import demo, watch
from relnotes.atlassian import AtlassianError
from relnotes.config import ConfigError
from relnotes.watch import Memory, Watcher
from relnotes.writer import WriterError

BOTH = {"Shelfmark 2.4.0 release notes", "Shelfmark 2.4.0 release notes (internal)"}


@pytest.fixture
def make(client):
    def build(memory=None, writer=demo.SavedWriter):
        return Watcher(
            client, writer, memory or Memory(), project="SHELF", product="Shelfmark",
            space_id="7001", internal_labels=frozenset({"internal-only"}),
        )

    return build


def titles(site):
    return [p["title"] for p in site.created]


class Broken:
    """A writer that can't reach Claude."""

    def external(self, release):
        raise WriterError("Claude is unavailable.")

    internal = external


def test_a_release_creates_both_drafts_once(site, make):
    watcher = make()
    assert watcher.start() == 0
    assert list(watcher.check()) == []
    site.release("SHELF")
    [outcome] = watcher.check()
    assert (outcome.version, outcome.problem) == ("2.4.0", "")
    assert set(titles(site)) == BOTH and len(site.created) == 2
    assert {p["status"] for p in site.created} == {"draft"}
    assert list(watcher.check()) == []
    assert len(site.created) == 2


def test_versions_released_before_watching_are_ignored(site, make):
    site.release("SHELF")
    watcher = make()
    assert watcher.start() == 1
    assert list(watcher.check()) == []
    assert site.created == []


def test_a_restart_repeats_nothing_and_misses_nothing(site, make, tmp_path):
    path = tmp_path / "memory.json"
    make(Memory(path)).start()
    site.release("SHELF")  # while nothing was running
    restarted = make(Memory(path))
    assert restarted.start() is None
    assert len(list(restarted.check())) == 1
    again = make(Memory(path))
    again.start()
    assert list(again.check()) == []
    assert len(site.created) == 2


def test_failures_are_retried_three_times(site, make):
    watcher = make(writer=Broken)
    watcher.start()
    site.release("SHELF")
    problems = [outcome.problem for _ in range(5) for outcome in watcher.check()]
    assert len(problems) == 3
    assert "will be tried again" in problems[0] and "won't be tried again" in problems[2]
    assert site.created == []


def test_a_retry_keeps_the_draft_that_worked(site, make, monkeypatch):
    watcher = make()
    watcher.start()
    site.release("SHELF")
    create, calls = watcher.client.create_draft, []

    def second_fails(*args):
        calls.append(args)
        if len(calls) == 2:
            raise AtlassianError("Confluence is unavailable.")
        return create(*args)

    monkeypatch.setattr(watcher.client, "create_draft", second_fails)
    [first] = watcher.check()
    assert "unavailable" in first.problem and len(first.urls) == 1
    [second] = watcher.check()
    assert second.problem == "" and len(second.urls) == 1
    assert set(titles(site)) == BOTH and len(site.created) == 2


def test_leaking_customer_notes_never_become_a_draft(site, make, monkeypatch):
    monkeypatch.setattr("relnotes.pipeline.find_leaks", lambda *a: ["ticket keys"])
    watcher = make()
    watcher.start()
    site.release("SHELF")
    [outcome] = watcher.check()
    assert "No customer draft was created" in outcome.problem
    assert titles(site) == ["Shelfmark 2.4.0 release notes (internal)"]
    assert list(watcher.check()) == []


def test_a_release_with_nothing_finished(site, make):
    for issue in site.issues:
        issue["fields"]["status"] = {"name": "To Do", "statusCategory": {"key": "new"}}
    watcher = make()
    watcher.start()
    site.release("SHELF")
    [outcome] = watcher.check()
    assert "no finished tickets" in outcome.problem
    assert site.created == [] and list(watcher.check()) == []


def test_all_internal_release_gets_no_customer_draft(site, make):
    for issue in site.issues:
        issue["fields"]["labels"] = ["internal-only"]
    watcher = make()
    watcher.start()
    site.release("SHELF")
    [outcome] = watcher.check()
    assert outcome.problem == ""
    assert titles(site) == ["Shelfmark 2.4.0 release notes (internal)"]


def test_damaged_memory_is_explained(tmp_path):
    path = tmp_path / "memory.json"
    path.write_text("{oops")
    with pytest.raises(ConfigError, match="damaged"):
        Memory(path)


@pytest.fixture
def command(site, monkeypatch, tmp_path):
    client = watch.Atlassian
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(watch, "Atlassian", lambda *a: client(*a[:3], httpx.MockTransport(site)))
    monkeypatch.setattr(watch, "load_config", lambda: demo.CONFIG)
    monkeypatch.setattr(watch, "ApiWriter", demo.SavedWriter)
    return watch.main


def test_command_checks_once(site, command, tmp_path, capsys):
    assert command(["--once"]) == 0
    site.release("SHELF")
    assert command(["--once"]) == 0
    assert command(["--once"]) == 0
    out = capsys.readouterr().out
    assert out.count("Watching SHELF") == 1 and out.count("2.4.0 was released") == 1
    assert out.count("draft: https://") == 2 and len(site.created) == 2
    assert "token" not in (tmp_path / ".relnotes-watch.json").read_text()


def test_command_reports_failure(site, command, monkeypatch):
    assert command(["--once"]) == 0
    monkeypatch.setattr(watch, "ApiWriter", Broken)
    site.release("SHELF")
    assert command(["--once"]) == 1


def test_command_keeps_going_after_a_lost_connection(site, command, monkeypatch, capsys):
    waits = []
    real = watch.Watcher.check

    def check(self):
        if len(waits) == 1:
            raise AtlassianError("No connection.")
        return real(self)

    def sleep(seconds):
        waits.append(seconds)
        if len(waits) == 2:
            site.release("SHELF")
        if len(waits) == 4:
            raise KeyboardInterrupt

    monkeypatch.setattr(watch.Watcher, "check", check)
    monkeypatch.setattr(watch.time, "sleep", sleep)
    assert command(["--every", "2"]) == 0
    assert waits == [120] * 4 and len(site.created) == 2
    assert "Couldn't check Jira: No connection." in capsys.readouterr().err


def test_two_watchers_cannot_share_a_memory_file(command, tmp_path, capsys):
    pytest.importorskip("fcntl")
    with watch.only_one(tmp_path / ".relnotes-watch.json"):
        assert command(["--once"]) == 1
    assert "already using" in capsys.readouterr().err
    assert command(["--once"]) == 0


def test_time_between_checks_has_a_minimum(command):
    for value in ("0", "nan", "x"):
        with pytest.raises(SystemExit):
            command(["--every", value])


def test_memory_is_kept_per_site_and_project(site, make, tmp_path):
    path = tmp_path / "memory.json"
    make(Memory(path)).start()
    assert list(json.loads(path.read_text())) == ["https://fernway.example SHELF"]
