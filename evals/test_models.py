"""list_models and run_model on the propeller model: the spec's ranges, the built solid, its thrust by rotor_hover, and
the stress check. The first run fetches the airfoil model and makes ~/.cache/scotty/cad with uv."""
import json
import os
import shutil
from collections import Counter
from pathlib import Path

import numpy as np
import pytest

from scotty import rotor, server
from scotty.drop_sim import read_stl
from scotty.models import propeller

needs_uv = pytest.mark.skipif(shutil.which("uv") is None, reason="uv is not installed")


def test_the_propeller_is_listed_with_its_spec():
    m = server.list_models()["models"]
    m = [x for x in m if x["model"] == "propeller"]
    fields = {f["name"]: f for f in m[0]["spec"]}
    assert list(fields) == ["thrust_n", "diameter_mm", "blades", "rpm", "material", "hub_diameter_mm", "bore_mm"]
    assert all(f["about"] and ("choices" in f or f["min"] < f["max"]) for f in fields.values())
    assert (fields["blades"]["min"], fields["blades"]["max"]) == (2, 4) and len(m[0]["checks"]) == 4


@pytest.mark.parametrize("spec, says", [
    (dict(diameter_mm=20), "diameter_mm = 20 mm is outside the allowed range, 50 to 800 mm"),
    (dict(thrust_n=500), "thrust_n = 500 N is outside the allowed range, 0.2 to 100 N"),
    (dict(blades=5), "outside the allowed range, 2 to 4"),
    (dict(blades=2.5), "blades is a whole number, 2 to 4"),
    (dict(rpm=100), "rpm = 100 rpm is outside the allowed range, 500 to 60000 rpm"),
    (dict(thrust_n="5"), "thrust_n is a number, 0.2 to 100 N"),
    (dict(thrust_n=True), "thrust_n is a number"),
    (dict(thrust_n=float("nan")), "thrust_n is a number"),
    (dict(material="unobtainium"), "no material called 'unobtainium': name one of 6061-T6"),
    (dict(pitch=10), "no spec field called 'pitch': the fields are thrust_n"),
    (dict(hub_diameter_mm=40, diameter_mm=100), "hub_diameter_mm = 40 mm is outside the allowed range for a 100 mm propeller, 8 to 30 mm"),
    (dict(bore_mm=12), "bore_mm = 12 mm is outside the allowed range for a 14 mm hub, 1.5 to 10 mm"),
])
def test_a_bad_spec_is_refused_with_the_range_and_nothing_is_built(tmp_path, spec, says):
    r = server.run_model("propeller", spec, str(tmp_path / "out"))
    assert says in r.get("error", ""), r
    assert not (tmp_path / "out").exists()               # refused before anything is sized or written


def test_an_unknown_model_or_no_folder_is_refused(tmp_path):
    assert "no model called '../propeller'" in server.run_model("../propeller", {}, str(tmp_path))["error"]
    assert "out_dir is needed" in server.run_model("propeller", {})["error"]


@pytest.fixture(scope="module")
def default(tmp_path_factory):
    out = tmp_path_factory.mktemp("propeller")
    return out, server.run_model("propeller", {}, str(out))


@needs_uv
def test_the_default_propeller_is_one_closed_solid(default):
    out, r = default
    assert "error" not in r, r
    assert r["passed"] and not r["findings"], r["findings"]
    assert len(r["parts"]) == 1 and not any("separate solids" in n for n in r["notes"]), r["notes"]
    p = r["parts"][0]
    assert p["id"] == "propeller" and (out / p["step"]).stat().st_size > 10_000
    assert p["size_mm"][0] == pytest.approx(254, abs=0.01) and p["size_mm"][2] < 25      # tip to tip; a flat part
    assert 12_000 < p["volume_mm3"] < 25_000             # a 10 in prop with a thick root: 12-25 cm3
    assert r["mass_g"] == pytest.approx(p["volume_mm3"] * 930e-6, rel=1e-3)               # PA12
    t = read_stl(out / p["stl"])
    edges = Counter(tuple(sorted((tuple(a), tuple(b)))) for a, b in
                    np.round(np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]]), 4).tolist())
    assert set(edges.values()) == {2}                    # closed: every edge is shared by exactly two triangles
    # build_cad's 0.01 mm facets read thin blades about 2 % under the solid (a finer mesh closes on it)
    assert np.einsum("ij,ij->i", t[:, 0], np.cross(t[:, 1], t[:, 2])).sum() / 6 == pytest.approx(p["volume_mm3"], rel=0.05)
    d = json.loads(Path(r["design"]).read_bytes())["parts"][0]
    assert d["material"] == "PA12" and d["params"]["stations"] == r["sizing"]["stations"]  # the build repeats from design.json
    assert Path(r["record"]).is_file()


@needs_uv
def test_rotor_hover_on_the_built_stations_meets_the_thrust(default):
    _, r = default
    s = r["sizing"]
    assert abs(r["checks"]["thrust_error_pct"]) < 3 and 0.55 < r["checks"]["figure_of_merit"] < 0.85, r["checks"]
    assert r["checks"]["blade_stress"]["safety_factor"] >= 4 and r["checks"]["tip_m_s"] <= 120
    h = server.rotor_hover(254, s["stations"], blades=2, airfoil=s["airfoil"], rpm=[s["rpm"]])    # the tool itself, asked afresh
    assert h["curve"][0]["thrust_g"] * rotor.G / 1000 == pytest.approx(5.0, rel=0.03), h["curve"]
    assert h["curve"][0]["shaft_W"] == pytest.approx(r["checks"]["shaft_W"], rel=1e-3)


@needs_uv
def test_an_overloaded_blade_is_flagged(tmp_path):
    """Twice the thrust through an 8 mm hub: the root's bending stress passes PA12's strength."""
    r = server.run_model("propeller", dict(thrust_n=10, hub_diameter_mm=8, bore_mm=3), str(tmp_path / "out"))
    assert "error" not in r, r
    f = {x["code"]: x for x in r["findings"]}
    assert f["blade_stress"]["level"] == "safety" and not r["passed"], r["findings"]
    assert r["checks"]["blade_stress"]["safety_factor"] < 1 and "breaks at hover" in f["blade_stress"]["msg"]
    assert r["findings"][0]["level"] == "safety"         # worst first


@needs_uv
def test_the_blade_stays_as_narrow_inboard_as_rotor_hover_is_validated_for():
    """20 N on a 400 mm three-blade: the ideal chord is 0.86 of the local radius at 29 % radius, past rotor_hover's limit
    (docs/validation.md: measured blades that wide read 26 % high on thrust); the cap holds it to 0.85, so no warning."""
    spec = dict(thrust_n=20.0, diameter_mm=400.0, blades=3, material="PA12", hub_diameter_mm=14.0, bore_mm=5.0)
    s = propeller.size(spec, "")
    st = np.array(s["sized"]["stations"])
    x = np.linspace(0.25, 0.6, 15) * 200
    assert (np.interp(x, st[:, 0], st[:, 1]) / x).max() <= rotor.WIDE + 1e-3, st[:6]
    assert not any("of the local radius" in n for n in s["hover"]["notes"]), s["hover"]["notes"]
    assert abs(propeller.check(spec, s)["checks"]["thrust_error_pct"]) < 3


@needs_uv
def test_logged_tests_move_the_thrust_the_blade_is_sized_for():
    """Three logged thrust tests reading 10 % under rotor_hover: the blade is sized for 1 / 0.9 of the thrust."""
    pts = [dict(predicted=p, measured=0.9 * p, uncertainty=1.0, unit="g", test="t.json") for p in (400, 500, 600)]
    cal = Path(os.environ["SCOTTY_RECORDS"]) / "calibration.json"
    cal.write_text(json.dumps({"rotor_hover": {"tip mach 0.2": {"curve.0.thrust_g": pts}}}))
    spec = dict(thrust_n=5.0, diameter_mm=254.0, blades=2, rpm=5660, material="PA12", hub_diameter_mm=14.0, bore_mm=5.0)
    s = propeller.size(spec, "")
    assert s["summary"]["calibrated_thrust_factor"] == pytest.approx(0.9)
    assert s["sized"]["thrust_n"] == pytest.approx(5 / 0.9, rel=0.005)
    c = propeller.check(spec, s)["checks"]
    assert c["thrust_n"] == pytest.approx(5.0, rel=0.01) and c["thrust_raw_n"] == pytest.approx(5 / 0.9, rel=0.01)
