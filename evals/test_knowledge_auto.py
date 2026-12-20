"""Scotty asking Highland's learning store by itself before a build and on a failure, through its local SQLite cache.
The store is a made-up one (knowledge.call is replaced), so nothing leaves this computer."""
import os
import sqlite3
import time

import pytest

from scotty import highland, knowledge


@pytest.fixture(autouse=True)
def cache(tmp_path, monkeypatch):
    monkeypatch.setenv("SCOTTY_KNOWLEDGE_CACHE", str(tmp_path / "kc.sqlite"))
    monkeypatch.delenv("SCOTTY_OFFLINE", raising=False)
    monkeypatch.delenv("SCOTTY_KNOWLEDGE", raising=False)


RESULT = dict(results=[
    dict(type="paper passage", text="Gyroid lattice cores give a high area per volume.", section="HX > Results", score=0.03,
         source=dict(title="Gyroid heat exchangers", doi="10.1/gyroid", year=2023, link="https://doi.org/10.1/gyroid")),
    dict(type="number from a paper", quantity="minimum wall", value="0.4", unit="mm", conditions="LPBF", quote="walls of 0.4 mm",
         score=0.02, source=dict(title="LPBF walls", doi="10.1/walls")),
    dict(type="entry", kind="lesson", title="Thin walls", text="walls under 0.8 mm failed", score=0.01),
])


@pytest.fixture
def store(monkeypatch):
    calls = []

    def fake(method, path, body=None, ask=True):
        calls.append(dict(body))
        return RESULT
    monkeypatch.setattr(knowledge, "call", fake)
    return calls


def test_query_for_build_returns_citations(store):
    got = knowledge.query_for_build("heat_exchanger", {"material": "CuCrZr printed"}, "start")
    assert got["from"] == "store" and len(got["citations"]) == 3
    assert got["citations"][0]["doi"] == "10.1/gyroid" and got["citations"][1]["value"] == "0.4"
    assert "heat exchanger" in store[0]["q"] and "CuCrZr" in store[0]["q"]


def test_cache_hit_is_fast_and_asks_nothing(store):
    knowledge.query_for_build("propeller", {}, "start")
    t0 = time.perf_counter()
    again = knowledge.query_for_build("propeller", {}, "start")
    ms = (time.perf_counter() - t0) * 1000
    assert again["from"] == "cache" and len(store) == 1
    assert ms < 5, ms


def test_ttl_expiry_asks_again(store, monkeypatch):
    knowledge.lookup("lattice fatigue")
    db = sqlite3.connect(os.environ["SCOTTY_KNOWLEDGE_CACHE"])
    db.execute("update answers set at = at - 90000"); db.commit(); db.close()
    assert knowledge.lookup("lattice fatigue")["from"] == "store" and len(store) == 2
    monkeypatch.setenv("SCOTTY_KNOWLEDGE_TTL_H", "48")
    db = sqlite3.connect(os.environ["SCOTTY_KNOWLEDGE_CACHE"])
    db.execute("update answers set at = at - 90000"); db.commit(); db.close()
    assert knowledge.lookup("lattice fatigue")["from"] == "cache" and len(store) == 2


def test_offline_uses_stale_cache_or_nothing_and_never_raises(store, monkeypatch):
    knowledge.lookup("aerospike nozzle cooling")
    monkeypatch.setenv("SCOTTY_OFFLINE", "1")
    assert knowledge.lookup("aerospike nozzle cooling")["from"] == "cache"
    db = sqlite3.connect(os.environ["SCOTTY_KNOWLEDGE_CACHE"])
    db.execute("update answers set at = 0"); db.commit(); db.close()
    stale = knowledge.lookup("aerospike nozzle cooling")
    assert stale["from"] == "stale cache" and stale["citations"]
    none = knowledge.lookup("never asked before")
    assert none["from"] == "none" and none["citations"] == []
    assert len(store) == 1


@pytest.mark.parametrize("boom", [OSError("no network"), highland.SiteError("down", 503), highland.SiteError("sign in", 401)])
def test_failures_never_raise(monkeypatch, boom):
    def bad(*a, **k):
        raise boom
    monkeypatch.setattr(knowledge, "call", bad)
    got = knowledge.query_for_build("motor", {}, "failure", failure_reason="over temperature")
    assert got["citations"] == [] and got["from"] == "none"


def test_slow_store_times_out(monkeypatch):
    def slow(*a, **k):
        time.sleep(2)
        return RESULT
    monkeypatch.setattr(knowledge, "call", slow)
    monkeypatch.setattr(knowledge, "ASK_S", 0.2)
    t0 = time.perf_counter()
    got = knowledge.lookup("slow question")
    assert got["from"] == "none" and time.perf_counter() - t0 < 1.5


def test_filters_go_to_the_store_and_fall_back_when_refused(monkeypatch):
    seen = []

    def old_store(method, path, body=None, ask=True):
        seen.append(dict(body))
        if "alloy" in body:
            raise highland.SiteError("unknown field", 400)
        return RESULT
    monkeypatch.setattr(knowledge, "call", old_store)
    got = knowledge.lookup("cooling", filters=dict(alloy="CuCrZr"))
    assert got["citations"] and len(seen) == 2 and "alloy" not in seen[1]


def test_ground_attaches_guidance_and_failure_fixes(store):
    ok = knowledge.ground(dict(model="propeller", passed=True, findings=[]), "propeller", {})
    assert ok["knowledge"]["guidance"]["citations"] and "on_failure" not in ok["knowledge"]
    bad = knowledge.ground(dict(model="propeller", passed=False, findings=[
        dict(level="function", msg="blade tip speed is above Mach 0.8"), dict(level="improve", msg="cosmetic")]), "propeller", {})
    fails = bad["knowledge"]["on_failure"]
    assert len(fails) == 1 and "tip speed" in fails[0]["failure"] and fails[0]["citations"]
    assert any("tip speed" in c["q"] for c in store)
    err = knowledge.ground(dict(error="wall under 0.8 mm"), "manifold_block", {})
    assert err["knowledge"]["on_failure"][0]["failure"] == "wall under 0.8 mm"


def test_ground_off_and_broken_cache(store, monkeypatch, tmp_path):
    monkeypatch.setenv("SCOTTY_KNOWLEDGE", "off")
    a = dict(passed=True)
    assert knowledge.ground(a, "motor") is a
    monkeypatch.delenv("SCOTTY_KNOWLEDGE")
    blocker = tmp_path / "file"
    blocker.write_text("not a folder")
    monkeypatch.setenv("SCOTTY_KNOWLEDGE_CACHE", str(blocker / "kc.sqlite"))
    assert knowledge.ground(dict(passed=True), "motor")["knowledge"]["guidance"]["citations"]


def test_run_model_asks_the_store(store, tmp_path):
    from scotty import models
    if not models.names() or (getattr(models, "CODE", None) and getattr(models, "ROOT", True) is None):
        pytest.skip("no models installed in this checkout")
    name = models.names()[0]
    out = models.run(name, {}, str(tmp_path / "run"))
    assert "knowledge" in out and out["knowledge"]["guidance"]["from"] == "store"
    if out.get("passed") is False or out.get("error"):
        assert out["knowledge"]["on_failure"]
