"""run_spice (ngspice, batch mode) against closed forms, each read back through the tool's own .meas parsing:
  an RC step: v(tau) = 1 - 1/e of the step, and the half-way time tau ln 2;
  a series RLC step, underdamped: overshoot exp(-pi zeta / sqrt(1 - zeta^2)) and the first time through the final value,
  (pi - atan(sqrt(1 - zeta^2) / zeta)) / omega_d
  (Ogata, Modern Control Engineering, 5th ed. 2010, sec. 5-3);
  a unity-gain Sallen-Key low-pass, R1 = R2, C1 = 2 C2 (Butterworth, Q 0.707): -3 dB at f0 = 1 / (2 pi sqrt(R1 R2 C1 C2))
  (Sallen & Key, IRE Trans. Circuit Theory 2(1), 1955);
  a diode at 10 mA from its own model: V = N Vt ln(I / IS + 1) (Shockley), with the model's IS and N;
  the RMS of a 1 V sine over whole cycles: 1 / sqrt(2).
These check that ngspice runs the netlist and that every .meas comes back under its own name: the circuits are
textbook ones with exact answers, not measured boards.
"""
import math
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import err_pct, save  # noqa: E402

from scotty import server  # noqa: E402

CIRCUITS = {
    "rc": """* RC step, 1 k and 1 uF
V1 in 0 PWL(0 0 1n 1)
R1 in out 1k
C1 out 0 1u
.tran 0.1u 5m
.meas tran v_tau FIND v(out) AT=1.0000005m
.meas tran t_half WHEN v(out)=0.5
.end
""",
    "rlc": """* series RLC step: 10 ohm, 1 mH, 1 uF
V1 in 0 PWL(0 0 1n 1)
R1 in a 10
L1 a out 1m
C1 out 0 1u
.tran 0.01u 1m
.meas tran v_peak MAX v(out)
.meas tran t_cross WHEN v(out)=1 RISE=1
.end
""",
    "sallen_key": """* unity-gain Sallen-Key low-pass, 10 k, 10 k, 20 n (feedback), 10 n (to ground)
V1 in 0 DC 0 AC 1
R1 in a 10k
R2 a b 10k
C1 a out 20n
C2 b 0 10n
E1 out 0 b out 1e6
.save all
.ac dec 2000 10 100k
.meas ac f_3db WHEN vdb(out)=-3.0103 FALL=1
.end
""",
    "diode": """* diode at 10 mA: IS 2.52 nA, N 1.752 (the 1N4148 model widely published with those values)
I1 0 a 10m
D1 a 0 DX
.model DX D(IS=2.52n N=1.752 RS=0)
.temp 27
.dc I1 9m 11m 1m
.meas dc v_d FIND v(a) AT=10m
.end
""",
    "rms": """* RMS of a 1 V, 1 kHz sine over ten cycles
V1 a 0 SIN(0 1 1k)
R1 a 0 1k
.tran 1u 10m
.meas tran v_rms RMS v(a) FROM=0 TO=10m
.end
""",
}


def run(name):
    d = Path(tempfile.mkdtemp())
    (d / f"{name}.cir").write_text(CIRCUITS[name])
    r = server.run_spice(str(d / f"{name}.cir"))
    assert r.get("ok"), r
    return r["measures"]


def main():
    t0 = time.time()
    rows = []
    add = lambda q, want, got: rows.append(dict(quantity=q, published=round(want, 6), scotty=round(got, 6), error_pct=err_pct(got, want)))

    m = run("rc")                                     # the 1 ns ramp acts from its middle, 0.5 ns in
    add("RC: v at one time constant (V)", 1 - math.exp(-1), m["v_tau"])
    add("RC: time to half (ms)", 1e3 * (1e-3 * math.log(2) + 0.5e-9), 1e3 * m["t_half"])

    R, L, C = 10, 1e-3, 1e-6
    w0, z = 1 / math.sqrt(L * C), R / 2 * math.sqrt(C / L)
    wd = w0 * math.sqrt(1 - z * z)
    m = run("rlc")
    add("RLC: overshoot (fraction of the step)", math.exp(-math.pi * z / math.sqrt(1 - z * z)), m["v_peak"] - 1)
    add("RLC: first time through the step's value (us)", 1e6 * ((math.pi - math.atan(math.sqrt(1 - z * z) / z)) / wd + 0.5e-9),
        1e6 * m["t_cross"])

    m = run("sallen_key")
    add("Sallen-Key: -3 dB frequency (Hz)", 1 / (2 * math.pi * math.sqrt(10e3 * 10e3 * 20e-9 * 10e-9)), m["f_3db"])

    vt = 1.380649e-23 * 300.15 / 1.602176634e-19
    m = run("diode")
    add("diode at 10 mA (V)", 1.752 * vt * math.log(10e-3 / 2.52e-9 + 1), m["v_d"])

    m = run("rms")
    add("RMS of a 1 V sine (V)", 1 / math.sqrt(2), m["v_rms"])
    save("spice", rows, t0)


if __name__ == "__main__":
    main()
