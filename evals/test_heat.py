"""Heat: the lumped network against hand sums (one part in still air, a part in a sealed box, the sun), and what it
flags and suggests."""
import json
import math

from scotty import heat as H


def surface(q, dims, v=0.0, eps=0.9, air=20.0):
    """A box's steady surface temperature (C) shedding q W into still or moving air, written out from Incropera: Churchill
    & Chu on its four sides, Lloyd-Moran / McAdams on top (0.54 Ra^1/4) and bottom (0.27 Ra^1/4), mixed with the forced
    film 3.9 sqrt(v / L) by cubes, and radiation at eps. dims in m, z up."""
    a, b, c = dims
    A, top, Lc = 2 * (a * b + b * c + c * a), a * b, a * b / (2 * (a + b))
    ts = air + 10
    for _ in range(200):
        tf = (ts + air) / 2 + 273.15
        nu, k, pr = 1.5e-5 * (tf / 293.15) ** 1.75, 0.0257 * (tf / 293.15) ** 0.85, 0.71
        ra = lambda x: 9.81 / tf * (ts - air) * x ** 3 / (nu * nu / pr)
        side = (0.825 + 0.387 * ra(c) ** (1 / 6) / (1 + (0.492 / pr) ** (9 / 16)) ** (8 / 27)) ** 2 * k / c
        nat = side * (A - 2 * top) + (0.54 + 0.27) * ra(Lc) ** 0.25 * k / Lc * top
        forced = 3.9 * math.sqrt(v / max(a, b, c)) * A if v else 0
        T, Ta = ts + 273.15, air + 273.15
        ts = 0.5 * ts + 0.5 * (air + q / ((nat ** 3 + forced ** 3) ** (1 / 3) + eps * 5.670e-8 * (T * T + Ta * Ta) * (T + Ta) * A))
    return ts


def design(tmp_path, parts, **kw):
    (tmp_path / "d.json").write_text(json.dumps(dict(name="t", parts=parts, **kw)))
    return str(tmp_path / "d.json")


def test_a_warm_part_in_still_air_settles_where_the_sums_say(tmp_path):
    """5 W in a 50 mm cube of 100 g in still air: natural convection and radiation at emissivity 0.9 settle it near 46.6
    C (26.6 K over the air), or near 61 C bare (0.1); the films' conductance near 0.19 W/K gives a time constant near
    100 g x 900 / 0.19 = 480 s, so after 60 min it is there."""
    cube = dict(id="esc", mass_g=100, heat_W=5, box=[50, 50, 50], pos=[0, 0, 0])
    r = H.run(dict(design=design(tmp_path, [cube]), phases=[dict(name="on", minutes=60, ambient_c=20)]))
    esc = r["parts"][0]
    assert abs(esc["steady_c"] - surface(5, (0.05,) * 3)) < 0.05 and abs(esc["steady_c"] - 46.6) < 0.3, esc
    assert abs(esc["end_c"] - esc["steady_c"]) < 0.2, esc
    bare = H.run(dict(design=design(tmp_path, [dict(cube, thermal=dict(emissivity=0.1))]), phases=[dict(name="on", minutes=1)]))
    assert abs(bare["parts"][0]["steady_c"] - surface(5, (0.05,) * 3, eps=0.1)) < 0.05, bare


def test_a_part_with_a_mesh_and_no_box_has_the_size_of_its_mesh(tmp_path):
    """As build_cad leaves one. It had no outside to lose heat through, and read 1,900 C with no word of warning."""
    import numpy as np

    from scotty.drop_sim import box_tris
    t = np.asarray(box_tris(np.array([-25.0] * 3), np.array([25.0] * 3)), float)
    (tmp_path / "c.stl").write_text("solid c\n" + "".join(
        "facet normal 0 0 0\nouter loop\n" + "".join("vertex %g %g %g\n" % tuple(v) for v in tri) + "endloop\nendfacet\n" for tri in t) + "endsolid c\n")
    part, on = dict(id="esc", mass_g=100, heat_W=5), [dict(name="on", minutes=60)]
    by_mesh, by_box = (H.run(dict(design=design(tmp_path, [dict(part, **k)]), phases=on))["parts"][0]["steady_c"] for k in (dict(mesh="c.stl"), dict(box=[50, 50, 50])))
    assert by_mesh == by_box


def test_a_part_in_a_sealed_box_heats_through_three_films(tmp_path):
    """3 W in a 40 x 30 x 10 mm board inside a 100 mm cube of skin: board to air 10 x A_board, air to skin 10 x A_box,
    in series with the skin's outside films."""
    parts = [dict(id="skin", mass_g=60, box=[100, 100, 100], pos=[0, 0, 0]),
             dict(id="board", mass_g=20, heat_W=3, box=[40, 30, 10], pos=[0, 0, 0], ratings=dict(temp_c=dict(max=85)))]
    r = H.run(dict(design=design(tmp_path, parts), phases=[dict(name="on", minutes=240)]))
    a_b, a_s = 2 * (0.04 * 0.03 + 0.03 * 0.01 + 0.01 * 0.04), 0.06
    want = surface(3, (0.1,) * 3) + 3 * (1 / (10 * a_b) + 1 / (10 * a_s))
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
    """A motor at 10 W only in hover, in its 8 m/s prop wash: forced convection 3.9 sqrt(8 / 0.03) mixed with natural, and
    radiation."""
    m = dict(id="motor", mass_g=30, heat_W=dict(hover=10), box=[30, 30, 20], pos=[0, 0, 0], thermal=dict(air_ms=8))
    r = H.run(dict(design=design(tmp_path, [m]), phases=[dict(name="ground", minutes=5), dict(name="hover", minutes=60)]))
    mo = r["parts"][0]
    assert abs(mo["steady_c"] - surface(10, (0.03, 0.03, 0.02), v=8)) < 0.05 and mo["phase"] == "hover", mo
    assert "heat_W" in H.run(dict(design=design(tmp_path, [dict(id="x", mass_g=1, box=[1, 1, 1])])))["error"]
