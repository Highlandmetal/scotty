"""Airflow (OpenFOAM) against a handbook number, and the axes it turns the design into. The run needs OpenFOAM."""
import json
import math
import os
import time

import numpy as np
import pytest

from scotty import cfd


def test_the_air_comes_from_below_the_nose_and_from_the_right():
    """Flying along x with z up: at 10 degrees nose up the air goes back and up past it and lift leans forward; at
    10 degrees of sideslip (nose left of the path) the air goes back and to the left (+y)."""
    s, c = math.sin(math.radians(10)), math.cos(math.radians(10))
    M = cfd.frame([1, 0, 0], [0, 0, 1], 0, 0)[0]
    assert np.allclose(M, [[-1, 0, 0], [0, -1, 0], [0, 0, 1]])
    M = cfd.frame([1, 0, 0], [0, 0, 1], 10, 0)[0]
    assert np.allclose(M[0], [-c, 0, s]) and np.allclose(M[2], [s, 0, c])
    M = cfd.frame([1, 0, 0], [0, 0, 1], 0, 10)[0]
    assert np.allclose(M[0], [-c, s, 0]) and np.allclose(np.cross(M[0], M[1]), M[2])


def test_bad_input(tmp_path):
    (tmp_path / "d.json").write_text(json.dumps(dict(parts=[dict(id="a", box=[1, 1, 1])])))
    d = str(tmp_path / "d.json")
    assert "no design" in cfd.start(dict(design=str(tmp_path / "x.json"), speed_ms=10))["error"]
    assert "speed_ms" in cfd.start(dict(design=d, speed_ms=0))["error"]
    assert "mesh" in cfd.start(dict(design=d, speed_ms=10, mesh="huge"))["error"]
    assert "along each other" in cfd.start(dict(design=d, speed_ms=10, forward=[0, 0, 1]))["error"]


@pytest.mark.skipif(not cfd.openfoam(), reason="OpenFOAM is not installed")
def test_a_cube_face_on(tmp_path):
    """A 100 mm cube face on at 20 m/s (Re 130,000): Cd 1.05 in the handbooks (Hoerner), the edges fixing where the
    flow leaves, so steady RANS should land near it (it read 14 % high
    in a box 2 lengths ahead and 3 to the side: the box is 5 and 7 now). Square on, so no lift, no side force, no moments. Named "mid", as
    the speed quad's middle is: a refinement box of that name once took its place and read 10 kN."""
    (tmp_path / "d.json").write_text(json.dumps(dict(name="cube", parts=[dict(id="mid", box=[100, 100, 100])])))
    r = cfd.start(dict(design=str(tmp_path / "d.json"), speed_ms=20, mesh="coarse", run_dir=str(tmp_path / "run")))
    assert "error" not in r, r
    t0 = time.time()
    while "drag_N" not in (s := cfd.status(r["run_dir"])) and "error" not in s and time.time() - t0 < 3600:
        time.sleep(5)
    assert "error" not in s, s
    assert abs(s["cda_m2"] / 0.01 / 1.05 - 1) < 0.06, s                  # 1.045 on the Mac
    assert abs(s["lift_N"]) < 0.02 * s["drag_N"] and abs(s["side_N"]) < 0.02 * s["drag_N"], s
    assert s["parts"][0]["part"] == "mid" and s["parts"][0]["pct"] == 100.0, s["parts"]


def test_a_part_inside_the_skin_that_feels_the_air_is_a_leak():
    """A battery inside its shell's box carrying force means air got in; a part beside the shell is just in the air."""
    job = dict(axes=np.eye(3).tolist(), speed_ms=20, forward=[1, 0, 0], up=[0, 0, 1], right=[0, -1, 0], lo=[0, 0, 0],
               hi=[0.1, 0.1, 0.1], moment_about_mm=[0, 0, 0], moment_about="given", run=".", started=time.time(),
               boxes=dict(shell=[[0, 0, 0], [100, 100, 100]], battery=[[20, 20, 20], [60, 60, 60]],
                          fin=[[100, 40, 40], [140, 60, 60]]))
    run = dict(force=np.array([10.0, 0, 0]), moment=np.zeros(3), spread_pct=0.1, iterations=600, y_plus=None,
               cells=1000, parts=[("shell", 8.0, 0), ("battery", 1.0, 0), ("fin", 1.0, 0)])
    found = {f["code"]: f for f in cfd.report(job, run, run)["findings"]}
    assert found["air_inside"]["where"] == "battery", found


def test_a_container_is_held_to_its_own_cores(monkeypatch):
    """A rented machine's 32 cores on a host of 128: os.cpu_count() says 128 there."""
    monkeypatch.setattr(cfd.os, "cpu_count", lambda: 128)
    for limit, n in (("3200000 100000", 32), ("max 100000", 128), ("50000 100000", 1), ("", 128)):
        monkeypatch.setattr(cfd.Path, "read_text", lambda self, *a, _l=limit, **k: _l)
        assert cfd.cpus() == n, limit


def test_where_a_run_goes(monkeypatch):
    """70 % of 10 cores is 7: with 1 busy a run takes the 6 left; with 9 busy it goes out if there is credit, else it
    takes one core here; the settings can send it out whatever the load."""
    from scotty import highland
    monkeypatch.setattr(cfd.os, "cpu_count", lambda: 10)
    account = {}

    def call(self, method, path, body=None):
        if not account:
            raise highland.SiteError("signin")
        return account
    monkeypatch.setattr(highland.Site, "call", call)
    monkeypatch.setattr(highland, "saved_sign_in", lambda: True)    # a sign-in on file; the site decides if it's live
    monkeypatch.setattr(cfd, "busy_cores", lambda n: 1.0)
    assert cfd.place({"cores": 8})[:2] == ("local", 6)
    monkeypatch.setattr(cfd, "busy_cores", lambda n: 9.0)
    assert cfd.place({"cores": 8})[:2] == ("local", 1)                  # not signed in: no credit
    account.update(settings=dict(max_local_cpu_pct=70, place={}, job_cap_cents=500), credit_cents=2000)
    w, _, why = cfd.place({"cores": 8})
    assert w == "local" and "where: rented" in why                     # Ask me: never out without the user's yes
    assert cfd.place({"cores": 8, "where": "rented"})[0] == "rented"
    monkeypatch.setattr(cfd, "busy_cores", lambda n: 0.0)
    account["settings"]["place"] = {"airflow": "rented"}
    assert cfd.place({"cores": 8})[0] == "rented"
    assert cfd.place({"cores": 8, "where": "local"})[:2] == ("local", 7)
    assert cfd.place({"cores": 8}, "antenna")[:2] == ("local", 7)         # each kind has its own setting


def leaky_box(gap):
    """A 200 mm box with 10 mm walls as six plates, its lid `gap` mm short of the front wall; an 80 mm core inside."""
    from scotty.drop_sim import box_tris
    o, t = 100, 10
    plates = [((-o, -o, -o), (o, o, -o + t)), ((-o, -o, o - t), (o - gap, o, o)), ((-o, -o, -o + t), (-o + t, o, o - t)),
              ((o - t, -o, -o + t), (o, o, o - t)), ((-o + t, -o, -o + t), (o - t, -o + t, o - t)),
              ((-o + t, o - t, -o + t), (o - t, o, o - t))]
    skin = np.concatenate([box_tris(np.array(a, float), np.array(b, float)) for a, b in plates])
    return skin, box_tris(np.array([-40.0] * 3), np.array([40.0] * 3))


def test_the_air_a_skin_closes_in_is_found_and_an_opening_is_left_open():
    """Leak closure needs a point in the air between the skin and what it holds: found for a sealed box and for one
    whose lid leaves a 12 mm seam, never for a lid open 120 mm (that air is outside, and sealing it changes the shape),
    and never in a part's material."""
    for gap, found in ((0, True), (12, True), (120, False)):
        skin, core = leaky_box(gap)
        c = cfd.cavities({"p_skin": skin / 1000, "p_core": core / 1000})
        assert bool(c) is found, (gap, c)
        for p in c:
            assert cfd.winding(np.array(p), skin / 1000) < 0.5 and cfd.winding(np.array(p), core / 1000) < 0.5
    skin, core = leaky_box(0)
    assert abs(cfd.winding(np.zeros(3), core / 1000) - 1) < 1e-6        # the core's middle is in its material
    assert cfd.cavities({"p_core": core / 1000}) == []                    # nothing inside anything: no leak closure


@pytest.mark.skipif(not cfd.openfoam(), reason="OpenFOAM is not installed")
def test_a_seam_in_the_skin_is_sealed_for_the_run(tmp_path):
    """The 200 mm box whose lid leaves a 12 mm seam, at 20 m/s: leak closure keeps the air out of it, so the core inside
    is no surface of the mesh and carries nothing, and the note says so. Drag 9.09 N sealed, 9.17 N leaking (Mac)."""
    skin, _ = leaky_box(12)
    cfd.write_stl(tmp_path / "skin.stl", skin)
    (tmp_path / "d.json").write_text(json.dumps(dict(name="leaky", parts=[dict(id="skin", mesh="skin.stl"), dict(id="core", box=[80, 80, 80])])))
    r = cfd.start(dict(design=str(tmp_path / "d.json"), speed_ms=20, mesh="coarse", where="local", run_dir=str(tmp_path / "run")))
    assert "error" not in r, r
    t0 = time.time()
    while "drag_N" not in (s := cfd.status(r["run_dir"])) and "error" not in s and time.time() - t0 < 3600:
        time.sleep(5)
    assert "error" not in s, s
    assert [p["part"] for p in s["parts"]] == ["skin"], s["parts"]
    assert any("core sit in that sealed air" in n for n in s["notes"]), s["notes"]
    assert 8.0 < s["drag_N"] < 10.5, s["drag_N"]


def test_a_crashed_worker_is_not_running():
    """A worker that died is reported, not polled forever: the server's own dead children are zombies until reaped."""
    import subprocess
    import sys
    import time
    p = subprocess.Popen([sys.executable, "-c", "raise SystemExit(1)"])
    time.sleep(1)                                                         # ended, not reaped: a zombie
    with pytest.raises(OSError):
        cfd.running(p.pid)
    cfd.running(os.getpid())                                              # this process is alive


@pytest.mark.skipif(__import__("shutil").which("uv") is None, reason="uv is not installed")
def test_a_uv_child_answers_with_its_last_json_line_and_a_stuck_one_is_stopped_with_what_it_started(tmp_path):
    import shutil
    uv = shutil.which("uv")
    talk = tmp_path / "talk.py"
    talk.write_text("import json, sys\njob = json.load(sys.stdin)\nprint('a solver says hello')\n"
                    "print(json.dumps(dict(got=job['x'])))\nprint('and goodbye')\n")
    assert cfd.uv_python(uv, talk, [], dict(x=3), 300) == dict(got=3)
    stuck = tmp_path / "stuck.py"
    pid = tmp_path / "pid"
    stuck.write_text("import subprocess, sys, time\n"
                     "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(600)'])\n"
                     f"open({str(pid)!r}, 'w').write(str(p.pid))\ntime.sleep(600)\n")
    t0 = time.time()
    r = cfd.uv_python(uv, stuck, [], {}, 20)
    assert "ran past 20 s" in r["error"] and time.time() - t0 < 60, r
    time.sleep(1)
    with pytest.raises(OSError):                                          # the grandchild went too
        cfd.running(int(pid.read_text()))


def test_a_settled_drag_stops_the_run_and_a_swinging_one_does_not():
    rng = np.random.default_rng(0)
    it = np.arange(400)
    assert cfd.settled(10 + 5 * np.exp(-it / 40))                               # decayed to within 0.2 %
    assert not cfd.settled(10 + 5 * np.exp(-it / 400))                          # still falling
    assert not cfd.settled(10 + 0.5 * np.sin(it / 3) + 0.01 * rng.standard_normal(400))   # shedding: never settles
    assert not cfd.settled(np.full(150, 10.0))                                  # too few iterations to say


def test_a_swinging_or_never_settled_steady_drag_goes_on_in_time():
    assert cfd.unsteady(dict(spread_pct=6.4, iterations=2000), 1000)           # swinging
    assert cfd.unsteady(dict(spread_pct=4.9, iterations=1000), 1000)           # at the cap, still wandering
    assert not cfd.unsteady(dict(spread_pct=0.4, iterations=522), 1000)        # settled before the cap


def test_a_smooth_round_body_under_re_3e5_is_flagged():
    """No edge over 30 degrees (the mesher's feature test) and Re under 3e5: RANS misses the laminar separation."""
    import sys
    sys.path.insert(0, str(__import__("pathlib").Path(__file__).parent / "validation"))
    from common import icosphere
    from scotty.drop_sim import box_tris
    assert cfd.sharp_edges(icosphere(0.05, 5)) == 0 and cfd.sharp_edges(icosphere(0.05, 2)) == 0
    assert cfd.sharp_edges(box_tris(np.zeros(3), np.ones(3) * 0.1)) == 12
    job = dict(axes=np.eye(3).tolist(), speed_ms=20, forward=[1, 0, 0], up=[0, 0, 1], right=[0, -1, 0], lo=[0, 0, 0],
               hi=[0.1, 0.1, 0.1], moment_about_mm=[0, 0, 0], moment_about="given", run=".", started=time.time(),
               boxes=dict(ball=[[0, 0, 0], [100, 100, 100]]), smooth=True)
    run = dict(force=np.array([1.0, 0, 0]), moment=np.zeros(3), spread_pct=0.1, iterations=600, cells=1000,
               parts=[("ball", 1.0, 0)], y_plus=None)
    codes = lambda j: {f["code"] for f in cfd.report(j, run, run)["findings"]}
    assert "smooth_body_low_re" in codes(job) and "smooth_body_low_re" in codes(dict(job, transition=True))
    assert "smooth_body_low_re" not in codes(dict(job, smooth=False))                 # a cube's edges fix the separation
    assert "smooth_body_low_re" not in codes(dict(job, speed_ms=60))                  # Re 4e5: past the drag crisis


def test_y_plus_out_of_the_wall_treatments_range_is_a_finding():
    """Spalding's wall function holds to a mean y+ of about 300; the transition model needs the wall resolved (y+ 1)."""
    job = dict(axes=np.eye(3).tolist(), speed_ms=20, forward=[1, 0, 0], up=[0, 0, 1], right=[0, -1, 0], lo=[0, 0, 0],
               hi=[0.1, 0.1, 0.1], moment_about_mm=[0, 0, 0], moment_about="given", run=".", started=time.time(),
               boxes=dict(ball=[[0, 0, 0], [100, 100, 100]]))
    run = lambda yp: dict(force=np.array([1.0, 0, 0]), moment=np.zeros(3), spread_pct=0.1, iterations=600, cells=1000,
                          parts=[("ball", 1.0, 0)], y_plus=dict(min=1, max=2 * yp, average=yp))
    codes = lambda j, yp: {f["code"] for f in cfd.report(j, run(yp), run(yp))["findings"]}
    assert "y_plus_out_of_range" in codes(job, 400) and "y_plus_out_of_range" not in codes(job, 30)
    assert "y_plus_out_of_range" in codes(dict(job, transition=True), 6)
    assert "y_plus_out_of_range" not in codes(dict(job, transition=True), 0.5)
    assert "y_plus_out_of_range" in codes(dict(job, transition=True), 3)          # mean 3 (max 6): over both
    gap = dict(force=np.array([1.0, 0, 0]), moment=np.zeros(3), spread_pct=0.1, iterations=600, cells=1000,
               parts=[("ball", 1.0, 0)], y_plus=dict(min=0, max=30, average=0.8))   # resolved, but a gap in the layers
    assert "y_plus_out_of_range" in {f["code"] for f in cfd.report(dict(job, transition=True), gap, gap)["findings"]}
    assert 1e-5 < cfd.first_cell(20, 0.1) < 3e-5                               # y+ 1 on a 100 mm ball at 20 m/s


def test_grid_convergence_index():
    """Celik et al., J. Fluids Eng. 130, 078001, 2008, table 1's first column (2D, h = (1/N)^(1/2)): N 18,000, 8,000,
    4,500 and phi 6.063, 5.972, 5.863 give p 1.53, phi_ext 6.1685, e_ext 1.7 % and GCI_fine 2.2 %. Two meshes: Roache's
    safety factor 3 at the formal order; a run checked against itself has no GCI."""
    g = cfd.gci([6.063, 5.972, 5.863], [18000, 8000, 4500], dim=2)
    assert g["r"] == [1.5, 1.333] and round(g["order"], 2) == 1.53 and not g["oscillating"], g
    assert round(g["extrapolated"], 4) == 6.1685 and round(g["band_pct"], 1) == 2.2, g
    assert round(100 * abs(g["extrapolated"] / 6.063 - 1) / (g["extrapolated"] / 6.063), 1) == 1.7
    two = cfd.gci([1.0, 0.9], [8000, 1000])                                       # r 2: GCI = 3 x 10 % / (4 - 1)
    assert two["order"] == 2.0 and two["safety"] == 3.0 and abs(two["band_pct"] - 10.0) < 1e-9 and abs(two["extrapolated"] - (1 + 0.1 / 3)) < 1e-9
    assert "why" in cfd.gci([1.0, 1.0], [1000, 1000])
    wobble = cfd.gci([0.083, 0.053, 0.083], [2.5e6, 552e3, 150e3])           # the transition sphere's three finest: no order
    assert wobble["oscillating"] and wobble["safety"] == 3.0 and wobble["r"] == [1.655] and "why" in wobble, wobble
    for bad in (([2.0, 2.1, 2.15], [1200000, 1000000, 640000]), ([1.0, 1.05, 1.08], [1000000, 455166, 78045])):
        g = cfd.gci(*bad)                                                     # r32 > r21: the order runs away (it raised)
        assert g["safety"] == 3.0 and g["observed_order"] is None and "why" in g and math.isfinite(g["band_pct"]), g
    flat = cfd.gci([1.0, 1.05, 1.05], [8000, 1000, 125])                    # the two coarser agree: no observed order
    assert flat["safety"] == 3.0 and flat["observed_order"] is None and "agree" in flat["why"], flat


def test_grid_convergence_index_never_raises():
    """A sweep of refinement ratios and error ratios, cells as ints and numpy ints: an answer or a why, never an error."""
    n = 0
    for r21 in np.linspace(1.06, 2, 12):
        for r32 in np.linspace(1.06, 2, 12):
            for ratio in [-3, -1, -0.1, 0, *np.linspace(0.1, 3, 15)]:
                cells = [int(1e6), int(1e6 / r21 ** 3), int(1e6 / (r21 * r32) ** 3)]
                for c in (cells, [np.int64(x) for x in cells]):
                    g = cfd.gci([2.0, 2.1, 2.1 + 0.1 * ratio], c)
                    assert "why" in g or g["safety"] == 1.25, g
                    assert "band_pct" not in g or math.isfinite(g["band_pct"]), g
                    n += 1
    assert n == 12 * 12 * 19 * 2
    job = dict(axes=np.eye(3).tolist(), speed_ms=20, forward=[1, 0, 0], up=[0, 0, 1], right=[0, -1, 0], lo=[0, 0, 0],
               hi=[0.1, 0.1, 0.1], moment_about_mm=[0, 0, 0], moment_about="given", run=".", started=time.time(),
               boxes=dict(cube=[[0, 0, 0], [100, 100, 100]]))
    run = lambda d, n: dict(force=np.array([d, 0, 0]), moment=np.zeros(3), spread_pct=0.1, iterations=600, cells=n,
                            parts=[("cube", d, 0)], y_plus=None)
    mc = cfd.report(job, run(1.0, 8000), run(0.9, 1000))["mesh_check"]
    assert mc["drag_band_N"] == [0.9, 1.1] and mc["drag_gci"]["meshes"] == 2, mc
    mc = cfd.report(job, run(6.063, 18000 ** 1.5), run(5.972, 8000 ** 1.5), run(5.863, 4500 ** 1.5))["mesh_check"]
    assert mc["drag_gci"]["meshes"] == 3 and round(mc["drag_gci"]["band_pct"], 1) == 2.2, mc
    notes = cfd.report(job, dict(run(1.0, 8000), transient=True), run(0.9, 1000))["notes"]   # a time mean against steady values
    assert any("unlike values" in n for n in notes) and not any("unlike" in n for n in cfd.report(job, run(1.0, 8000), run(0.9, 1000))["notes"])
    look = cfd.report(job, run(0.03642, 8000))           # search_design's quick look: one mesh, and a small drag keeps its digits
    assert look["mesh_check"] is None and look["drag_N"] == 0.03642 and "mesh_unsettled" not in {f["code"] for f in look["findings"]}


def test_a_quick_look_runs_one_mesh_and_never_goes_on_in_time(tmp_path, monkeypatch):
    ran, going = [], []
    monkeypatch.setattr(cfd, "write_case", lambda case, job, lv: case.mkdir(parents=True))
    monkeypatch.setattr(cfd, "mesh_and_solve", lambda job, case, say, prev: ran.append(case.name))
    monkeypatch.setattr(cfd, "read", lambda *a, **k: dict(spread_pct=50.0, iterations=400))      # a drag that swings
    monkeypatch.setattr(cfd, "transient", lambda *a: going.append(1))
    monkeypatch.setattr(cfd, "report", lambda *a: {})
    for look in (True, False):
        run = tmp_path / str(look)
        run.mkdir()
        (run / "job.json").write_text(json.dumps(dict(mesh="coarse", iterations=400, look=look, openfoam=str(tmp_path), cores=1)))
        cfd.work(run)
    assert ran == ["asked", "check", "asked"] and going == [1]


def test_two_runs_in_one_second_never_share_a_folder(tmp_path):
    runs = [cfd.new_run(tmp_path, "a") for _ in range(20)]
    assert len(set(runs)) == 20 and all(r.is_dir() for r in runs)


def test_a_finished_case_keeps_its_answers_and_drops_its_mesh(tmp_path):
    for d in ("constant/polyMesh", "processor0/0", "processor11/constant", "0", "1000", "0.05", "system", "postProcessing/skin/1000"):
        (tmp_path / d).mkdir(parents=True)
    (tmp_path / "log.simpleFoam").write_text("done")
    cfd.tidy(tmp_path)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["log.simpleFoam", "postProcessing", "system"]


def test_a_quick_look_does_not_go_on_in_time():
    assert not cfd.unsteady(dict(spread_pct=0.4, iterations=100), 100)          # 100 asked for: settled() can't judge it
    assert cfd.unsteady(dict(spread_pct=9.0, iterations=100), 100)
