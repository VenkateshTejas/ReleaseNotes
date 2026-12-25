from relnotes.collect import draft_title
from relnotes.demo import CONFIG


def keys(tickets):
    return [t.key for t in tickets]


def test_only_finished_tickets_are_covered(gather):
    release = gather()
    assert len(release.tickets) == 7
    assert [(x.ticket.key, x.kind) for x in release.left_out] == [("SHELF-208", "unfinished")]


def test_tickets_named_by_hand_are_added_once(gather):
    release = gather(extra_tickets=["SHELF-198", "SHELF-201"])
    assert keys(release.tickets).count("SHELF-201") == 1
    assert "SHELF-198" in keys(release.tickets)


def test_an_unfinished_ticket_named_by_hand_is_included_with_a_warning(gather):
    release = gather(extra_tickets=["SHELF-208"])
    assert "SHELF-208" in keys(release.tickets)
    assert release.left_out == ()
    assert "In Progress" in release.warnings[0]


def test_pages_come_from_link_sections_descriptions_and_by_hand(gather):
    release = gather(extra_pages=[f"{CONFIG.site}/wiki/spaces/SUP/pages/90104/FAQ"])
    pages = {p.id: p for p in release.pages}
    assert pages["90101"].linked_from == ("SHELF-201",)  # link section
    assert pages["90102"].linked_from == ("SHELF-202",)  # description
    assert pages["90104"].added_by_hand


def test_pages_that_cannot_be_read_are_reported(gather):
    release = gather(extra_pages=["404404", "https://elsewhere.example/doc"])
    assert len(release.warnings) == 2
    assert "elsewhere.example" in release.warnings[0]
    assert "404404" in release.warnings[1]


def test_earlier_notes_for_the_same_release_are_not_used_as_a_source(gather, site):
    site.pages["90101"]["title"] = draft_title("Shelfmark", "2.4.0", "external")
    assert "90101" not in {p.id for p in gather().pages}


def test_internal_tickets_and_their_pages_are_hidden(gather):
    visible = gather().without_labels(frozenset({"internal-only"}))
    assert "SHELF-207" not in keys(visible.tickets)
    assert "90103" not in {p.id for p in visible.pages}  # only SHELF-207 links to it
    assert "90101" in {p.id for p in visible.pages}
