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
     {"lead_wanders"}),
]


def test_clean_design_has_no_findings():
    assert checks.check(clean(), TODAY) == []


@pytest.mark.parametrize("name,about,change,expect", CASES, ids=[c[0] for c in CASES])
def test_case(name, about, change, expect):
    d = copy.deepcopy(clean())
    change(d)
    found = checks.check(d, TODAY)
    assert {f["code"] for f in found} == expect, found


def test_pad_with_two_jobs():
    """A flight controller's LED pad set up as a servo output (the whoop's tilt servo): not a fault."""
    d = clean()
    d["devices"]["fc"]["pins"]["LED"] = dict(kind=["led", "pwm"])
    lead(d, "servo_sig").update(to="fc.LED")
    assert checks.check(d, TODAY) == []


def test_5v_on_3v3_is_a_safety_finding():
    d = clean()
    lead(d, "servo_5v").update(to="fc.3V3")
    assert [f["level"] for f in checks.check(d, TODAY)] == ["safety"]


def test_scorecard():
    s = checks.scorecard(clean())
    assert (s["parts"], s["placeholders"], s["leads_drawn"], s["mass_g"]) == (10, 0, 9, 38.8)
    assert s["joints"] == {"screw": 6, "bond": 1}
