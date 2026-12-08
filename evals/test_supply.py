"""The makers' screen on made-up list rows (no download): a maker found by its own name or its group's, and a name
inside another word not mistaken for it."""
from scotty import supply


def test_screen_finds_maker_and_group():
    d = dict(parts=[dict(id="cam", kind="bought", maker="Acme Optics", maker_group=["Acme Holdings"]),
                    dict(id="tvs", kind="bought", maker="Volt Parts"),
                    dict(id="frame", kind="made", maker="Acme Optics Fab")])
    rows = [("US Entity List", "EAR", "ACME HOLDINGS LTD", "2024-12-02", "ACME HOLDINGS LTD | Shenzhen", False),
            ("UK", "Russia", "Voltparts Trading", "2025-01-01", "Voltparts Trading | Moscow", False),
            ("EU", "Belarus", "Volt Parts", "2025-02-02", "Volt Parts | born 1970", True)]          # a person, not the maker
    hits = supply.screen(d, rows)
    assert [h[2] for h in hits["Acme Optics"]] == ["ACME HOLDINGS LTD"]
    assert hits["Volt Parts"] == []
    assert supply.makers(d)["Acme Optics"][0] == ["cam"]


def test_screen_names_ending_in_a_dot():
    """A group name like "J.S.T." ends in a dot, where a word boundary never matches."""
    d = dict(parts=[dict(id="plug", kind="bought", maker="Plugco", maker_group=["J.S.T."])])
    hits = supply.screen(d, [("US Entity List", "", "J.S.T. Trading", "", "J.S.T. Trading", False)])
    assert [h[2] for h in hits["Plugco"]] == ["J.S.T. Trading"]
