"""Alloy-aware Laser Powder Bed Fusion (LPBF / DMLS / SLM) design-for-manufacturing rules.

Overhang angle convention (documented explicitly to avoid vertical-vs-horizontal ambiguity):
- min_self_supporting_deg: minimum inclination angle measured FROM HORIZONTAL (build plate = 0 deg,
  vertical wall = 90 deg) that prints self-supporting without sacrificial supports. Surfaces with
  inclination < min_self_supporting_deg are overhanging.
- max_overhang_deg: maximum overhang angle measured FROM VERTICAL (= 90.0 - min_self_supporting_deg).
  Vertical wall = 0 deg, horizontal ceiling = 90 deg. Surfaces leaning farther from vertical than
  max_overhang_deg require supports or redesign.

All limits are grounded in peer-reviewed LPBF design guidelines and experimental studies indexed in
Highland's literature database (DOIs cited per alloy).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import re
from typing import Any


@dataclass(frozen=True)
class LPBFAlloyRules:
    alloy: str
    aliases: tuple[str, ...]
    min_wall_mm: float
    min_gap_mm: float
    max_overhang_deg: float          # from vertical (0 = vertical wall, 90 = horizontal ceiling)
    min_self_supporting_deg: float   # from horizontal (= 90 - max_overhang_deg; 0 = plate, 90 = vertical)
    max_bridge_mm: float             # max unsupported horizontal bridge span
    min_drain_dia_mm: float          # minimum internal channel diameter for powder removal
    max_drain_ld: float              # max channel path-length-to-diameter ratio (L/D) to nearest drain exit
    max_area_jump_ratio: float       # max layer-to-layer cross-sectional area spike A(z_i)/A(z_{i-1})
    recoater_slenderness_max: float  # max unsupported freestanding blade height / thickness (H/t)
    citations: tuple[dict[str, str], ...]
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["aliases"] = list(self.aliases)
        d["citations"] = [dict(c) for c in self.citations]
        return d


# Shared peer-reviewed LPBF literature citations (queried from Highland's 32,000-paper vector DB)
_CIT_DEPOWDER = {
    "title": "Assessment of trapped powder removal and inspection strategies for powder bed fusion techniques",
    "year": "2020",
    "doi": "10.1007/s00170-020-04930-w",
}
_CIT_THINWALL_BUCKLE = {
    "title": "Design guidelines for suppressing distortion and buckling in metallic thin-wall structures built by powder-bed fusion additive manufacturing",
    "year": "2022",
    "doi": "10.1016/j.matdes.2022.110489",
}
_CIT_THINWALL_LIMITS = {
    "title": "Exploring the fabrication limits of thin-wall structures in a laser powder bed fusion process",
    "year": "2020",
    "doi": "10.1007/s00170-020-05827-4",
}
_CIT_OVERHANG_FLOW = {
    "title": "Automated design of additive manufactured flow components with consideration of overhang constraint",
    "year": "2021",
    "doi": "10.1016/j.addma.2021.102119",
}
_CIT_IN718_GUIDE = {
    "title": "Design guidelines for laser powder bed fusion in Inconel 718",
    "year": "2021",
    "doi": "10.2351/7.0000508",
}
_CIT_IN718_CHAN = {
    "title": "The effect of build direction and geometric optimization in laser powder bed fusion of Inconel 718 structures with internal channels",
    "year": "2021",
    "doi": "10.1016/j.matdes.2021.109858",
}
_CIT_IN718_THIN = {
    "title": "Overcoming manufacturing limits by decoupling thermal-mechanical instability during laser powder bed fusion of thin-walled GH4169 structures",
    "year": "2026",
    "doi": "10.1016/j.jmrt.2026.10.235",
}
_CIT_ALSI_CHAN = {
    "title": "Characterization of Geometry and Surface Texture of AlSi10Mg Laser Powder Bed Fusion Channels Using X-ray Computed Tomography",
    "year": "2021",
    "doi": "10.3390/app11094304",
}
_CIT_COOLING_3ALLOYS = {
    "title": "Comparative Study of Surface Roughness in Upskin and Downskin Regions of Conformal Cooling Channel Sections Fabricated with AlSi10Mg, Ti64, 316L in AM-LPBF",
    "year": "2025",
    "doi": "10.28979/jarnas.1652484",
}
_CIT_316L_LATTICE = {
    "title": "Influence of feature size and shape on corrosion of 316L lattice structures fabricated by laser powder bed fusion",
    "year": "2022",
    "doi": "10.1016/j.addma.2022.103288",
}
_CIT_GRCOP42 = {
    "title": "GRCop-42 Development and Hot-fire Testing Using Additive Manufacturing Powder Bed Fusion for Channel-cooled Combustion Chambers",
    "year": "2019",
    "doi": "10.2514/6.2019-4228",
}
_CIT_GRCOP_POWDER = {
    "title": "Precipitate Size in GRCop-42 and GRCop-84 Cu-Cr-Nb Alloy Gas Atomized Powder and L-PBF Additive Manufactured Material",
    "year": "2023",
    "doi": "10.1080/15361055.2022.2147765",
}
_CIT_MARAGING = {
    "title": "Investigation of Distortion, Porosity and Residual Stresses in Internal Channels Fabricated in Maraging 300 Steel by Laser Powder Bed Fusion",
    "year": "2025",
    "doi": "10.3390/ma18051019",
}
_CIT_BUCKLING_2026 = {
    "title": "Spatiotemporal variations and control strategies for buckling deformation during laser powder bed fusion of thin-walled structures",
    "year": "2026",
    "doi": "10.1088/2631-7990/aec055",
}


AM_RULES: dict[str, LPBFAlloyRules] = {
    "Ti-6Al-4V": LPBFAlloyRules(
        alloy="Ti-6Al-4V",
        aliases=("ti64", "ti-6al-4v", "ti6al4v", "ti_6al_4v", "titanium", "grade 5", "grade 23", "ti64 eli"),
        min_wall_mm=0.50,
        min_gap_mm=0.30,
        max_overhang_deg=45.0,
        min_self_supporting_deg=45.0,
        max_bridge_mm=1.5,
        min_drain_dia_mm=2.0,
        max_drain_ld=20.0,
        max_area_jump_ratio=2.5,
        recoater_slenderness_max=12.0,
        citations=(_CIT_COOLING_3ALLOYS, _CIT_THINWALL_BUCKLE, _CIT_DEPOWDER, _CIT_OVERHANG_FLOW),
        notes="Low thermal conductivity drives steep thermal gradients and residual stress; keep area jumps <= 2.5x and avoid unsupported overhangs below 45 deg from horizontal.",
    ),
    "316L": LPBFAlloyRules(
        alloy="316L",
        aliases=("316l", "ss316l", "ss 316l", "stainless 316l", "1.4404", "aisi 316l", "stainless"),
        min_wall_mm=0.40,
        min_gap_mm=0.25,
        max_overhang_deg=45.0,
        min_self_supporting_deg=45.0,
        max_bridge_mm=2.0,
        min_drain_dia_mm=1.5,
        max_drain_ld=25.0,
        max_area_jump_ratio=3.0,
        recoater_slenderness_max=15.0,
        citations=(_CIT_316L_LATTICE, _CIT_COOLING_3ALLOYS, _CIT_THINWALL_LIMITS, _CIT_DEPOWDER),
        notes="Ductile austenitic stainless steel; most forgiving LPBF alloy for thin walls, fine gaps, and small drain bores.",
    ),
    "AlSi10Mg": LPBFAlloyRules(
        alloy="AlSi10Mg",
        aliases=("alsi10mg", "al-si10mg", "al si10mg", "aluminum", "aluminium", "alsi10", "alsi10mg as built"),
        min_wall_mm=0.60,
        min_gap_mm=0.40,
        max_overhang_deg=42.0,
        min_self_supporting_deg=48.0,
        max_bridge_mm=1.5,
        min_drain_dia_mm=2.5,
        max_drain_ld=18.0,
        max_area_jump_ratio=2.8,
        recoater_slenderness_max=10.0,
        citations=(_CIT_ALSI_CHAN, _CIT_COOLING_3ALLOYS, _CIT_DEPOWDER, _CIT_THINWALL_BUCKLE),
        notes="High reflectivity and thermal conductivity cause downskin dross below ~48 deg from horizontal; lightweight Al powder clumps easily, requiring >= 2.5 mm drain bores.",
    ),
    "Inconel 718": LPBFAlloyRules(
        alloy="Inconel 718",
        aliases=("inconel 718", "in718", "inconel718", "in-718", "gh4169", "ni718", "alloy 718", "inconel"),
        min_wall_mm=0.50,
        min_gap_mm=0.35,
        max_overhang_deg=42.0,
        min_self_supporting_deg=48.0,
        max_bridge_mm=1.0,
        min_drain_dia_mm=2.0,
        max_drain_ld=15.0,
        max_area_jump_ratio=2.2,
        recoater_slenderness_max=10.0,
        citations=(_CIT_IN718_GUIDE, _CIT_IN718_CHAN, _CIT_IN718_THIN, _CIT_DEPOWDER),
        notes="High yield strength at elevated temperature produces severe residual stress and edge curling; strictly limit area jumps (<= 2.2x), bridge spans (<= 1.0 mm), and unsupported overhangs (< 48 deg).",
    ),
    "CuCrZr": LPBFAlloyRules(
        alloy="CuCrZr",
        aliases=("cucrzr", "cu-cr-zr", "c18150", "cu1cr0.1zr", "copper", "cucr1zr"),
        min_wall_mm=0.80,
        min_gap_mm=0.45,
        max_overhang_deg=38.0,
        min_self_supporting_deg=52.0,
        max_bridge_mm=0.8,
        min_drain_dia_mm=2.5,
        max_drain_ld=15.0,
        max_area_jump_ratio=2.5,
        recoater_slenderness_max=9.0,
        citations=(_CIT_GRCOP42, _CIT_THINWALL_LIMITS, _CIT_DEPOWDER, _CIT_BUCKLING_2026),
        notes="Very high thermal conductivity and laser reflectivity demand higher energy input, causing severe downskin sintering below ~52 deg and requiring >= 0.80 mm walls.",
    ),
    "GRCop-42": LPBFAlloyRules(
        alloy="GRCop-42",
        aliases=("grcop-42", "grcop42", "grcop 42", "grcop-84", "grcop84", "cu-cr-nb", "grcop"),
        min_wall_mm=0.75,
        min_gap_mm=0.40,
        max_overhang_deg=38.0,
        min_self_supporting_deg=52.0,
        max_bridge_mm=0.8,
        min_drain_dia_mm=1.8,
        max_drain_ld=20.0,
        max_area_jump_ratio=2.5,
        recoater_slenderness_max=9.0,
        citations=(_CIT_GRCOP42, _CIT_GRCOP_POWDER, _CIT_DEPOWDER, _CIT_OVERHANG_FLOW),
        notes="Dispersion-strengthened Cu-Cr-Nb rocket chamber alloy; steep self-supporting channels (>= 52 deg from horizontal) and aggressive vibratory/acoustic depowdering are required for regen passages.",
    ),
    "Maraging 300": LPBFAlloyRules(
        alloy="Maraging 300",
        aliases=("maraging 300", "maraging300", "ms1", "1.2709", "18ni300", "maraging"),
        min_wall_mm=0.50,
        min_gap_mm=0.30,
        max_overhang_deg=43.0,
        min_self_supporting_deg=47.0,
        max_bridge_mm=1.5,
        min_drain_dia_mm=2.0,
        max_drain_ld=20.0,
        max_area_jump_ratio=2.4,
        recoater_slenderness_max=12.0,
        citations=(_CIT_MARAGING, _CIT_THINWALL_BUCKLE, _CIT_DEPOWDER),
        notes="Martensitic tool steel with low distortion relative to Ni superalloys, but internal channels still require >= 47 deg self-supporting roofs and controlled area transitions.",
    ),
    "default": LPBFAlloyRules(
        alloy="default",
        aliases=("default", "generic", "unknown", "metal", "lpbf"),
        min_wall_mm=0.80,
        min_gap_mm=0.45,
        max_overhang_deg=40.0,
        min_self_supporting_deg=50.0,
        max_bridge_mm=1.0,
        min_drain_dia_mm=2.5,
        max_drain_ld=15.0,
        max_area_jump_ratio=2.2,
        recoater_slenderness_max=10.0,
        citations=(_CIT_THINWALL_BUCKLE, _CIT_DEPOWDER, _CIT_OVERHANG_FLOW, _CIT_IN718_GUIDE),
        notes="Conservative fallback LPBF limits used when alloy is unspecified or not yet in the alloy table.",
    ),
}


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", name.strip().lower())


_ALIAS_MAP: dict[str, str] = {}
for _canonical, _rule in AM_RULES.items():
    _ALIAS_MAP[_norm(_canonical)] = _canonical
    for _a in _rule.aliases:
        _ALIAS_MAP[_norm(_a)] = _canonical


def resolve_alloy_name(alloy: str | None) -> tuple[str, bool]:
    """Return (canonical_alloy_name, used_default)."""
    if not alloy or not str(alloy).strip():
        return "default", True
    key = _norm(str(alloy))
    if key in _ALIAS_MAP:
        canon = _ALIAS_MAP[key]
        return canon, canon == "default"
    return "default", True


def get_alloy_rules(alloy: str | None = None) -> LPBFAlloyRules:
    """Look up alloy-specific LPBF DFM limits (case/punctuation-insensitive), falling back to conservative default."""
    canon, _ = resolve_alloy_name(alloy)
    return AM_RULES[canon]


def list_alloys() -> list[str]:
    """Return all named LPBF alloys (excluding 'default')."""
    return [k for k in AM_RULES if k != "default"]


def check_lpbf_metrics(metrics: dict[str, Any], alloy: str | None = None) -> dict[str, Any]:
    """Evaluate scalar LPBF DFM metrics against alloy-specific rules.

    Recognized optional keys in metrics:
    - min_wall_mm: 2nd-percentile or minimum wall thickness (mm)
    - min_gap_mm: minimum solid-to-solid clearance gap (mm)
    - worst_angle_from_horizontal_deg: flattest unsupported overhang inclination from horizontal (deg)
    - overhang_area_mm2: total overhanging surface area below min_self_supporting_deg (mm^2)
    - trapped_powder_mm3: enclosed internal void volume with zero drain exit (mm^3)
    - min_drain_dia_mm: narrowest internal channel inscribed diameter (mm)
    - max_drain_ld: longest internal channel path-length-to-diameter ratio (L/D)
    - max_tortuosity: max geodesic/Euclidean channel tortuosity ratio
    - max_area_jump_ratio: worst layer-to-layer cross-sectional area jump ratio
    - max_blade_slenderness: worst freestanding thin-blade height/thickness ratio
    """
    canon, used_default = resolve_alloy_name(alloy)
    rule = AM_RULES[canon]
    findings: list[dict[str, Any]] = []
    cits = [dict(c) for c in rule.citations]

    def _add(code: str, level: str, metric: str, value: Any, limit: Any, unit: str, msg: str, fix: str = "") -> None:
        findings.append(dict(code=code, level=level, metric=metric, value=value, limit=limit, unit=unit, msg=msg, fix=fix, citations=cits))

    v = metrics.get("min_wall_mm")
    if v is not None:
        if v < rule.min_wall_mm:
            _add("lpbf_thin_wall", "fail", "min_wall_mm", round(float(v), 3), rule.min_wall_mm, "mm",
                 f"{rule.alloy} wall thickness {v:.2f} mm is below the {rule.min_wall_mm:.2f} mm LPBF minimum.",
                 f"Thicken walls to >= {rule.min_wall_mm:.2f} mm for {rule.alloy}.")
        elif v < rule.min_wall_mm * 1.15:
            _add("lpbf_thin_wall", "warn", "min_wall_mm", round(float(v), 3), rule.min_wall_mm, "mm",
                 f"{rule.alloy} wall thickness {v:.2f} mm is close to the {rule.min_wall_mm:.2f} mm LPBF minimum.",
                 f"Add margin (>= {rule.min_wall_mm * 1.2:.2f} mm) to avoid melt-pool burn-through or warping.")

    v = metrics.get("min_gap_mm")
    if v is not None:
        if v < rule.min_gap_mm:
            _add("lpbf_min_gap", "fail", "min_gap_mm", round(float(v), 3), rule.min_gap_mm, "mm",
                 f"{rule.alloy} clearance gap {v:.2f} mm is below the {rule.min_gap_mm:.2f} mm LPBF minimum (risk of powder fusion).",
                 f"Widen solid-to-solid clearances to >= {rule.min_gap_mm:.2f} mm.")

    ang = metrics.get("worst_angle_from_horizontal_deg")
    area = metrics.get("overhang_area_mm2")
    if area is not None and area > 2.0:
        if area > 25.0 or (ang is not None and ang < rule.min_self_supporting_deg - 10.0 and area > 10.0):
            _add("lpbf_overhang", "fail", "overhang_area_mm2", round(float(area), 2), rule.min_self_supporting_deg, "mm2",
                 f"{area:.1f} mm2 of downward surface overhangs below {rule.min_self_supporting_deg:.0f} deg from horizontal for {rule.alloy}"
                 + (f" (worst {ang:.1f} deg)." if ang is not None else "."),
                 f"Reorient part, chamfer overhangs to >= {rule.min_self_supporting_deg:.0f} deg from horizontal, or add removable supports.")
        else:
            _add("lpbf_overhang", "warn", "overhang_area_mm2", round(float(area), 2), rule.min_self_supporting_deg, "mm2",
                 f"{area:.1f} mm2 of minor overhang below {rule.min_self_supporting_deg:.0f} deg for {rule.alloy}.",
                 "Verify small downskin regions do not require support removal inside inaccessible zones.")

    tp = metrics.get("trapped_powder_mm3")
    if tp is not None and tp > 0.0:
        _add("lpbf_trapped_powder", "fail", "trapped_powder_mm3", round(float(tp), 2), 0.0, "mm3",
             f"{tp:.1f} mm3 of enclosed internal void has zero exit to the exterior (trapped unfused powder).",
             f"Add >= 2 drain holes of diameter >= {rule.min_drain_dia_mm:.1f} mm to every internal cavity.")

    dd = metrics.get("min_drain_dia_mm")
    if dd is not None and dd < rule.min_drain_dia_mm:
        _add("lpbf_drain_dia", "fail", "min_drain_dia_mm", round(float(dd), 3), rule.min_drain_dia_mm, "mm",
             f"Internal channel bottleneck diameter {dd:.2f} mm is below {rule.alloy} depowdering minimum {rule.min_drain_dia_mm:.2f} mm.",
             f"Enlarge internal passage diameter to >= {rule.min_drain_dia_mm:.2f} mm or add intermediate drain ports.")

    ld = metrics.get("max_drain_ld")
    if ld is not None and ld > rule.max_drain_ld:
        _add("lpbf_drain_ld", "fail", "max_drain_ld", round(float(ld), 2), rule.max_drain_ld, "L/D",
             f"Internal channel depowdering L/D {ld:.1f} exceeds {rule.alloy} limit {rule.max_drain_ld:.1f}.",
             "Add intermediate powder-drain ports or widen the channel to reduce L/D.")

    tort = metrics.get("max_tortuosity")
    if tort is not None and tort > 2.2:
        lvl = "fail" if (tort > 2.8 or (ld is not None and ld > 0.6 * rule.max_drain_ld)) else "warn"
        _add("lpbf_drain_tortuosity", lvl, "max_tortuosity", round(float(tort), 2), 2.2, "ratio",
             f"Internal channel tortuosity {tort:.2f} (geodesic/Euclidean) creates a powder-removal trap.",
             "Smooth bends, reduce turns between drain openings, or add clean-out ports at inflection points.")

    aj = metrics.get("max_area_jump_ratio")
    if aj is not None:
        if aj > rule.max_area_jump_ratio:
            _add("lpbf_area_jump", "fail", "max_area_jump_ratio", round(float(aj), 2), rule.max_area_jump_ratio, "ratio",
                 f"Layer cross-sectional area jump {aj:.2f}x exceeds {rule.alloy} limit {rule.max_area_jump_ratio:.2f}x (thermal distortion / recoater crash risk).",
                 "Taper abrupt flange/slab transitions with >= 45 deg chamfers or fillets, or tilt the build orientation.")
        elif aj > 0.85 * rule.max_area_jump_ratio:
            _add("lpbf_area_jump", "warn", "max_area_jump_ratio", round(float(aj), 2), rule.max_area_jump_ratio, "ratio",
                 f"Layer cross-sectional area jump {aj:.2f}x approaches {rule.alloy} limit {rule.max_area_jump_ratio:.2f}x.",
                 "Consider adding a gradual transition chamfer to reduce thermal stress spike.")

    sl = metrics.get("max_blade_slenderness")
    if sl is not None:
        if sl > rule.recoater_slenderness_max:
            _add("lpbf_recoater_slenderness", "fail", "max_blade_slenderness", round(float(sl), 2), rule.recoater_slenderness_max, "H/t",
                 f"Freestanding thin blade slenderness H/t={sl:.1f} exceeds {rule.alloy} recoater limit {rule.recoater_slenderness_max:.1f}.",
                 "Thicken thin tall fins, add gussets/ribs, or rotate blades to avoid facing the recoater broadside.")
        elif sl > 0.8 * rule.recoater_slenderness_max:
            _add("lpbf_recoater_slenderness", "warn", "max_blade_slenderness", round(float(sl), 2), rule.recoater_slenderness_max, "H/t",
                 f"Freestanding thin blade slenderness H/t={sl:.1f} approaches {rule.alloy} recoater limit {rule.recoater_slenderness_max:.1f}.",
                 "Consider stiffening tall thin walls or using a soft/silicone recoater blade.")

    n_fail = sum(1 for f in findings if f["level"] == "fail")
    n_warn = sum(1 for f in findings if f["level"] == "warn")
    return dict(
        alloy=rule.alloy,
        used_default_rules=used_default,
        passed=(n_fail == 0),
        summary=dict(fail=n_fail, warn=n_warn),
        rules=rule.to_dict(),
        findings=findings,
    )
