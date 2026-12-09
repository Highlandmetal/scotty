"""Compass field (Magpylib): a disc magnet against its closed form on axis and turned, a far magnet against the dipole,
a lead against check_design's Biot-Savart, and what swings against what calibrates out."""
import json
import math

from scotty import checks, magnets as M

GPS = dict(gps=dict(compass=True, at=[0, 0, 0], pins={}))


def run(tmp_path, parts=(), leads=(), **kw):
    (tmp_path / "d.json").write_text(json.dumps(dict(name="m", parts=list(parts), leads=list(leads), devices=GPS)))
    r = M.run(dict(design=str(tmp_path / "d.json"), **kw))
    assert "error" not in r, r
    return r


def disc_on_axis(Br, D, L, z):
    """A cylinder magnet's field on its axis, z from its middle: Br/2 [(L/2 + z)/sqrt(R^2 + (L/2 + z)^2) - ...]."""
    R, a, b = D / 2, z + L / 2, z - L / 2
    return Br / 2 * (a / math.hypot(R, a) - b / math.hypot(R, b)) * 1e6


def test_a_disc_magnet_matches_its_closed_form_whichever_way_it_points(tmp_path):
    """5 x 2 mm N52 10 mm from the compass: about 8,100 uT, far past what calibration takes (180)."""
    want = disc_on_axis(1.4, 5, 2, 10)
    for axis, at in (([0, 0, 1], [0, 0, -10]), ([1, 0, 0], [-10, 0, 0]), ([0, -1, 0], [0, 10, 0])):
        r = run(tmp_path, [dict(id="mag", at=at, magnet=dict(shape="disc", dim_mm=[5, 2], axis=axis))])
        c = r["compasses"][0]
        assert abs(c["offset_ut"] / want - 1) < 1e-3 and c["swing_ut"] == 0, (axis, c, want)
        assert [f["code"] for f in r["findings"]] == ["compass_offset"]


def test_far_off_a_magnet_is_a_dipole_and_a_moving_one_swings(tmp_path):
    """200 mm away the disc is its dipole, 2 (mu0 / 4 pi) m / r^3 with m = Br V / mu0; it moves, so it swings."""
    V = math.pi * 2.5e-3 ** 2 * 2e-3
    dip = 2e-7 * (1.4 * V / (4e-7 * math.pi)) / 0.2 ** 3 * 1e6
    r = run(tmp_path, [dict(id="hall", at=[0, 0, -200], moves=True, magnet=dict(shape="disc", dim_mm=[5, 2]))])
    c = r["compasses"][0]
    assert abs(c["swing_ut"] / dip - 1) < 0.01 and c["offset_ut"] == 0, (c, dip)
    assert abs(run(tmp_path, [dict(id="h", at=[0, 0, -200], magnet_am2=1.4 * V / (4e-7 * math.pi))])["compasses"][0]["offset_ut"] - dip) < 0.1


def test_a_lead_matches_check_designs_biot_savart_and_sets_the_heading_error(tmp_path):
    """A straight 30 A lead 40 mm under the compass, square to forward: about 150 uT, a big heading error."""
    lead = dict(id="bat", amps=30, pts=[[0, -300, -40], [0, 300, -40]])
    c = run(tmp_path, leads=[lead])["compasses"][0]
    want = math.hypot(*checks._segment_ut(*lead["pts"], [0, 0, 0], 30))
    assert abs(c["swing_ut"] / want - 1) < 1e-3, (c, want)
    assert c["heading_error_deg"] == 90.0                                   # 150 uT across a ~20 uT horizontal field
    back = dict(id="ret", amps=30, pts=[[0, 300, -42], [0, -300, -42]])     # its return 2 mm away: almost all cancels
    c2 = run(tmp_path, leads=[lead, back])["compasses"][0]
    assert c2["swing_ut"] < 0.06 * c["swing_ut"], c2


def test_it_needs_a_compass(tmp_path):
    (tmp_path / "d.json").write_text(json.dumps(dict(name="m", parts=[])))
    assert "compass" in M.run(dict(design=str(tmp_path / "d.json")))["error"]
