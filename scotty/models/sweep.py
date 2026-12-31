"""A model over a grid of specs, with no language model in the loop: every variant is sized and checked in worker
processes on this computer (or on one of Highland's computers, through remote.py: the same code there), the best few
are built, and the table is ranked by a number the caller names.

Two passes, because the geometry is the slow part (the propeller: about 3 s to size and check, 12 s more to build):
  1  every variant through models.size(): the spec validated, sized and checked, nothing built
  2  the best passing variants through models.build(), each in its own folder with a run_model record
A number only the build gives (the propeller's mass_g) is empty for a variant that was not built; ranking by one builds
every passing variant. docs/models.md has the how-to.

Optional, off by default so a call with no extra arguments is the same grid as before:
  strategy="grid" | "bo" | "auto"   grid is the Cartesian product (capped at 200). bo guesses each untried variant's
                                    number and its chance to pass (Gaussian processes on what was tried, here and in this
                                    computer's earlier sweeps of the model: memory.py), and tries the most promising, a
                                    batch at a time. auto uses the grid when the product is at most 200, else bo.
  multifidelity=True / stages=2     size() first (refuse before any build), then a coarse voxel/mesh when the model
                                    has one, then full resolution on the top `promote` fraction (0.2 unless set).
                                    A model with no resolution field falls back to a single full-resolution stage.
"""
from __future__ import annotations

import csv
import importlib
import itertools
import math
import os
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

from . import build, declaration, memory, names, size, validate

CAP = 200                 # variants in one sweep
SHOWN = 160               # characters of a finding in the returned rows (the CSV has it whole)
FRONT = 30                # Pareto rows returned (the CSV marks them all)
LATE = "not run: the sweep's time limit passed first"
N_GP = 20                 # variants spread over the space before the guesses choose
BATCH = 8                 # variants chosen at once, so the cores work side by side; the same on every computer
MOST = 300                # observations one guess learns from: its time grows with their cube
DRAWS = 1600              # untried variants weighed for each batch
CLOSE = 0.2 + 1e-9        # of each size's range
CLIMBS = 4                # rounds of steps from the most promising of them, in a space with more than that
TRIES = 5000              # the most variants in one search
PROMOTE = 0.2             # share of coarse survivors promoted to full resolution
COARSE = 2.0              # coarse voxel / mesh is this times the fine value
RES_NAMES = ("voxel_mm", "mesh_mm", "resolution_mm")
STRATEGIES = ("grid", "bo", "auto")
ACQUIRE = ("ei", "ucb")
ENUM = 100_000            # materialise a Cartesian product up to this many points; above, sample


def values(v):
    """A varied field's values from a list or {min, max, steps}, or None when it is neither."""
    if isinstance(v, list) and v:
        return list(v)
    if isinstance(v, dict) and set(v) == {"min", "max", "steps"} and type(v["steps"]) is int and v["steps"] >= 2 \
            and all(type(v[k]) in (int, float) for k in ("min", "max")):
        return [round(v["min"] + (v["max"] - v["min"]) * i / (v["steps"] - 1), 6) for i in range(v["steps"])]
    return None


def grid(decl: dict, spec: dict | None, vary) -> tuple[list[dict], str | None]:
    """Every combination of the varied values, each value checked against the model's ranges, or what is wrong."""
    if not isinstance(vary, dict) or not vary:
        return [], 'vary is needed: {field: [values]} or {field: {"min": , "max": , "steps": }}'
    _, bad = validate(decl, spec)
    if bad:
        return [], bad
    lists = {name: values(v) for name, v in vary.items()}
    if name := next((k for k, v in lists.items() if v is None), None):
        return [], f"vary.{name} is a list of values, or min, max and steps (2 or more)"
    n = math.prod(len(v) for v in lists.values())
    if n > CAP:
        return [], f"{' x '.join(str(len(v)) for v in lists.values())} = {n} variants is over the limit of {CAP} in " \
                   f"one sweep: vary fewer fields, give fewer values, or say how many to try (tries)"
    for name, vs in lists.items():
        for i, v in enumerate(vs):
            clean, bad = validate(decl, {**(spec or {}), name: v})
            if bad:
                return [], f"vary.{name}: {bad}"
            vs[i] = clean[name]
    return [dict(zip(lists, c)) for c in itertools.product(*lists.values())], None


def axes_of(decl: dict, spec: dict | None, vary) -> tuple[dict[str, list], str | None]:
    """The validated values of each varied field, without building the Cartesian product."""
    if not isinstance(vary, dict) or not vary:
        return {}, 'vary is needed: {field: [values]} or {field: {"min": , "max": , "steps": }}'
    _, bad = validate(decl, spec)
    if bad:
        return {}, bad
    lists = {name: values(v) for name, v in vary.items()}
    if name := next((k for k, v in lists.items() if v is None), None):
        return {}, f"vary.{name} is a list of values, or min, max and steps (2 or more)"
    for name, vs in lists.items():
        for i, v in enumerate(vs):
            clean, bad = validate(decl, {**(spec or {}), name: v})
            if bad:
                return {}, f"vary.{name}: {bad}"
            vs[i] = clean[name]
    return lists, None


def goals(decl: dict, objective) -> list[tuple[str, int]] | None:
    """[(number, 1 to minimise or -1 to maximise)] from "min power_w" or two such, or None."""
    obj = [objective] if isinstance(objective, str) else objective
    if not isinstance(obj, list) or not 1 <= len(obj) <= 2:
        return None
    out = []
    for o in obj:
        way, _, name = o.strip().partition(" ") if isinstance(o, str) else ("", "", "")
        if way not in ("min", "max") or name.strip() not in decl["numbers"]:
            return None
        out.append((name.strip(), 1 if way == "min" else -1))
    return out


def sized(model: str, spec: dict, out_dir: str, deadline: float) -> dict:
    """One variant in a worker process: sized and checked, or why not. It never raises: a broken variant is a row."""
    if time.time() > deadline:
        return {"error": LATE}
    try:
        return size(model, spec, out_dir)
    except Exception as e:
        return {"error": f"{type(e).__name__}: {e}"}


def built(s: dict, folder: str, deadline: float) -> dict | None:
    """One sized variant's geometry in a worker process (None: past the time limit), with when it started."""
    if time.time() > deadline:
        return None
    t0 = time.time()
    try:
        return dict(t0=t0, out=build(s, folder))
    except Exception as e:
        return dict(t0=t0, out={"error": f"{type(e).__name__}: {e}"})


def answer(f):
    return {"error": f"the worker process stopped: {e!r}"} if (e := f.exception()) else f.result()


def resolution_field(decl: dict) -> tuple[str, dict] | tuple[None, None]:
    """The spec field that sets voxel or mesh size, or (None, None) when the model has none."""
    fields = {f["name"]: f for f in decl.get("spec", [])}
    for name in RES_NAMES:
        if name in fields:
            return name, fields[name]
    return None, None


def coarse_spec(decl: dict, spec: dict, sized_res: dict | None, factor: float = COARSE) -> dict | None:
    """The same spec at a coarser voxel/mesh, or None when the model has no resolution field or is already coarsest."""
    name, field = resolution_field(decl)
    if not name:
        return None
    current = None
    if sized_res and isinstance(sized_res.get("params"), dict):
        current = sized_res["params"].get(name)
    if current is None and spec:
        current = spec.get(name)
    if current is None:
        current = field.get("default")
    if current is None or field.get("max") is None:
        return None
    coarse = min(float(field["max"]), float(current) * factor)
    if field.get("min") is not None:
        coarse = max(float(field["min"]), coarse)
    if coarse <= float(current) + 1e-12:
        return None
    out = dict(spec)
    out[name] = coarse
    return out


def promote_rows(rows: list[dict], name: str, sign: int, fraction: float = PROMOTE) -> list[dict]:
    """The top `fraction` of passing rows by the objective (at least one when any passed)."""
    ok = [r for r in rows if r.get("result") == "pass" and r.get(name) is not None]
    if not ok:
        return []
    ok = sorted(ok, key=lambda r: (sign * r[name], r.get("n", 0)))
    k = max(1, int(math.ceil(len(ok) * fraction)))
    return ok[:k]


def _phi(z):
    """Standard normal pdf and cdf, NumPy only (no SciPy required)."""
    z = np.asarray(z, dtype=float)
    pdf = np.exp(-0.5 * z * z) / math.sqrt(2 * math.pi)
    cdf = 0.5 * (1.0 + np.vectorize(math.erf)(z / math.sqrt(2.0)))
    return pdf, cdf


def scales(rows: list[dict], names_) -> dict:
    """How each field becomes numbers: 0 to 1 (by its logarithm when it spans over three times), or one column a word."""
    out = {}
    for k in names_:
        vs = [r[k] for r in rows]
        if all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in vs):
            lo, hi = min(vs), max(vs)
            log = lo > 0 and hi / lo > 3
            out[k] = (math.log(lo), math.log(hi), True) if log else (lo, hi, False)
        else:
            out[k] = sorted(set(map(str, vs)))
    return out


def encode(rows: list[dict], how: dict) -> np.ndarray:
    cols = []
    for k, h in how.items():
        if isinstance(h, list):
            cols += [[0.7 * (str(r[k]) == w) for r in rows] for w in h]
        else:
            lo, hi, log = h
            cols.append([((math.log(r[k]) if log else r[k]) - lo) / ((hi - lo) or 1) for r in rows])
    return np.array(cols, float).T


class gp_fit:
    """A Gaussian process (Matern 5/2, a length of its own for every column, so a field that hardly matters stops
    counting) fitted by maximum likelihood from a seeded search. Called with points, it gives their mean and std."""

    def __init__(self, X, y, rng=None, theta=None, steps: int = 40):
        self.X, y = np.asarray(X, float), np.asarray(y, float).reshape(-1)
        self.mean, self.std = float(y.mean()), float(y.std()) or 1.0
        self.y, n = (y - self.mean) / self.std, self.X.shape[1]
        if theta is None:
            rng, best = rng or np.random.default_rng(0), None
            first = [np.r_[np.full(n, math.log(v)), math.log(1e-4)] for v in (0.3, 0.8, 2.0)]
            for i in range(steps):
                t = first[i] if i < 3 else best[1] + rng.normal(0, 0.5, n + 1) * (rng.random(n + 1) < 0.5)
                t = np.r_[np.clip(t[:n], math.log(0.05), math.log(20)), np.clip(t[n], math.log(1e-6), math.log(0.3))]
                loss = self._loss(t)
                if best is None or loss < best[0]:
                    best = (loss, t)
            theta = best[1]
        self.theta = theta
        self._loss(theta, keep=True)

    @staticmethod
    def _near(A, B):
        d2 = (A * A).sum(1)[:, None] + (B * B).sum(1)[None] - 2 * A @ B.T
        d = np.sqrt(5 * np.maximum(d2, 0))
        return (1 + d + d * d / 3) * np.exp(-d)

    def _loss(self, t, keep=False):
        long = np.exp(t[:-1])
        K = self._near(self.X / long, self.X / long)
        K.flat[::len(K) + 1] += math.exp(t[-1]) + 1e-8
        try:
            L = np.linalg.cholesky(K)
        except np.linalg.LinAlgError:
            if keep:
                raise
            return math.inf
        z = np.linalg.solve(L, self.y)
        size = z @ z / len(z) + 1e-12
        if keep:
            self.long, self.L, self.a, self.size = long, L, np.linalg.solve(L.T, z), size
        return 0.5 * len(z) * math.log(size) + np.log(np.diag(L)).sum() + 0.02 * (t[:-1] ** 2).sum()

    def __call__(self, Q):
        K = self._near(self.X / self.long, np.atleast_2d(np.asarray(Q, float)) / self.long)
        v = np.linalg.solve(self.L, K)
        return K.T @ self.a * self.std + self.mean, np.sqrt(np.maximum(1 - (v * v).sum(0), 1e-9) * self.size) * self.std


def expected_improvement(mu, std, best: float, xi: float = 0.0):
    """EI for minimisation. mu, std, best are already in the minimised sign."""
    mu, std = np.asarray(mu, dtype=float), np.maximum(np.asarray(std, dtype=float), 1e-12)
    z = (best - mu - xi) / std
    pdf, cdf = _phi(z)
    return (best - mu - xi) * cdf + std * pdf


def ucb_score(mu, std, kappa: float = 2.0):
    """Upper confidence bound for minimisation: lower is better, so score = -(mu - kappa std)."""
    mu, std = np.asarray(mu, dtype=float), np.asarray(std, dtype=float)
    return -(mu - kappa * std)


def combo_key(combo: dict, axes: dict[str, list]) -> tuple:
    return tuple(combo[k] for k in axes)


def lhs_combos(axes: dict[str, list], n: int, rng: np.random.Generator) -> list[dict]:
    """n unique space-filling candidates on the discrete axes (Latin hypercube, snapped to listed values)."""
    names_ = list(axes)
    space = math.prod(len(axes[k]) for k in names_)
    n = max(0, min(n, space))
    if n == 0:
        return []
    if space <= n:
        return [dict(zip(names_, c)) for c in itertools.product(*(axes[k] for k in names_))]
    cuts = [np.linspace(0, 1, n + 1) for _ in names_]
    u = np.column_stack([rng.uniform(cuts[j][:-1], cuts[j][1:]) for j in range(len(names_))])
    for j in range(len(names_)):
        rng.shuffle(u[:, j])
    out, seen = [], set()
    for row in u:
        combo = {}
        for j, name in enumerate(names_):
            vs = axes[name]
            idx = min(len(vs) - 1, int(row[j] * len(vs)))
            combo[name] = vs[idx]
        key = combo_key(combo, axes)
        if key not in seen:
            seen.add(key)
            out.append(combo)
    # fill if snapping collided
    guard = 0
    while len(out) < n and guard < n * 20:
        guard += 1
        combo = {name: axes[name][int(rng.integers(0, len(axes[name])))] for name in names_}
        key = combo_key(combo, axes)
        if key not in seen:
            seen.add(key)
            out.append(combo)
    return out


def step_from(combo: dict, axes: dict[str, list], rng: np.random.Generator) -> dict:
    """The combo with one or a few fields moved a step or several along their lists."""
    names_ = [k for k in axes if len(axes[k]) > 1]
    out = dict(combo)
    for k in [k for k in names_ if rng.random() < 0.35] or [names_[int(rng.integers(len(names_)))]]:
        vs = axes[k]
        step = max(1, round(abs(rng.normal(0, 0.12 * len(vs)))))
        out[k] = vs[int(np.clip(vs.index(combo[k]) + step * rng.choice((-1, 1)), 0, len(vs) - 1))]
    return out


def untried(axes, seen, good, rng) -> list[dict]:
    """Variants not tried yet: all of a small space, else some from anywhere and more from around the best so far."""
    if math.prod(len(v) for v in axes.values()) <= DRAWS:
        every = (dict(zip(axes, c)) for c in itertools.product(*axes.values()))
        return [c for c in every if combo_key(c, axes) not in seen]
    keys, out = set(seen), []
    for i in range(DRAWS):
        c = step_from(good[int(rng.integers(len(good)))], axes, rng) if good and i % 4 else \
            {k: v[int(rng.integers(len(v)))] for k, v in axes.items()}
        if (key := combo_key(c, axes)) not in keys:
            keys.add(key)
            out.append(c)
    return out


def propose(axes, seen, observations, rng, acquisition="ei", k=1, job=None, past=()) -> list[dict]:
    """The k untried variants worth trying next: the expected gain on the best so far, times the chance to pass.
    job: the fields held fixed; past: observations of the model's earlier sweeps, whose combo is the whole spec, so what
    another job taught counts here as far as the jobs are alike. An observation may hold slack: how far inside each of
    the limits it came out (below 0: outside), None where nothing came out. A near miss then teaches more than a fail.
    In a space too big to weigh whole, the most promising of the variants drawn are climbed from: where sizes must change
    together to stay inside a limit, a draw alone hardly ever lands on the best. Where slack is known, every other pick
    stays close to the best so far: a limit with cliffs in it (a hole that grazes an edge) else keeps the rest gambling."""
    tried = sorted((o for o in observations if o["y"] is not None and not o["refused"]), key=lambda o: o["y"])
    draw = untried(axes, seen, [o["combo"] for o in tried[:8]], rng)
    if not draw:
        return []

    def some(rows, n):                                   # the best half of them as they are, the rest at random
        if len(rows) <= n:
            return rows
        rows = sorted(rows, key=lambda o: (o["refused"] or o["y"] is None, o["y"] or 0))
        return rows[:n // 2] + [rows[i] for i in rng.choice(np.arange(n // 2, len(rows)), n - n // 2, replace=False)]

    own = some(observations, MOST)
    past = some(list(past), MOST - len(own))
    job = job or {}
    use, obs = [{**job, **o["combo"]} for o in own] + [o["combo"] for o in past], own + past
    ends = [{**job, **{a: v[min(i, len(v) - 1)] for a, v in axes.items()}} for i in range(max(map(len, axes.values())))]
    how = scales(use + ends, [*axes, *(f for f in job if len({str(r[f]) for r in use}) > 1)])
    X, Q = encode(use, how), encode([{**job, **c} for c in draw], how)
    passed = np.array([not o["refused"] for o in obs], float)
    near = [i for i, o in enumerate(obs) if o.get("slack")]
    yes, inside = [], []                                 # guesses of a yes (1) or no (0), and of the room to a limit
    if len(near) >= 4:                                   # each limit guessed by itself, in place of one yes or no
        came = np.array([o.get("slack") is not None for o in obs], float)
        if not came.all():
            yes.append(gp_fit(X, came, rng, steps=20))
        for j in range(len(obs[near[0]]["slack"])):
            inside.append(gp_fit(X[near], np.array([obs[i]["slack"][j] for i in near]), rng))
    elif passed.any() and not passed.all():
        yes.append(gp_fit(X, passed, rng, steps=20))

    def chances(Q):
        out = np.ones(len(Q))
        for g in yes:
            mu, std = g(Q)
            out = out * _phi((mu - 0.5) / np.maximum(std, 0.05))[1]
        for g in inside:
            mu, std = g(Q)
            out = out * _phi(mu / std)[1]
        return out

    chance = chances(Q)
    at = [i for i, o in enumerate(obs) if o["y"] is not None and (o.get("slack") or not o["refused"])]
    if len(at) < 4:
        return [draw[i] for i in np.argsort(-chance - 0.05 * rng.random(len(draw)))[:k]]
    y = np.array([obs[i]["y"] for i in at], float)
    if y.min() > 0:                                      # a mass spans decades over a space: its logarithm is smoother
        y = np.log(y)
    elif y.max() < 0:
        y = -np.log(-y)
    mine = [v for v, i in zip(y, at) if i < len(own) and not own[i]["refused"]]
    X, guess, out = X[at], None, []
    whole = math.prod(len(v) for v in axes.values()) <= DRAWS
    keys = {*seen, *(combo_key(c, axes) for c in draw)}
    home = encode([{**job, **tried[0]["combo"]}], how) if tried else None

    def worth(Q, chance):
        mu, std = guess(Q)
        best = min(mine) if mine else mu[int(np.argmax(chance))]
        gain = ucb_score(mu, std) - ucb_score(mu, std).min() if acquisition == "ucb" else expected_improvement(mu, std, best)
        if near and not mine:
            gain = np.ones(len(Q))                       # nothing passes yet: look for what does
        return mu, gain * chance + 1e-15 * chance

    for _ in range(min(k, len(draw))):                   # a pick counts as tried, at its guess, for the next pick
        guess = gp_fit(X, y, rng, guess and guess.theta)
        mu, gain = worth(Q, chance)
        for _ in range(0 if whole or not near else CLIMBS):   # on a yes or no alone it climbs into what fails
            new = []
            for i in np.argsort(-gain)[:10]:
                for c in (step_from(draw[i], axes, rng) for _ in range(20)):
                    if (key := combo_key(c, axes)) not in keys:
                        keys.add(key)
                        new.append(c)
            if not new:
                break
            q = encode([{**job, **c} for c in new], how)
            draw, Q, chance = draw + new, np.vstack([Q, q]), np.r_[chance, chances(q)]
            mu, gain = worth(Q, chance)
        gain[out] = -1
        i = int(np.argmax(gain))
        if near and mine and len(out) % 2:               # every other pick from close around the best so far
            close = np.where((np.abs(Q - home) <= CLOSE).all(1), gain, -1)
            i = int(np.argmax(close)) if close.max() > 0 else i
        out.append(i)
        X, y = np.vstack([X, Q[i]]), np.r_[y, mu[i]]
    return [draw[i] for i in out]


def search(axes: dict[str, list], evaluate, *, strategy: str = "bo", budget: int = CAP, seed: int = 0,
           acquisition: str = "ei", multifidelity: bool = False, promote: float = PROMOTE,
           sign: int = 1) -> dict:
    """Surrogate / multi-fidelity search over a discrete space.

    evaluate(combo, fidelity) -> dict with keys:
      refused (bool), y (float or None, already signed so smaller is better), result, and any payload.
    fidelity is "size", "coarse" or "full".
    Returns observations, evaluation counts, and the ordered combos that were tried.
    """
    rng = np.random.default_rng(seed)
    names_ = list(axes)
    space_n = math.prod(len(axes[k]) for k in names_)
    every = [dict(zip(names_, c)) for c in itertools.product(*(axes[k] for k in names_))] if space_n <= ENUM else None
    budget = max(1, min(int(budget), space_n))
    counts = dict(size=0, coarse=0, full=0, refused=0)
    observations, rows = [], []
    seen: set = set()

    def run_one(combo, fidelity):
        got = evaluate(combo, fidelity)
        counts[fidelity] = counts.get(fidelity, 0) + 1
        if got.get("refused"):
            counts["refused"] += 1
        return got

    def consider(combo):
        key = combo_key(combo, axes)
        if key in seen:
            return
        seen.add(key)
        sized_got = run_one(combo, "size")
        row = dict(combo=combo, sized=sized_got, coarse=None, full=None, fidelity="size",
                   refused=bool(sized_got.get("refused")), y=sized_got.get("y"),
                   result=sized_got.get("result", "error"))
        if row["refused"] or sized_got.get("result") != "pass":
            observations.append(dict(combo=combo, refused=True, y=None))
            rows.append(row)
            return
        if multifidelity:
            coarse_got = run_one(combo, "coarse")
            if coarse_got.get("fallback"):
                full_got = run_one(combo, "full")
                row.update(full=full_got, fidelity="full", y=full_got.get("y"),
                           result=full_got.get("result", row["result"]),
                           refused=bool(full_got.get("refused")))
            else:
                row.update(coarse=coarse_got, fidelity="coarse", y=coarse_got.get("y"),
                           result=coarse_got.get("result", row["result"]),
                           refused=bool(coarse_got.get("refused")))
        else:
            full_got = run_one(combo, "full")
            row.update(full=full_got, fidelity="full", y=full_got.get("y"),
                       result=full_got.get("result", row["result"]),
                       refused=bool(full_got.get("refused")))
        observations.append(dict(combo=combo, refused=row["refused"] or row["result"] != "pass",
                                 y=None if row["refused"] or row["y"] is None else row["y"]))
        rows.append(row)

    n_init = min(budget, space_n, max(N_GP, 2 * len(axes) + 2) if strategy == "bo" else budget)
    if strategy == "grid":
        todo = every if every is not None else lhs_combos(axes, budget, rng)
        todo = todo[:budget]
    else:
        todo = lhs_combos(axes, n_init, rng)
    for combo in todo:
        if len(seen) >= budget:
            break
        consider(combo)

    if strategy == "bo":
        while len(seen) < budget:
            nxt = propose(axes, seen, observations, rng, acquisition=acquisition)
            if not nxt:
                break
            consider(nxt[0])

    if multifidelity:
        coarse_ok = [r for r in rows if r["fidelity"] == "coarse" and r["result"] == "pass" and r["y"] is not None]
        if coarse_ok:
            ranked = sorted(coarse_ok, key=lambda r: (r["y"],))
            k = max(1, int(math.ceil(len(ranked) * promote)))
            for r in ranked[:k]:
                full_got = run_one(r["combo"], "full")
                r.update(full=full_got, fidelity="full", y=full_got.get("y"),
                         result=full_got.get("result", r["result"]),
                         refused=bool(full_got.get("refused")))
                for o in observations:
                    if combo_key(o["combo"], axes) == combo_key(r["combo"], axes):
                        o["refused"] = r["refused"] or r["result"] != "pass"
                        o["y"] = None if o["refused"] else r["y"]
                        break

    return dict(rows=rows, observations=observations, counts=counts, seen=len(seen), space=space_n)


def _strategy(strategy, n) -> tuple[str, str | None]:
    if strategy not in STRATEGIES:
        return "grid", f'strategy is "grid", "bo" or "auto": got {strategy!r}'
    if strategy == "auto":
        return ("grid" if n <= CAP else "bo"), None
    return strategy, None


def searching(tries, plan=False) -> dict:
    """sweep_model's tries as run()'s options (or plan()'s): 0 is the grid as ever."""
    if type(tries) is int and tries == 0:
        return {}
    return dict(strategy="auto") if plan else dict(strategy="auto", budget=tries)


def plan(model: str, spec: dict | None, vary, out_dir: str, objective, strategy: str = "grid"):
    """(the model's declaration, the goals, the grid), or an error: every check, before a variant runs here or the
    sweep is sent to Highland's computers."""
    if model not in names():
        return {"error": f"no model called {model!r}: the models are {', '.join(names())}"}
    if not out_dir or not isinstance(out_dir, str):
        return {"error": "out_dir is needed: the folder the sweep's table, the built variants and the records go in"}
    out = Path(out_dir).expanduser()
    if (out / "sweep.csv").exists():                     # its variant folders would mix with this sweep's
        return {"error": f"{out} already holds a sweep (sweep.csv): give this one its own folder"}
    decl = declaration(model)
    want = goals(decl, objective)
    if not want:
        return {"error": f'objective is "min <number>" or "max <number>", or a list of two for the Pareto set: '
                         f"{model}'s numbers are {', '.join(decl['numbers'])}"}
    if not isinstance(vary, dict) or not vary:
        return {"error": 'vary is needed: {field: [values]} or {field: {"min": , "max": , "steps": }}'}
    lists = {name: values(v) for name, v in vary.items()}
    if name := next((k for k, v in lists.items() if v is None), None):
        return {"error": f"vary.{name} is a list of values, or min, max and steps (2 or more)"}
    n = math.prod(len(v) for v in lists.values())
    use, bad = _strategy(strategy, n)
    if bad:
        return {"error": bad}
    if use == "grid":
        combos, bad = grid(decl, spec, vary)             # cap first, then each value, as the original grid did
        return {"error": bad} if bad else (decl, want, combos)
    axes, bad = axes_of(decl, spec, vary)
    if bad:
        return {"error": bad}
    # bo: do not cap the Cartesian product; combos stay empty and run() samples from the axes
    return decl, want, []


def _cells_from(record, shown, r):
    got = {}
    for k, path in shown.items():
        try:
            v = record.pick(r, path)
        except (KeyError, IndexError, TypeError, ValueError):
            v = None                                 # mass_g before the build
        got[k] = v if type(v) in (int, float) else None
    return got


def _row_from_size(n, c, r, shown, cells):
    if "error" in r:
        return dict(n=n, **c, **dict.fromkeys(shown), result="error", worst=r["error"], built="")
    w = r["findings"][:1]
    return dict(n=n, **c, **cells(r), result="pass" if r["passed"] else "fail",
                worst=f"{w[0]['level']}: {w[0]['msg']}" if w else "", built="")


def _ranked(rows, want):
    name, sign = want[0]
    return sorted(rows, key=lambda r: (("pass", "fail", "error").index(r["result"]), r[name] is None,
                                       sign * (r[name] or 0), r["n"]))


def _prebuild(model, decl, spec, combos, deadline):
    """Ask the learning store once per material/process/alloy, as main's sweep does, before any variant is sized."""
    if time.time() >= deadline:
        return
    from .. import knowledge
    clean, _ = validate(decl, spec)
    seen = set()
    for c in combos:
        merged = {**(clean or {}), **c}
        key = (merged.get("material"), merged.get("process"), merged.get("alloy"))
        if key in seen:
            continue
        seen.add(key)
        if time.time() >= deadline:
            break
        knowledge.prebuild(model, merged)


def _finish(model, spec, vary, out, decl, want, rows, todo, by_build, t0, time_limit_s, why, top, extra=None):
    from .. import record
    rows = _ranked(rows, want)
    front = []
    if len(want) == 2:
        (a, sa), (b, sb) = want
        ok = [r for r in rows if r["result"] == "pass" and r[a] is not None and r[b] is not None]
        front = [r for r in ok if not any(sa * q[a] <= sa * r[a] and sb * q[b] <= sb * r[b] and (q[a], q[b]) != (r[a], r[b])
                                          for q in ok)]
        for r in rows:
            r["pareto"] = "yes" if r in front else ""
    with open(out / "sweep.csv", "w", newline="") as f:
        keys = []
        for row in rows:
            for k in row:
                if k not in keys:
                    keys.append(k)
        w = csv.DictWriter(f, keys, restval="")
        w.writeheader()
        w.writerows(rows)

    def short(r):
        return {**r, "worst": r["worst"] if len(r["worst"]) <= SHOWN else r["worst"][:SHOWN] + "..."}

    count, top = Counter(r["result"] for r in rows), max(1, top)
    checked = _measured(model)                           # its built shape has checks of its own: a size alone proves nothing
    best = next((short(r) for r in rows if r["result"] == "pass" and (r["built"] or not checked)), None)
    done = [r["built"] for r in rows if r["built"]]
    notes = [f"built: {', '.join(done) or 'none'} (folders in out_dir, each as run_model writes it). Every other row is "
             f"sized and checked, not built: run_model with its values builds it"]
    if by_build:
        notes.append(f"{', '.join(by_build)} comes from the built solid, so every passing variant was to be built")
    if late := sum(r["worst"] == LATE for r in rows) + sum(not r["built"] for r in todo if r["result"] == "pass"):
        notes.append(f"the time limit of {time_limit_s:g} s passed with {late} variants not run or not built")
    if best and not best["built"]:
        notes.append("the best variant is not built")
    if checked and (sure := sum(r["result"] == "pass" and not r["built"] for r in rows)):
        notes.append(f"{sure} rows pass on their sizes only: this model checks the built shape too, and theirs was not built. "
                     f"best is only ever a built one")
    if not best and not (checked and count["pass"]):
        notes.append("no variant passed: worst says why for each")
    if len(rows) > top:
        notes.append(f"rows holds the best {top} of {len(rows)}: the rest are in the CSV")
    res = dict(model=model, variants=len(rows), passed=count["pass"], failed=count["fail"], errors=count["error"],
               objective=[f"{'min' if s > 0 else 'max'} {k}" for k, s in want], best=best,
               rows=[short(r) for r in rows[:top]], csv=str(out / "sweep.csv"), csv_sha256=record.sha(out / "sweep.csv"),
               out_dir=str(out), model_code=memory.code(model), cores=why, seconds=round(time.time() - t0, 1), notes=notes)
    if extra:
        res.update(extra)
        notes.extend(extra.get("notes_extra") or [])
        res["notes"] = notes
        res.pop("notes_extra", None)
    from .. import knowledge                     # asked once for the sweep, not once per variant
    worst = [r["worst"] for r in rows if r["result"] != "pass" and r["worst"]]
    res = knowledge.ground(res, model, spec) if not worst or best else \
        knowledge.ground(dict(res, findings=[dict(level="function", msg=w) for w in dict.fromkeys(worst)][:3]), model, spec)
    if len(want) == 2:
        res["pareto"] = [{k: r[k] for k in ("n", *vary, *dict(want))} for r in front[:FRONT]]
        if len(front) > FRONT:
            notes.append(f"pareto holds {FRONT} of {len(front)}: the CSV marks them all")
    return res


def _cores(n):
    from .. import cfd
    if os.environ.get("SCOTTY_CORES"):                   # as airflow reads it: Highland's computers set it to all of the
        cores = max(1, min(max(n, 1), int(os.environ["SCOTTY_CORES"])))   # machine's, which is this run's alone
        why = f"SCOTTY_CORES: {cores} worker processes"
    else:
        _, cores, why = cfd.place(dict(where="local", cores=min(max(n, 1), os.cpu_count() or 1)), "models")
    return cores, why


def _share(cores):
    os.environ["SCOTTY_CORES"] = str(cores)


def _measured(model):
    """Does the model check its built shape as well (a verify in its code)?"""
    return hasattr(importlib.import_module(f"{__package__}.{model}"), "verify")


def _built_row(row, res, cells, name):
    """What a variant's build does to its row: the built shape's numbers, and a fail when its own checks (a model's verify) found one."""
    if "error" in res:
        row.update(result="error", worst=f"not built: {res['error']}")
        return
    row.update(cells(res), built=name)
    if res.get("passed") is False:
        w = (res.get("findings") or [])[:1]
        row.update(result="fail", worst=f"{w[0]['level']}: {w[0]['msg']}" if w else "the built shape did not pass")


def _build_best(ex, model, got, ranked, need, out, deadline, cells, t0):
    """Builds the best of ranked until `need` built shapes pass or the time is up: one that fails its own checks is no pass, and
    the next best is built instead. Returns the rows it tried. got[n - 1] is row n's size() answer."""
    from .. import cad, record
    todo, recs = [], record.folder(dict(out_dir=str(out)))
    if ranked and need > 0 and time.time() <= deadline:
        try:                                             # made once, here: workers making it at the same moment (a first
            cad.python()                                 # sweep, every rented machine) would clear each other's
        except RuntimeError:
            pass                                         # each build says why
    while need > 0 and len(todo) < len(ranked):
        batch = ranked[len(todo):len(todo) + need]
        todo += batch
        futs = [ex.submit(built, got[r["n"] - 1], str(out / f"{model}-{r['n']:03d}"), deadline) for r in batch]
        for r, f in zip(batch, futs):
            b = answer(f)
            if b is None:
                continue
            name, res = f"{model}-{r['n']:03d}", b.get("out", b)
            try:                                         # here, one after another: a records folder is one chain
                record.write("run_model", dict(model=model, spec=got[r["n"] - 1]["spec"], out_dir=str(out / name)),
                             res, b.get("t0", t0), recs)
            except OSError:
                pass
            _built_row(r, res, cells, name)
            need -= r["result"] == "pass"
        if time.time() > deadline:
            break
    return todo


def _pool(n):
    """The sweep's workers, each told its own share of the cores: a model that starts workers itself (robot_motor's search,
    CalculiX's threads) would else start a whole computer's worth in every one of them."""
    cores, why = _cores(n)
    total = cores if cores < n else _cores(os.cpu_count() or 1)[0]
    return ProcessPoolExecutor(cores, initializer=_share, initargs=(max(1, total // cores),)), why


def _run_grid(model, spec, vary, out_dir, objective, n_build, top, time_limit_s):
    """The original two-pass Cartesian sweep. Default calls land here and match the previous answers."""
    from .. import cad, record
    t0 = time.time()
    p = plan(model, spec, vary, out_dir, objective)
    if isinstance(p, dict):
        return p
    (decl, want, combos), out, numbers = p, Path(out_dir).expanduser(), p[0]["numbers"]
    shown = {k: p for k, p in numbers.items() if k not in vary}          # a varied field keeps its column

    def cells(r):
        return _cells_from(record, shown, r)

    deadline, rows = t0 + time_limit_s, []
    _prebuild(model, decl, spec, combos, deadline)
    out.mkdir(parents=True, exist_ok=True)
    pool, why = _pool(len(combos))
    with pool as ex:
        got = [answer(f) for f in [ex.submit(sized, model, {**(spec or {}), **c}, str(out), deadline) for c in combos]]
        for n, (c, r) in enumerate(zip(combos, got), 1):
            rows.append(_row_from_size(n, c, r, shown, cells))
        passing = [r for r in _ranked(rows, want) if r["result"] == "pass"]
        by_build = [k for k, _ in want if passing and all(r[k] is None for r in passing)]   # only the solid gives it
        todo = _build_best(ex, model, got, passing, len(passing) if by_build else n_build, out, deadline, cells, t0)
    memory.keep(model, decl, spec, vary, [r for r in rows if r["built"] or r["result"] != "pass" or not _measured(model)])
    return _finish(model, spec, vary, out, decl, want, rows, todo, by_build, t0, time_limit_s, why, top)


def _needs_build(want, rows, shown_paths):
    passing = [r for r in rows if r["result"] == "pass"]
    return [k for k, _ in want if passing and all(r.get(k) is None for r in passing)]


def _run_opt(model, spec, vary, out_dir, objective, n_build, top, time_limit_s, *,
             strategy, multifidelity, promote, budget, acquisition, seed):
    """Stage-0 size(), optional coarse screening, optional Bayesian sampling. Used when the caller opts in."""
    from .. import cad, record
    t0 = time.time()
    p = plan(model, spec, vary, out_dir, objective, strategy=strategy)
    if isinstance(p, dict):
        return p
    decl, want, _ = p
    axes, bad = axes_of(decl, spec, vary)
    if bad:
        return {"error": bad}
    n_space = math.prod(len(v) for v in axes.values())
    use, bad = _strategy(strategy, n_space)
    if bad:
        return {"error": bad}
    if use == "grid" and n_space > CAP:
        _, err = grid(decl, spec, vary)
        return {"error": err}
    out, numbers = Path(out_dir).expanduser(), decl["numbers"]
    shown = {k: path for k, path in numbers.items() if k not in vary}
    name0, sign0 = want[0]
    res_name, _ = resolution_field(decl)
    notes_extra = []
    if multifidelity and not res_name:
        multifidelity = False
        notes_extra.append("multifidelity asked for, but this model has no voxel or mesh field: one full-resolution stage")
    budget = CAP if budget is None else int(budget)
    if acquisition not in ACQUIRE:
        return {"error": f'acquisition is "ei" or "ucb": got {acquisition!r}'}
    if not 0 < promote <= 1:
        return {"error": "promote is the fraction of coarse survivors sent to full resolution, over 0 and at most 1"}

    def cells(r):
        return _cells_from(record, shown, r)

    pool, why = _pool(min(n_space, budget if use == "bo" else n_space))
    deadline = t0 + time_limit_s
    out.mkdir(parents=True, exist_ok=True)
    counts = dict(size=0, coarse=0, full=0, refused=0)

    def y_of(row):
        v = row.get(name0)
        return None if v is None else sign0 * v

    with pool as ex:
        # materialise the candidate list
        if use == "grid":
            combos, err = grid(decl, spec, vary)
            if err:
                return {"error": err}
        else:
            combos = None

        rng = np.random.default_rng(seed)
        if use == "grid":
            todo = list(combos)
        else:
            n_init = min(budget, n_space, max(N_GP, 2 * len(axes) + 2))
            job, past = memory.recall(model, decl, spec, axes, name0, sign0)
            todo = lhs_combos(axes, n_init // 2 if past else n_init, rng)
        _prebuild(model, decl, spec, todo, deadline)

        rows, got_size, seen = [], {}, set()
        observations = []

        def add_sized(todo):
            """A batch sized side by side: its rows, each an observation too."""
            futs, new = [ex.submit(sized, model, {**(spec or {}), **c}, str(out), deadline) for c in todo], []
            for combo, f in zip(todo, futs):
                n, r = len(rows) + 1, answer(f)
                counts["size"] += 1
                if "error" in r or not r.get("passed"):
                    counts["refused"] += 1
                got_size[n] = r
                row = dict(_row_from_size(n, combo, r, shown, cells), fidelity="size")
                rows.append(row)
                seen.add(combo_key(combo, axes))
                refused = row["result"] != "pass"
                observations.append(dict(combo=combo, refused=refused, y=None if refused else y_of(row)))
                new.append((row, observations[-1]))
            return new

        def score(new):
            """Rows whose number only the solid gives, built now: the next guess needs it."""
            new = [(r, o) for r, o in new if r["result"] == "pass" and y_of(r) is None]
            if use != "bo" or not new or time.time() > deadline:
                return
            try:
                cad.python()
            except RuntimeError:
                pass
            futs = [ex.submit(built, got_size[r["n"]], str(out / f"{model}-{r['n']:03d}"), deadline) for r, _ in new]
            for (r, o), f in zip(new, futs):
                if (b := answer(f)) is None:
                    continue
                counts["full"] += 1
                _built_row(r, b.get("out", b), cells, f"{model}-{r['n']:03d}")
                r["fidelity"] = "full"
                o["refused"] = r["result"] != "pass"
                o["y"] = None if o["refused"] else y_of(r)

        score(add_sized(todo))
        while use == "bo" and len(seen) < min(budget, n_space) and time.time() <= deadline:
            k = min(max(BATCH, len(seen) // 20), min(budget, n_space) - len(seen))
            nxt = propose(axes, seen, observations, rng, acquisition=acquisition, k=k, job=job, past=past)
            if not nxt:
                break
            score(add_sized(nxt))

        passing = [r for r in _ranked(rows, want) if r["result"] == "pass"]
        by_build = _needs_build(want, rows, shown)

        # Stage-0 is already done: refused / failed rows are never built.
        # Multi-fidelity: coarse-build passing variants, promote the top fraction, full-build those.
        built_todo = []
        if multifidelity and passing:
            coarse_score = {}
            fallback = []
            jobs = []
            for r in passing:
                s = got_size[r["n"]]
                cspec = coarse_spec(decl, s["spec"], s)
                if cspec is None:
                    fallback.append(r)
                    continue
                jobs.append((r, s, cspec))
            coarse_sized = {}
            size_futs = []
            size_order = []
            for r, s, cspec in jobs:
                if time.time() > deadline:
                    fallback.append(r)
                    continue
                size_futs.append(ex.submit(sized, model, cspec, str(out), deadline))
                size_order.append(r)
            for r, f in zip(size_order, size_futs):
                cs = answer(f)
                counts["size"] += 1
                if "error" in cs or not cs.get("passed"):
                    coarse_sized[r["n"]] = None
                    fallback.append(r)                   # coarse refused: keep a full-resolution fallback
                else:
                    coarse_sized[r["n"]] = cs
            build_jobs = [(r, coarse_sized[r["n"]]) for r, _, _ in jobs if coarse_sized.get(r["n"])]
            if build_jobs and time.time() <= deadline:
                try:
                    cad.python()
                except RuntimeError:
                    pass
            futs = [ex.submit(built, cs, str(out / f"{model}-{r['n']:03d}-coarse"), deadline) for r, cs in build_jobs]
            for (r, _), f in zip(build_jobs, futs):
                b = answer(f)
                if b is None:
                    fallback.append(r)
                    continue
                counts["coarse"] += 1
                res = b.get("out", b)
                if "error" in res:
                    r.update(result="error", worst=f"not built: {res['error']}")
                    continue
                scored = dict(r)
                scored.update(cells(res))
                if res.get("passed") is False:
                    w = (res.get("findings") or [])[:1]
                    r.update(result="fail",
                             worst=f"{w[0]['level']}: {w[0]['msg']}" if w else "the coarse shape did not pass")
                    continue
                r["fidelity"] = "coarse"
                coarse_score[r["n"]] = dict(r, **{name0: scored.get(name0)})
            ranked_coarse = list(coarse_score.values())
            promoted = promote_rows(ranked_coarse, name0, sign0, promote) if ranked_coarse else []
            promoted_ns = {p["n"] for p in promoted}
            built_todo = [r for r in rows if r["n"] in promoted_ns]
            # no usable coarse score: fall back to the single-stage build policy
            if by_build:
                built_todo += [r for r in fallback if r["result"] == "pass" and r["n"] not in promoted_ns]
            elif n_build:
                need = [r for r in fallback if r["result"] == "pass" and r["n"] not in promoted_ns]
                built_todo += need[:max(0, n_build)]
        else:
            built_todo = passing if by_build else passing[:max(0, n_build)]

        built_todo = [r for r in built_todo if not r.get("built")]
        rest = [] if multifidelity or by_build else [r for r in passing[max(0, n_build):] if not r.get("built")]
        built_todo = _build_best(ex, model, [got_size[k] for k in sorted(got_size)], built_todo + rest, len(built_todo), out,
                                 deadline, cells, t0)
        for r in built_todo:
            if r["built"] or r["worst"].startswith("not built:"):
                counts["full"] += 1
                r["fidelity"] = "full"

    extra = dict(strategy=use, multifidelity=bool(multifidelity and res_name),
                 evaluations=counts, space=n_space, budget=budget if use == "bo" else len(rows),
                 notes_extra=notes_extra)
    if use == "bo":
        extra["notes_extra"] = notes_extra + [
            f"searched, not a full grid: {len(rows)} of {n_space} variants sized and checked, each batch picked by guesses "
            f"learned from the ones before"
            + (f" and from {len(past)} variants of earlier sweeps on this computer" if past else "")]
    if multifidelity and res_name:
        extra["notes_extra"] = extra.get("notes_extra", notes_extra) + [
            f"multi-fidelity: coarse {res_name} first, top {promote:g} promoted to full resolution "
            f"({counts['coarse']} coarse, {counts['full']} full)"]
    memory.keep(model, decl, spec, vary, [r for r in rows if r["built"] or r["result"] != "pass" or not _measured(model)])
    return _finish(model, spec, vary, out, decl, want, rows, built_todo, by_build, t0, time_limit_s, why, top, extra)


def run(model: str, spec: dict | None, vary, out_dir: str, objective, n_build: int = 3, top: int = 10,
        time_limit_s: float = 900, *, strategy: str = "grid", multifidelity: bool = False,
        stages: int | None = None, promote: float = PROMOTE, budget: int | None = None,
        acquisition: str = "ei", seed: int = 0) -> dict:
    if stages is not None:
        if type(stages) is not int or stages not in (1, 2):
            return {"error": "stages is 1 (single fidelity) or 2 (coarse then full)"}
        multifidelity = stages == 2
    if strategy == "grid" and not multifidelity:
        return _run_grid(model, spec, vary, out_dir, objective, n_build, top, time_limit_s)
    # auto with a small grid and no multifidelity is the same Cartesian sweep
    if strategy == "auto" and not multifidelity:
        if model in names():
            axes, bad = axes_of(declaration(model), spec, vary)
            if not bad:
                n = math.prod(len(v) for v in axes.values())
                if n <= CAP:
                    return _run_grid(model, spec, vary, out_dir, objective, n_build, top, time_limit_s)
        # fall through: plan() will report a bad model / vary
    if strategy not in STRATEGIES:
        return {"error": f'strategy is "grid", "bo" or "auto": got {strategy!r}'}
    if acquisition not in ACQUIRE:
        return {"error": f'acquisition is "ei" or "ucb": got {acquisition!r}'}
    if not 0 < promote <= 1:
        return {"error": "promote is the fraction of coarse survivors sent to full resolution, over 0 and at most 1"}
    if budget is not None and (type(budget) is not int or not 1 <= budget <= TRIES):
        return {"error": f"budget is the number of variants to try (sweep_model's tries), 1 to {TRIES}: got {budget!r}"}
    return _run_opt(model, spec, vary, out_dir, objective, n_build, top, time_limit_s,
                    strategy=strategy, multifidelity=multifidelity, promote=promote, budget=budget,
                    acquisition=acquisition, seed=seed)
