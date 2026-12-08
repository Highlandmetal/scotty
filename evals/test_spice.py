"""ngspice on a circuit with a known answer: 1 k and 1 uF charge to 63.2 % in one time constant (1 ms)."""
import pytest

from scotty import spice

RC = """* RC step
V1 in 0 PWL(0 0 1n 1)
R1 in out 1k
C1 out 0 1u
.tran 1u 5m
.meas tran v_tau FIND v(out) AT=1m
.meas tran t_half WHEN v(out)=0.5
.end
"""


@pytest.mark.skipif(spice.find_ngspice() is None, reason="ngspice is not installed")
def test_rc_time_constant(tmp_path):
    (tmp_path / "rc.cir").write_text(RC)
    r = spice.run(tmp_path / "rc.cir")
    assert r["ok"], r
    assert abs(r["measures"]["v_tau"] - 0.632) < 0.002 and abs(r["measures"]["t_half"] - 0.693e-3) < 2e-6, r["measures"]
