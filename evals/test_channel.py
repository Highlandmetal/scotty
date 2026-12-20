"""Internal-channel CFD: case setup, residual parsing, conservation and multi-fidelity screening. No OpenFOAM needed."""
import json
from pathlib import Path

from scotty import channel, gates, server


def test_a_straight_duct_case_is_written_for_simplefoam(tmp_path):
    job = dict(speed_ms=5, mesh="coarse", cores=1, iterations=50, fluid=channel.fluid_of("air"),
               length_m=0.2, width_m=0.02, height_m=0.01, dh_m=0.0133, heat_W=None)
    meta = channel.write_case(tmp_path / "duct", job)
    ctl = (tmp_path / "duct/system/controlDict").read_text()
    assert "application simpleFoam" in ctl and "inletFlux" in ctl and "outletFlux" in ctl
    assert (tmp_path / "duct/system/blockMeshDict").is_file()
    assert "kOmegaSST" in (tmp_path / "duct/constant/turbulenceProperties").read_text()
    u = (tmp_path / "duct/0/U").read_text()
    assert "inlet" in u and "outlet" in u and "walls" in u and meta["cells_est"] > 0
    assert "RASModel kOmegaSST" in (tmp_path / "duct/constant/turbulenceProperties").read_text()


def test_a_heated_channel_uses_buoyant_simplefoam(tmp_path):
    job = dict(speed_ms=2, mesh="coarse", cores=1, iterations=20, fluid=channel.fluid_of("water"),
               length_m=0.1, width_m=0.01, height_m=0.01, dh_m=0.01, heat_W=50, t_in_K=293.15)
    channel.write_case(tmp_path / "hot", job)
    assert "buoyantSimpleFoam" in (tmp_path / "hot/system/controlDict").read_text()
    assert (tmp_path / "hot/0/T").is_file() and (tmp_path / "hot/constant/thermophysicalProperties").is_file()


def test_heat_W_is_a_wall_flux_and_the_energy_balance_uses_enthalpy(tmp_path):
    L, W, H, Q = 0.1, 0.01, 0.01, 50.0
    job = dict(speed_ms=2, mesh="coarse", cores=1, iterations=20, fluid=channel.fluid_of("water"),
               length_m=L, width_m=W, height_m=H, dh_m=0.01, heat_W=Q, t_in_K=293.15)
    channel.write_case(tmp_path / "hot", job)
    T = (tmp_path / "hot/0/T").read_text()
    area = 2 * (W + H) * L
    q = Q / area
    assert "externalWallHeatFluxTemperature" in T and "mode flux" in T
    assert f"q uniform {q:.6g}" in T
    assert "fixedGradient; gradient uniform 0" not in T
    ctl = (tmp_path / "hot/system/controlDict").read_text()
    assert "inletT" in ctl and "outletT" in ctl and "fields (T)" in ctl
    # fake a settled heated run: 0.02 kg/s water, 50 W raises T by Q/(m cp)
    case = tmp_path / "hot"
    (case / "log.buoyantSimpleFoam").write_text(
        "smoothSolver:  Solving for Ux, Initial residual = 1e-5, Final residual = 1e-7, No Iterations 1\n"
        "GAMG:  Solving for p_rgh, Initial residual = 1e-5, Final residual = 1e-7, No Iterations 1\n")
    mdot, tin = 0.02, 293.15
    tout = tin + Q / (mdot * job["fluid"]["cp"])
    for name, val in (("inletFlux", mdot), ("outletFlux", -mdot), ("inletT", tin), ("outletT", tout),
                      ("inletP", 1.01e5), ("outletP", 1.00e5)):
        d = case / "postProcessing" / name / "0"
        d.mkdir(parents=True)
        (d / "surfaceFieldValue.dat").write_text(f"# Time value\n20 {val}\n")
    got = channel.read_level(case, dict(job, application="buoyantSimpleFoam"))
    assert got["heat_out_W"] is not None
    assert abs(got["heat_out_W"] - Q) / Q < 0.01
    ok, err = gates.energy_ok(Q, got["heat_out_W"])
    assert ok and err < 1
    r = channel.report(dict(job, mesh="coarse", Re=20000, run="."), got, got)
    assert "energy_imbalance" not in {f["code"] for f in r["findings"]}
    assert r["heat_out_W"] is not None
    bad = dict(got, heat_out_W=20.0)
    r = channel.report(dict(job, mesh="coarse", Re=20000, run="."), bad, bad)
    assert "energy_imbalance" in {f["code"] for f in r["findings"]}
    missing = dict(got, heat_out_W=None)
    r = channel.report(dict(job, mesh="coarse", Re=20000, run="."), missing, missing)
    assert "energy_imbalance" in {f["code"] for f in r["findings"]}


def _stl(path):
    path.write_text("""solid channel
  facet normal 0 0 1
    outer loop
      vertex 0 0 0
      vertex 0.1 0 0
      vertex 0 0.01 0
    endloop
  endfacet
endsolid channel
""")
    return path


def test_snappy_hex_mesh_dict_has_error_reduction_for_an_stl_passage(tmp_path):
    stl = _stl(tmp_path / "passage.stl")
    job = dict(speed_ms=5, mesh="coarse", cores=1, iterations=20, fluid=channel.fluid_of("air"),
               length_m=0.1, width_m=0.01, height_m=0.01, dh_m=0.01, heat_W=None, stl=str(stl))
    channel.write_case(tmp_path / "stl", job)
    d = (tmp_path / "stl/system/snappyHexMeshDict").read_text()
    assert "errorReduction 0.75;" in d
    assert "meshQualityControls" in d
    assert '#includeEtc "caseDicts/meshQualityDict"' in d
    assert "nSmoothScale 4;" in d
    assert "locationInMesh" in d and "castellatedMeshControls" in d and "addLayersControls" in d


def test_laminar_under_re_2300_and_sst_with_layers_when_turbulent(tmp_path):
    # Re = U Dh / nu: air, Dh 0.01 m, U 1 m/s → Re ≈ 667 (laminar); U 5 m/s → Re ≈ 3333 (SST)
    lam = dict(speed_ms=1, mesh="coarse", cores=1, iterations=20, fluid=channel.fluid_of("air"),
               length_m=0.1, width_m=0.01, height_m=0.01, dh_m=0.01, heat_W=None)
    meta = channel.write_case(tmp_path / "lam", lam)
    assert meta["Re"] < 2300 and meta["model"] == "laminar"
    turb = (tmp_path / "lam/constant/turbulenceProperties").read_text()
    assert "simulationType laminar" in turb and "kOmegaSST" not in turb
    assert not (tmp_path / "lam/0/k").exists()
    sst = dict(lam, speed_ms=5)
    meta = channel.write_case(tmp_path / "sst", sst)
    assert meta["Re"] >= 2300 and meta["model"] == "kOmegaSST"
    assert "kOmegaSST" in (tmp_path / "sst/constant/turbulenceProperties").read_text()
    assert (tmp_path / "sst/0/k").is_file() and (tmp_path / "sst/0/omega").is_file()
    stl = _stl(tmp_path / "passage.stl")
    channel.write_case(tmp_path / "stl_lam", dict(lam, stl=str(stl)))
    d = (tmp_path / "stl_lam/system/snappyHexMeshDict").read_text()
    assert "addLayers false;" in d and "nSurfaceLayers 0;" in d
    channel.write_case(tmp_path / "stl_sst", dict(sst, stl=str(stl)))
    d = (tmp_path / "stl_sst/system/snappyHexMeshDict").read_text()
    assert "addLayers true;" in d and "nSurfaceLayers 3;" in d


def test_residuals_are_read_from_the_solver_log():
    log = """
smoothSolver:  Solving for Ux, Initial residual = 0.12, Final residual = 0.001, No Iterations 2
smoothSolver:  Solving for Uy, Initial residual = 0.08, Final residual = 0.001, No Iterations 2
GAMG:  Solving for p, Initial residual = 0.4, Final residual = 0.002, No Iterations 5
time step continuity errors
smoothSolver:  Solving for Ux, Initial residual = 2.1e-5, Final residual = 1e-7, No Iterations 1
GAMG:  Solving for p, Initial residual = 3.4e-5, Final residual = 1e-7, No Iterations 3
"""
    r = channel.parse_residuals(log)
    assert r["Ux"] == 2.1e-5 and r["p"] == 3.4e-5
    ok, bad = gates.residuals_ok({"p": r["p"], "Ux": r["Ux"]})
    assert ok and not bad
    ok, bad = gates.residuals_ok({"p": 0.4, "Ux": 0.12})
    assert not ok and "p" in bad


def test_mass_and_energy_balance_and_mesh_independence():
    ok, err = gates.conservation_ok(1.0, -0.995)
    assert ok and err < 2
    ok, err = gates.conservation_ok(1.0, -0.90)
    assert not ok and err > 2
    ok, err = gates.energy_ok(100, 97)
    assert ok
    ok, ch = gates.mesh_independent(100.0, 99.0)
    assert ok and ch == 1.0
    ok, ch = gates.mesh_independent(100.0, 90.0)
    assert not ok and ch == 10.0


def test_coarse_screening_stops_a_bad_design_before_the_fine_mesh():
    fail, why = gates.screen_fail(dict(pressure_drop_Pa=8000, mass_err_pct=0.5), dict(pressure_drop_Pa=2000))
    assert fail and "pressure drop" in why[0]
    fail, why = gates.screen_fail(dict(pressure_drop_Pa=500), dict(pressure_drop_Pa=2000))
    assert not fail
    stop = gates.iteration_stop(mesh_change=0.5, residuals={"p": 1e-5}, mass_err_pct=0.4, safety_factor=1.5, findings=[])
    assert stop["stop"]
    stop = gates.iteration_stop(mesh_change=5.0, safety_factor=0.8, findings=[dict(level="function")])
    assert not stop["stop"] and len(stop["reasons"]) >= 2


def test_channel_flow_refuses_bad_input():
    assert "speed_ms" in server.channel_flow(0, 100, 10, 10)["error"]
    assert "length_mm" in channel.start(dict(speed_ms=1))["error"]
    r = channel.start(dict(speed_ms=1, length_mm=100, width_mm=10, height_mm=10, mesh="huge"))
    assert "mesh" in r["error"]


def test_a_run_dir_with_spaces_is_staged_in_a_spaceless_folder(tmp_path, monkeypatch):
    from scotty import cfd
    asked = tmp_path / "Grok Parts" / "channel run"
    monkeypatch.setattr(cfd, "openfoam", lambda: "/usr/bin/openfoam")
    monkeypatch.setattr(cfd, "place", lambda *a, **k: ("local", 1, "test"))
    monkeypatch.setattr(cfd, "launch", lambda *a, **k: None)
    r = channel.start(dict(speed_ms=5, length_mm=100, width_mm=10, height_mm=10, run_dir=str(asked)))
    assert "error" not in r and Path(r["run_dir"]) == asked
    job = json.loads((asked / "job.json").read_text())
    assert job["asked_run"] == str(asked)
    assert " " not in job["run"] and channel.foam_safe(job["run"])
    assert Path(job["run"]).is_dir()


def test_mesh_fine_unsettled_does_not_ask_to_rerun_fine():
    job = dict(speed_ms=5, fluid=channel.fluid_of("air"), mesh="fine", Re=4000, run=".")
    fine = dict(pressure_drop_Pa=146.1, residual_ok=True, residuals={"p": 1e-5}, mass_err_pct=0.2)
    coarse = dict(pressure_drop_Pa=100.0)
    r = channel.report(job, fine, coarse)
    hit = next(f for f in r["findings"] if f["code"] == "mesh_unsettled")
    assert "run mesh=fine" not in hit["msg"]
    assert "mesh=fine" in hit["msg"] and "31.6" in hit["msg"]


def test_report_fails_an_unsettled_or_unbalanced_run():
    job = dict(speed_ms=5, fluid=channel.fluid_of("air"), mesh="normal", Re=4000, run=".")
    fine = dict(pressure_drop_Pa=100, residual_ok=False, residuals={"p": 0.1}, mass_err_pct=8.0)
    coarse = dict(pressure_drop_Pa=80)
    r = channel.report(job, fine, coarse)
    codes = {f["code"] for f in r["findings"]}
    assert "not_settled" in codes and "mass_imbalance" in codes and "mesh_unsettled" in codes
    assert all(f["level"] == "function" for f in r["findings"])
