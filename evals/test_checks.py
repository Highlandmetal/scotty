"""Each case is a small made-up design that repeats a fault found on a real build. The checks must find exactly it.
To add a lesson: add a case here first, watch it fail, then make the check catch it. Never use a real user's files."""
import copy
from datetime import date

import pytest

from scotty import checks

TODAY = date(2026, 12, 7)


def clean():
    bought = dict(kind="bought", url="https://example.com/part", checked="2026-12-01")
    pts = lambda *p: [list(x) for x in p]
    return dict(
        name="sensor pod",
        requirements={"for": "a made-up pod that points a GPS and tilts a camera", "must_keep": ["tilt"], "mass_limit_g": 60},
        parts=[
            dict(id="frame", name="carbon plate", kind="made", material="2 mm carbon plate", process="CNC routed",
                 mass_g=14.0, root=True),
            dict(id="fc", name="flight controller", maker="Example", price=60.0, mass_g=8.0, **bought,
                 held_by=[dict(to="frame", how="screw", count=4)]),
            dict(id="gps", name="GPS with compass", maker="Example", price=25.0, mass_g=6.0, **bought,
                 held_by=[dict(to="frame", how="bond")]),
            dict(id="servo", name="tilt servo", maker="Example", price=12.0, mass_g=9.0, features=["tilt"], **bought,
                 held_by=[dict(to="frame", how="screw", count=2)]),
            dict(id="m2x6", name="M2 x 6 screw", maker="Example", price=0.1, mass_g=0.3, qty=6, fastener=True, **bought),
        ],
        devices=dict(
            fc=dict(needs=[], pins={"5V": dict(kind="power", volts=5, max_leads=2), "GND": dict(kind="gnd", max_leads=2),
                                    "3V3": dict(kind="power", volts=3.3), "TX3": "uart_tx", "RX3": "uart_rx",
                                    "SDA": "i2c_sda", "SCL": "i2c_scl", "S1": "pwm", "LED": "led"}),
            gps=dict(pins={"5V": dict(kind="power", volts=5), "GND": "gnd", "TX": "uart_tx", "RX": "uart_rx",
                           "SDA": "i2c_sda", "SCL": "i2c_scl"}),
            servo=dict(pins={"5V": dict(kind="power", volts=5), "GND": "gnd", "SIG": "pwm"}),
        ),
        leads=[dict(id=i, **{"from": a, "to": b}, pts=pts((0, 0, 0), (40, 0, 0), (40, 15, 0)), bought_mm=150)
               for i, a, b in [("gps_5v", "gps.5V", "fc.5V"), ("gps_gnd", "gps.GND", "fc.GND"),
                               ("gps_tx", "gps.TX", "fc.RX3"), ("gps_rx", "gps.RX", "fc.TX3"),
                               ("gps_sda", "gps.SDA", "fc.SDA"), ("gps_scl", "gps.SCL", "fc.SCL"),
                               ("servo_5v", "servo.5V", "fc.5V"), ("servo_gnd", "servo.GND", "fc.GND"),
                               ("servo_sig", "servo.SIG", "fc.S1")]],
    )


def lead(d, i):
    return next(l for l in d["leads"] if l["id"] == i)


def part(d, i):
    return next(p for p in d["parts"] if p["id"] == i)


def drop_leads(d, *ids):
    d["leads"] = [l for l in d["leads"] if l["id"] not in ids]


def with_plug(d):
    """A battery feeding an ESC through a plug and its socket, and the link that says it must."""
    pwr = lambda: {"+": dict(kind="power", volts=16.8), "-": "gnd"}
    d["devices"].update(bat=dict(pins=pwr()), esc=dict(pins=pwr()),
                        plug=dict(mate="socket", pins={"1": "contact", "2": "contact"}),
                        socket=dict(mate="plug", pins={"1": "contact", "2": "contact"}))
    d["leads"] += [dict(id=i, **{"from": a, "to": b}, pts=[[0, 0, 0], [30, 0, 0]], bought_mm=60)
                   for i, a, b in [("bat_pos", "bat.+", "plug.1"), ("bat_neg", "bat.-", "plug.2"),
                                   ("esc_pos", "socket.1", "esc.+"), ("esc_neg", "socket.2", "esc.-")]]
    d["links"] = [dict(id="P1", **{"from": "bat", "to": "esc"}, what="pack to the ESC")]
    return d


def with_motor(d):
    """A brushless motor on a drive board, its supply and its bus: nothing missing."""
    phase = {k: "phase" for k in "ABC"}
    d["parts"].append(dict(id="joint_motor", name="joint motor", kind="bought", maker="Example", url="https://example.com/part", checked="2026-12-01", price=1.0, mass_g=1.0,
                           held_by=[dict(to="frame", how="screw", count=4)]))
    d["devices"].update(joint_motor=dict(pins=dict(phase)), pack=dict(pins={"+": dict(kind="power", volts=48), "-": "gnd"}), host=dict(pins=dict(H="can_h", L="can_l")),
                        drive=dict(pins=dict(phase, **{"V+": dict(kind="power", volts=48), "GND": "gnd", "H": "can_h", "L": "can_l"})))
    d["leads"] += [dict(id=i, **{"from": a, "to": b}, pts=[[0, 0, 0], [30, 0, 0]], bought_mm=60) for i, a, b in
                   [(f"ph_{k}", f"joint_motor.{k}", f"drive.{k}") for k in "ABC"] + [("m_pos", "pack.+", "drive.V+"), ("m_neg", "pack.-", "drive.GND"), ("m_h", "host.H", "drive.H"), ("m_l", "host.L", "drive.L")]]
    return d


def undriven(d):
    """The motor alone: drawn, held, and nothing to run it."""
    with_motor(d)
    for k in ("joint_motor", "drive", "pack", "host"): del d["devices"][k]
    d["leads"] = [l for l in d["leads"] if not l["id"].startswith(("ph_", "m_"))]


def no_servo(d):
    d["parts"] = [p for p in d["parts"] if p["id"] != "servo"]
    del d["devices"]["servo"]
    drop_leads(d, "servo_5v", "servo_gnd", "servo_sig")


CASES = [  # name, the real fault it repeats, the change, the codes that must come back
    ("gps_no_power", "a GPS drawn with data leads but no 5V or ground",
     lambda d: drop_leads(d, "gps_5v", "gps_gnd"), {"pin_unconnected"}),
    ("uart_straight", "TX wired to TX and RX to RX",
     lambda d: (lead(d, "gps_tx").update(to="fc.TX3"), lead(d, "gps_rx").update(to="fc.RX3")), {"uart_not_crossed"}),
    ("sda_scl_swapped", "I2C data and clock swapped",
     lambda d: (lead(d, "gps_sda").update(to="fc.SCL"), lead(d, "gps_scl").update(to="fc.SDA")), {"pin_mismatch"}),
    ("servo_on_led_pad", "a servo signal lead ending on the LED pad",
     lambda d: lead(d, "servo_sig").update(to="fc.LED"), {"pin_mismatch"}),
    ("two_leads_one_pad", "two signal leads soldered to one pad",
     lambda d: lead(d, "gps_scl").update(to="fc.SDA", **{"from": "gps.SDA"}), {"pin_shared", "pin_unconnected"}),
    ("5v_on_3v3", "a 5 V device fed from a 3.3 V pad",
     lambda d: lead(d, "servo_5v").update(to="fc.3V3"), {"pin_mismatch"}),
    ("lead_too_short", "motor leads that never reached the board",
     lambda d: lead(d, "servo_sig").update(bought_mm=30), {"lead_short"}),
    ("leads_not_drawn", "links listed in the wiring table but never drawn",
     lambda d: [l.pop("pts") for l in d["leads"][:3]], {"lead_not_drawn"}),
    ("nothing_holds_it", "hundreds of parts and a handful of fasteners",
     lambda d: part(d, "gps").pop("held_by"), {"not_held"}),
    ("feature_dropped", "a required feature removed to make the weight limit", no_servo, {"feature_dropped"}),
    ("still_a_box", "a stand-in box left in the model",
     lambda d: part(d, "gps").update(placeholder=True), {"placeholder"}),
    ("over_mass", "the build is over its weight limit",
     lambda d: part(d, "frame").update(mass_g=40.0), {"over_mass"}),
    ("no_price", "a bought part with no price or link",
     lambda d: [part(d, "gps").pop(k) for k in ("price", "url")], {"no_source"}),
    ("old_price", "a price nobody has checked in months",
     lambda d: part(d, "gps").update(checked="2026-06-01"), {"price_stale"}),
    ("wandering_lead", "a lead that wanders to its pad",
     lambda d: lead(d, "gps_tx").update(pts=[[0, 0, 0], [60, 0, 0], [60, 40, 0], [5, 40, 0], [5, 12, 0]], bought_mm=400),
     {"lead_wanders", "lead_unsupported"}),
    ("power_on_ground", "a 5 V lead landed on a ground pad",
     lambda d: lead(d, "gps_5v").update(to="fc.GND"), {"short", "pin_shared"}),
    ("plug_polarity_crossed", "the speed jet's port wing: + and - swapped behind a plug",
     lambda d: (with_plug(d), lead(d, "esc_pos").update(to="esc.-"), lead(d, "esc_neg").update(to="esc.+")),
     {"short", "link_missing"}),
    ("link_never_wired", "the speed jet: 6 of 33 system links drawn",
     lambda d: (with_plug(d), drop_leads(d, "esc_pos", "esc_neg")), {"link_missing", "pin_unconnected"}),
    ("link_to_a_part_not_drawn", "a link to a part left out of the model",
     lambda d: (with_plug(d), d["links"].append(dict(id="S1", **{"from": "fc", "to": "gimbal"}))), {"link_part_missing"}),
    ("motor_with_nothing_to_run_it", "a robot joint's motor drawn with no leads, controller or supply", undriven, {"motor_not_wired"}),
    ("motor_without_controller", "phases wired out of the motor to nowhere",
     lambda d: (with_motor(d), drop_leads(d, "ph_B")), {"motor_no_controller", "pin_unconnected"}),
    ("controller_spare_pins", "a controller whose board lists no needs, with no supply and no command",
     lambda d: (with_motor(d), drop_leads(d, "m_pos", "m_neg", "m_h", "m_l"), [d["devices"].pop(k) for k in ("pack", "host")], d["devices"]["drive"].update(needs=[])),
     {"motor_no_supply", "motor_no_command"}),
    ("lead_hangs_free", "a 300 mm lead with no tie mounts on a vibrating airframe",
     lambda d: lead(d, "servo_sig").update(pts=[[0, 0, 0], [300, 0, 0]], bought_mm=400), {"lead_unsupported"}),
    ("radio_without_cert", "the Scout's receiver picked before checking it has an ISED number",
     lambda d: part(d, "gps").update(radio=True), {"radio_uncertified"}),
    ("stack_rejects", "the Scout's latch seat once print tolerances are stacked",
     lambda d: d.update(stacks=[dict(id="seat", dims=[dict(nom=5.0, tol=0.2), dict(nom=4.6, tol=0.2, sign=-1)], min=0.2)]),
     {"stack_fails"}),
    ("stack_worst_case_only", "a stack that holds statistically, not at its worst",
     lambda d: d.update(stacks=[dict(id="seat", dims=[dict(nom=5.0, tol=0.12), dict(nom=4.6, tol=0.12, sign=-1)], min=0.2)]),
     {"stack_worst_case"}),
]


def test_clean_design_has_no_findings():
    assert checks.check(clean(), TODAY) == []


@pytest.mark.parametrize("name,about,change,expect", CASES, ids=[c[0] for c in CASES])
def test_case(name, about, change, expect):
    d = copy.deepcopy(clean())
    change(d)
    found = checks.check(d, TODAY)
    assert {f["code"] for f in found} == expect, found


def test_a_motor_with_its_drive_supply_and_bus_is_clean():
    assert checks.check(with_motor(clean()), TODAY) == []
    d = with_motor(clean())
    d["parts"] += [dict(p, id=i, name=n) for p in [part(d, "gps")] for i, n in (("motor_mount", "motor mount"), ("m3", "motor screw"), ("esc", "motor controller"))]
    assert not [f for f in checks.check(d, TODAY) if f["code"] == "motor_not_wired"]                 # a mount is not a motor


def test_pad_with_two_jobs():
    """A flight controller's LED pad set up as a servo output (the whoop's tilt servo): not a fault."""
    d = clean()
    d["devices"]["fc"]["pins"]["LED"] = dict(kind=["led", "pwm"])
    lead(d, "servo_sig").update(to="fc.LED")
    assert checks.check(d, TODAY) == []


def test_link_through_a_plug():
    """A circuit crosses a mated plug pin for pin; the link is carried and the plug's contacts are not leads' ends."""
    assert checks.check(with_plug(clean()), TODAY) == []


def test_link_reports_what_it_reaches():
    d = with_plug(clean())
    d["links"][0]["to"] = "fc"
    f = [x for x in checks.check(d, TODAY) if x["code"] == "link_missing"]
    assert len(f) == 1 and f[0]["msg"].endswith("its leads reach only esc"), f


def test_branch_off_a_lead():
    """A BEC tapped off the pack's leads (the speed jet's cone bundle and its branches): the link is carried, and the
    tap swapped + for - is a short."""
    d = with_plug(clean())
    d["devices"]["bec"] = dict(pins={"IN+": dict(kind="power", volts=16.8), "IN-": "gnd"})
    d["leads"] += [dict(id=i, **{"from": a, "to": b}, pts=[[0, 0, 0], [20, 0, 0]], bought_mm=60)
                   for i, a, b in [("bec_pos", "bec.IN+", "lead:bat_pos"), ("bec_neg", "bec.IN-", "lead:bat_neg")]]
    d["links"].append(dict(id="P2", **{"from": "bat", "to": "bec"}))
    assert checks.check(d, TODAY) == []
    lead(d, "bec_pos")["to"], lead(d, "bec_neg")["to"] = "lead:bat_neg", "lead:bat_pos"
    assert "short" in {f["code"] for f in checks.check(d, TODAY)}
    lead(d, "bec_pos")["to"] = "lead:nothing"
    assert "pin_unknown" in {f["code"] for f in checks.check(d, TODAY)}


def test_ties_hold_a_long_lead():
    d = clean()
    lead(d, "servo_sig").update(pts=[[0, 0, 0], [300, 0, 0]], bought_mm=400, ties=[[100, 1, 0], [200, -1, 0]])
    assert checks.check(d, TODAY) == []


def test_compass_field():
    """30 A in a long straight lead 80 mm from the compass is 75 uT (mu0 I / 2 pi d); its return laid 1 mm beside it
    cancels nearly all of it (the Scout's S6: the pack's leads near the GPS mast)."""
    d = dict(devices=dict(gps=dict(compass=True, at=[0, 80, 0])),
             leads=[dict(id="pack_pos", amps=30, pts=[[-5000, 0, 0], [5000, 0, 0]])])
    f = checks.compass(d)
    field = float(f[0]["msg"].split(" uT")[0])
    assert f[0]["code"] == "compass_interference" and abs(field - 75.0) < 0.5, f
    d["leads"].append(dict(id="pack_neg", amps=30, pts=[[5000, 1, 0], [-5000, 1, 0]]))
    assert checks.compass(d) == []


def test_compass_magnets_and_steel():
    """A 5 x 2 mm N52 disc (about 0.04 A m2) on a folding arm 60 mm away swings 37 uT; the same magnet fixed 30 mm away
    is a 296 uT offset, past calibration; a 2 g steel pin that moves 30 mm away is a fraction of a microtesla."""
    c = lambda parts: {f["code"] for f in checks.compass(dict(devices=dict(gps=dict(compass=True, at=[0, 0, 0])),
                                                               parts=parts))}
    assert c([dict(id="arm_magnet", magnet_am2=0.04, at=[60, 0, 0], moves=True)]) == {"compass_interference"}
    assert c([dict(id="latch_magnet", magnet_am2=0.04, at=[30, 0, 0])]) == {"compass_offset"}
    assert c([dict(id="pin", steel=True, mass_g=2, at=[30, 0, 0], moves=True)]) == set()
    assert abs(2e8 * checks.STEEL_AM2_G * 2 / 30 ** 3 - 0.225) < 0.01


def test_5v_on_3v3_is_a_safety_finding():
    d = clean()
    lead(d, "servo_5v").update(to="fc.3V3")
    assert [f["level"] for f in checks.check(d, TODAY)] == ["safety"]


def test_scorecard():
    s = checks.scorecard(clean())
    assert (s["parts"], s["placeholders"], s["leads_drawn"], s["mass_g"]) == (10, 0, 9, 38.8)
    assert s["joints"] == {"screw": 6, "bond": 1}


def test_bend_radius():
    """A lead must turn its corners at its least bend radius: a 2 mm jog between two right angles needs 2 x r tan 45
    of straight (the speed quad's phase wires: 4 or 5 of 9 straights too short a run). bend_r from the wire's sheet."""
    jog = [[0, 0, 0], [10, 0, 0], [10, 2, 0], [20, 2, 0]]
    assert checks.tight_straights(jog, 3.0) == 1 and checks.tight_straights(jog, 0.9) == 0
    d = dict(leads=[dict(id="phase", r=1.0, pts=jog, **{"from": "a", "to": "b"})])
    assert "bend_too_tight" in {f["code"] for f in checks.wiring(d)}
    d["leads"][0]["bend_r"] = 0.9
    assert "bend_too_tight" not in {f["code"] for f in checks.wiring(d)}


def test_ratings_against_the_worst_case():
    """The speed quad: its AS150 at 131 A on a 60 A rating, props at 99.85 % of APC's rpm, an ESC whose 12S rating
    rests on a 35 V capacitor, and a 3-6S flight controller fed 12S."""
    d = dict(parts=[
        dict(id="as150", ratings=dict(amps=dict(max=60, peak=90)), worst=dict(amps=dict(value=131, source="top speed"))),
        dict(id="prop", ratings=dict(rpm=21429), worst=dict(rpm=21396)),
        dict(id="esc", ratings=dict(volts=dict(max=50.4, verified=False, note="a 35 V MLCC on the bus")), worst=dict(volts=50.4)),
        dict(id="fc", worst=dict(volts=50.4)),
        dict(id="servo", ratings=dict(volts=8.4), worst=dict(volts=5.0))])
    got = sorted((f["where"], f["code"]) for f in checks.ratings(d))
    assert got == [("as150", "rating_exceeded"), ("esc", "rating_no_margin"), ("esc", "rating_unverified"),
                   ("fc", "rating_missing"), ("prop", "rating_no_margin")], got


def test_held_by_a_screw():
    """A bracket held by a drawn screw is anchored through what the screw goes into (the speed quad's FC adapter)."""
    d = dict(parts=[dict(id="plate", root=True), dict(id="m3", fastener=True, into=["bracket", "plate"]),
                    dict(id="bracket", held_by=[dict(to="m3", how="screw")])])
    assert checks.fastening(d) == []


def test_leads_through_each_other():
    """Two leads drawn through each other mid-run (the speed jet's audit lists every such pair). Side by side is fine, a
    lead sleeved in a conduit says so with `through`, and leads meeting at their ends (a splice, one plug) are fine."""
    lead = lambda i, pts, r=1.5, **k: dict(id=i, r=r, pts=pts, **{"from": f"a.{i}", "to": f"b.{i}"}, **k)
    across = lead("power", [[0, 0, 0], [100, 0, 0]])
    d = dict(leads=[across, lead("signal", [[50, -40, 0], [50, 40, 0]], r=0.6)])
    assert [(f["code"], f["where"]) for f in checks.crossings(d)] == [("leads_cross", "power+signal")]
    d["leads"][1]["pts"] = [[0, 3.0, 0], [100, 3.0, 0]]                              # alongside, touching
    assert checks.crossings(d) == []
    d["leads"][1].update(pts=[[0, 0, 0], [100, 0, 0]], through=["power"])            # inside it, on purpose
    assert checks.crossings(d) == []
    d["leads"][1] = lead("tap", [[100, 0, 0], [100, 30, 0]])                         # spliced on at its end
    assert checks.crossings(d) == []


def test_a_joint_holds_both_parts():
    """A joint written on either part holds both (the speed jet lists its skins as held by the frames, so 107 parts read
    as loose when only one direction counted). A group joined only to itself is still loose."""
    d = dict(parts=[dict(id="skin", root=True, held_by=[dict(to="frame", how="bond")]), dict(id="frame"),
                    dict(id="bracket", held_by=[dict(to="frame", how="screw")])])
    assert checks.fastening(d) == []
    d["parts"] += [dict(id="servo", held_by=[dict(to="block", how="screw")]), dict(id="block")]
    assert sorted((f["where"], f["code"]) for f in checks.fastening(d)) == [("block", "not_anchored"), ("servo", "not_anchored")]
