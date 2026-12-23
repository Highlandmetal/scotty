"""Run a SPICE netlist in ngspice (the Scout's power-rail sims): the netlist's .meas results, its errors and its log.

Write the netlist with its analyses (.tran, .ac, .op) and a .meas for every number the question needs; part models from
the maker, or built from the data sheet's numbers and said so.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path


# shortcut: the ngspice program only; KiCad's bundled libngspice (the Scout drives it by ctypes) is not used yet
def find_ngspice():
    for c in (os.environ.get("SCOTTY_NGSPICE"), shutil.which("ngspice"), "/opt/homebrew/bin/ngspice",
              "/usr/local/bin/ngspice", r"C:\Spice64\bin\ngspice_con.exe"):
        if c and Path(c).exists():
            return c
    return None


INC = re.compile(r"\.(inc|lib)\S*(.*)", re.I | re.S | re.A)     # any word that starts so: ngspice matches the first letters only
NAME = re.compile(r"""\s*(?:"([^"]*)"|'([^']*)'|([^\s"']+))(.*)""", re.S | re.A)
# a model that starts a program or loads a library, with no command anywhere; and one whose kind a parameter fills in
RUNS = re.compile(r"d_process|d_cosim|^\.c?model\s+\S+\s+[^\s(]*[{'\"]", re.I)


def cards(path):
    """The file's lines as ngspice reads them: split at \\n alone, every \\r dropped, `+` lines joined. Raises ValueError
    on one it would read otherwise than Scotty does."""
    data = path.read_bytes()
    if b"\0" in data:
        raise ValueError("not plain text: save it as UTF-8")
    if len(data.split(b"\n", 1)[0]) > 4000:
        raise ValueError("its first line is over 4000 characters, which ngspice reads in pieces")
    out = []
    for ln in data.removeprefix(b"\xef\xbb\xbf").replace(b"\r", b"").decode("utf-8", "surrogateescape").split("\n"):
        ln = ln.strip(" \t\v\f")                          # not strip(): ngspice's spaces are ASCII's
        if ln.startswith("+"):
            k = next((k for k in range(len(out) - 1, -1, -1) if out[k] and out[k][0] not in "*#$"), None)
            if k is not None:
                out[k] += " " + ln[1:]
                continue
        out.append(ln)
    return out


def there(p):
    try:
        return p.is_file()
    except (OSError, ValueError):                            # a name too long, or not one
        return False


def control_block(path):
    """The first line of the netlist, or of a file it includes, that could run a program, or that Scotty can't follow to
    be sure; or None. A .control block, a `*#` line and some models can run anything, so a netlist from anywhere could;
    Scotty's netlists need only .meas. The rules are ngspice's own reader's (src/frontend/inpcom.c, inp.c)."""
    path = Path(path).resolve()
    todo, seen, dirs, names = [path], set(), [path.parent], {}
    while todo:
        f = todo.pop().resolve()
        if f in seen or not f.is_file():
            continue
        seen.add(f)
        if f.parent not in dirs:
            dirs.append(f.parent)
        try:
            lines = cards(f)
        except (OSError, ValueError) as e:
            return f"{f.name}: {e}"
        for ln in lines:
            s, say = ln.lower(), f"{f.name}: {ln[:60]}"
            # `*#` runs the rest of the line as a command (`*###` and `*#**` are banners: a comment to it)
            if s.startswith((".control", "shell", ".exec", "*ng_script")) or re.match(r"\*#\s*[^#*\s]", s):
                return say
            if s.startswith("*"):
                continue
            if "`" in s or RUNS.search(s):
                return say
            if m := INC.match(ln):
                n = NAME.match(m[2])
                name = n and next(g for g in n.groups() if g is not None)
                # ngspice fills in $VAR and ~, cuts a bare name at ; or //, joins the next line at \\, and pairs quotes its own way
                if not name or name[0] in "$~" or re.search(r"""["']|\\$""", name) or \
                        (n[3] and (re.search(r";|//|\$", name) or n[4][:1] in ('"', "'"))):
                    return f"{say} (an include Scotty can't follow: write the file's path out)"
                # .lib with one word opens or closes a section, or is an include in LTspice's dialect if it is a file
                names.setdefault(name, None if m[1].lower() == "lib" and not n[4].strip() else say)
        # ngspice looks beside the netlist, beside the file, and beside any file read before: read every one that is there
        todo += [p for name in names for d in dirs if there(p := d / name) and p.resolve() not in seen]
    for name, say in names.items():
        if say and not any(there(d / name) for d in dirs):
            return f"{say} (Scotty can't find this file to check it)"
    return None


def run(netlist, timeout=600):
    path = Path(netlist).resolve()
    if hit := control_block(path):
        return dict(error=f"the netlist has a line that can run a program, or that Scotty can't check ({hit}): it runs "
                          "netlists with .meas lines only, because a .control block or a command can run any program")
    ng = find_ngspice()
    if not ng:
        return dict(error="ngspice was not found: install it (brew install ngspice, apt install ngspice, or "
                          "ngspice.sourceforge.io), or set SCOTTY_NGSPICE")
    names = [m.lower() for m in re.findall(r"^\s*\.meas(?:ure)?\s+\w+\s+(\w+)", path.read_text(encoding="utf-8", errors="replace"), re.M | re.I)]
    # -n: no .spiceinit, from this folder or the user's (it is a script too, and a downloaded model folder can carry one);
    # fenced as build_cad's scripts are, where this computer can; where it can't, the check above is what holds, so it
    # still runs and `sandbox` says so
    from .cad import jail
    cmd, held = jail([ng, "-n", "-b", str(path)], path.parent, tmpfile=True)
    # a bare environment: the user's keys and tokens stay out of it. Kept: where ngspice finds its own files and libraries
    env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "LD_LIBRARY_PATH", "SPICE_LIB_DIR", "SPICE_SCRIPTS", "SPICE_EXEC_DIR",
                                      "OMP_NUM_THREADS") if k in os.environ}
    env.update(dict.fromkeys(("TMPDIR", "TEMP", "TMP"), str(path.parent)))   # its tmpfile(), inside the fence
    r = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=timeout, cwd=path.parent,
                       stdin=subprocess.DEVNULL, env=env)
    log = r.stdout + r.stderr
    got = {k.lower(): v for k, v in re.findall(r"^\s*(\w+)\s*=\s*([-+]?[\d.]+(?:[eE][-+]?\d+)?)", r.stdout, re.M)}
    measures = {n: float(got[n]) for n in names if n in got}
    errors = [ln.strip() for ln in log.splitlines() if re.search(r"\berror\b|failed|denied", ln, re.I)]
    return dict(measures=measures, missing=[n for n in names if n not in got], errors=errors[:20],
                ok=r.returncode == 0 and not errors and len(measures) == len(names), sandbox=held,
                log=log[-3000:])
