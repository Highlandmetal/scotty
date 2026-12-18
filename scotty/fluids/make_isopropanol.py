"""Writes isopropanol.json, the liquid's properties for cooling.py (CoolProp has no isopropanol). Run once, by hand:
    uv run --no-project --python 3.12 --with thermo==0.6.1 python scotty/fluids/make_isopropanol.py
Source: thermo 0.6.1 (Caleb Bell, MIT), its default correlations for 2-propanol (CAS 67-63-0). Liquid only, up to 0.95 of
the critical temperature: past there the correlations lose the pressure, and nothing here is trusted."""
import json
from pathlib import Path

import numpy as np
from thermo import Chemical

c = Chemical("isopropanol")
TOP = round(0.95 * c.Tc, 1)
T = np.round(np.linspace(c.Tm + 2, TOP, 100), 3).tolist()
P = [1, 2, 5, 10, 20, 30, 40, 50, 60, 80, 100, 130, 160, 200, 250]                     # bar
rho, mu, k, cp, psat = [], [], [], [], []
for t in T:
    rows = [Chemical("isopropanol", T=t, P=p * 1e5) for p in P]
    rho.append([round(r.rhol, 3) for r in rows]); mu.append([float(f"{r.mul:.5g}") for r in rows]); k.append([round(r.kl, 5) for r in rows])
    cp.append(round(rows[0].Cpl, 2)); psat.append(float(f"{rows[0].Psat:.6g}"))
h = np.concatenate([[0.0], np.cumsum(np.diff(T) * (np.array(cp[1:]) + cp[:-1]) / 2)])
h -= np.interp(298.15, T, h)                                                             # J/kg, 0 for the liquid at 25 C
out = dict(fluid="isopropanol (2-propanol)", source="thermo 0.6.1 (MIT), default correlations; liquid only", T_K=T, P_bar=P,
           rho_kg_m3=rho, mu_Pa_s=mu, k_W_mK=k, cp_J_kgK=cp, h_J_kg=np.round(h, 1).tolist(), psat_Pa=psat,
           T_crit_K=c.Tc, p_crit_Pa=c.Pc, rho_crit_kg_m3=round(c.MW / c.Vc / 1000, 2), T_top_K=TOP)
(Path(__file__).parent / "isopropanol.json").write_text(json.dumps(out, separators=(",", ":")))
print("T", T[0], "to", TOP, "K;", len(T), "x", len(P))
