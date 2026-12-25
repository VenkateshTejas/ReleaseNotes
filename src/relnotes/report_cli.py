"""Command line for the internal documents. It suits a weekly scheduled job."""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

from relnotes import demo
from relnotes.atlassian import Atlassian, AtlassianError, ticket_key
from relnotes.config import Config, ConfigError, load_config
from relnotes.pipeline import write_report
from relnotes.render import preview
from relnotes.reports import Change, Incident, Report, Week
from relnotes.writer import ApiWriter, ClaudeCodeWriter, WriterError


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="relnotes-report", description="Draft documents for internal stakeholders from Jira and Confluence."
    )
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("-o", "--out", type=Path, default=Path("out"), help="folder for the local preview")
    shared.add_argument("--dry-run", action="store_true", help="write a local preview only; create nothing in Confluence")
    shared.add_argument("--demo", action="store_true", help="use the built-in sample company; needs no accounts")
    shared.add_argument(
        "--writer", choices=["api", "claude-code", "sample"],
        help="the Claude API (default), your Claude Code sign-in, or the saved sample (default with --demo)",
    )
    extras = argparse.ArgumentParser(add_help=False)
    extras.add_argument("-t", "--ticket", action="append", default=[], metavar="KEY", help="also read this ticket")
    extras.add_argument("-p", "--page", action="append", default=[], metavar="URL", help="also read this Confluence page")

    kinds = parser.add_subparsers(dest="kind", required=True)
    week = kinds.add_parser("week", parents=[shared], help="weekly status update")
    week.add_argument("--ending", type=date.fromisoformat, metavar="YYYY-MM-DD", help="last day of the week (default: today)")
    incident = kinds.add_parser("incident", parents=[shared, extras], help="incident report")
    incident.add_argument("incident", metavar="TICKET", help="the incident's ticket (key or link)")
    change = kinds.add_parser("change", parents=[shared, extras], help="change approval record")
    change.add_argument("version", help="fix version in Jira, for example 2.4.0")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    args.writer = args.writer or ("sample" if args.demo else "api")
    if args.writer == "sample" and not args.demo:
        parser.error("--writer sample only works with --demo")
    try:
        args.ticket = [ticket_key(value) for value in getattr(args, "ticket", [])]
        if args.kind == "incident":
            args.incident = ticket_key(args.incident)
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
        config = demo.config_for(args.version if args.kind == "change" else demo.WEEK_VERSION)
        transport = demo.transport()
    else:
        config, transport = load_config(needs_space=not args.dry_run), None
    writer = {"api": ApiWriter, "claude-code": ClaudeCodeWriter, "sample": demo.SavedWriter}[args.writer]()
    create_draft = not (args.dry_run or args.demo)

    with Atlassian(config.site, config.email, config.api_token, transport) as client:
        client.check_sign_in()
        # Find a wrong space key now, not after the text is written.
        space_id = client.space_id(config.space) if create_draft else ""
        report = _collect(client, config, args)
        print(report.title)
        if report.nothing_to_write:
            print(report.nothing_to_write, file=sys.stderr)
            return 1
        print(f"  Read {len(report.tickets)} tickets and {len(report.pages)} Confluence pages")
        for left in report.left_out:
            print(f"  Left out: {left.ticket.key} ({left.reason})")
        for warning in report.warnings:
            print(f"  Warning: {warning}")
        print("Using the saved sample text..." if args.writer == "sample" else "Writing with Claude...")
        draft = write_report(writer, report)

        checks = draft.coverage
        for label, found in (
            ("Doesn't cover", checks.missing), ("Names tickets that weren't read", checks.unknown),
            ("No ticket behind", checks.unsourced),
        ):
            if found:
                print(f"  Warning: {label}: {', '.join(found)}")
        for problem in draft.problems:
            print(f"  Check this: {problem}")

        args.out.mkdir(parents=True, exist_ok=True)
        path = args.out / f"{''.join(c if c.isalnum() or c in '._-' else '_' for c in report.file_name)}.html"
        path.write_text(preview(draft.title, draft.markup), encoding="utf-8")
        print(f"Preview: {path}")
        if create_draft:
            print(f"Draft:   {client.create_draft(space_id, draft.title, draft.markup, config.internal_parent_id)}")
    return 0


def _collect(client: Atlassian, config: Config, args: argparse.Namespace) -> Report:
    if args.kind == "week":
        today = demo.WEEK_ENDING if args.demo else date.today()
        return Week.collect(
            client, project=config.project, product=config.product, end=args.ending or today, today=today
        )
    if args.kind == "incident":
        return Incident.collect(client, args.incident, extra_tickets=args.ticket, extra_pages=args.page)
    return Change.collect(
        client, project=config.project, product=config.product, version=args.version,
        extra_tickets=args.ticket, extra_pages=args.page,
    )
