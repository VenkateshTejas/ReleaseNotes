"""Turn Jira and Confluence document formats into plain text."""

from __future__ import annotations

from html.parser import HTMLParser

_ADF_BLOCKS = {
    "paragraph", "heading", "listItem", "codeBlock", "tableRow", "blockquote", "panel", "rule",
    "blockCard", "embedCard", "taskItem", "decisionItem", "expand",
}


def adf_to_text(node: object) -> tuple[str, list[str]]:
    """Return the text of a Jira description (Atlassian Document Format) and its links."""
    out: list[str] = []
    links: list[str] = []

    def walk(n: object) -> None:
        if isinstance(n, list):
            for child in n:
                walk(child)
            return
        if not isinstance(n, dict):
            return
        kind, attrs = n.get("type"), n.get("attrs") or {}
        if kind == "text":
            out.append(n.get("text", ""))
            for mark in n.get("marks") or []:
                if mark.get("type") == "link" and (mark.get("attrs") or {}).get("href"):
                    links.append(mark["attrs"]["href"])
        elif kind == "hardBreak":
            out.append("\n")
        elif kind in ("inlineCard", "blockCard", "embedCard") and attrs.get("url"):
            out.append(attrs["url"])
            links.append(attrs["url"])
        elif kind in ("mention", "emoji", "status"):
            out.append(attrs.get("text", ""))
        if kind == "listItem":
            out.append("- ")
        walk(n.get("content"))
        if kind == "tableCell" or kind == "tableHeader":
            out.append(" | ")
        if kind in _ADF_BLOCKS:
            out.append("\n")

    walk(node)
    return _tidy("".join(out)), links


class _StorageParser(HTMLParser):
    _BLOCKS = {"p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "tr", "br", "pre", "blockquote"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self._skipping = 0

    def handle_starttag(self, tag: str, attrs: object) -> None:
        if tag == "ac:parameter":  # macro settings, not page content
            self._skipping += 1
        elif tag == "li":
            self.out.append("- ")

    def handle_startendtag(self, tag: str, attrs: object) -> None:
        if tag in self._BLOCKS:
            self.out.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag == "ac:parameter":
            self._skipping = max(0, self._skipping - 1)
        elif tag in ("td", "th"):
            self.out.append(" | ")
        elif tag in self._BLOCKS:
            self.out.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skipping:
            self.out.append(data)

    def unknown_decl(self, data: str) -> None:  # code blocks are stored as CDATA
        if data.startswith("CDATA[") and not self._skipping:
            self.out.append(data[len("CDATA["):] + "\n")


def storage_to_text(markup: str) -> str:
    """Return the text of a Confluence page stored in storage format."""
    parser = _StorageParser()
    parser.feed(markup)
    parser.close()
    return _tidy("".join(parser.out))


def _tidy(text: str) -> str:
    return "\n".join(line.rstrip() for line in text.splitlines() if line.strip()).strip()
