"""The OS fence round programs that read CAD or run a script: what cad.jail holds here, and fence.py's own rules. The Linux
kernel part runs on Linux only (CI: offline.yml); its rules and its filter are checked everywhere."""
import os
import struct
import subprocess
import sys

import pytest

from scotty import cad, fence

linux = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Landlock and seccomp are Linux's")
held = pytest.mark.skipif(sys.platform == "win32", reason="no OS fence on Windows")
TRY = """import os, socket, sys
for what, do in [("out", lambda: open(sys.argv[1] + "/in.txt", "w")), ("null", lambda: open(os.devnull, "w")),
                 ("write", lambda: open(sys.argv[2] + "/new.txt", "w")), ("delete", lambda: os.remove(sys.argv[2] + "/old.txt")),
                 ("rename", lambda: os.rename(sys.argv[2] + "/old.txt", sys.argv[1] + "/old.txt")),
                 ("empty", lambda: os.truncate(sys.argv[2] + "/old.txt", 0)),
                 ("child", lambda: os.system("echo x > " + sys.argv[2] + "/sub.txt") and 1 / 0),
                 ("tcp", lambda: socket.create_connection(("127.0.0.1", int(sys.argv[3])), 5)),
                 ("udp", lambda: socket.socket(socket.AF_INET, socket.SOCK_DGRAM).sendto(b"x", ("127.0.0.1", int(sys.argv[3])))),
                 ("local", lambda: socket.socket(socket.AF_UNIX).connect(sys.argv[2] + "/s"))]:
    try:
        do()
        print(what, "yes")
    except (OSError, ZeroDivisionError):
        print(what, "no")
"""


@held
def test_the_fence_holds_writes_and_the_network():
    """With the same program run bare first: each thing it is refused really worked without the fence."""
    import socket
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory(dir="/tmp") as d, socket.create_server(("127.0.0.1", 0)) as srv, socket.socket(socket.AF_UNIX) as loc:
        out, else_ = Path(d) / "out", Path(d) / "else"          # /tmp: a local socket's path has to be short
        out.mkdir()
        else_.mkdir()
        loc.bind(str(else_ / "s"))
        loc.listen()
        cmd = [sys.executable, "-I", "-c", TRY, str(out), str(else_), str(srv.getsockname()[1])]
        say = {}
        for bare in (True, False):
            (else_ / "old.txt").write_text("keep")
            r = subprocess.run(cmd if bare else cad.jail(cmd, out)[0], capture_output=True, text=True, timeout=60)
            say[bare] = dict(x.split() for x in r.stdout.splitlines())
            assert say[bare], r.stderr
        assert set(say[True].values()) <= {"yes", "no"} and all(say[True][k] == "yes" for k in ("write", "delete", "child", "tcp", "udp", "local"))
        want = {k: "yes" if k in ("out", "null") else "no" for k in say[False]}
        if fence.abi() in (1, 2):                                # these kernels can't refuse it, and jail says so
            want["empty"] = "yes"
        assert say[False] == want
        assert (else_ / "old.txt").exists()


@linux
def test_this_linux_has_the_whole_fence():
    assert fence.abi() >= 1 and fence.NET, "CI's kernel should have Landlock: without it the test above proves less"


@linux
def test_a_program_that_calls_tmpfile_gets_no_more_than_that():
    """ngspice's scratch file is glibc's tmpfile(): nameless, in /tmp whatever TMPDIR says."""
    import tempfile
    from pathlib import Path
    code = """import ctypes, os, sys
print("tmpfile", "yes" if ctypes.CDLL(None).tmpfile() else "no")
for what, do in [("make", lambda: open(sys.argv[1] + "/new.txt", "w")), ("delete", lambda: os.remove(sys.argv[1] + "/old.txt")),
                 ("home", lambda: open(sys.argv[2], "w"))]:
    try:
        do()
        print(what, "yes")
    except OSError:
        print(what, "no")
"""
    with tempfile.TemporaryDirectory(dir="/tmp") as d, tempfile.TemporaryDirectory(dir=Path.home()) as home:
        out = Path(d) / "out"
        out.mkdir()
        (Path(d) / "old.txt").write_text("keep")
        cmd = [sys.executable, "-I", "-c", code, d, home + "/h.txt"]
        for tmp in (False, True):
            r = subprocess.run(cad.jail(cmd, out, tmpfile=tmp)[0], capture_output=True, text=True, timeout=60)
            assert dict(x.split() for x in r.stdout.splitlines()) == \
                dict(tmpfile="yes" if tmp else "no", make="no", delete="no", home="no"), r.stderr


def test_what_each_kernel_is_asked_to_hold(tmp_path):
    for version, tree, file in ((1, 0x1FF2, 0x2), (2, 0x3FF2, 0x2), (3, 0x7FF2, 0x4002), (7, 0x7FF2, 0x4002)):
        assert fence.rights(version) == (tree, file)
        calls = []

        def call(*a):
            calls.append(a)
            return os.open(os.devnull, os.O_RDONLY) if a[0] == fence.CREATE_RULESET else 0
        if sys.platform != "win32":
            fence.hold_writes([str(tmp_path)], version, call)
            assert [c[0] for c in calls] == [fence.CREATE_RULESET, fence.ADD_RULE, fence.ADD_RULE, fence.RESTRICT_SELF]
            assert struct.unpack("Q", calls[0][1]) == (tree,)
            assert [struct.unpack("=Qi", c[3])[0] for c in calls[1:3]] == [tree, file]      # the folder, then /dev/null
            calls.clear()
            fence.hold_writes([str(tmp_path)], version, call, tmpfile=True)
            assert [struct.unpack("=Qi", c[3])[0] for c in calls[1:4]] == [tree, file, file]    # and /tmp: no making or deleting


@pytest.mark.parametrize("arch,socket", [(0xC000003E, 41), (0xC00000B7, 198)])
def test_the_filter_refuses_sockets_and_nothing_else(arch, socket):
    code = list(struct.iter_unpack("HBBI", fence.no_sockets(arch, socket)))

    def answer(a, nr):                                           # the kernel's own steps, for the four it uses
        at, acc = 0, 0
        while True:
            op, yes, no, k = code[at]
            if op == 0x06:
                return k
            if op == 0x20:
                acc = {0: nr, 4: a}[k]
            else:
                at += yes if (acc == k if op == 0x15 else acc >= k) else no
            at += 1
    allow, refuse = 0x7FFF0000, 0x00050001
    assert answer(arch, socket) == answer(arch, 425) == answer(0x40000003, 1) == answer(arch, 0x40000000 + socket) == refuse
    assert all(answer(arch, n) == allow for n in range(450) if n not in (socket, 425))


def test_jail_says_what_is_not_held(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    for version, net, says, not_ in ((5, (1, 2), "seccomp (no network) + Landlock", "NOT held"), (1, (1, 2), "emptying a file", None),
                                     (0, (1, 2), "NOT held by the OS: writes", "Landlock (writes"), (5, None, "NOT held by the OS: the network", "seccomp")):
        monkeypatch.setattr(fence, "abi", lambda v=version: v)
        monkeypatch.setattr(fence, "NET", net)
        cmd, how = cad.jail(["x"], tmp_path)
        assert says in how and (not_ is None or not_ not in how), how
        assert cmd[-3:] == [str(tmp_path.resolve()), "--", "x"]
        cmd, how = cad.jail(["x"], tmp_path, tmpfile=True)
        assert cmd[-4:] == ["--tmpfile", str(tmp_path.resolve()), "--", "x"] and ("/tmp" in how) is bool(version)
    monkeypatch.setattr(fence, "abi", lambda: 0)
    monkeypatch.setattr(fence, "NET", None)
    assert cad.jail(["x"], tmp_path) == (["x"], "no OS sandbox here")


@held
@pytest.mark.parametrize("name", ["step_import", "toolpaths", "fea", "cad_convert", "machining", "view", "draw"])
def test_every_cad_reader_runs_inside_the_fence(name, tmp_path, monkeypatch):
    """Each reader's command, as it is started: through jail, or it reads a stranger's file with the user's own rights."""
    from scotty import cad_convert, cfd, fea, machining, step_import, toolpaths, view

    class Fenced(Exception):
        pass

    def jail(cmd, out):
        raise Fenced(cmd)
    monkeypatch.setattr(cad, "jail", jail)
    monkeypatch.setattr(cad, "python", lambda: sys.executable)
    monkeypatch.setattr(cfd, "_uv", lambda *a, **k: pytest.fail("ran with no fence"))
    monkeypatch.setattr(fea, "ccx_there", lambda: "ccx")
    monkeypatch.setattr(machining, "reader", lambda: ("js", "wasm"))
    monkeypatch.setattr(cad_convert, "kernels", lambda: tmp_path)
    monkeypatch.setattr("shutil.which", lambda x: x)
    step = tmp_path / ("a.3dm" if name == "cad_convert" else "a.step")
    step.write_text("ISO-10303-21;")
    go = dict(step_import=lambda: step_import.run(str(step)), toolpaths=lambda: toolpaths.run(str(step)),
              fea=lambda: fea.run(dict(step=str(step), faces_only=True)), cad_convert=lambda: cad_convert.to_step(step),
              machining=lambda: machining.check_model(step), view=lambda: view.step_mesh(step), draw=lambda: cad.draw(str(step)))[name]
    with pytest.raises(Fenced):
        go()
    assert not list(tmp_path.rglob(".scotty-tmp-*"))


def test_a_converter_with_nowhere_to_write_says_so(tmp_path, monkeypatch):
    from scotty import cad_convert
    monkeypatch.setattr(cad_convert, "kernels", lambda: tmp_path)
    monkeypatch.setattr("shutil.which", lambda x: x)
    (tmp_path / "a.3dm").write_text("x")
    assert "can't be written" in cad_convert.to_step(tmp_path / "a.3dm", tmp_path / "gone" / "a.step")["error"]
