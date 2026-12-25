from xml.etree import ElementTree

from relnotes.checks import coverage, find_leaks
from relnotes.demo import CONFIG, SavedWriter
from relnotes.models import ExternalNotes, NoteItem
from relnotes.render import render_external, render_internal
from relnotes.text import adf_to_text, storage_to_text

HIDDEN = frozenset({"internal-only"})


def notes(title="Title", description="Text", tickets=("SHELF-201",)):
    item = NoteItem(title=title, description=description, tickets=list(tickets))
    return ExternalNotes(summary="Summary", new_features=[item], improvements=[], bug_fixes=[], known_issues=[])


def leaks(release, written):
    return find_leaks(written, release, release.without_labels(HIDDEN), CONFIG.site)


def test_sample_notes_cover_the_release_and_do_not_leak(gather):
    release = gather()
    writer = SavedWriter()
    result = coverage(writer.internal(release).sections(), release.tickets)
    assert (result.unknown, result.missing, result.unsourced) == ((), (), ())
    assert leaks(release, writer.external(release)) == []


def test_coverage_finds_made_up_missing_and_unsourced_items(gather):
    release = gather()
    assert coverage(notes(tickets=["SHELF-999"]).sections(), release.tickets).unknown == ("SHELF-999",)
    assert "SHELF-202" in coverage(notes().sections(), release.tickets).missing
    assert coverage(notes(title="Odd", tickets=[]).sections(), release.tickets).unsourced == ("Odd",)


def test_leaks_are_found(gather):
    release = gather()
    assert "SHELF-201" in leaks(release, notes(description="See SHELF-201"))[0]
    assert "fernway.example" in leaks(release, notes(description="At fernway.example/wiki"))[0]
    assert "SHELF-207" in leaks(release, notes(tickets=["SHELF-207"]))[0]


def test_technical_terms_are_not_mistaken_for_ticket_keys(gather):
    assert leaks(gather(), notes(description="Exports use UTF-8 and SHA-256")) == []


def test_external_page_shows_no_ticket_keys(gather):
    assert "SHELF-" not in render_external(SavedWriter().external(gather()))


def test_pages_are_well_formed_and_escaped(gather):
    """Confluence rejects storage format that isn't valid XML."""
    release = gather()
    internal = SavedWriter().internal(release)
    internal.support_notes.append("Use <b> & \"quotes\"")
    markup = render_internal(internal, release)
    assert "&lt;b&gt; &amp;" in markup
    ElementTree.fromstring(f"<div>{markup}</div>")
    assert 'href="https://fernway.example/browse/SHELF-201"' in markup


def test_jira_description_text_and_links():
    link = {"type": "link", "attrs": {"href": "https://x.example/a"}}
    text, links = adf_to_text(
        {
            "type": "doc",
            "content": [
                {"type": "paragraph", "content": [{"type": "text", "text": "See "}, {"type": "text", "text": "this", "marks": [link]}]},
                {"type": "paragraph", "content": [{"type": "inlineCard", "attrs": {"url": "https://x.example/b"}}]},
            ],
        }
    )
    assert text == "See this\nhttps://x.example/b"
    assert links == ["https://x.example/a", "https://x.example/b"]
    assert adf_to_text(None) == ("", [])


def test_confluence_page_text():
    markup = (
        "<h2>A &amp; B</h2><ul><li>One</li></ul>"
        '<ac:structured-macro ac:name="code"><ac:parameter ac:name="language">py</ac:parameter>'
        "<ac:plain-text-body><![CDATA[x = 1 < 2]]></ac:plain-text-body></ac:structured-macro>"
    )
    assert storage_to_text(markup) == "A & B\n- One\nx = 1 < 2"
