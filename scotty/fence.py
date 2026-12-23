"""Hold a program on Linux, whatever it runs: no sockets, and writes only in the folders named.

    python -I fence.py [--tmpfile] <folder> [folder ...] -- <program> [argument ...]

It fences itself, then becomes the program, so the fence covers it and all it starts, and nothing can take it off. No
root and no namespaces: Landlock (kernel 5.13 and later) holds the writes; a seccomp filter refuses socket() and io_uring,
so no TCP, UDP or local socket (Docker's, D-Bus's) can be opened. Not held, because Landlock can't: a file's date and
permissions (chmod, touch), anywhere the user may change them. --tmpfile is for a program that calls C's tmpfile(), on
Linux always a nameless file in /tmp: it may then write to a file in /tmp, and still not make or delete one. Memory is capped at
three quarters of the computer's. Standard library only: it runs in whichever Python starts it. cad.jail() decides when it is used.
"""
import ctypes
import os
import platform
import struct
import sys

NET = {"x86_64": (0xC000003E, 41), "aarch64": (0xC00000B7, 198)}.get(platform.machine()) \
    if sys.maxsize > 1 << 32 else None                    # AUDIT_ARCH and socket()'s number; not 32-bit programs'
IO_URING_SETUP, CREATE_RULESET, ADD_RULE, RESTRICT_SELF = 425, 444, 445, 446                 # the same on both
FILE = 1 << 1                                             # LANDLOCK_ACCESS_FS_WRITE_FILE
TREE = FILE | sum(1 << b for b in range(4, 13))           # and remove or make a folder, file, device, socket, pipe, link


def syscall(*a):
    libc = ctypes.CDLL(None, use_errno=True)
    libc.syscall.restype = ctypes.c_long
    r = libc.syscall(*[ctypes.c_long(x) if isinstance(x, int) else x for x in a])
    if r < 0:
        raise OSError(ctypes.get_errno(), os.strerror(ctypes.get_errno()))
    return r


def abi(call=syscall) -> int:
    """The kernel's Landlock version, 0 for none (an old kernel, or switched off)."""
    if not sys.platform.startswith("linux"):
        return 0
    try:
        return call(CREATE_RULESET, None, 0, 1)
    except OSError:
        return 0


def rights(version):
    """What is refused outside the folders: (for a folder and all in it, for one file)."""
    refer, truncate = (1 << 13) * (version >= 2), (1 << 14) * (version >= 3)
    return TREE | refer | truncate, FILE | truncate


def hold_writes(folders, version, call=syscall, tmpfile=False):
    tree, file = rights(version)
    rules = call(CREATE_RULESET, struct.pack("Q", tree), 8, 0)
    for p, may in [*((f, tree) for f in folders), (os.devnull, file), *([("/tmp", file)] if tmpfile else [])]:
        fd = os.open(p, getattr(os, "O_PATH", 0) | os.O_CLOEXEC)
        call(ADD_RULE, rules, 1, struct.pack("=Qi", may, fd), 0)
        os.close(fd)
    call(RESTRICT_SELF, rules, 0)
    os.close(rules)


def no_sockets(arch, socket):
    """The filter: another architecture's calls, x32's, socket() and io_uring_setup() fail with EPERM; the rest go on."""
    load, equal, least, ret = 0x20, 0x15, 0x35, 0x06
    code = [(load, 0, 0, 4), (equal, 0, 5, arch), (load, 0, 0, 0), (least, 3, 0, 0x40000000), (equal, 2, 0, socket),
            (equal, 1, 0, IO_URING_SETUP), (ret, 0, 0, 0x7FFF0000), (ret, 0, 0, 0x00050000 | 1)]
    return b"".join(struct.pack("HBBI", *c) for c in code)


def main(argv):
    import resource
    cut = argv.index("--")
    libc = ctypes.CDLL(None, use_errno=True)

    def prctl(*a):
        if libc.prctl(*a):
            raise OSError(ctypes.get_errno(), os.strerror(ctypes.get_errno()))
    most = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") * 3 // 4
    had = resource.getrlimit(resource.RLIMIT_DATA)[1]
    most = most if had == resource.RLIM_INFINITY else min(most, had)
    resource.setrlimit(resource.RLIMIT_DATA, (most, most))
    prctl(38, ctypes.c_ulong(1), ctypes.c_ulong(0), ctypes.c_ulong(0), ctypes.c_ulong(0))        # PR_SET_NO_NEW_PRIVS
    if version := abi():
        hold_writes([a for a in argv[:cut] if a != "--tmpfile"], version, tmpfile=argv[0] == "--tmpfile")
    if NET:
        code = ctypes.create_string_buffer(no_sockets(*NET))
        prog = ctypes.create_string_buffer(struct.pack("HP", len(code) // 8, ctypes.addressof(code)))
        prctl(22, ctypes.c_ulong(2), ctypes.byref(prog))                                          # PR_SET_SECCOMP, a filter
    os.execvp(argv[cut + 1], argv[cut + 1:])


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except OSError as e:                                  # not fenced: say so and stop, never run it without
        sys.exit(f"Scotty could not fence this program, so it was not run: {e}")
