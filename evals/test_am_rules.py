"""Tests for alloy-aware LPBF DFM rules in scotty.dfm.am_rules."""
from scotty.dfm import (
    AM_RULES,
    LPBFAlloyRules,
    check_lpbf_metrics,
    get_alloy_rules,
    list_alloys,
    resolve_alloy_name,
)


def test_required_alloys_and_citations():
    required = {"Ti-6Al-4V", "AlSi10Mg", "Inconel 718", "316L", "CuCrZr", "GRCop-42", "Maraging 300"}
    assert required <= set(list_alloys())
    assert "default" in AM_RULES
    for name, rule in AM_RULES.items():
        assert isinstance(rule, LPBFAlloyRules)
        assert abs((rule.max_overhang_deg + rule.min_self_supporting_deg) - 90.0) < 1e-9
        assert rule.min_wall_mm > 0 and rule.min_gap_mm > 0
        assert rule.min_drain_dia_mm > 0 and rule.max_drain_ld > 0
        assert rule.max_area_jump_ratio > 1.0 and rule.recoater_slenderness_max > 1.0
        assert len(rule.citations) >= 2
        for c in rule.citations:
            assert c.get("doi") and c.get("title")


def test_alias_resolution_and_default_fallback():
    assert get_alloy_rules("ti64").alloy == "Ti-6Al-4V"
    assert get_alloy_rules("IN-718").alloy == "Inconel 718"
    assert get_alloy_rules("ss316l").alloy == "316L"
    assert get_alloy_rules("cu-cr-zr").alloy == "CuCrZr"
    assert get_alloy_rules("grcop42").alloy == "GRCop-42"
    assert get_alloy_rules("MS1").alloy == "Maraging 300"
    assert get_alloy_rules("Al-Si10Mg").alloy == "AlSi10Mg"

    canon, used_default = resolve_alloy_name("Unobtainium-9000")
    assert canon == "default" and used_default is True
    assert get_alloy_rules(None).alloy == "default"


def test_alloy_sensitivity_copper_vs_stainless_and_ti():
    cu = get_alloy_rules("CuCrZr")
    grcop = get_alloy_rules("GRCop-42")
    ti = get_alloy_rules("Ti-6Al-4V")
    ss = get_alloy_rules("316L")

    assert cu.min_wall_mm > ti.min_wall_mm >= ss.min_wall_mm
    assert grcop.min_wall_mm > ti.min_wall_mm
    assert {r.min_self_supporting_deg for r in (cu, grcop, ti, ss)} == {45.0}

    assert check_lpbf_metrics({"min_wall_mm": 0.60}, alloy="Ti-6Al-4V")["passed"] is True
    assert check_lpbf_metrics({"min_wall_mm": 0.60}, alloy="316L")["passed"] is True
    r_cu = check_lpbf_metrics({"min_wall_mm": 0.60}, alloy="CuCrZr")
    assert r_cu["passed"] is False
    assert any(f["code"] == "lpbf_thin_wall" and f["level"] == "fail" for f in r_cu["findings"])


def test_check_lpbf_metrics_flags_trapped_powder_ld_tortuosity_and_area_jump():
    bad = check_lpbf_metrics(
        {
            "trapped_powder_mm3": 120.0,
            "min_drain_dia_mm": 1.2,
            "max_drain_ld": 28.0,
            "max_tortuosity": 3.4,
            "max_area_jump_ratio": 3.5,
            "max_blade_slenderness": 18.0,
            "overhang_area_mm2": 80.0,
            "worst_angle_from_horizontal_deg": 25.0,
        },
        alloy="Inconel 718",
    )
    assert bad["passed"] is False
    codes = {f["code"] for f in bad["findings"] if f["level"] == "fail"}
    assert {
        "lpbf_trapped_powder",
        "lpbf_drain_dia",
        "lpbf_drain_ld",
        "lpbf_drain_tortuosity",
        "lpbf_area_jump",
        "lpbf_recoater_slenderness",
        "lpbf_overhang",
    } <= codes


def test_a_finding_cites_only_papers_that_state_its_number():
    from scotty.dfm import am_rules
    fields = set(LPBFAlloyRules.__dataclass_fields__)
    for e in am_rules.EVIDENCE["limits"]:
        assert e["limit"] in fields and (e.get("doi") or e.get("url")) and e["read"] in ("full text", "abstract", "cited")
        assert set(e["alloys"]) <= set(AM_RULES) | {"any"} and e["quote"] and e["value"] > 0
    bad = {f["code"]: f for f in check_lpbf_metrics({"min_wall_mm": 0.2, "max_area_jump_ratio": 9.0}, alloy="IN718")["findings"]}
    assert bad["lpbf_thin_wall"]["basis"] == "published" and any("0.4 mm" in c["quote"] for c in bad["lpbf_thin_wall"]["citations"])
    assert bad["lpbf_area_jump"]["basis"] == "estimate" and bad["lpbf_area_jump"]["citations"] == []


def test_every_limit_has_a_source_and_is_never_looser_than_it():
    from scotty.dfm import limit_evidence
    smallest = ("min_wall_mm", "min_gap_mm", "min_drain_dia_mm")       # stricter is larger; for the others stricter is smaller
    for alloy, rule in AM_RULES.items():
        assert limit_evidence(alloy, "max_area_jump_ratio") == []      # nobody publishes one: still our estimate
        for limit in (*smallest, "min_self_supporting_deg", "max_bridge_mm", "max_drain_ld", "recoater_slenderness_max"):
            rows, ours = limit_evidence(alloy, limit), getattr(rule, limit)
            assert rows, (alloy, limit)
            for e in rows:
                if "outvoted" not in e:
                    held = ours >= e["value"] if limit in (*smallest, "min_self_supporting_deg") else ours <= e["value"]
                    assert held, (alloy, limit, ours, e["value"], e.get("doi") or e["url"])


def test_thin_walls_are_weaker_and_it_only_warns():
    from scotty.dfm import wall_strength
    assert wall_strength("GRCop-42", 0.7)["factor"] == 0.81 and wall_strength("GRCop-42", 5)["factor"] == 1.0
    assert wall_strength("AlSi10Mg", 0.75)["factor"] == 0.71      # half way between 0.5 and 0.92
    assert wall_strength("316L", 0.5)["thinner_than_measured"] is True
    from scotty.dfm.am_rules import EVIDENCE
    for alloy, row in EVIDENCE["wall_strength"].items():          # exactly on a measured wall: its own number, not full strength
        for t, f in row["points"]:
            assert wall_strength(alloy, t)["factor"] == f, (alloy, t)
        walls = [wall_strength(alloy, k / 100)["factor"] for k in range(10, 400)]
        assert walls == sorted(walls), alloy                      # never weaker for being thicker
        assert row["basis"].startswith("estimate from") or row.get("doi") or row.get("url")
    assert wall_strength("in718", 0.51)["factor"] == 0.94 and wall_strength("IN625 printed", 0.51)["factor"] == 0.78      # NASA's two studies
    assert wall_strength("CuCrZr", 0.7)["basis"].startswith("estimate")      # GRCop-42's walls: nobody has tested its own
    r = check_lpbf_metrics({"min_wall_mm": 0.6}, alloy="maraging")
    assert next(f for f in r["findings"] if f["code"] == "lpbf_thin_wall_strength")["citations"][0]["doi"] == "10.3390/ma16134699"
    r = check_lpbf_metrics({"min_wall_mm": 0.9}, alloy="GRCop-42")
    assert r["passed"] is True and "lpbf_thin_wall_strength" in {f["code"] for f in r["findings"]}
