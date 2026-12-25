"""Write the drafts by itself when a version is released in Jira.

This checks Jira on a timer instead of having Jira call in, so it needs no public address and no
Jira admin rights.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

from relnotes.atlassian import Atlassian, AtlassianError
from relnotes.collect import collect
from relnotes.config import ConfigError, load_config
from relnotes.models import Release
from relnotes.pipeline import Audience, Draft, NotesWriter, write_draft
from relnotes.writer import ApiWriter, ClaudeCodeWriter, WriterError

MAX_TRIES = 3


class Memory:
    """Which releases have been dealt with. Kept in a file so a restart doesn't repeat them."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path
        self.projects: dict[str, dict] = {}
        if path and path.exists():
            try:
                self.projects = json.loads(path.read_text(encoding="utf-8"))
            except ValueError as e:
                raise ConfigError(f"{path} is damaged. Delete it to start watching afresh.") from e

    def save(self) -> None:
        if self._path:
            temporary = self._path.with_name(self._path.name + ".tmp")
            temporary.write_text(json.dumps(self.projects, indent=2), encoding="utf-8")
            os.replace(temporary, self._path)


@dataclass
class Outcome:
    """What happened with one newly released version."""

    version: str
    release: Release | None = None
    drafts: dict[Audience, Draft] = field(default_factory=dict)
    urls: dict[Audience, str] = field(default_factory=dict)
    problem: str = ""


@dataclass
class Watcher:
    client: Atlassian
    make_writer: Callable[[], NotesWriter]
    memory: Memory
    project: str
    product: str
    space_id: str
    internal_labels: frozenset[str]
    parents: dict[Audience, str | None] = field(default_factory=dict)

    @property
    def _place(self) -> str:
        return f"{self.client.site} {self.project}"

    def start(self) -> int | None:
        """Begin watching. Returns how many past releases are ignored, or None if already begun."""
        if self._place in self.memory.projects:
            return None
        released = self._released()
        self.memory.projects[self._place] = {
            v["id"]: {"name": v["name"], "done": True, "tries": 0, "drafts": {}} for v in released
        }
        self.memory.save()
        return len(released)

    def check(self) -> Iterator[Outcome]:
        """Create drafts for every version released since the last check."""
        seen = self.memory.projects[self._place]
        for version in self._released():
            entry = seen.setdefault(
                version["id"], {"name": version["name"], "done": False, "tries": 0, "drafts": {}}
            )
            if not entry["done"]:
                yield self._handle(version["name"], entry)

    def _released(self) -> list[dict]:
        return [v for v in self.client.versions(self.project) if v["released"]]

    def _handle(self, version: str, entry: dict) -> Outcome:
        entry["tries"] += 1
        self.memory.save()  # counts even if the program is stopped halfway
        outcome = Outcome(version)
        try:
            self._create(version, entry, outcome)
            entry["done"] = True
        except (AtlassianError, WriterError) as e:
            entry["done"] = entry["tries"] >= MAX_TRIES
            then = "It won't be tried again." if entry["done"] else "It will be tried again."
            outcome.problem = f"{e} {then}"
        self.memory.save()
        return outcome

    def _create(self, version: str, entry: dict, outcome: Outcome) -> None:
        release = outcome.release = collect(
            self.client, project=self.project, product=self.product, version=version
        )
        if not release.tickets:
            outcome.problem = "It has no finished tickets, so there was nothing to write."
            return
        audiences: list[Audience] = ["external", "internal"]
        if not release.without_labels(self.internal_labels).tickets:
            audiences.remove("external")
        # A retry leaves alone whatever an earlier try already created.
        audiences = [a for a in audiences if a not in entry["drafts"]]
        writer = self.make_writer()
        for audience in audiences:
            outcome.drafts[audience] = write_draft(
                writer, release, audience,
                internal_labels=self.internal_labels, site=self.client.site,
            )
        for audience, draft in outcome.drafts.items():
            if draft.leaks:
                outcome.problem = f"No customer draft was created. Found {'; '.join(draft.leaks)}."
                continue
            outcome.urls[audience] = self.client.create_draft(
                self.space_id, draft.title, draft.markup, self.parents.get(audience)
            )
            entry["drafts"][audience] = outcome.urls[audience]
            self.memory.save()


@contextmanager
def only_one(path: Path) -> Iterator[None]:
    """Stop two watchers from sharing a memory file, which would create every draft twice."""
    try:
        import fcntl
    except ImportError:  # Windows
        yield
        return
    with open(path.with_name(path.name + ".lock"), "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as e:
            raise ConfigError(f"Another watcher is already using {path}") from e
        yield


def _minutes(value: str) -> float:
    number = float(value)
    if not number >= 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return number


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="relnotes-watch",
        description="Create release note drafts by itself when a version is released in Jira. "
        "Reads its settings from .env.",
    )
    parser.add_argument("--every", type=_minutes, default=5, metavar="MINUTES", help="time between checks (default: 5)")
    parser.add_argument("--once", action="store_true", help="check once and stop, for use with a scheduler")
    parser.add_argument("--writer", choices=["api", "claude-code"], default="api", help="how Claude is reached")
    parser.add_argument(
        "--memory", type=Path, default=Path(".relnotes-watch.json"), metavar="FILE",
        help="where finished releases are remembered (default: .relnotes-watch.json)",
    )
    args = parser.parse_args(argv)
    load_dotenv(".env")
    try:
        with only_one(args.memory):
            return _run(args)
    except (ConfigError, AtlassianError, WriterError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 0


def _run(args: argparse.Namespace) -> int:
    config = load_config()
    make_writer = {"api": ApiWriter, "claude-code": ClaudeCodeWriter}[args.writer]
    with Atlassian(config.site, config.email, config.api_token) as client:
        client.check_sign_in()
        watcher = Watcher(
            client, make_writer, Memory(args.memory),
            project=config.project, product=config.product, space_id=client.space_id(config.space),
            internal_labels=config.internal_labels,
            parents={"internal": config.internal_parent_id, "external": config.external_parent_id},
        )
        ignored = watcher.start()
        if ignored is not None:
            print(f"Watching {config.project} from now on. Versions already released ({ignored}) are ignored.", flush=True)
        while True:
            failed = False
            try:
                for outcome in watcher.check():
                    _print(outcome)
                    failed = failed or bool(outcome.problem)
            except AtlassianError as e:  # a lost connection shouldn't end the watch
                print(f"{time.strftime('%H:%M')} Couldn't check Jira: {e}", file=sys.stderr, flush=True)
                failed = True
            if args.once:
                return 1 if failed else 0
            time.sleep(args.every * 60)


def _print(outcome: Outcome) -> None:
    print(f"{time.strftime('%H:%M')} {outcome.version} was released.")
    for audience, url in outcome.urls.items():
        print(f"  {audience.capitalize()} draft: {url}")
    if outcome.problem:
        print(f"  Problem: {outcome.problem}")
    sys.stdout.flush()
