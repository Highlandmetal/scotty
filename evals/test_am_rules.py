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
    assert cu.min_self_supporting_deg > ti.min_self_supporting_deg
    assert grcop.min_self_supporting_deg > ss.min_self_supporting_deg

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
