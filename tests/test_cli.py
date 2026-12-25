import httpx2 as httpx
import pytest

from relnotes import cli, demo
from relnotes.config import ConfigError, load_config

SETTINGS = {
    "ATLASSIAN_SITE": "team.atlassian.net/wiki",
    "ATLASSIAN_EMAIL": "a@b.example",
    "ATLASSIAN_API_TOKEN": "token",
    "JIRA_PROJECT": "SHELF",
    "CONFLUENCE_SPACE": "PROD",
}


@pytest.fixture
def real_run(site, monkeypatch):
    """Run without --demo, with the fake site standing in for Atlassian."""
    client = cli.Atlassian
    monkeypatch.setattr(cli, "Atlassian", lambda *a: client(*a[:3], httpx.MockTransport(site)))
    monkeypatch.setattr(cli, "load_config", lambda **_: demo.CONFIG)
    monkeypatch.setattr(cli, "ApiWriter", demo.SavedWriter)
    return site


def test_demo_writes_both_previews(tmp_path, capsys):
    assert cli.main([demo.VERSION, "--demo", "--out", str(tmp_path)]) == 0
    assert {p.name for p in tmp_path.iterdir()} == {"2.4.0-internal.html", "2.4.0-external.html"}
    out = capsys.readouterr().out
    assert "saved sample" in out and "draft:" not in out


def test_run_creates_two_drafts(tmp_path, real_run):
    assert cli.main([demo.VERSION, "--out", str(tmp_path)]) == 0
    assert [p["title"] for p in real_run.created] == [
        "Shelfmark 2.4.0 release notes (internal)",
        "Shelfmark 2.4.0 release notes",
    ]
    assert {p["status"] for p in real_run.created} == {"draft"}


def test_dry_run_creates_nothing(tmp_path, real_run):
    assert cli.main([demo.VERSION, "--dry-run", "--out", str(tmp_path)]) == 0
    assert real_run.created == []


def test_leaking_external_notes_are_not_sent(tmp_path, real_run, monkeypatch, capsys):
    class Leaky(demo.SavedWriter):
        def external(self, release):
            notes = super().external(release)
            notes.summary += " See SHELF-207."
            return notes

    monkeypatch.setattr(cli, "ApiWriter", Leaky)
    assert cli.main([demo.VERSION, "--out", str(tmp_path)]) == 2
    assert [p["title"] for p in real_run.created] == ["Shelfmark 2.4.0 release notes (internal)"]
    assert "SHELF-207" in capsys.readouterr().err


def test_settings():
    config = load_config(SETTINGS)
    assert config.site == "https://team.atlassian.net"
    assert config.product == "SHELF"
    with pytest.raises(ConfigError, match="ATLASSIAN_API_TOKEN"):
        load_config({**SETTINGS, "ATLASSIAN_API_TOKEN": ""})
    with pytest.raises(ConfigError, match="https"):
        load_config({**SETTINGS, "ATLASSIAN_SITE": "http://team.atlassian.net"})
