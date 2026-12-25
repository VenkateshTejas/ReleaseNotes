"""Command line entry point."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from dotenv import load_dotenv

from relnotes import demo
from relnotes.atlassian import Atlassian, AtlassianError, ticket_key
from relnotes.collect import collect
from relnotes.config import ConfigError, load_config
from relnotes.pipeline import Audience, Draft, write_draft
from relnotes.render import preview
from relnotes.writer import ApiWriter, ClaudeCodeWriter, WriterError


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="relnotes",
        description="Draft internal and external release notes from Jira tickets and Confluence pages.",
    )
    parser.add_argument("version", help="fix version in Jira, for example 2.4.0")
    parser.add_argument(
        "-t", "--ticket", action="append", default=[], metavar="KEY",
        help="also include this ticket (key or link); repeat for more",
    )
    parser.add_argument(
        "-p", "--page", action="append", default=[], metavar="URL",
        help="also read this Confluence page (link or ID); repeat for more",
    )
    parser.add_argument("-o", "--out", type=Path, default=Path("out"), help="folder for local previews")
    parser.add_argument(
        "--dry-run", action="store_true", help="write local previews only; create nothing in Confluence"
    )
    parser.add_argument(
        "--demo", action="store_true",
        help="use the built-in sample company, for example with 3.2.0 or 2.4.0; needs no accounts",
    )
    parser.add_argument(
        "--writer", choices=["api", "claude-code", "sample"],
        help="how the notes are written: the Claude API (default), your Claude Code sign-in, "
        "or the saved sample (default with --demo)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    args.writer = args.writer or ("sample" if args.demo else "api")
    if args.writer == "sample" and not args.demo:
        parser.error("--writer sample only works with --demo")
    try:
        args.ticket = [ticket_key(value) for value in args.ticket]
    except ValueError as e:
        parser.error(str(e))
    load_dotenv(".env")
    try:
        return run(args)
    except (ConfigError, AtlassianError, WriterError) as e:
        hint = ", or add --demo to try the sample data" if isinstance(e, ConfigError) and not args.demo else ""
        print(f"Error: {e}{hint}", file=sys.stderr)
        return 1


def run(args: argparse.Namespace) -> int:
    if args.demo:
        config, transport = demo.config_for(args.version), demo.transport()
    else:
        config, transport = load_config(needs_space=not args.dry_run), None
    writer = {"api": ApiWriter, "claude-code": ClaudeCodeWriter, "sample": demo.SavedWriter}[args.writer]()
    create_drafts = not (args.dry_run or args.demo)

    with Atlassian(config.site, config.email, config.api_token, transport) as client:
        client.check_sign_in()
        # Find a wrong space key now, not after the notes are written.
        space_id = client.space_id(config.space) if create_drafts else ""

        print(f"Reading {config.product} {args.version}...")
        release = collect(
            client,
            project=config.project,
            product=config.product,
            version=args.version,
            extra_tickets=args.ticket,
            extra_pages=args.page,
        )
        if not release.tickets:
            print(f"No finished tickets have the fix version {args.version}.", file=sys.stderr)
            return 1
        visible = release.without_labels(config.internal_labels)
        print(f"  {_count(release.tickets, 'ticket')}, {_count(release.pages, 'Confluence page')}")
        hidden = [t.key for t in release.tickets if t not in visible.tickets]
        if hidden:
            print(f"  Kept out of the external notes by label: {', '.join(hidden)}")
        for left in release.left_out:
            print(f"  Left out: {left.ticket.key} ({left.reason})")
        for warning in release.warnings:
            print(f"  Warning: {warning}")

        if args.writer == "sample":
            print("Using the saved sample notes (choose --writer to have Claude write them)...")
        else:
            print("Writing the notes with Claude...")
        audiences: list[Audience] = ["internal", "external"]
        if not visible.tickets:
            print("  Every ticket is internal, so there are no external notes.")
            audiences.remove("external")
        drafts = [
            write_draft(writer, release, a, internal_labels=config.internal_labels, site=config.site)
            for a in audiences
        ]

        parents = {"internal": config.internal_parent_id, "external": config.external_parent_id}
        args.out.mkdir(parents=True, exist_ok=True)
        for draft in drafts:
            label = draft.audience.capitalize()
            _report(draft)
            path = args.out / f"{_safe(args.version)}-{draft.audience}.html"
            path.write_text(preview(draft.title, draft.markup), encoding="utf-8")
            print(f"{label} preview: {path}")
            if create_drafts and not draft.leaks:
                url = client.create_draft(space_id, draft.title, draft.markup, parents[draft.audience])
                print(f"{label} draft:   {url}")

    leaks = [leak for draft in drafts for leak in draft.leaks]
    if leaks:
        print(f"The external notes need fixing before you share them. Found {'; '.join(leaks)}.", file=sys.stderr)
        if create_drafts:
            print("No external draft was created.", file=sys.stderr)
        return 2
    return 0


def _report(draft: Draft) -> None:
    label, result = draft.audience.capitalize(), draft.coverage
    if result.unknown:
        print(f"  Warning: {label} notes cite tickets that aren't in the release: {', '.join(result.unknown)}")
    if result.unsourced:
        print(f"  Warning: {label} notes have items without a ticket: {', '.join(result.unsourced)}")
    if result.missing and draft.audience == "internal":
        print(f"  Warning: Internal notes don't cover: {', '.join(result.missing)}")
    elif result.missing:  # expected when a ticket has nothing for customers
        print(f"  Not mentioned in the external notes: {', '.join(result.missing)}")


def _count(things, noun: str) -> str:
    return f"{len(things)} {noun}{'' if len(things) == 1 else 's'}"


def _safe(version: str) -> str:
    return "".join(c if c.isalnum() or c in "._-" else "_" for c in version)
