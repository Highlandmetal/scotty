"""antenna_check (openEMS FDTD) on a half-wave wire dipole in free space against theory (Balanis, Antenna Theory, 4th
ed. 2016, sec. 4.6): directivity 1.643 (2.15 dBi), input resistance 73.1 ohm for a thin wire exactly half a wavelength
long (the tool's default length); such a wire resonates (reactance through zero) a few % below that frequency, by how
thick it is, so the resonance is reported, not scored. Three frequencies, which the
tool meshes at lambda/40 with its cell held to 1-4 mm: 915 MHz (cell 4 mm, lambda/82), 2.4 GHz (lambda/40) and 5.8 GHz
(lambda/40), so the 915 MHz run doubles as a finer mesh. The tool gives no other mesh control.
"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from common import err_pct, save, wait  # noqa: E402

from scotty import server  # noqa: E402


def main():
    t0 = time.time()
    os.environ.setdefault("SCOTTY_CORES", "4")
    rows, runs = [], []
    for f in (915, 2400, 5800):
        t = time.time()
        tmp = Path(tempfile.mkdtemp())
        (tmp / "design.json").write_text(json.dumps(dict(name="dipole", parts=[dict(id="radio", kind="bought",
                                                                                     antenna=dict(freq_MHz=f, at=[0, 0, 0], axis="z"))])))
        r = server.antenna_check(str(tmp / "design.json"), where="local")
        assert "error" not in r, r
        fr = wait(server.antenna_status, r["run_dir"], key="antennas")["antennas"]["radio"]["free"]
        runs.append(dict(freq_MHz=f, **fr, seconds=round(time.time() - t, 1)))
        print(runs[-1], flush=True)
        rows.append(dict(quantity=f"{f} MHz: directivity (dBi)", published=2.15, scotty=fr["Dmax_dBi"], error_pct=None,
                         difference_dB=round(fr["Dmax_dBi"] - 2.15, 2)))
        rows.append(dict(quantity=f"{f} MHz: input resistance at half a wavelength (ohm)", published=73.1, scotty=fr["Zin_ohm"][0],
                         error_pct=err_pct(fr["Zin_ohm"][0], 73.1)))
        rows.append(dict(quantity=f"{f} MHz: resonance (MHz), expected a few % below", published=f, scotty=fr["f_res_MHz"],
                         error_pct=None, shift_pct=err_pct(fr["f_res_MHz"], f)))
    save("antenna", rows, t0, runs=runs)


if __name__ == "__main__":
    main()
