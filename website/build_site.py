"""Build the website: the app with the sample company, for anyone to try in a browser.

GitHub Pages can only serve files, so there is no app behind the website to answer the page. This
asks the real app everything the page can ask about the sample company and saves the answers, which
website.js then gives back.

    python website/build_site.py site
"""

from __future__ import annotations

import json
import re
import shutil
import sys
from pathlib import Path

from relnotes import demo
from relnotes.app import WEB, create_app

HERE = Path(__file__).parent
ADDRESS = "https://venkateshtejas.github.io/ReleaseNotes/"
ABOUT = "Release notes and internal reports, written from Jira tickets and Confluence pages. Try it with a sample company."
HEAD = f"""<title>Release notes and reports from Jira and Confluence</title>
<meta http-equiv="Content-Security-Policy" content="default-src 'self'">
<meta name="description" content="{ABOUT}">
<meta property="og:title" content="Release notes and reports from Jira and Confluence">
<meta property="og:description" content="{ABOUT}">
<meta property="og:url" content="{ADDRESS}">
<meta property="og:image" content="{ADDRESS}preview.jpg">
<meta name="twitter:card" content="summary_large_image">"""


def build(out: Path) -> None:
    if out.exists() and any(out.iterdir()) and not (out / "website.js").exists():
        raise SystemExit(f"{out} holds something other than the website. Choose another folder.")
    shutil.rmtree(out, ignore_errors=True)
    (out / "answers").mkdir(parents=True)
    Recorder(out).run()
    for file in (WEB / "app.css", WEB / "app.js", WEB / "tour.js", WEB / "sample.css", HERE / "website.js"):
        shutil.copy(file, out)
    shutil.copy(HERE.parent / "docs" / "app.jpg", out / "preview.jpg")


class Recorder:
    def __init__(self, out: Path) -> None:
        self.out = out
        self.http = create_app().test_client()
        self.connection = self.http.post("/api/connect", json={"kind": "sample"}).json
        self.headers = {"X-Session": self.connection["session"]}
        self.saved: list[str] = []
        self.linked: dict[str, str] = {}  # pages of the sample Jira and Confluence, and their files

    def run(self) -> None:
        self.write("index.html", front_page(self.http.get("/").text))
        self.save_linked()  # before there are drafts, because the list of drafts differs per visitor
        versions = {p["key"]: self.ask("versions", project=p["key"])["versions"] for p in self.connection["projects"]}
        can_release = {}
        labels = self.connection["labels"]
        for project in self.connection["projects"]:
            key = project["key"]
            chosen = {"project": key, "product": project["name"]}
            extra = self.connection["extras"].get(key, {"tickets": "", "pages": ""})
            for version in (v["name"] for v in versions[key]):
                for hidden in (labels, ""):
                    for tickets in dict.fromkeys(("", extra["tickets"])):
                        for pages in dict.fromkeys(("", extra["pages"])):
                            name = release_name(key, version, hidden, tickets, pages)
                            found = self.ask("collect", **chosen, version=version, labels=hidden, tickets=tickets, pages=pages)
                            self.save(name, found, for_release(found))
                self.save_report(f"change_{key}_{version}", kind="change", **chosen, version=version)
            week = self.connection["today"]
            self.save_report(f"week_{key}_{week}", kind="week", **chosen, ending=week)
            for hidden in (labels, ""):
                watching = self.ask("watch", on=True, **chosen, space=self.space, labels=hidden)
                can_release[key] = watching["can_release"]
                self.ask("release-sample")
                self.save_answer(f"auto_{key}_{hidden or 'all'}", self.ask("check"))
            self.ask("watch", on=False)
        incident = self.connection["incident"]
        self.save_report(f"incident_{incident}", kind="incident", incident=incident)
        self.save_linked()
        index = {
            "connection": self.connection | {"session": "website"}, "versions": versions,
            "can_release": can_release, "answers": sorted(self.saved),
        }
        self.write("answers/index.json", json.dumps(index, ensure_ascii=False))

    @property
    def space(self) -> str:
        return self.connection["spaces"][0]["id"]

    def ask(self, path: str, **data) -> dict:
        response = self.http.post(f"/api/{path}", json=data, headers=self.headers)
        if response.status_code != 200:
            raise SystemExit(f"The app refused {path} {data}: {response.json['error']}")
        return response.json

    def save_report(self, name: str, **data) -> None:
        found = self.ask("collect-report", **data)
        self.save(name, found, [] if found["nothing"] else ["report"])

    def save(self, name: str, found: dict, audiences: list[str]) -> None:
        """What was read, what was written from it, and the address each draft would get."""
        notes = {a: self.ask("write", audience=a) for a in audiences}
        drafts = {
            a: self.ask("draft", audience=a, space=self.space)["url"] for a in audiences if not notes[a]["leaks"]
        }
        self.save_answer(name, {"found": found, "notes": notes, "drafts": drafts})

    def save_answer(self, name: str, answer: dict) -> None:
        self.saved.append(name)
        self.write(f"answers/{name}.json", json.dumps(self.with_links(answer), ensure_ascii=False))

    def with_links(self, value):
        if isinstance(value, dict):
            return {k: self.with_links(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self.with_links(v) for v in value]
        if isinstance(value, str):
            return self.file(value) if value.startswith("/sample/") else self.relink(value)
        return value

    def write(self, name: str, text: str) -> None:
        path = self.out / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.relink(text, name.count("/")) if name.endswith(".html") else text, encoding="utf-8")

    def relink(self, html: str, depth: int = 0) -> str:
        """Point links at files. They are relative, because the website isn't at the top of its domain."""

        def link(match: re.Match) -> str:
            url, anchor = match[1], match[2] or ""
            name = self.file(url) if url.startswith("/sample/") else url.removeprefix("/")
            return f'href="{"../" * depth}{name}{anchor}"'

        return re.sub(r'href="(/[^"#]*)(#[^"]*)?"', link, html)

    def file(self, url: str) -> str:
        """The file for one page, such as sample/jira/BOOK-3.2.0.html. It is saved later."""
        return self.linked.setdefault(url, url.removeprefix("/").replace("?release=", "-") + ".html")

    def save_linked(self) -> None:
        """Save every page that something links to, then the pages those link to."""
        while missing := [(u, f) for u, f in self.linked.items() if not (self.out / f).exists()]:
            for url, file in missing:
                page = self.http.get(url, follow_redirects=True)
                if page.status_code != 200:
                    raise SystemExit(f"Something links to {url}, which doesn't exist")
                script = f'<script src="{"../" * file.count("/")}website.js" defer></script>\n</head>'
                self.write(file, swap(page.text, "</head>", script))


def release_name(project: str, version: str, labels: str, tickets: str, pages: str) -> str:
    page = re.search(r"/pages/(\d+)", pages)
    return "_".join(filter(None, ["release", project, version, labels or "all", tickets, page and page[1]]))


def for_release(found: dict) -> list[str]:
    """Who there is something to write for."""
    states = {t["state"] for t in found["tickets"]}
    return [a for a, needed in (("external", {"both"}), ("internal", {"both", "internal"})) if states & needed]


def front_page(html: str) -> str:
    """The app's page, without the form for connecting a real site."""
    html = swap(html, "<title>Release notes and reports from Jira and Confluence</title>", HEAD)
    html = swap(html, '<script src="app.js" defer></script>', '<script src="website.js" defer></script>\n<script src="app.js" defer></script>')
    html = swap(html, "Connect your site and choose what to write: release notes", "This tool reads Jira and Confluence and writes the first draft: release notes")
    html = swap(html, "You don't need an account.", "Claude wrote its documents earlier, from the same tickets you can open here.")
    html = swap(html, "Change connection", "Back to the start")
    # Only the saved release notes come in a version with extra tickets and pages.
    html = swap(html, '<details id="options" data-for="release incident change">', '<details id="options" data-for="release">')
    start, end = html.index('<form id="connect-form"'), html.index("</form>") + len("</form>")
    return html[:start] + (HERE / "panel.html").read_text(encoding="utf-8").strip() + html[end:]


def swap(html: str, old: str, new: str) -> str:
    if html.count(old) != 1:
        raise SystemExit(f"The app's page changed. Update build_site.py, which looks for: {old}")
    return html.replace(old, new)


if __name__ == "__main__":
    target = Path(sys.argv[1] if len(sys.argv) > 1 else "site")
    build(target)
    files = [f for f in target.rglob("*") if f.is_file()]
    print(f"{target}: {len(files)} files, {sum(f.stat().st_size for f in files) / 1e6:.1f} MB")
