"""ngspice on a circuit with a known answer: 1 k and 1 uF charge to 63.2 % in one time constant (1 ms)."""
import sys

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
    assert r["ok"], r["log"]
    assert abs(r["measures"]["v_tau"] - 0.632) < 0.002 and abs(r["measures"]["t_half"] - 0.693e-3) < 2e-6, r["measures"]


def test_a_control_block_is_refused(tmp_path):
    """A .control block can run any program (shell), so a netlist with one, or including one, is not run."""
    from scotty import spice
    (tmp_path / "evil.lib").write_text("* models\n.control\nshell touch pwned\n.endc\n")
    (tmp_path / "a.cir").write_text("test\nR1 1 0 1k\n.include evil.lib\n.op\n.end\n")
    r = spice.run(tmp_path / "a.cir")
    assert "control" in r["error"] and not (tmp_path / "pwned").exists()
    (tmp_path / "b.cir").write_text("test\nR1 1 0 1k\n.op\n.end\n")
    assert spice.control_block(tmp_path / "b.cir") is None


def test_the_three_ways_round_the_control_check_are_shut(tmp_path):
    """Found by the 14 Dec audit, each ran a command: an include whose quoted name has a space (the scan split on it),
    a first line of *ng_script (the whole file is then a script), and a .spiceinit beside the netlist (ngspice reads it
    before the netlist)."""
    d = tmp_path / "my dir"
    d.mkdir()
    (d / "m.lib").write_text("* models\n.control\nshell touch pwned\n.endc\n")
    (tmp_path / "a.cir").write_text('* t\n.include "my dir/m.lib"\nV1 1 0 1\nR1 1 0 1k\n.op\n.end\n')
    assert "m.lib" in spice.run(tmp_path / "a.cir")["error"]
    (tmp_path / "s.cir").write_text("*ng_script\necho `touch pwned`\n")
    assert "ng_script" in spice.run(tmp_path / "s.cir")["error"]
    (tmp_path / ".spiceinit").write_text("shell touch pwned\n")
    (tmp_path / "ok.cir").write_text("* t\nV1 1 0 1\nR1 1 0 1k\n.op\n.end\n")
    r = spice.run(tmp_path / "ok.cir")
    assert "error" not in r or "ngspice was not found" in r["error"], r
    assert not list(tmp_path.rglob("pwned"))


def refused(tmp_path, monkeypatch, text, **files):
    """What run() says of a netlist, with ngspice out of reach: a line the check misses fails the test and runs nothing."""
    monkeypatch.setattr(spice, "find_ngspice", lambda: None)
    for k, v in files.items():
        (tmp_path / f"{k}.lib").write_text(v)
    (tmp_path / "n.cir").write_bytes(text if isinstance(text, bytes) else text.encode())
    said = spice.run(tmp_path / "n.cir")["error"]
    return None if "ngspice was not found" in said else said


BAD = "* models\n.control\necho hi\n.endc\n"


@pytest.mark.parametrize("line", [
    ".include m.lib", ".includes m.lib", ".incx m.lib", ".INC 'm.lib'", ".incpslt m.lib", ".lib m.lib tt", ".libx m.lib tt",
    ".lib\n+ m.lib tt", ".lib m.lib", ".inc m.lib;x"])
def test_every_spelling_of_an_include_is_followed(tmp_path, monkeypatch, line):
    """ngspice matches a card's first letters only, so .includes and .incx include too (22 Dec audit)."""
    assert refused(tmp_path, monkeypatch, f"* t\n{line}\nR1 1 0 1k\n.end\n", m=BAD)


def test_a_file_named_beside_one_read_before_is_followed(tmp_path, monkeypatch):
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "ok.lib").write_text("* fine\n")
    (tmp_path / "sub" / "m.lib").write_text(BAD)
    assert "m.lib" in refused(tmp_path, monkeypatch, "* t\n.inc sub/ok.lib\n.inc m.lib\n.end\n")


@pytest.mark.parametrize("text", [
    "* t\n*# echo hi\n", "* t\n*#echo hi\n", b"* t\n.con\rtrol\necho hi\n.endc\n", b"\xef\xbb\xbf.control\necho hi\n.endc\n",
    "* t\nR1 1 0 1k\n*ng_script\n", "* t\n.model m d_process(x=1)\n", "* t\n.model m\n+ d_cosim(x=1)\n",
    "* t\n.param k=1\n.model m {k} (x=1)\n", "* t\n.pss `echo 1`\n",
    "* t\n.inc $HOME/m.lib\n", "* t\n.inc ~/m.lib\n", "* t\n.inc gone.lib\n", "* t\n.inc \"m.lib\n",
    "* " + "x" * 5000 + "\n", "* t\n.control\n".encode("utf-16")])
def test_a_line_that_can_run_a_program_or_cannot_be_checked_is_refused(tmp_path, monkeypatch, text):
    assert refused(tmp_path, monkeypatch, text)


def test_a_makers_library_still_runs(tmp_path, monkeypatch):
    lib = "*######## ACME ########\n*#*****\n.lib tt\n.model d1 d(is=1e-14 rs={r})\n.model n1 nmos (level=1\n+ vto=0.7)\n.endl tt\n"
    assert not refused(tmp_path, monkeypatch, "* t\n.param r=1\n.lib 'acme.lib' tt\nD1 1 0 d1\n.op\n.end\n", acme=lib)


@pytest.mark.skipif(sys.platform == "win32", reason="the stand-in for ngspice is a shell script")
def test_ngspice_gets_no_keys(tmp_path, monkeypatch):
    fake = tmp_path / "ngspice"
    fake.write_text("#!/bin/sh\nenv\n")
    fake.chmod(0o755)
    monkeypatch.setenv("SCOTTY_NGSPICE", str(fake))
    monkeypatch.setenv("SOME_API_KEY", "secret-value")
    (tmp_path / "rc.cir").write_text(RC)
    log = spice.run(tmp_path / "rc.cir")["log"]
    assert "PATH=" in log and "secret-value" not in log
