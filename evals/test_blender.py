"""The Blender assembly on made-up boxes: one floats, one passes through the plate, one bond does not meet."""
import json

import pytest

from scotty import assemble, server

BOX = [(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1), (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4),
       (1, 5, 7), (1, 7, 3)]


def box_stl(path, lo, hi):
    v = [(x, y, z) for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]
    rows = ["solid b"]
    for t in BOX:
        rows += ["facet normal 0 0 0", "outer loop"] + ["vertex %g %g %g" % v[i] for i in t] + ["endloop", "endfacet"]
    path.write_text("\n".join(rows + ["endsolid b"]))


def cyl_stl(path, x, y, z0, z1, r, n=48):
    import math
    ring = lambda z: [(x + r * math.cos(2 * math.pi * k / n), y + r * math.sin(2 * math.pi * k / n), z) for k in range(n)]
    lo, hi, rows = ring(z0), ring(z1), ["solid c"]
    tris = []
    for k in range(n):
        k1 = (k + 1) % n
        tris += [(lo[k], lo[k1], hi[k1]), (lo[k], hi[k1], hi[k]), ((x, y, z0), lo[k1], lo[k]), ((x, y, z1), hi[k], hi[k1])]
    for t in tris:
        rows += ["facet normal 0 0 0", "outer loop"] + ["vertex %g %g %g" % v for v in t] + ["endloop", "endfacet"]
    path.write_text("\n".join(rows + ["endsolid c"]))


def ring_stl(path, r0, r1, z0, z1, n):
    """A thick-walled tube, its walls n-sided."""
    import math
    ring = lambda r, z: [(r * math.cos(2 * math.pi * k / n), r * math.sin(2 * math.pi * k / n), z) for k in range(n)]
    i0, i1, o0, o1, tris = ring(r0, z0), ring(r0, z1), ring(r1, z0), ring(r1, z1), []
    for k in range(n):
        j = (k + 1) % n
        tris += [(o0[k], o0[j], o1[j]), (o0[k], o1[j], o1[k]), (i0[k], i1[j], i0[j]), (i0[k], i1[k], i1[j]),
                 (i0[k], i0[j], o0[j]), (i0[k], o0[j], o0[k]), (i1[k], o1[j], i1[j]), (i1[k], o1[k], o1[j])]
    rows = ["solid r"]
    for t in tris:
        rows += ["facet normal 0 0 0", "outer loop"] + ["vertex %g %g %g" % v for v in t] + ["endloop", "endfacet"]
    path.write_text("\n".join(rows + ["endsolid r"]))


def joined_stl(path, solid, *flipped):
    """One STL of several bodies, the later ones faced inward (each facet's last two corners swapped)."""
    body = lambda p: p.read_text().splitlines()[1:-1]
    flip = lambda rows: [x for i in range(0, len(rows), 7) for x in rows[i:i + 2] + [rows[i + 3], rows[i + 2]] + rows[i + 4:i + 7]]
    path.write_text("\n".join(["solid j"] + body(solid) + [x for p in flipped for x in flip(body(p))] + ["endsolid j"]))


needs_blender = pytest.mark.skipif(assemble.find() is None, reason="Blender is not installed")


@needs_blender
def test_parts_face_to_face_are_not_a_clash(tmp_path):
    """A prop's hub sitting on a motor's bell: round parts face to face must not read as passing through. (The whoop's
    real swept prop misread here before clashes were measured with an exact boolean; plain cylinders never did.)"""
    cyl_stl(tmp_path / "bell.stl", 0, 0, 0, 13.5, 9.95)
    cyl_stl(tmp_path / "hub.stl", 0, 0, 13.5, 19.0, 6.5)
    cyl_stl(tmp_path / "magnet.stl", 0, 0, 2.0, 13.5, 9.0)                  # a second shell inside the bell, sharing its top
    design = dict(parts=[dict(id="motor", mesh=["bell.stl", "magnet.stl"], root=True),
                         dict(id="prop", mesh="hub.stl", held_by=[dict(to="motor", how="press")])])
    (tmp_path / "design.json").write_text(json.dumps(design))
    r = server.assemble_in_blender(str(tmp_path / "design.json"), render=False)
    assert r["findings"] == [], r["findings"]


@needs_blender
def test_clearance_fit_and_undrawn_screw(tmp_path):
    """A latch with 0.3 mm of play is held if the design says so; a screw with no shape is not a missing part."""
    box_stl(tmp_path / "plate.stl", (0, 0, 0), (100, 60, 2))
    box_stl(tmp_path / "latch.stl", (10, 10, 2.3), (20, 20, 6))
    design = dict(parts=[dict(id="plate", mesh="plate.stl", root=True),
                         dict(id="latch", mesh="latch.stl", held_by=[dict(to="plate", how="clip", clearance_mm=0.4)]),
                         dict(id="m2x6", fastener=True, qty=4)])
    (tmp_path / "design.json").write_text(json.dumps(design))
    r = server.assemble_in_blender(str(tmp_path / "design.json"), render=False)
    assert r["findings"] == [], r["findings"]
    design["parts"][1]["held_by"][0]["clearance_mm"] = 0.1                         # less play than drawn: an open bond
    (tmp_path / "design.json").write_text(json.dumps(design))
    r = server.assemble_in_blender(str(tmp_path / "design.json"), render=False)
    assert {f["code"] for f in r["findings"]} == {"floating", "bond_open", "nothing_to_mount_on"}, r["findings"]


@needs_blender
def test_leads_heat_paste_and_screws(tmp_path):
    """The speed jet's audit, on boxes: a lead 3 mm from a 400 C nozzle, a lead drawn through a rib, a block bonded
    with 0.3 mm of paste (held), a drawn screw that misses the block it is meant to go into."""
    shapes = dict(plate=((0, 0, 0), (100, 60, 2)), block=((10, 10, 2.3), (30, 30, 12)), nozzle=((60, 40, 2), (80, 55, 20)),
                  rib=((40, 0, 2), (42, 60, 10)), screw=((50, 5, 2), (52, 7, 8)))
    for k, (lo, hi) in shapes.items():
        box_stl(tmp_path / f"{k}.stl", lo, hi)
    bond = lambda: [dict(to="plate", how="bond")]
    design = dict(requirements=dict(hot_clear_mm=4),
                  parts=[dict(id="plate", mesh="plate.stl", root=True),
                         dict(id="block", mesh="block.stl", held_by=bond()),
                         dict(id="nozzle", mesh="nozzle.stl", hot_c=400, held_by=bond()),
                         dict(id="rib", mesh="rib.stl", held_by=bond()),
                         dict(id="screw", mesh="screw.stl", fastener=True, into=["block"])],
                  leads=[dict(id="hot_lead", pts=[[5, 37, 15], [95, 37, 15]], **{"from": "fc.1", "to": "esc.1"}),
                         dict(id="through_lead", pts=[[5, 35, 5], [95, 35, 5]], **{"from": "fc.2", "to": "esc.2"})])
    (tmp_path / "design.json").write_text(json.dumps(design))
    r = server.assemble_in_blender(str(tmp_path / "design.json"), render=False)
    got = {(f["code"], f["where"]) for f in r["findings"]}
    assert got == {("lead_near_hot", "hot_lead"), ("lead_through_part", "through_lead"), ("fastener_misses", "screw")}, r


@needs_blender
def test_screw_drawn_without_threads(tmp_path):
    """The speed jet draws its screws as plain rods: 50 of them sit a thread's depth (0.22-0.27 mm, M2-M3) off their
    inserts and still hold. 0.6 mm off is a screw that misses."""
    box_stl(tmp_path / "plate.stl", (0, 0, 0), (40, 40, 2))
    box_stl(tmp_path / "insert.stl", (10, 10, 2), (20, 20, 8))
    design = dict(parts=[dict(id="plate", mesh="plate.stl", root=True),
                         dict(id="insert", mesh="insert.stl", held_by=[dict(to="plate", how="press")]),
                         dict(id="screw", mesh="screw.stl", fastener=True, into=["insert"])])
    (tmp_path / "design.json").write_text(json.dumps(design))
    for off, expect in ((0.27, set()), (0.6, {"fastener_misses"})):
        box_stl(tmp_path / "screw.stl", (20 + off, 14, 2), (22 + off, 16, 8))
        r = server.assemble_in_blender(str(tmp_path / "design.json"), render=False)
        assert {f["code"] for f in r["findings"]} == expect, (off, r["findings"])


@needs_blender
def test_centre_of_mass(tmp_path):
    """A 100 g plate centred at x 50 and a 50 g block at x 20: the centre of mass is at x 40; the screw's 2 g, not
    drawn, is reported as left out."""
    box_stl(tmp_path / "plate.stl", (0, 0, 0), (100, 60, 2))
    box_stl(tmp_path / "block.stl", (10, 10, 2), (30, 30, 12))
    design = dict(requirements=dict(cg_mm=dict(x=[-5, 0])),
                  parts=[dict(id="plate", mesh="plate.stl", root=True, mass_g=100),
                         dict(id="block", mesh="block.stl", mass_g=50, held_by=[dict(to="plate", how="bond")]),
                         dict(id="m2", fastener=True, mass_g=0.5, qty=4)])
    (tmp_path / "design.json").write_text(json.dumps(design))
    r = server.assemble_in_blender(str(tmp_path / "design.json"), render=False)
    assert r["cg"]["at"] == [40.0, 26.67, 3.0] and r["cg"]["left_out_g"] == 2.0, r["cg"]
    assert [f["code"] for f in r["findings"]] == ["cg_out"], r["findings"]


@needs_blender
def test_assembly_finds_floating_clash_and_open_bond(tmp_path):
    shapes = dict(plate=((0, 0, 0), (100, 60, 2)), block=((10, 10, 2), (30, 30, 12)), rod=((60, 28, -10), (64, 32, 20)),
                  lost=((40, 10, 30), (50, 20, 40)), lid=((70, 5, 7), (90, 25, 9)))
    for k, (lo, hi) in shapes.items():
        box_stl(tmp_path / f"{k}.stl", lo, hi)
    held = lambda: [dict(to="plate", how="bond")]
    design = dict(parts=[dict(id="plate", mesh="plate.stl", root=True),
                         dict(id="block", mesh="block.stl", held_by=held()),
                         dict(id="rod", mesh="rod.stl", held_by=held()),
                         dict(id="lost", mesh="lost.stl"),
                         dict(id="lid", mesh="lid.stl", held_by=held()),
                         dict(id="ghost")])
    (tmp_path / "design.json").write_text(json.dumps(design))
    r = server.assemble_in_blender(str(tmp_path / "design.json"))
    assert "error" not in r, r
    got = {(f["code"], f["where"]) for f in r["findings"]}
    assert got == {("passes_through", "plate+rod"), ("floating", "lost"), ("floating", "lid"), ("bond_open", "lid"),
                   ("nothing_to_mount_on", "lost"), ("nothing_to_mount_on", "lid"), ("not_drawn", "ghost")}, got
    assert [s["touches"] for s in r["steps"]][:2] == [[], ["plate"]]
    assert len(r["images"]) == 2 and all((tmp_path / "assembly" / n).stat().st_size > 5000
                                         for n in ("outside.png", "exploded.png"))


@needs_blender
def test_bond_where_no_corner_is_near(tmp_path):
    """Two bars crossing 0.3 mm apart, bonded: no corner of either is near the other, but their faces are (the speed
    jet's bus conduit 0.07 mm from frame F4 read as more than 0.5 mm off)."""
    box_stl(tmp_path / "lower.stl", (0, 20, 0), (100, 30, 5))
    box_stl(tmp_path / "upper.stl", (45, -40, 5.3), (55, 90, 9))
    design = dict(parts=[dict(id="lower", mesh="lower.stl", root=True),
                         dict(id="upper", mesh="upper.stl", held_by=[dict(to="lower", how="bond")])])
    (tmp_path / "design.json").write_text(json.dumps(design))
    r = server.assemble_in_blender(str(tmp_path / "design.json"), render=False)
    assert r["findings"] == [], r["findings"]


@needs_blender
def test_overlap_thinner_than_the_meshes_chords(tmp_path):
    """A shaft in a collar bored for it, the two meshed differently: their chords interleave in slivers about 0.1 mm thick
    (parts bonded to the speed jet's curved skins). Pushed 2 mm into the collar's
    wall, it is a clash."""
    ring_stl(tmp_path / "collar.stl", 50, 60, 0, 200, 48)          # its bore's chords cut 0.1 mm in
    design = dict(parts=[dict(id="collar", mesh="collar.stl", root=True),
                         dict(id="shaft", mesh="shaft.stl", held_by=[dict(to="collar", how="bond")])])
    (tmp_path / "design.json").write_text(json.dumps(design))
    for r, expect in ((50, set()), (52, {"passes_through"})):
        cyl_stl(tmp_path / "shaft.stl", 0, 0, 0, 200, r, n=192)
        r_ = server.assemble_in_blender(str(tmp_path / "design.json"), render=False)
        assert {f["code"] for f in r_["findings"]} == expect, (r, r_["findings"])


@needs_blender
def test_a_mesh_with_a_hole_is_still_measured_exactly(tmp_path):
    """Real STLs have a few open edges (the jet's wing: 2 in 16,346 faces). Their overlaps are still cut exactly, not
    guessed on a grid (which read the wing and its aileron servo as 3,625 mm3 apart-in-each-other; it is 0)."""
    cyl_stl(tmp_path / "plate.stl", 0, 0, 0, 10, 40)
    text = (tmp_path / "plate.stl").read_text().split("facet normal")
    (tmp_path / "plate.stl").write_text(text[0] + "facet normal" + "facet normal".join(text[2:]))   # a side triangle short
    box_stl(tmp_path / "block.stl", (-10, -10, 8), (10, 10, 20))                                    # 2 mm into it: 800 mm3
    design = dict(parts=[dict(id="plate", mesh="plate.stl", root=True),
                         dict(id="block", mesh="block.stl", held_by=[dict(to="plate", how="bond")])])
    (tmp_path / "design.json").write_text(json.dumps(design))
    r = server.assemble_in_blender(str(tmp_path / "design.json"), render=False)
    f = [x for x in r["findings"] if x["code"] == "passes_through"]
    assert len(f) == 1 and abs(float(f[0]["msg"].split("same ")[1].split(" mm3")[0]) - 800) < 20, r["findings"]


@needs_blender
def test_a_pin_in_a_hollow_part(tmp_path):
    """A pin in a closed bore inside a moulded part, the bore meshed as an inward-facing shell (the speed jet's aileron
    and its spar bar, read as 502 mm3 into each other): the bore is empty, not solid, so the pin is not in the part."""
    box_stl(tmp_path / "box.stl", (0, 0, 0), (60, 30, 30))
    cyl_stl(tmp_path / "bore.stl", 30, 15, 5, 25, 8, n=24)
    joined_stl(tmp_path / "hollow.stl", tmp_path / "box.stl", tmp_path / "bore.stl")
    cyl_stl(tmp_path / "pin.stl", 30, 15, 5, 25, 8, n=96)
    design = dict(parts=[dict(id="hollow", mesh="hollow.stl", root=True),
                         dict(id="pin", mesh="pin.stl", held_by=[dict(to="hollow", how="bond")])])
    (tmp_path / "design.json").write_text(json.dumps(design))
    r = server.assemble_in_blender(str(tmp_path / "design.json"), render=False)
    assert r["findings"] == [], r["findings"]


@needs_blender
def test_a_body_faced_wrong_in_open_air_is_still_solid(tmp_path):
    """A bought part whose file faces one body inward where it sits in the part's open air (a magnet in a motor's bell):
    it is a body, not a hole, so a pin pushed into it clashes. The pin lies wholly inside, touching no face (as the
    speed jet's lead clips sit in its wing's core): it is still in contact, not loose."""
    ring_stl(tmp_path / "bell.stl", 10, 20, 0, 40, 48)
    cyl_stl(tmp_path / "magnet.stl", 0, 0, 5, 35, 5, n=24)            # in the bell's bore, inside its bounding box
    joined_stl(tmp_path / "motor.stl", tmp_path / "bell.stl", tmp_path / "magnet.stl")
    cyl_stl(tmp_path / "pin.stl", 0, 0, 10, 30, 3)
    design = dict(parts=[dict(id="motor", mesh="motor.stl", root=True),
                         dict(id="pin", mesh="pin.stl", held_by=[dict(to="motor", how="bond")])])
    (tmp_path / "design.json").write_text(json.dumps(design))
    r = server.assemble_in_blender(str(tmp_path / "design.json"), render=False)
    codes = {f["code"] for f in r["findings"]}
    assert "passes_through" in codes and "bond_open" not in codes, r["findings"]


@needs_blender
def test_way_in(tmp_path):
    """A board must be able to come in along its approach: through a closed box's wall it can't (the speed quad's ESC
    and its tail block), from the open top it can, and not once the lid is on."""
    box_stl(tmp_path / "floor.stl", (0, 0, 0), (50, 50, 2))
    for k, (lo, hi) in enumerate([((0, 0, 2), (2, 50, 30)), ((48, 0, 2), (50, 50, 30)), ((2, 0, 2), (48, 2, 30)), ((2, 48, 2), (48, 50, 30))]):
        box_stl(tmp_path / f"wall{k}.stl", lo, hi)
    box_stl(tmp_path / "lid.stl", (0, 0, 30), (50, 50, 32))
    box_stl(tmp_path / "board.stl", (10, 10, 2), (40, 40, 4))
    walls = [dict(id=f"wall{k}", mesh=f"wall{k}.stl", held_by=[dict(to="floor", how="bond")]) for k in range(4)]

    def run(approach, lid=False, together=False):
        parts = [dict(id="floor", mesh="floor.stl", root=True), *walls]
        if lid:
            parts.append(dict(id="lid", mesh="lid.stl", held_by=[dict(to="wall0", how="bond")], **({"step": "s"} if together else {})))
        parts.append(dict(id="board", mesh="board.stl", approach=approach, held_by=[dict(to="floor", how="bond")],
                          **({"step": "s"} if together else {})))
        (tmp_path / "design.json").write_text(json.dumps(dict(parts=parts)))
        return [(f["code"], f["msg"]) for f in server.assemble_in_blender(str(tmp_path / "design.json"), render=False)["findings"]]
    assert run([0, 0, 1]) == []
    side = run([1, 0, 0])
    assert len(side) == 1 and side[0][0] == "blocked_path" and "wall1 8 mm" in side[0][1], side
    top = run([0, 0, 1], lid=True)
    assert [c for c, _ in top] == ["blocked_path"] and "lid" in top[0][1], top
    assert run([0, 0, 1], lid=True, together=True) == []                    # lid and board go in as one sub-assembly
