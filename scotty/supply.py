"""Screen every maker in a design against the official sanctions and export lists (from the Scout's supply screen).

Lists, downloaded fresh and cached: the US Consolidated Screening List (Treasury SDN and CMIC, Commerce Entity List,
MEU, Unverified, Denied Persons and more), Canada's autonomous sanctions list (SEMA), the EU's financial sanctions file
and the UK sanctions list. Not covered (no machine-readable file; check by hand): the US DoD 1260H list, the FCC
Covered List, the UFLPA Entity List. Rerun before every order: the lists change.

A hit is a name match, not a finding: read the listed party's name, address and program before acting on it. A
listed parent or group company can stand behind an unlisted maker, so give each part's `maker_group` too.

Run: python -m scotty.supply design.json [--refresh]
"""
from __future__ import annotations

import csv
import json
import re
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

csv.field_size_limit(10 ** 9)

LISTS = {
    "us_csl": "https://data.trade.gov/downloadable_consolidated_screening_list/v1/consolidated.csv",
    "canada": "https://www.international.gc.ca/world-monde/assets/office_docs/international_relations-relations_internationales/sanctions/sema-lmes.xml",
    "eu": "https://webgate.ec.europa.eu/fsd/fsf/public/files/csvFullSanctionsList_1_1/content?token=dG9rZW4tMjAxNw",
    "uk": "https://sanctionslist.fcdo.gov.uk/docs/UK-Sanctions-List.csv",
}
KNOWN = ("DJI", "US Entity List")      # a party known to be listed: if it isn't found, a list's format changed
CACHE = Path.home() / ".cache" / "scotty" / "lists"   # the user's own folder: a shared temp folder could be planted
MAX_AGE_DAYS = 7                                       # lists change weekly; older ones are fetched again


def fetch(cache=CACHE, refresh=False):
    import truststore                                  # the system's certificates: Canada's site sends no intermediate
    truststore.inject_into_ssl()
    cache.mkdir(parents=True, exist_ok=True, mode=0o700)
    paths = {}
    for k, url in LISTS.items():
        p = cache / k
        old = p.exists() and time.time() - p.stat().st_mtime > MAX_AGE_DAYS * 86400
        if refresh or old or not p.exists() or p.stat().st_size < 100_000:
            req = urllib.request.Request(url, headers={"User-Agent": "scotty-list-screen"})
            with urllib.request.urlopen(req, timeout=180) as r:
                p.write_bytes(r.read())
        paths[k] = p
    return paths


def entries(paths):
    """Yield (list, program, listed name, date, text to search, not a company?) for every listed party. Only names are
    searched: a street named after someone is not a match."""
    with open(paths["us_csl"], encoding="utf-8") as f:
        for r in csv.DictReader(f):
            yield ("US " + r["source"].split(" - ")[0], r["programs"], r["name"], r["start_date"], r["name"] + " | " + r["alt_names"],
                   r["type"] in ("Individual", "Vessel", "Aircraft"))        # shortcut: the Entity List and DPL leave type blank
    for rec in ET.parse(paths["canada"]).getroot().iter("record"):
        d = {c.tag: (c.text or "") for c in rec}
        nm = d.get("EntityOrShip-EntiteOuNavire") or " ".join(filter(None, (d.get("GivenName-Prenom"), d.get("LastName-NomDeFamille"))))
        yield ("Canada SEMA", d.get("Country-Pays", ""), nm, d.get("DateOfListing-DateDinscription", ""), " | ".join(d.values()),
               not d.get("EntityOrShip-EntiteOuNavire"))
    with open(paths["eu"], encoding="utf-8-sig") as f:
        r = csv.reader(f, delimiter=";")
        h = next(r)
        i_nm, i_dt, i_rm, i_prog, i_ty = (h.index(c) for c in ("NameAlias_WholeName", "Entity_DesignationDate", "Entity_Remark",
                                                                "Entity_Regulation_Programme", "Entity_SubjectType_ClassificationCode"))
        for row in r:
            if len(row) > max(i_rm, i_ty):
                yield "EU", row[i_prog], row[i_nm], row[i_dt], row[i_nm] + " | " + row[i_rm], row[i_ty] == "person"
    with open(paths["uk"], encoding="utf-8-sig") as f:
        next(f)                                        # "Report Date: ..."
        for r in csv.DictReader(f):
            nm = " ".join(filter(None, (r.get(f"Name {i}", "") for i in range(1, 7))))
            yield ("UK", r.get("Regime Name", ""), nm, r.get("Date Designated", ""), nm + " | " + r.get("Other Information", ""),
                   r.get("Designation Type") in ("Individual", "Ship"))


def makers(d):
    """{maker: (the parts it makes, its names to look for)} from the bought parts: the maker and its group's names."""
    out = {}
    for p in d.get("parts", []):
        if p.get("kind") == "bought" and p.get("maker"):
            uses, names = out.setdefault(p["maker"], ([], {p["maker"]}))
            uses.append(p["id"])
            names.update(p.get("maker_group", []))
    return out


def screen(d, rows):
    """{maker: [(list, program, listed name, date, matched)]} for every maker in the design, over the listed rows."""
    pats = {mk: re.compile("|".join(rf"(?<!\w){re.escape(n)}(?!\w)" for n in sorted(names)), re.I)
            for mk, (_, names) in makers(d).items()}
    hits = {mk: set() for mk in pats}
    for lst, prog, nm, dt, txt, person in rows:
        if person:                                     # makers are companies: a listed Maxim or a ship is not a maker
            continue
        for mk, rx in pats.items():
            m = rx.search(txt)
            if m:
                hits[mk].add((lst, prog, nm, dt, m.group(0)))
    return {mk: sorted(h) for mk, h in hits.items()}


def screen_design(path, refresh=False):
    d = json.loads(Path(path).read_bytes())
    rows = list(entries(fetch(refresh=refresh)))
    known = [r for r in rows if re.search(rf"\b{KNOWN[0]}\b", r[4]) and r[0].startswith(KNOWN[1])]
    if not known:
        raise RuntimeError(f"{KNOWN[0]} is not on the {KNOWN[1]} as read: a list's format changed, check the parser")
    hits = screen(d, rows)
    uses = makers(d)
    return dict(listed={mk: dict(parts=uses[mk][0], matches=[dict(zip(("list", "program", "name", "listed", "matched"), h))
                                                              for h in hs[:25]])
                        for mk, hs in hits.items() if hs},
                clean=sorted(mk for mk, hs in hits.items() if not hs),
                lists_age_days={k: round((time.time() - Path(p).stat().st_mtime) / 86400, 1) for k, p in fetch().items()},
                not_covered="the US DoD 1260H list, the FCC Covered List, the UFLPA Entity List: check by hand; "
                            "and who owns each maker (give parts a maker_group)")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        print(__doc__)
        return 2
    print(json.dumps(screen_design(argv[0], "--refresh" in argv), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
