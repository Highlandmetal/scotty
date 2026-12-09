"""Heat: the lumped network against hand sums (one part in still air, a part in a sealed box, the sun), and what it
flags and suggests."""
import json
import math

from scotty import heat as H


def design(tmp_path, parts, **kw):
    (tmp_path / "d.json").write_text(json.dumps(dict(name="t", parts=parts, **kw)))
    return str(tmp_path / "d.json")


def test_a_warm_part_in_still_air_settles_where_the_sums_say(tmp_path):
    """5 W in a 50 mm cube of 100 g in still air: G = (6 + 4) W/m2K x 0.015 m2, so 33.3 K over the air, with a time
    constant of 100 g x 900 / 0.15 = 600 s; after 60 min (6 of them) it is 99.75 % of the way."""
    r = H.run(dict(design=design(tmp_path, [dict(id="esc", mass_g=100, heat_W=5, box=[50, 50, 50], pos=[0, 0, 0])]),
                   phases=[dict(name="on", minutes=60, ambient_c=20)]))
    esc = r["parts"][0]
    assert abs(esc["steady_c"] - (20 + 5 / 0.15)) < 0.05, esc
    assert abs(esc["end_c"] - (20 + 5 / 0.15 * (1 - math.exp(-6)))) < 0.1, esc


def test_a_part_in_a_sealed_box_heats_through_three_films(tmp_path):
    """3 W in a 40 x 30 x 10 mm board inside a 100 mm cube of skin: board to air 10 x A_board, air to skin 10 x A_box,
    skin to outside (6 + 4) x A_box, in series."""
    parts = [dict(id="skin", mass_g=60, box=[100, 100, 100], pos=[0, 0, 0]),
             dict(id="board", mass_g=20, heat_W=3, box=[40, 30, 10], pos=[0, 0, 0], ratings=dict(temp_c=dict(max=85)))]
    r = H.run(dict(design=design(tmp_path, parts), phases=[dict(name="on", minutes=240)]))
    a_b, a_s = 2 * (0.04 * 0.03 + 0.03 * 0.01 + 0.01 * 0.04), 0.06
    want = 20 + 3 * (1 / (10 * a_b) + 1 / (10 * a_s) + 1 / (10 * a_s))
    b = next(p for p in r["parts"] if p["part"] == "board")
    assert r["bays"] == {"skin": ["board"]} and b["bay"] == "skin"
    assert abs(b["steady_c"] - want) < 0.05 and b["limit_c"] == 85, (b, want)


def test_it_flags_a_hot_part_and_says_what_cools_it(tmp_path):
    """The same board held to the skin by two screws, rated 60 C: over its limit, and doubling the board's own film or
    the screws is what helps (the screws most); the sun on the skin adds 1000 x 0.9 x its top (0.01 m2) over the skin's film."""
    parts = [dict(id="skin", mass_g=60, box=[100, 100, 100], pos=[0, 0, 0]),
             dict(id="board", mass_g=20, heat_W=3, box=[40, 30, 10], pos=[0, 0, 0], ratings=dict(temp_c=dict(max=50)),
                  held_by=[dict(to="skin", how="screw", count=2)])]
    r = H.run(dict(design=design(tmp_path, parts), phases=[dict(name="hover", minutes=240)]))
    f = r["findings"]
    assert [x["code"] for x in f] == ["over_temp"] and f[0]["level"] == "function" and f[0]["msg"].index("board to skin (screw)") < f[0]["msg"].index("air in skin"), f
    cool = next(p for p in r["parts"] if p["part"] == "board")["steady_c"]
    alone = H.run(dict(design=design(tmp_path, [dict(parts[1], held_by=[]), parts[0]]), phases=[dict(name="hover", minutes=1)]))
    assert cool < next(p for p in alone["parts"] if p["part"] == "board")["steady_c"] - 1     # the screws carry some away
    sun = H.run(dict(design=design(tmp_path, parts), phases=[dict(name="hover", minutes=1, sun=True)]))
    dsk = next(p for p in sun["parts"] if p["part"] == "skin")["steady_c"] - next(p for p in r["parts"] if p["part"] == "skin")["steady_c"]
    assert abs(dsk - 900 * 0.01 / (10 * 0.06 + 0.0)) < 3.5, dsk                     # less what flows in through the bay


def test_wind_cools_and_phases_switch_heat(tmp_path):
    """A motor at 10 W only in hover, in its 8 m/s prop wash: forced convection 3.9 sqrt(8 / 0.03) on top of radiation."""
    m = dict(id="motor", mass_g=30, heat_W=dict(hover=10), box=[30, 30, 20], pos=[0, 0, 0], thermal=dict(air_ms=8))
    r = H.run(dict(design=design(tmp_path, [m]), phases=[dict(name="ground", minutes=5), dict(name="hover", minutes=60)]))
    mo = r["parts"][0]
    A = 2 * (0.03 * 0.03 + 0.03 * 0.02 + 0.02 * 0.03)
    assert abs(mo["steady_c"] - (20 + 10 / ((6 + 3.9 * math.sqrt(8 / 0.03)) * A))) < 0.05 and mo["phase"] == "hover", mo
    assert "heat_W" in H.run(dict(design=design(tmp_path, [dict(id="x", mass_g=1, box=[1, 1, 1])])))["error"]
