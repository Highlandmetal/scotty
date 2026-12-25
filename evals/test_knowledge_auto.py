"""Scotty asking Highland's learning store by itself before a build and on a failure, through its local SQLite cache.
The store is a made-up one (knowledge.call is replaced), so nothing leaves this computer."""
import json
import os
import sqlite3
import time

import pytest

from scotty import highland, knowledge


@pytest.fixture(autouse=True)
def cache(tmp_path, monkeypatch):
    monkeypatch.setenv("SCOTTY_KNOWLEDGE_CACHE", str(tmp_path / "kc.sqlite"))
    monkeypatch.delenv("SCOTTY_OFFLINE", raising=False)
    monkeypatch.setenv("SCOTTY_KNOWLEDGE", "on")
    monkeypatch.setattr(highland, "sims_settings", lambda: dict(settings=dict(keep_local=False)))
    knowledge.clear_prebuild_memo()
    yield
    knowledge.clear_prebuild_memo()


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


def test_automatic_questions_carry_no_numbers_names_or_paths(monkeypatch):
    asked = []
    monkeypatch.setattr(knowledge, "lookup", lambda q, *a, **k: asked.append(q) or dict(citations=[]))
    for why in ("heat_w = 5000 W is outside the allowed range",
                "cannot read /Users/someone/Secret Client/arm_v3.step has 41.7 mm bore",
                "cannot read '~/Secret Client/arm.step'",
                r"cannot read C:\Secret Client\arm.step",
                "Tip speed 320 m/s, over the limit."):
        knowledge.query_for_build("motor", {"heat_w": 5000}, "failure", failure_reason=why)
    assert not any(c.isdigit() for q in asked for c in q) and not any(w in q for q in asked for w in ("Secret", "Client", "heat_w", "arm"))
    assert "outside the allowed range" in asked[0] and "Tip speed over the limit" in asked[4]


def test_ground_off_and_broken_cache(store, monkeypatch, tmp_path):
    monkeypatch.setenv("SCOTTY_KNOWLEDGE", "off")
    a = dict(passed=True)
    assert knowledge.ground(a, "motor") is a
    monkeypatch.setenv("SCOTTY_KNOWLEDGE", "on")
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


def test_prebuild_extracts_research_priors_and_alloy_dfm(store):
    ctx = knowledge.prebuild("heat_exchanger", {"material": "AlSi10Mg"})
    assert ctx.status == "store" and ctx.alloy == "AlSi10Mg"
    assert ctx.dfm["alloy"] == "AlSi10Mg" and ctx.dfm["min_wall_mm"] == 0.60
    assert ctx.dfm["max_overhang_deg"] == 45.0 and ctx.dfm["applies"] is True
    assert ctx.priors["from_research"]["min_wall_mm"] == 0.4
    assert ctx.priors["numbers"][0]["quantity"] == "minimum wall"
    assert any(c.get("doi") == "10.1/gyroid" for c in ctx.citations)
    assert [q["stage"] for q in ctx.queries] == ["start", "size", "dfm"]
    assert "heat exchanger" in store[0]["q"] and "AlSi10Mg" in store[0]["q"]


def test_prebuild_runs_before_size(store, monkeypatch):
    from scotty import models
    from scotty.models import heatsink
    order = []
    real_pre, real_size = knowledge.prebuild, heatsink.size

    def pre(*a, **k):
        order.append("prebuild")
        return real_pre(*a, **k)

    def sized(spec, out_dir):
        order.append("size")
        return real_size(spec, out_dir)

    monkeypatch.setattr(knowledge, "prebuild", pre)
    monkeypatch.setattr(heatsink, "size", sized)
    got = models.size("heatsink", {}, "unused")
    assert "error" not in got, got
    assert order[:2] == ["prebuild", "size"]
    assert got["prebuild"]["status"] == "store"


def test_size_passes_context_when_the_model_accepts_it(store, monkeypatch):
    from scotty import models
    from scotty.models import heatsink
    seen = {}
    real = heatsink.size

    def sized(spec, out_dir, context=None):
        seen["context"] = context
        return real(spec, out_dir)

    monkeypatch.setattr(heatsink, "size", sized)
    got = models.size("heatsink", {"material": "AlSi10Mg", "process": "printed"}, "unused")
    assert "error" not in got, got
    ctx = seen["context"]
    assert isinstance(ctx, knowledge.PreBuildContext)
    assert ctx.dfm["min_wall_mm"] == 0.60 and ctx.priors["from_research"]["min_wall_mm"] == 0.4
    assert got["prebuild"]["dfm"]["alloy"] == "AlSi10Mg"


def test_legacy_size_without_context_still_runs(store):
    from scotty import models
    from scotty.models import heatsink
    import inspect
    assert "context" not in inspect.signature(heatsink.size).parameters
    got = models.size("heatsink", {}, "unused")
    assert "error" not in got, got
    assert got["params"]["fins"] >= 2 and got["prebuild"]["dfm"]["min_wall_mm"] > 0


def test_cached_prebuild_does_not_ask_the_store_again(store):
    from scotty import models
    models.size("heatsink", {}, "unused")
    n = len(store)
    assert n == 3                                          # start, size, dfm
    models.size("heatsink", {}, "unused")
    assert len(store) == n                                 # in-process memo
    knowledge.clear_prebuild_memo()
    again = models.size("heatsink", {}, "unused")         # same validated spec as the first size, so the same cache keys
    assert again["prebuild"]["status"] == "cache" and len(store) == n     # day's SQLite cache


def test_offline_prebuild_never_stops_sizing(store, monkeypatch):
    from scotty import models
    monkeypatch.setenv("SCOTTY_OFFLINE", "1")
    knowledge.clear_prebuild_memo()
    ctx = knowledge.prebuild("heatsink", {"material": "AlSi10Mg", "process": "printed"})
    assert ctx.status == "none" and ctx.priors["numbers"] == []
    assert ctx.dfm["alloy"] == "AlSi10Mg" and ctx.dfm["min_wall_mm"] == 0.60
    got = models.size("heatsink", {"material": "AlSi10Mg", "process": "printed"}, "unused")
    assert "error" not in got, got
    assert got["prebuild"]["status"] == "none"
    assert len(store) == 0


@pytest.mark.parametrize("boom", [OSError("no network"), highland.SiteError("down", 503)])
def test_store_errors_leave_empty_priors_and_sizing_goes_on(monkeypatch, boom):
    from scotty import models

    def bad(*a, **k):
        raise boom
    monkeypatch.setattr(knowledge, "call", bad)
    ctx = knowledge.prebuild("motor", {})
    assert ctx.status == "none" and ctx.dfm["min_wall_mm"] > 0
    got = models.size("heatsink", {}, "unused")
    assert "error" not in got, got
    assert got["prebuild"]["status"] == "none"


def test_ground_reuses_prebuild_guidance_without_asking_again(store):
    ctx = knowledge.prebuild("propeller", {})
    n = len(store)
    out = knowledge.ground(dict(model="propeller", passed=True, findings=[]), "propeller", {}, prior=ctx.to_dict())
    assert out["knowledge"]["guidance"]["citations"] and len(store) == n


@pytest.mark.skipif(__import__("shutil").which("uv") is None, reason="uv is not installed")
def test_prebuild_runs_before_build_and_verify_can_take_context(store, tmp_path, monkeypatch):
    from scotty import cad, models
    from scotty.models import heatsink
    order = []
    seen = {}
    real_pre, real_build = knowledge.prebuild, cad.build

    def pre(*a, **k):
        order.append("prebuild")
        return real_pre(*a, **k)

    def built(*a, **k):
        order.append("build")
        return real_build(*a, **k)

    def verify(spec, sized, facts, context=None):
        order.append("verify")
        seen["context"] = context
        seen["prebuild"] = sized.get("prebuild")
        return dict(checks={}, findings=[])

    monkeypatch.setattr(knowledge, "prebuild", pre)
    monkeypatch.setattr(cad, "build", built)
    monkeypatch.setattr(heatsink, "verify", verify, raising=False)
    out = models.run("heatsink", {}, str(tmp_path / "run"))
    assert "error" not in out, out
    assert order.index("prebuild") < order.index("build")
    assert "verify" in order and order.index("build") < order.index("verify")
    assert isinstance(seen["context"], knowledge.PreBuildContext)
    assert seen["prebuild"]["status"] == "store"
    assert out["knowledge"]["guidance"]["from"] == "store"
    n = len(store)
    assert n == 3                                          # start, size, dfm once; ground reused start
    models.run("heatsink", {}, str(tmp_path / "run2"))
    assert len(store) == n


def test_printed_material_names_resolve_to_alloy_dfm(store):
    ctx = knowledge.prebuild("heat_exchanger", {"material": "316L printed"})
    assert ctx.dfm["alloy"] == "316L" and ctx.dfm["min_wall_mm"] == 0.40
    assert ctx.dfm["used_default_rules"] is False and ctx.dfm["applies"] is True
    assert ctx.process == "laser powder bed"


def test_an_explicit_machined_process_does_not_apply_lpbf_limits(store):
    ctx = knowledge.prebuild("heatsink", {"material": "AlSi10Mg", "process": "machined"})
    assert ctx.dfm["alloy"] == "AlSi10Mg" and ctx.dfm["applies"] is False


def test_overhang_in_radians_is_stored_as_degrees(monkeypatch):
    def fake(method, path, body=None, ask=True):
        return dict(results=[dict(type="number from a paper", quantity="overhang", value="0.785398", unit="rad",
                                  conditions="LPBF", quote="0.785 rad", score=0.02,
                                  source=dict(title="angles", doi="10.1/ang"))])
    monkeypatch.setattr(knowledge, "call", fake)
    ctx = knowledge.prebuild("heatsink", {"process": "printed"})
    assert ctx.priors["from_research"]["overhang_deg"] == pytest.approx(45.0, abs=0.01)


def test_two_numbers_from_one_paper_are_both_kept(monkeypatch):
    def fake(method, path, body=None, ask=True):
        src = dict(title="walls", doi="10.1/walls")
        return dict(results=[
            dict(type="number from a paper", quantity="minimum wall", value="0.4", unit="mm",
                 conditions="LPBF", quote="0.4 mm", score=0.02, source=src),
            dict(type="number from a paper", quantity="minimum wall", value="0.8", unit="mm",
                 conditions="as printed", quote="0.8 mm", score=0.01, source=src),
        ])
    monkeypatch.setattr(knowledge, "call", fake)
    ctx = knowledge.prebuild("heatsink", {})
    walls = [n["value"] for n in ctx.priors["numbers"] if n.get("quantity") == "minimum wall"]
    assert walls == ["0.4", "0.8"]


def test_empty_prebuild_is_retried_after_the_store_recovers(monkeypatch):
    n = {"i": 0}

    def flaky(method, path, body=None, ask=True):
        n["i"] += 1
        if n["i"] == 1:
            raise OSError("no network")
        return RESULT
    monkeypatch.setattr(knowledge, "call", flaky)
    first = knowledge.prebuild("propeller", {})
    assert first.status == "none"
    second = knowledge.prebuild("propeller", {})
    assert second.status == "store" and second.citations


def test_size_accepts_prebuild_even_with_kwargs(store, monkeypatch):
    from scotty import models
    from scotty.models import heatsink
    seen = {}
    real = heatsink.size

    def sized(spec, out_dir, prebuild=None, **kwargs):
        seen["prebuild"] = prebuild
        seen["kwargs"] = kwargs
        return real(spec, out_dir)

    monkeypatch.setattr(heatsink, "size", sized)
    got = models.size("heatsink", {}, "unused")
    assert "error" not in got, got
    assert isinstance(seen["prebuild"], knowledge.PreBuildContext)
    assert "context" not in seen["kwargs"]


def test_verify_accepts_positional_priors(store, tmp_path, monkeypatch):
    from scotty import models
    from scotty.models import heatsink
    seen = {}

    def verify(spec, sized, facts, priors):
        seen["priors"] = priors
        return dict(checks={}, findings=[])

    monkeypatch.setattr(heatsink, "verify", verify, raising=False)
    import shutil
    if shutil.which("uv") is None:
        pytest.skip("uv is not installed")
    out = models.run("heatsink", {}, str(tmp_path / "run"))
    assert "error" not in out, out
    assert isinstance(seen["priors"], knowledge.PreBuildContext)


def test_one_call_waits_for_the_store_once_however_many_faults(monkeypatch):
    """A design with three faults asked four questions, each with its own 12 s wait: 48 s on a store that hangs."""
    monkeypatch.setattr(knowledge, "call", lambda *a, **k: time.sleep(3) or RESULT)
    monkeypatch.setattr(knowledge, "ASK_S", 0.4)
    t0 = time.perf_counter()
    got = knowledge.ground(dict(findings=[dict(level="safety", msg=f"slow fault {i}") for i in range(3)]), "design check slow")
    assert len(got["knowledge"]["on_failure"]) == 3 and time.perf_counter() - t0 < 1.2


# ------------------------------------------------------------------ nothing goes without the user's yes
def test_nothing_goes_until_the_user_says_yes(store, monkeypatch):
    monkeypatch.delenv("SCOTTY_KNOWLEDGE")
    assert knowledge.choice() is None
    out = knowledge.ground(dict(error="too thin"), "motor", {})
    assert out["error"] == "too thin" and "not asked" in out["knowledge"]["note"]
    assert knowledge.query_for_build("motor")["citations"] == [] and knowledge.lookup("anything")["from"] == "none"
    assert store == []
    knowledge.choose(True)
    assert knowledge.ground(dict(passed=True), "motor")["knowledge"]["guidance"]["citations"] and len(store) == 1
    knowledge.choose(False)
    a = dict(passed=True)
    assert knowledge.ground(a, "propeller") is a and len(store) == 1


@pytest.mark.parametrize("settings", [None, {}, dict(settings={}), dict(settings=dict(keep_local=True))])
def test_keep_my_designs_here_or_unreadable_settings_send_nothing(store, monkeypatch, settings):
    monkeypatch.setattr(highland, "sims_settings", lambda: settings)
    got = knowledge.query_for_build("motor", {"material": "steel"}, "start")
    assert got["citations"] == [] and "nothing was sent" in got["note"] and store == []


@pytest.mark.parametrize("path", ["/Users/ann smith/secret arm/a.step", "/private/tmp/x/a.step", "~/secret/a", r"C:\Users\ann\secret",
                                  "file:///home/ann/secret", r"\\server\secret"])
def test_a_question_is_cut_where_a_path_starts(store, path):
    knowledge.query_for_build("motor", {"material": f"steel {path}"}, "failure", failure_reason=f"no such file: '{path}' in secret")
    q = store[0]["q"]
    assert "steel" in q and not any(w in q for w in ("secret", "ann", "smith", "a.step"))


def test_highlands_own_headless_token_is_a_yes(store, monkeypatch):
    monkeypatch.delenv("SCOTTY_KNOWLEDGE")
    monkeypatch.setattr(highland, "sims_settings", lambda: None)          # no person is signed in there
    monkeypatch.setenv("SCOTTY_LEARN_TOKEN", "test-bearer")
    assert knowledge.lookup("gyroid")["from"] == "store"
    monkeypatch.setenv("SCOTTY_KNOWLEDGE", "off")
    assert knowledge.lookup("another")["from"] == "none" and len(store) == 1


def test_no_prebuild_question_without_a_yes(store, monkeypatch):
    from scotty import models
    monkeypatch.delenv("SCOTTY_KNOWLEDGE")
    knowledge.clear_prebuild_memo()
    got = models.size("heatsink", {}, "unused")
    assert "error" not in got and got["prebuild"]["dfm"]["min_wall_mm"] > 0 and store == []


def test_units_are_not_paths():
    for s in ("212 N/mm2 is over 180 N/mm2", "10 W/m2K / 3 cases", "ratio 3:1, 5 m/s"):
        assert knowledge._no_path(s) == s


def test_the_tools_ask_once_and_keep_the_answer(store, monkeypatch):
    import asyncio
    from types import SimpleNamespace as NS
    from mcp.server.mcpserver.resolve import Elicit, find_resolved_parameters
    from scotty import server
    monkeypatch.delenv("SCOTTY_KNOWLEDGE")
    tools = {t.name: t for t in asyncio.run(server.mcp.list_tools())}
    for name in ("check_design", "run_model", "sweep_model", "compute_frame"):
        assert "lookup" in find_resolved_parameters(getattr(server, name)), name
        assert "lookup" not in json.dumps(tools[name].input_schema["properties"]), name      # the model can't answer it
    can = NS(client_capabilities=NS(elicitation=True))
    q = server.look_question(can)
    assert isinstance(q, Elicit) and "material" in q.message and "plain words" in q.message
    assert server.look_question(NS(client_capabilities=None)) is None
    monkeypatch.setattr(highland, "sims_settings", lambda: dict(settings=dict(keep_local=True)))
    assert server.look_question(can) is None
    server.looks_up(lambda: 0)(lookup=NS(action="cancel", data=None))
    assert knowledge.choice() is None
    server.looks_up(lambda: 0)(lookup=NS(action="accept", data=None))      # how the SDK says that nobody was asked
    assert knowledge.choice() is None
    server.looks_up(lambda: 0)(lookup=NS(action="accept", data=server.LookYes(look=True)))
    assert knowledge.choice() is True and server.look_question(can) is None
    server.looks_up(lambda: 0)(lookup=NS(action="accept", data=None))
    assert knowledge.choice() is True                       # a later call asks nothing and keeps the yes
    server.looks_up(lambda: 0)(lookup=NS(action="decline", data=None))
    assert knowledge.choice() is False


def test_asking_leaves_the_tools_answers_as_they_were():
    """A signature the SDK can't read gives a tool a second, wrapped answer, and its picture is lost."""
    import asyncio
    from scotty import server
    tools = {t.name: t for t in asyncio.run(server.mcp.list_tools())}
    for name in ("check_design", "run_model", "sweep_model", "compute_frame"):
        assert tools[name].output_schema is None and "lookup" not in tools[name].input_schema["properties"], name
