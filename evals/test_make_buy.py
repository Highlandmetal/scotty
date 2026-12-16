"""Make or buy: each rule once. Run: uv run python evals/test_make_buy.py"""
from scotty.make_buy import decide

NEED = dict(torque_Nm=[30, None], mass_g=[None, 700])
O = lambda i, how, t, m, price=None, cur="USD": dict(id=i, how=how, has=dict(torque_Nm=t, mass_g=m), price=price, currency=cur, url="x", checked="2026-12-16")
way = lambda *o, **k: decide(dict(id="p", needs=NEED, options=list(o), **k))[0]


def test_rules():
    assert way(O("a", "buy", 34, 600)).get("pick") == "a"
    assert way(O("a", "buy", 20, 600), O("m", "make", 35, 500))["decision"] == "make"
    assert way(O("a", "buy", None, 600), O("m", "make", 35, 500))["decision"] == "open"          # ask the maker first
    r = way(O("a", "buy", 34, 600, 200), O("m", "make", 35, 500))
    assert r["decision"] == "buy" and r["ask"], r                                                # no price, so it can't win on price
    assert way(O("a", "buy", 34, 600, 200), O("m", "make", 35, 500, 120))["decision"] == "make"
    assert way(O("a", "buy", 34, 600, 200), O("m", "make", 35, 500, 210))["pick"] == "m"         # about the same: the lighter
    assert way(O("a", "buy", 34, 600, 200), O("m", "make", 35, 500, 120, "CAD"))["decision"] == "buy"
    assert decide(dict(id="p", role="frame"))[0]["decision"] == "make"
    assert decide(dict(id="p", needs=NEED))[0]["decision"] == "open"                             # nobody looked
    _, f = decide(dict(id="p", needs=NEED, options=[O("a", "buy", 20, 600), O("m", "make", 25, 500)]))
    assert [x for x in f if "unproven" in str(x)]


if __name__ == "__main__":
    test_rules()
    print("ok")
