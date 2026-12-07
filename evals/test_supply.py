"""The makers' screen on made-up list rows (no download): a maker found by its own name or its group's, and a name
inside another word not mistaken for it."""
from scotty import supply


def test_screen_finds_maker_and_group():
    d = dict(parts=[dict(id="cam", kind="bought", maker="Acme Optics", maker_group=["Acme Holdings"]),
                    dict(id="tvs", kind="bought", maker="Volt Parts"),
                    dict(id="frame", kind="made", maker="Acme Optics Fab")])
    rows = [("US Entity List", "EAR", "ACME HOLDINGS LTD", "2024-12-02", "ACME HOLDINGS LTD | Shenzhen"),
            ("UK", "Russia", "Voltparts Trading", "2025-01-01", "Voltparts Trading | Moscow")]
    hits = supply.screen(d, rows)
    assert [h[2] for h in hits["Acme Optics"]] == ["ACME HOLDINGS LTD"]
    assert hits["Volt Parts"] == []
    assert supply.makers(d)["Acme Optics"][0] == ["cam"]
