"""The one materials table (scotty/materials.json): the tools that kept their own tables read the same numbers they
always had, every row names its sources, and names find their row."""
from scotty import crush, fea, rotordyn, step_import

# The tables as they were in fea.py and crush.py before materials.json: results must not move.
FEA_BEFORE = {
    "6061-T6": (68.9, 0.33, 2700, 276), "7075-T6": (71.7, 0.33, 2810, 503), "Ti-6Al-4V": (113.8, 0.34, 4430, 880),
    "304 stainless": (193, 0.29, 8000, 215), "PLA": (3.5, 0.36, 1240, 50), "PETG": (2.1, 0.38, 1270, 50),
}
CRUSH_BEFORE = {
    "PLA": (2300, 0.36, 1240, 51, 50, 0.02, "E and yield: Prusament PLA TDS v1.1 (ISO 527, printed flat); tangent and "
            "failure strain est (PLA breaks at 2-6 % strain)"),
    "PETG": (1900, 0.38, 1270, 50, 30, 0.05, "E: CNC Kitchen's test of Prusament PETG; yield: PolyLite PETG TDS (50.8 "
             "MPa printed XY); tangent and failure strain est"),
    "ASA": (2170, 0.35, 1070, 49, 40, 0.15, "colorFabb ASA TDS (ASTM D638): E 2170 MPa, yield 49 MPa, 20 % at break; "
            "density and tangent est"),
    "TPU": (26, 0.45, 1220, 8.6, 5.8, 4.5, "Ultimaker TPU 95A TDS v3.005 (printed, ASTM D638): E 26 MPa, yield 8.6 MPa "
            "at 55 %, 39 MPa at 580 % (the tangent and failure strain follow from them); density PolyFlex TPU95; "
            "Poisson's ratio est. TPU is rubbery: as a plastic it rebounds too little"),
    "nylon": (1900, 0.39, 1120, 55, 100, 0.10, "est (conditioned PA6/PA12 prints; PolyMide CoPA reaches 78 MPa dry and "
              "annealed); density PolyMide CoPA"),
}
WANTED = ("6061-T6", "7075-T6", "Ti-6Al-4V", "304 stainless", "17-4 PH H900", "carbon/epoxy quasi-iso", "PETG", "PLA",
          "PA12", "TPU 95A", "PC")
FIELDS = ("E_GPa", "nu", "density", "yield_MPa", "uts_MPa", "k_W_mK", "cte_um_mK", "max_service_C", "machinability")


def test_existing_materials_keep_their_numbers():
    for k, v in FEA_BEFORE.items():
        assert fea.MATERIALS[k] == v, k
        assert fea.material(k) == dict(E_GPa=v[0], nu=v[1], density=v[2], yield_MPa=v[3], name=k)
    assert crush.MATERIALS == CRUSH_BEFORE
    assert step_import.density("6061-T6") == 2700
    assert rotordyn.materials()["Ti-6Al-4V"] == dict(E=113.8e9, nu=0.34, rho=4430)


def test_every_row_is_complete_and_sourced():
    for k in WANTED:
        m = fea.TABLE[k]
        assert all(m.get(f) is not None for f in FIELDS), k
        assert m["kind"] in ("metal", "plastic", "composite")
        named = {f.strip() for key in m["sources"] for f in key.split(",")}
        for f in FIELDS[:-1] + ("endurance_MPa",):
            assert f in named, f"{k}: no source for {f}"
        assert 0 < m["nu"] < 0.5 and m["yield_MPa"] <= m["uts_MPa"]
    assert fea.material("17-4 PH H900")["yield_MPa"] == 1170          # new rows reach stress_and_modes too


def test_names_find_their_row():
    assert fea.find("Aluminum 6061 T6") == "6061-T6"
    assert fea.find("7075-T651 plate".replace("T651", "T6")) == "7075-T6"
    assert fea.find("2 mm carbon plate") == "carbon/epoxy quasi-iso"
    assert fea.find("Stainless 304") == "304 stainless"
    assert fea.find("petg") == "PETG" and fea.find("PC") == "PC"
    assert fea.find("carbon steel") is None and fea.find("") is None
