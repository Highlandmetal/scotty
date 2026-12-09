"""Rotor dynamics (ROSS): a Jeffcott rotor against sqrt(k/m) and its unbalance response, a pinned shaft against beam
theory, Friswell's Example 5.9.5 as ROSS documents it, and the findings. Synthetic rotors only."""
import json
import math

from scotty import rotordyn as R

E, D = 205e9, 0.020
EI = E * math.pi * D ** 4 / 64
# a massless shaft for Jeffcott: steel's stiffness, next to no density
NO_MASS = dict(E_GPa=205, density=1.0, nu=0.29)


def run(tmp_path, rotor, parts=(), **kw):
    (tmp_path / "d.json").write_text(json.dumps(dict(name="r", parts=list(parts), rotor=rotor)))
    r = R.run(dict(design=str(tmp_path / "d.json"), **kw))
    assert "error" not in r, r
    return r


def jeffcott(rpm, disc=None, bearings=None):
    return dict(shaft=[dict(L_mm=500, od_mm=20, material=NO_MASS)],
                discs=[disc or dict(at_mm=250, mass_kg=10, Ip=1e-6, Id=1e-6)],
                bearings=bearings or [dict(at_mm=0, type="rigid"), dict(at_mm=500, type="rigid")], speeds_rpm=rpm)


W_J = math.sqrt(48 * EI / 0.5 ** 3 / 10)                                 # 248.6 rad/s, 2374 rpm


def test_jeffcott_critical_is_sqrt_k_over_m_and_its_unbalance_follows_the_closed_form(tmp_path):
    """A 10 kg disc mid-span on a massless 20 x 500 mm steel shaft, rigid bearings: k = 48 EI / L^3, w = sqrt(k / m)
    = 2374 rpm, forward and backward alike (the disc doesn't tilt), 32 % over an 1800 rpm top speed (API asks 26 %).
    G2.5 at 1800 rpm: e = 2.5 mm/s / w_top and the disc runs at e r^2 / (1 - r^2), r = w_top / w_n."""
    r = run(tmp_path, jeffcott([0, 1800]))
    want = W_J * 30 / math.pi
    first = [c for c in r["criticals"] if c["rpm"] < 1.5 * want]
    assert {c["whirl"] for c in first} == {"forward", "backward"}, r["criticals"]
    for c in first:
        assert abs(c["rpm"] / want - 1) < 0.02, (c, want)
        assert "first bending" in c["shape"] and "disc 1" in c["shape"], c
    assert r["findings"] == [], r["findings"]
    w = 1800 * math.pi / 30
    e = 2.5e-3 / w
    x = e * (w / W_J) ** 2 / (1 - (w / W_J) ** 2) * 1e6
    got = next(u for u in r["unbalance"]["where"] if u["at"] == "disc 1")["at_top_speed_um"]
    assert abs(got / x - 1) < 0.02, (got, x)


def test_a_disc_from_a_part_matches_the_same_disc_given_by_numbers(tmp_path):
    """The disc as a design part (mass_g and a box) along the axis from origin_mm: the same critical."""
    part = dict(id="wheel", mass_g=10000, box=[4, 4, 4], pos=[300, 0, 0])
    rot = dict(jeffcott([0, 1800], disc=dict(part="wheel")), origin_mm=[50, 0, 0])
    r = run(tmp_path, rot, parts=[part])
    c = r["criticals"][0]
    assert abs(c["rpm"] / (W_J * 30 / math.pi) - 1) < 0.02 and "wheel" in c["shape"], c


def test_a_pinned_shaft_first_bends_at_the_beam_formula(tmp_path):
    """A uniform 20 x 400 mm steel shaft on rigid bearings at its ends: (pi / L)^2 sqrt(EI / rho A) = 250.8 Hz
    (Euler-Bernoulli; ROSS's Timoshenko beam reads a little lower at L/D 20)."""
    r = run(tmp_path, dict(shaft=[dict(L_mm=400, od_mm=20, material="steel")],
                           bearings=[dict(at_mm=0, type="rigid"), dict(at_mm=400, type="rigid")], speeds_rpm=[0, 1000]))
    rho_a = 7850 * math.pi * D ** 2 / 4
    want = (math.pi / 0.4) ** 2 * math.sqrt(EI / rho_a) / (2 * math.pi)
    assert abs(r["at_rest_hz"][0] / want - 1) < 0.01, (r["at_rest_hz"], want)
    assert abs(r["at_rest_hz"][1] / (4 * want) - 1) < 0.03, r["at_rest_hz"]        # second: 4 x the first


def test_friswell_example_595(tmp_path):
    """Friswell, Penny, Garvey and Lees, Dynamics of Rotating Machines (Cambridge, 2010), Example 5.9.5, as ROSS's
    user guide (Example 6) builds and documents it: a 1.5 m, 50 mm steel shaft (E 211 GPa, G 81.2 GPa, 7810 kg/m3),
    70 mm thick discs of 280 and 350 mm at 0.5 and 1.0 m, bearings 1 MN/m and 3 kN s/m at the ends. ROSS's documented
    natural frequencies at rest: 834.32 and 2890.66 rpm."""
    def disc(at, od):
        m = 7810 * math.pi / 4 * (od ** 2 - 0.05 ** 2) * 0.07
        return dict(at_mm=at, mass_kg=m, Ip=m / 8 * (od ** 2 + 0.05 ** 2), Id=m / 16 * (od ** 2 + 0.05 ** 2) + m * 0.07 ** 2 / 12)
    brg = lambda at: dict(at_mm=at, kxx=1e6, cxx=3e3)
    r = run(tmp_path, dict(shaft=[dict(L_mm=1500, od_mm=50, material=dict(E_GPa=211, density=7810, nu=211 / (2 * 81.2) - 1))],
                           discs=[disc(500, 0.28), disc(1000, 0.35)], bearings=[brg(0), brg(1500)], speeds_rpm=[500, 4000]))
    for got, want in zip(r["at_rest_hz"], (834.32 / 60, 2890.66 / 60)):
        assert abs(got / want - 1) < 0.01, (r["at_rest_hz"], want)


def test_findings_inside_the_range_near_it_and_unstable(tmp_path):
    """The Jeffcott critical (2374 rpm, undamped) inside 2000-3000 rpm is a safety finding; 7.9 % over a 2200 rpm top
    speed is short of API's 26 %; cross-coupled bearings (kxy = -kyx, as a fluid film or seal makes) whirl unstably."""
    r = run(tmp_path, jeffcott([2000, 3000]))
    assert any(f["severity"] == "safety" and f["id"].endswith("_in_range") for f in r["findings"]), r["findings"]
    r = run(tmp_path, jeffcott([0, 2200]))
    assert [f["severity"] for f in r["findings"]] == ["improve"] and r["criticals"][0]["margin_needed_pct"] == 26.0, r
    soft = [dict(at_mm=a, kxx=2e6, cxx=50, kxy=8e5, kyx=-8e5) for a in (0, 500)]
    r = run(tmp_path, jeffcott([0, 1000], bearings=soft))
    assert any(f["id"] == "unstable" for f in r["findings"]), r


def test_campbell_plot_and_input_errors(tmp_path):
    r = run(tmp_path, jeffcott([0, 1000]), plot=str(tmp_path / "c.svg"))
    assert (tmp_path / "c.svg").read_text().startswith("<svg") and "top speed" in (tmp_path / "c.svg").read_text()
    (tmp_path / "d.json").write_text(json.dumps(dict(name="r", parts=[])))
    assert "rotor" in R.run(dict(design=str(tmp_path / "d.json")))["error"]
    bad = dict(jeffcott([0, 1000]), bearings=[dict(at_mm=900, type="ball")])
    assert "off the shaft" in R.run(dict(design=str(tmp_path / "d.json"), rotor=bad))["error"]
