# Release notes from Jira and Confluence

Writing release notes usually means someone opening every ticket in a release, working out what it
means, and writing it up twice: once for customers and once for the company. This tool does the
first draft.

Connect a Jira and Confluence site, pick a release, and it writes both versions and saves them in
Confluence as unpublished drafts. A person reviews and publishes them.

![The app showing a release's tickets beside the customer and team release notes](docs/app.jpg)

## Try it

You need Python 3.10 or later. The sample company needs no accounts.

```bash
git clone https://github.com/VenkateshTejas/ReleaseNotes.git
cd ReleaseNotes
python3 -m venv .venv
.venv/bin/pip install -e .
.venv/bin/relnotes-app
```

Choose **Try the sample company**. Fernway is made up, with four products, 159 tickets, and stand-ins
for Jira and Confluence that you can open and look around in.

1. Pick a product and a release, then choose **Write release notes**. Select any ticket to see what
   was written from it.
2. Choose **Create draft in Confluence**, then open the draft in the sample Confluence.
3. Turn on **Write drafts automatically when a version is released in Jira**, then select
   **Release 3.2.0 in the sample Jira**. Both versions appear a moment later.

Claude wrote the sample's notes earlier from these same tickets, using this tool's instructions. They
are saved in the project, so the sample works offline and costs nothing. Finding the tickets, keeping
internal work out and running the checks all happen live.

The command line has the sample too:

```bash
.venv/bin/relnotes 3.2.0 --demo
```

## What it does

- **Finds the work.** It reads finished tickets from the fix version, the Confluence pages they link
  to, and any extra tickets or pages you add.
- **Follows parent tickets.** An epic brings in its stories, and a story its sub-tasks, even if only
  the parent has the fix version. Children set to another release, or not finished, are left out and
  shown with the reason.
- **Writes for two audiences.** Customers get plain language. The team gets every ticket, support
  notes, and deployment and rollback steps.
- **Keeps internal work internal.** Tickets with an internal label, and everything below them, are
  removed before Claude writes the customer version, so it never sees them.
- **Checks the result.** Ordinary code, not AI, compares the notes with the tickets. It flags tickets
  that are missing or made up. If the customer version contains a ticket key or a link to your site,
  no draft is created.
- **Never publishes.** Pages are only ever created as drafts.
- **Can run by itself.** Turn on automatic drafts and both versions are written when someone releases
  a version in Jira. This is off unless you choose it.

## Connect a real site

It works with Jira Cloud and Confluence Cloud. Atlassian has a free plan you can test with.

1. In your Atlassian account, create an [API token](https://id.atlassian.com/manage-profile/security/api-tokens)
   without scopes.
2. Give the app access to Claude in one of two ways:

   | | Claude API | Claude Code |
   | --- | --- | --- |
   | Account | Claude Console, pay per use | The account Claude Code is signed in to |
   | Set up | `ant auth login` or set `ANTHROPIC_API_KEY` ([ant CLI](https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart)) | Install [Claude Code](https://code.claude.com/docs/en/setup), then `claude auth login` |
   | Start the app | `.venv/bin/relnotes-app` | `.venv/bin/relnotes-app --writer claude-code` |

3. Enter the site address, email address and token in the app. Projects, releases and spaces then
   appear as lists to pick from.

The token is kept in memory and is gone when the app closes. To skip typing it, copy `.env.example`
to `.env` and fill it in.

### Automatic drafts

This is optional. The tool checks Jira on a timer, so Jira needs no setup and no admin has to approve
anything. Versions that were already released when you turn it on are ignored.

- **In the app:** turn on the switch under the release fields. It checks every minute while the page
  is open.
- **All the time:** run `relnotes-watch` on a computer or server that stays on. It reads its settings
  from `.env`.

```bash
.venv/bin/relnotes-watch
```

| Option | What it does |
| --- | --- |
| `--every 15` | Minutes between checks. The default is 5. |
| `--once` | Checks once and stops, for use with a scheduler such as cron |
| `--writer claude-code` | Uses Claude Code instead of the Claude API |

`relnotes-watch` remembers finished releases in `.relnotes-watch.json`, so a restart doesn't repeat
them, and it catches up on versions released while it was stopped. If something fails, both forms try
again at the next check, up to three times, without repeating a draft that was already created.

### From the command line

The same engine runs as a command, which suits a scheduled job or a build pipeline. It reads its
settings from `.env`.

```bash
.venv/bin/relnotes 2.4.0 --dry-run
.venv/bin/relnotes 2.4.0 --ticket ABC-12 --page https://your-site.atlassian.net/wiki/spaces/DOCS/pages/123/Title
```

`--dry-run` writes local previews and creates nothing in Confluence. The command exits with code 2 if
the customer version fails the leak check.

## How it works

```
Jira tickets ──┐                 ┌─ all tickets ─────────► Claude ─► checks ─► team draft
               ├─► read release ─┤
Confluence  ───┘                 └─ minus internal ones ─► Claude ─► checks ─► customer draft
```

| File | What it does |
| --- | --- |
| `atlassian.py` | Jira and Confluence API client |
| `collect.py` | Gathers the tickets and pages in a release |
| `writer.py` | Instructions for Claude, and the two ways to reach it |
| `checks.py` | Coverage and leak checks |
| `pipeline.py` | Writes and checks one version |
| `watch.py` | Automatic drafts, and the `relnotes-watch` command |
| `app.py`, `web/` | Web app |
| `cli.py` | Command line |
| `demo.py`, `demo_data/` | Sample company, also used by the tests |
| `sample_pages.py` | The sample's Jira and Confluence pages |

## Using it across a company

This version runs on one person's computer with that person's access. To share it across a company,
these are the next steps:

- Host it, with sign-in through Atlassian (OAuth) instead of API tokens.
- Let each team set its own sections, tone and internal labels.

## Limits

- Reading a live Jira and Confluence site, and writing with Claude Code, have been tested. Creating
  drafts and writing through the Claude API have only been tested against stand-ins.
- The leak check looks for ticket keys and links to your site. It can't recognise a code name or a
  customer's name, so read the customer version before publishing it.
- A finished child with no fix version counts as part of its parent's release, even if it shipped
  earlier. Set its fix version to avoid that.
- Extra pages you add are used for both versions. Automatic drafts don't include extra tickets or
  pages.
- Automatic drafts don't check for notes you already created by hand for the same release.
- If an internal ticket has an effect customers will notice, the customer version won't mention it.
- Short Confluence links (`/wiki/x/...`) aren't followed. Use the full page address.

## Tests

```bash
.venv/bin/pip install -e ".[dev]"
.venv/bin/pytest
```

They need no accounts and cost nothing.

To try the tool on a real Atlassian site, `test-site/fill_site.py` adds the three Fernway products to a
new, empty one. It only looks at the site unless you add `--create`.
[What the tool should find](test-site/expected-results.md) lists the right answers.
