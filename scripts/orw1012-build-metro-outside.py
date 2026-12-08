#!/usr/bin/env python3
"""ORW-1012: derive the metro "outside X" table (src/engine/data/world/metro-outside.json) from two public-domain US Census files.

Inputs (fetched once by hand, not by the build; pass the paths):
  --places  Population Estimates, cities and towns, vintage 2023 (the same file places.json is built from):
            https://www2.census.gov/programs-surveys/popest/datasets/2020-2023/cities/totals/sub-est2023.csv
  --metros  OMB July 2023 delineation of core based statistical areas (list 1):
            https://www2.census.gov/programs-surveys/metro-micro/geographies/reference-files/2023/delineation-files/list1_2023.xlsx
Public domain. Standard library only.

One row per Metropolitan Statistical Area (micropolitan areas are not metros; Puerto Rico is left out, as places.json leaves it
out). The row's weight is the metro's residents who live in NO incorporated place: the file's own "Balance of <county>" rows,
summed over the metro's counties, so no incorporated town is counted twice. The anchor is the first city of the metro's title;
its population (for the job-market size class) is that incorporated place's estimate.
"""
import argparse, csv, json, re, sys, zipfile
import xml.etree.ElementTree as ET
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

# The places builder's state codes and place-name cleaning, loaded by path so it also works under `python3 -I`.
_spec = spec_from_file_location("orw508", Path(__file__).resolve().with_name("orw508-build-world-tables.py"))
_orw508 = module_from_spec(_spec); _spec.loader.exec_module(_orw508)
STATES, place_name = _orw508.STATES, _orw508.place_name

NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
# What people call the anchor, where the Census place name is a government's name.
SPOKEN = {"Nashville-Davidson": "Nashville", "Lexington-Fayette": "Lexington", "Athens-Clarke County": "Athens", "Augusta-Richmond County": "Augusta",
          "Macon-Bibb County": "Macon", "Boise City": "Boise", "Louisville/Jefferson County": "Louisville", "Barnstable Town": "Barnstable", "Amherst Town": "Amherst"}
# Anchors that are not incorporated places (towns of a New England state, census-designated places): the anchor's own population is not
# in the places file, so its size class is stated here (rounded estimates, used only for the job-market size class).
UNINCORPORATED_ANCHORS = {("Kahului", "HI"): ("Kahului", 28000), ("Urban Honolulu", "HI"): ("Honolulu", 343000),
                          ("Lexington Park", "MD"): ("Lexington Park", 13000), ("Homosassa Springs", "FL"): ("Homosassa Springs", 15000)}
# Where the title's first city is not the one people name the area by (name, state, that city's 2023 estimate).
KNOWN_AS = {("Kiryas Joel", "NY"): ("Poughkeepsie", 31772), ("North Port", "FL"): ("Sarasota", 57602), ("Deltona", "FL"): ("Daytona Beach", 82485)}


def sheet(path):
    z = zipfile.ZipFile(path)
    ss = ["".join(t.text or "" for t in si.iter(NS + "t")) for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall(NS + "si")]
    head = None
    for r in ET.fromstring(z.read("xl/worksheets/sheet1.xml")).iter(NS + "row"):
        row = {}
        for c in r.findall(NS + "c"):
            v = c.find(NS + "v")
            if v is not None:
                row[re.match(r"[A-Z]+", c.get("r")).group(0)] = ss[int(v.text)] if c.get("t") == "s" else v.text
        if head is None:
            if row.get("A") == "CBSA Code":
                head = {k: v for k, v in row.items()}
            continue
        yield {head[k]: v for k, v in row.items() if k in head}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--places", required=True)
    ap.add_argument("--metros", required=True)
    ap.add_argument("--out", default="src/engine/data/world/metro-outside.json")
    ap.add_argument("--min-pop", type=int, default=1000)
    a = ap.parse_args()

    balance, whole, in_county = {}, {}, {}
    with open(a.places, newline="", encoding="latin-1") as f:
        for r in csv.DictReader(f):
            if r["STATE"] not in STATES:
                continue
            pop = int(r["POPESTIMATE2023"] or 0)
            county = (r["STATE"], r["COUNTY"])
            if r["SUMLEV"] == "157":
                if r["PLACE"] == "99990":
                    balance[county] = pop
                else:
                    in_county.setdefault(county, []).append((r["STATE"], r["PLACE"]))
            elif r["SUMLEV"] == "162":
                whole[(r["STATE"], r["PLACE"])] = (r["NAME"] if r["NAME"] == "Carson City" else place_name(r["NAME"]), pop)

    metros = {}
    for r in sheet(a.metros):
        if r.get("Metropolitan/Micropolitan Statistical Area") != "Metropolitan Statistical Area" or r.get("FIPS State Code") not in STATES:
            continue
        metros.setdefault((r["CBSA Code"], r["CBSA Title"]), []).append((r["FIPS State Code"], r["FIPS County Code"]))

    rows = {}
    for (_, title), counties in metros.items():
        head, states = title.rsplit(", ", 1)
        state = states.split("-")[0]
        outside = sum(balance.get(c, 0) for c in counties)
        found = []
        for c in counties:
            for key in in_county.get(c, []):
                name, pop = whole.get(key, ("", 0))
                name = re.sub(r" (urban county|unified government)$", "", name)
                if name and STATES[key[0]] == state and (head == name or head.startswith(name + "-") or head.startswith(name + "/")):
                    found.append((len(name), pop, name))
        if found:
            _, anchor_pop, name = max(found)
            name = SPOKEN.get(name, name)
        else:
            first = re.split(r"--|-|/", head)[0]
            hit = UNINCORPORATED_ANCHORS.get((first, state))
            if not hit:
                sys.exit(f"no anchor city for metro: {title}")
            name, anchor_pop = hit
        name, anchor_pop = KNOWN_AS.get((name, state), (name, anchor_pop))
        if outside < a.min_pop:
            continue
        town = f"outside {name}, {state}"
        if town in rows:
            sys.exit(f"two metros share an anchor: {town}")
        rows[town] = [town, state, outside, anchor_pop]

    out = sorted(rows.values(), key=lambda x: (-x[2], x[0]))
    doc = {
        "source": "US Census Bureau Population Estimates, vintage 2023 (residents of each county outside any incorporated place), summed by the OMB July 2023 Metropolitan Statistical Areas. Public domain. Built by scripts/orw1012-build-metro-outside.py.",
        "columns": ["hometown", "state", "residentsOutsideIncorporatedPlaces", "anchorCityPopulation"],
        "rows": out,
    }
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(doc, f, separators=(",", ":"), ensure_ascii=False)
        f.write("\n")
    print(f"{len(metros)} metros; {len(out)} rows; {sum(r[2] for r in out):,} residents", file=sys.stderr)


if __name__ == "__main__":
    main()
