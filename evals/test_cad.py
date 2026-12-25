"""build_cad and make_drawing on a bracket written here: an L of 8 mm plate with four Ø6.6 holes. Never a real user's
CAD. The first run makes ~/.cache/scotty/cad with uv (build123d, matplotlib)."""
import json
import math
import re
import shutil
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from scotty import cad, server
from scotty.drop_sim import read_stl

pytestmark = pytest.mark.skipif(shutil.which("uv") is None, reason="uv is not installed")

BRACKET = """
from build123d import *
w = params.get("width", 80)
d, t, hole = 50, 8, 6.6
with BuildPart() as bracket:
    Box(w, d, t, align=(Align.MIN, Align.MIN, Align.MIN))
    with Locations((0, d - t, 0)):
        Box(w, t, 40, align=(Align.MIN, Align.MIN, Align.MIN))
    with Locations((w / 2, (d - t) / 2, t)):
        with GridLocations(w - 24, d - t - 20, 2, 2):
            Hole(hole / 2)
parts = {"bracket": bracket}
"""


def volume(w):
    return w * 50 * 8 + w * 8 * 32 - 4 * math.pi * 3.3 ** 2 * 8


def script(tmp_path, text, name="part.py"):
    p = tmp_path / name
    p.write_text(text)
    return str(p)


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("cad")
    out = tmp / "bracket"
    r = server.build_cad(script(tmp, BRACKET, "bracket.py"), str(out), material="6061-T6")
    return tmp, out, r


def test_build_writes_step_stl_and_design(built):
    _, out, r = built
    assert "error" not in r, r
    p = r["parts"][0]
    assert p["id"] == "bracket" and p["volume_mm3"] == pytest.approx(volume(80), rel=1e-6)
    assert p["box_mm"] == [[0, 0, 0], [80, 50, 40]]
    assert p["mass_g"] == pytest.approx(volume(80) * 2700e-6, rel=1e-4)
    step = (out / "cad" / "bracket.step").read_text()
    assert step.startswith("ISO-10303-21") and "MANIFOLD_SOLID_BREP" in step
    assert "PRODUCT('bracket'" in step and "DESCRIPTIVE_REPRESENTATION_ITEM('6061-T6','')" in step   # named, and of what
    t = read_stl(out / "stl" / "bracket.stl")
    import numpy as np
    assert np.einsum("ij,ij->i", t[:, 0], np.cross(t[:, 1], t[:, 2])).sum() / 6 == pytest.approx(volume(80), rel=0.01)
    d = json.loads((out / "design.json").read_text())
    assert {"id": "bracket", "cad": "cad/bracket.step", "mesh": "stl/bracket.stl", "material": "6061-T6",
            "mass_g": p["mass_g"]}.items() <= d["parts"][0].items()


def materials_in(step):                                    # {product: material}, following the ids as a CAD program does
    t, out = step.read_text(), {}
    for pdef, pd in re.findall(r"#(\d+) = PROPERTY_DEFINITION\('material property','material name',#(\d+)\);", t):
        rep = re.search(rf"PROPERTY_DEFINITION_REPRESENTATION\(#{pdef},#(\d+)\)", t)[1]
        item = re.search(rf"#{rep} = REPRESENTATION\('material name',\(#(\d+)\)", t)[1]
        form = re.search(rf"#{pd} = PRODUCT_DEFINITION\('[^']*','[^']*',#(\d+)", t)[1]
        prod = re.search(rf"#{form} = PRODUCT_DEFINITION_FORMATION\('[^']*','[^']*',#(\d+)", t)[1]
        out[re.search(rf"#{prod} = PRODUCT\('([^']*)'", t)[1]] = re.search(
            rf"#{item} = DESCRIPTIVE_REPRESENTATION_ITEM\('([^']*)'", t)[1]
    return out


def test_each_part_is_named_and_made_of_its_material_in_the_files(tmp_path):
    # two parts, one of them three separate solids off the origin: each part's file, and the one file that holds both
    src = ("from build123d import *\nparts = {'plate': Box(40, 20, 2), "
           "'posts': Compound([Pos(10 * k, 0, 8) * Cylinder(2, 12) for k in range(3)])}\n")
    out = tmp_path / "rig"
    r = server.build_cad(script(tmp_path, src, "rig.py"), str(out), material={"plate": "carbon/epoxy quasi-iso", "posts": "PETG"})
    assert "error" not in r, r
    assert r["whole"] == "rig.step" and json.loads((out / "design.json").read_text())["cad"] == "rig.step"
    assert materials_in(out / "rig.step") == {"plate": "carbon/epoxy quasi-iso", "posts": "PETG"}
    assert materials_in(out / "cad" / "plate.step") == {"plate": "carbon/epoxy quasi-iso"}
    assert materials_in(out / "cad" / "posts.step") == {"posts": "PETG"}
    assert "POSITIVE_RATIO_MEASURE(1.27)" in (out / "cad" / "posts.step").read_text()        # its density, g/cm3
    r = server.build_cad(str(tmp_path / "rig.py"), str(out), material={"posts": 1100})      # a bare density names nothing
    assert "error" not in r, r
    assert materials_in(out / "rig.step") == {"plate": "carbon/epoxy quasi-iso"}


def test_params_edit_the_part_in_place(built):
    tmp, out, _ = built
    d = json.loads((out / "design.json").read_text())
    d["parts"][0]["held_by"] = [{"to": "frame", "how": "screw", "count": 4}]       # the agent's own fields stay
    (out / "design.json").write_text(json.dumps(d))
    r = server.build_cad(str(tmp / "bracket.py"), str(out), params={"width": 100})
    assert "error" not in r, r
    assert r["parts"][0]["volume_mm3"] == pytest.approx(volume(100), rel=1e-6)
    d = json.loads((out / "design.json").read_text())
    assert len(d["parts"]) == 1
    p = d["parts"][0]
    assert p["params"] == {"width": 100} and p["held_by"][0]["count"] == 4
    assert p["material"] == "6061-T6" and p["mass_g"] == pytest.approx(volume(100) * 2700e-6, rel=1e-4)
    server.build_cad(str(tmp / "bracket.py"), str(out))                             # back to 80 for the drawing


def test_drawing_has_views_dims_datums_and_frames(built):
    _, out, _ = built
    r = server.make_drawing(str(out / "cad" / "bracket.step"), str(out / "design.json"))
    assert "error" not in r, r
    for ext in ("svg", "pdf", "png"):
        assert (out / "drawings" / f"bracket.{ext}").stat().st_size > 1000
    assert (out / "drawings" / "bracket.pdf").read_bytes().startswith(b"%PDF")
    root = ET.parse(out / "drawings" / "bracket.svg").getroot()
    ids = [g.get("id") or "" for g in root.iter("{http://www.w3.org/2000/svg}g")]
    text = lambda gid: "".join(next(g for g in root.iter("{http://www.w3.org/2000/svg}g") if g.get("id") == gid).itertext()).strip()
    for v in ("front", "top", "right", "iso"):
        assert any(i.startswith(f"visible-{v}-") for i in ids), v
    assert any(i.startswith("hidden-front-") for i in ids)            # the holes, dashed, in the front view
    dims = [text(i) for i in ids if i.startswith("dim-")]
    assert len(dims) >= 8 and {"80", "50", "40", "8", "12", "68"} <= set(dims), dims
    assert {i for i in ids if i.startswith("datum-")} == {"datum-A", "datum-B", "datum-C"}
    assert [text(i) for i in ids if i.startswith("hole-")] == ["4× Ø6.6 THRU"]
    fcf = {i.split("-")[1]: text(i) for i in ids if i.startswith("fcf-")}
    assert fcf == {"position": "Ø0.6", "flatness": "0.2"}            # ISO 2768-mK: ±0.3 at 80 mm; K flatness 0.2
    assert r["datums"][0]["normal"] == [0, 0, -1] and r["datums"][0]["name"] == "A"     # the base's underside
    assert text("title-material") == "6061-T6" and text("title-tolerance") == "ISO 2768-mK"


def test_drawing_takes_tolerances_from_the_stacks(built, tmp_path):
    _, out, _ = built
    d = json.loads((out / "design.json").read_text())
    d["stacks"] = [{"id": "bolt_fit", "dims": [{"name": "hole spacing", "part": "bracket", "nom": 56, "tol": 0.05},
                                               {"name": "frame spacing", "part": "frame", "nom": 56, "tol": 0.01}], "max": 0.4}]
    (tmp_path / "design.json").write_text(json.dumps(d))
    r = server.make_drawing(str(out / "cad" / "bracket.step"), str(tmp_path / "design.json"), out_dir=str(tmp_path))
    assert {f["kind"]: f["tol_mm"] for f in r["fcfs"]} == {"position": 0.1, "flatness": 0.05}


def test_a_bad_script_says_its_line(tmp_path):
    r = server.build_cad(script(tmp_path, "from build123d import *\n\nb = Box(10, 10)\nparts = {'b': b}\n"))
    assert r["line"] == 3 and r["code"] == "b = Box(10, 10)" and "TypeError" in r["error"]
    r = server.build_cad(script(tmp_path, "x = (\n", "syntax.py"))
    assert "SyntaxError" in r["error"] and r["line"] == 1
    r = server.build_cad(script(tmp_path, "from build123d import *\nb = Box(1, 1, 1)\n", "noparts.py"))
    assert "parts = {id: shape}" in r["error"]


def test_a_script_past_its_time_is_stopped(tmp_path):
    t0 = time.time()
    r = server.build_cad(script(tmp_path, "import time\ntime.sleep(600)\n"), timeout_s=20)
    assert "ran past 20 s" in r["error"] and time.time() - t0 < 60
    assert ": at " in r["error"] and ".py:2" in r["error"], r["error"]     # where it was stuck: line 2, the sleep


def test_a_script_that_prints_a_lot_still_builds(tmp_path):
    # its output goes to a file and only the tail comes back: printing can't fill Scotty's memory or hide the result
    r = server.build_cad(script(tmp_path, "from build123d import *\nfor i in range(100000):\n    print('x' * 50)\n"
                                          "parts = {'b': Box(10, 10, 10)}\n"))
    assert "error" not in r, r.get("error")
    assert len(r.get("printed", "")) <= 2000


def test_a_script_that_prints_forever_is_stopped(tmp_path, monkeypatch):
    from scotty import cad
    monkeypatch.setattr(cad, "PRINT_MAX", 2 << 20)
    t0 = time.time()
    r = server.build_cad(script(tmp_path, "while True:\n    print('x' * 1000)\n"), timeout_s=60)
    assert "printed over 2 MB" in r["error"] and time.time() - t0 < 30, r


def test_the_parent_checks_the_parts_the_child_returns(tmp_path):
    # the script runs the child: it can print the final line itself, with a part id or files of its choosing
    for part in (dict(id="../../x", step="cad/x.step", stl="stl/x.stl"), dict(id="x", step="/etc/x.step", stl="stl/x.stl"),
                 dict(id="x", step="cad/x.step", stl="../../x.stl")):
        line = json.dumps(dict(parts=[dict(part, volume_mm3=1.0)], notes=[], params={}))
        r = server.build_cad(script(tmp_path, f"import os\nprint({line!r}, flush=True)\nos._exit(0)\n"), str(tmp_path / "out"))
        assert "breaks the rules" in r.get("error", ""), (part, r)
    assert not (tmp_path / "out" / "design.json").exists()


def test_no_network(tmp_path):
    r = server.build_cad(script(tmp_path, "import socket\nsocket.create_connection(('example.com', 80), timeout=5)\n"))
    assert "PermissionError" in r["error"] and r["line"] == 2


def test_no_writes_outside_the_output_folder(tmp_path):
    bad = tmp_path / "outside.txt"
    for code in (f"open({str(bad)!r}, 'w').write('x')", f"import pathlib\npathlib.Path({str(bad)!r}).write_text('x')",
                 f"import os\nos.close(os.open({str(bad)!r}, os.O_CREAT | os.O_WRONLY))",
                 "import subprocess\nsubprocess.run(['touch', " + repr(str(bad)) + "])"):
        r = server.build_cad(script(tmp_path, code), str(tmp_path / "out"))
        assert "PermissionError" in r["error"], (code, r)
        assert not bad.exists()
    # the audit hook alone is no fence (sys.audit can be replaced): the OS sandbox has to hold, whatever out_dir is called
    if sys.platform != "win32":
        sneak = (f"import sys\nsys.audit = lambda *a: None\nimport subprocess\nsubprocess.run(['touch', {str(bad)!r}])\n"
                 "from build123d import Box\nparts = {'b': Box(1, 1, 1)}\n")
        for out in ("out", 'q") (literal "/dev/null"))(allow file-write* (subpath "/")) (allow file-write* (literal "B'):
            r = server.build_cad(script(tmp_path, sneak), str(tmp_path / out))
            assert not bad.exists(), (out, r)
    # inside it is fine
    r = server.build_cad(script(tmp_path, "open('note.txt', 'w').write('x')\nfrom build123d import Box\n"
                                          "parts = {'b': Box(1, 2, 3)}\n"), str(tmp_path / "out"))
    assert "error" not in r and (tmp_path / "out" / "note.txt").exists()


def test_the_hook_alone_refuses_what_got_past_it(tmp_path, monkeypatch):
    """Where the computer has no OS sandbox (Windows): rewriting the hook through gc, replacing the function it checks paths
    with, and OpenCascade's own writer each wrote outside out_dir (22 Dec audit). It is still no sandbox."""
    from scotty import cad
    monkeypatch.setattr(cad, "jail", lambda cmd, out: (cmd, "none, for this test"))
    bad = tmp_path / "outside.step"
    for code in ("import gc\ngc.get_objects()", "import gc\ngc.get_referrers(open)",
                 f"import os\nos.path.realpath = lambda p: os.getcwd()\nopen({str(bad)!r}, 'w')",
                 f"from build123d import *\nexport_step(Box(1, 1, 1), {str(bad)!r})",
                 f"import build123d as bd, pathlib\nbd.export_brep(bd.Box(1, 1, 1), file_path=pathlib.Path({str(bad)!r}))"):
        r = server.build_cad(script(tmp_path, code), str(tmp_path / "out"))
        assert "PermissionError" in r.get("error", ""), (code, r)
        assert not bad.exists(), code
    r = server.build_cad(script(tmp_path, "from build123d import *\nb = Box(1, 1, 1)\nexport_step(b, 'mine.step')\nparts = {'b': b}\n"),
                         str(tmp_path / "out"))
    assert "error" not in r and (tmp_path / "out" / "mine.step").exists(), r


@pytest.mark.skipif(sys.platform != "darwin", reason="sandbox-exec is macOS's")
def test_the_script_cannot_read_scottys_sign_in(tmp_path, monkeypatch):
    from scotty import highland
    monkeypatch.setattr(highland, "CONFIG", tmp_path / "config")
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "highland-token.json").write_text("secret")
    r = server.build_cad(script(tmp_path, f"print(open({str(tmp_path / 'config' / 'highland-token.json')!r}).read())\n"),
                         str(tmp_path / "out"))
    assert "PermissionError" in r["error"] and "secret" not in json.dumps(r)


def test_part_ids_stay_file_names_and_the_users_tmp_is_kept(tmp_path):
    out = tmp_path / "out"
    (out / ".tmp").mkdir(parents=True)
    (out / ".tmp" / "mine.txt").write_text("keep")                     # a folder the user already had there
    r = server.build_cad(script(tmp_path, "from build123d import Box\nparts = {'../../escape': Box(1, 1, 1)}\n"), str(out))
    assert "part id" in r["error"] and not list(tmp_path.rglob("escape*"))
    assert (out / ".tmp" / "mine.txt").read_text() == "keep" and not list(out.glob(".scotty-tmp-*"))


def test_holes_facing_each_other_on_one_axis_are_each_called_out(tmp_path):
    """Two blind holes from opposite ends share an axis and a size: they are two holes, not one with a gap."""
    r = server.build_cad(script(tmp_path, "import build123d as bd\nparts = {'bar': bd.Box(60, 20, 20)"
                                " - bd.Pos(25, 0, 0) * bd.Rot(0, 90, 0) * bd.Cylinder(3, 10)"
                                " - bd.Pos(-25, 0, 0) * bd.Rot(0, 90, 0) * bd.Cylinder(3, 10)}\n", "bar.py"), str(tmp_path / "o"))
    assert "error" not in r, r
    d = server.make_drawing(str(tmp_path / "o" / "cad" / "bar.step"))
    assert d["holes"] == ["2× Ø6 ↧ 10"], d


def test_another_scottys_environment_is_never_wiped(tmp_path, monkeypatch):
    """Two versions that want different packages each keep their own: the first one's may be in use."""
    made = []

    def uv(cmd, **kw):
        if "venv" in cmd:
            assert not (Path(cmd[-1]) / "pkgs.txt").exists(), "a finished environment was about to be cleared"
            made.append(cmd[-1])
            (Path(cmd[-1]) / "bin").mkdir(parents=True, exist_ok=True)
            (Path(cmd[-1]) / "Scripts").mkdir(exist_ok=True)
            (Path(cmd[-1]) / "bin/python").touch()
            (Path(cmd[-1]) / "Scripts/python.exe").touch()
    monkeypatch.setattr(cad.subprocess, "run", uv)
    monkeypatch.setattr(cad.shutil, "which", lambda name: name)
    monkeypatch.setattr(cad, "ENV", tmp_path / "cad")
    first = cad.python()
    monkeypatch.setattr(cad, "PKGS", ["another==1"])
    second = cad.python()
    assert first != second and cad.python() == second and len(made) == 2
    monkeypatch.undo()
    monkeypatch.setattr(cad, "ENV", tmp_path / "cad")
    assert cad.python() == first and first.exists()
