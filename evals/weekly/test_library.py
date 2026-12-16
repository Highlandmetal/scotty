"""python test_library.py: the week starts only on a library that answered every question, and tries again before it gives up."""
import library

hit = dict(results=[dict(type="paper", text="a  b", source=dict(title="T", year=2020, link="https://doi.org/x"))])
calls, slept = [], []


def flaky(q, n):
    calls.append(q)
    if len(calls) == 1:
        raise OSError("statement timeout")
    return hit


got = library.ask(flaky, sleep=slept.append)
assert len(got) == len(library.ASK) and len(calls) == len(library.ASK) + 1, "one failure, one more try"
assert "**T** (2020), https://doi.org/x: a b" in library.page(got)
for bad in (lambda q, n: dict(error="down"), lambda q, n: dict(results=[])):
    try:
        library.ask(bad, sleep=lambda s: None)
    except SystemExit as e:
        assert "Not started" in str(e)
    else:
        raise AssertionError("a library that says nothing must stop the week")
print("ok")
