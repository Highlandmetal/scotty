"""The rented validation script's spend guard (evals/validation/rented.py): no machine, no network."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent / "validation"))
import rented  # noqa: E402


def state(cap=5000):
    return dict(cap=cap, since="2026-12-13T00:00:00", runs=[], spent=0)


def test_not_signed_in_sends_nothing():
    with pytest.raises(rented.Stop, match="not signed in"):
        rented.budget(state(), lambda: None)
    with pytest.raises(rented.Stop):
        rented.budget(state(), lambda: {"settings": {}})                      # no balance in the answer


def test_it_stops_before_the_job_that_could_pass_the_cap():
    s = state(cap=1200)
    o = dict(credit_cents=6000, settings=dict(job_cap_cents=500), jobs=[])
    rented.budget(s, lambda: o)                                               # nothing spent: 0 + 5.00 fits in 12.00
    o = dict(o, credit_cents=5300)
    rented.budget(s, lambda: o)                                               # 7.00 + 5.00 = 12.00 still fits
    o = dict(o, credit_cents=5299)
    with pytest.raises(rented.Stop, match="stops here"):
        rented.budget(s, lambda: o)
    assert s["spent"] == 701


def test_a_top_up_mid_run_does_not_hide_spend_and_low_credit_stops():
    s = state()
    rented.budget(s, lambda: dict(credit_cents=1000, settings={}, jobs=[]))
    jobs = [dict(cost_cents=4700, created_at="2026-12-13T01:00:00.000Z"), dict(cost_cents=900, created_at="2026-12-12T23:00:00.000Z")]
    with pytest.raises(rented.Stop, match="stops here"):                      # topped up to more than it began with: the jobs' own cost counts
        rented.budget(s, lambda: dict(credit_cents=9000, settings={}, jobs=jobs))
    assert s["spent"] == 4700
    with pytest.raises(rented.Stop, match="top up"):
        rented.budget(state(), lambda: dict(credit_cents=300, settings={}, jobs=[]))
