#!/usr/bin/env python3
"""ORW-1517: derive the by-birth-decade given-name table (src/engine/data/world/birth-country-names-by-decade.json) from OFFICIAL open statistics.

The ORW-1437 table (birth-country-names.json) holds popular names of RECENT births (about 2010 to 2022). A houseguest in their 40s born abroad was dealt a name popular
decades after their own birth. This script adds, for the places whose statistics office publishes the data under a licence that allows redistribution, the popular names of
each BIRTH DECADE. A place or decade it does not cover keeps the ORW-1437 recent list (or the SSA name, for the places that list also lacks).

Inputs (fetched once by hand with the requests documented below, not by the build; pass the directory):
  ssb_data.json   Statistics Norway, table 10467 "Born persons, by girls' or boys' name, contents and year", the `Personer` series for 1950 to 2025,
                  https://data.ssb.no/api/v0/en/table/10467 (POST, json-stat2). Licence: CC BY 4.0 (https://www.ssb.no/en/diverse/lisens). Attribution required.
  is_M.json, is_F.json
                  Statistics Iceland (Hagstofa), tables MAN11105 / MAN11115 "Ranks of male / female names by age group, 1st January 2023",
                  https://px.hagstofa.is/pxen/api/v1/en/Ibuar/Faeddirdanir/Nofn/ (POST, json). Licence: see NOTICE (attribution).
  scb_data.json   Statistics Sweden, table BE0001T05AR "Newborns, the 10 and 100 most common first names normally used, by year" (1998 to 2022), number of bearers,
                  https://api.scb.se/OV0104/v1/doris/en/ssd/BE/BE0001/BE0001D/BE0001T05AR (POST, json-stat2). Licence: CC0 (no attribution required).
  cso_VSA10.json, cso_VSA11.json
                  Central Statistics Office Ireland, PxStat tables VSA10 / VSA11 "Boys / Girls Names Registered in Ireland" (1998 to 2019),
                  https://ws.cso.ie/public/api.restful/PxStat.Data.Cube_API.ReadDataset/VSA10/JSON-stat/2.0/en. Licence: CC BY 4.0. Attribution required.

How to fetch each input (the same recipe for the PxWeb offices, Norway, Sweden and Iceland): POST to the table URL above a JSON body that selects EVERY value of EVERY dimension and asks for
json-stat2, for example {"query": [{"code": "<dimension code>", "selection": {"filter": "all", "values": ["*"]}}, ...one entry per dimension of the table...], "response": {"format": "json-stat2"}};
a GET of the same URL lists the dimension codes. Ireland's CSO cubes are plain GETs of the URLs above. Save each response under the file name listed. Iceland's two files are not the raw
response: they are reduced to {"names": {<name key>: <name>}, "ages": {<age-group key>: <age-group label>}, "data": [{"key": [<name key>, <age-group key>], "values": [<rank>]}, ...]}, which is
what `iceland()` reads (a rank of ".." or empty is skipped). Check a rebuild by running this script with --out to a scratch path and diffing it against the committed table: the two must match.

For each place and decade it keeps the 40 most common names per sex, ranked by births in that decade (Sweden and Ireland: births in the years the office publishes; a decade with
fewer than 3 published years is dropped), letters only, written in title case. A person's decade is read from their age (NAMES_REFERENCE_YEAR minus age).
Standard library only.
"""
import argparse, json, os, re, sys

TOP = 40
NAME_RE = re.compile(r"^[A-Za-zÀ-ÖØ-öø-ÿ']+$")


def title(s):
    return s[:1].upper() + s[1:].lower()


def ok(n):
    return bool(NAME_RE.match(n)) and len(n) >= 2


def jsonstat_cube(d):
    """Yield (labels-per-dimension tuple, value) of a json-stat2 cube."""
    ids = d["id"]
    cats = [list(d["dimension"][i]["category"]["index"]) for i in ids]
    lab = [d["dimension"][i]["category"].get("label", {}) for i in ids]
    vals = d["value"]
    n = 1
    sizes = [len(c) for c in cats]
    for i, v in enumerate(vals):
        if v is None:
            continue
        rem, pos = i, []
        for s in reversed(sizes):
            pos.append(rem % s)
            rem //= s
        pos.reverse()
        yield [cats[k][p] for k, p in enumerate(pos)], [lab[k].get(cats[k][p], cats[k][p]) for k, p in enumerate(pos)], v


def top_by_births(births_by_name_year, decade_of):
    """births_by_name_year: {(sex, name): {year: births}}. Returns {decade: {sex: [names]}}, ranked by births in the decade."""
    per = {}
    years = {}
    for (sex, name), by_year in births_by_name_year.items():
        for y, n in by_year.items():
            d = decade_of(y)
            per.setdefault((d, sex), {}).setdefault(name, 0)
            per[(d, sex)][name] += n
            years.setdefault(d, set()).add(y)
    out = {}
    for (d, sex), names in per.items():
        if len(years[d]) < 3:
            continue
        ranked = [n for n, _ in sorted(names.items(), key=lambda kv: (-kv[1], kv[0])) if ok(n)][:TOP]
        out.setdefault(str(d), {})[sex] = ranked
    return {d: v for d, v in out.items() if v.get("F") and v.get("M")}


def norway(path):
    d = json.load(open(path, encoding="utf-8"))
    rows = {}
    for codes, _labels, v in jsonstat_cube(d):
        code, _content, year = codes
        sex = {"1": "F", "2": "M"}.get(code[:1])
        if sex is None:
            continue
        rows.setdefault((sex, title(code[1:])), {})[int(year)] = v
    return top_by_births(rows, lambda y: y // 10 * 10)


def sweden(path):
    d = json.load(open(path, encoding="utf-8"))
    rows = {}
    for codes, _labels, v in jsonstat_cube(d):
        code, _content, year = codes
        if code.startswith("10") or code.startswith("20"):
            continue  # the top-10 lists repeat names the top-100 lists carry
        sex = {"1": "M", "2": "F"}.get(code[:1])  # SCB: 1 = boys, 2 = girls
        if sex is None:
            continue
        rows.setdefault((sex, title(code[1:])), {})[int(year)] = v
    return top_by_births(rows, lambda y: y // 10 * 10)


def ireland(path_m, path_f):
    rows = {}
    for sex, path in (("M", path_m), ("F", path_f)):
        d = json.load(open(path, encoding="utf-8"))
        name_dim = d["id"][0]
        for codes, labels, v in jsonstat_cube(d):
            if codes[2] not in ("VSA10C02", "VSA11C02"):  # C02 = registered births (C01 is the rank)
                continue
            rows.setdefault((sex, title(str(labels[0]))), {})[int(codes[1])] = v
    return top_by_births(rows, lambda y: y // 10 * 10)


def iceland(path_m, path_f, reference_year=2023):
    out = {}
    for sex, path in (("M", path_m), ("F", path_f)):
        d = json.load(open(path, encoding="utf-8"))
        name_of, group_of = d["names"], d["ages"]
        best = {}
        for row in d["data"]:
            n_key, g_key = row["key"]
            try:
                rank = int(row["values"][0])
            except (ValueError, TypeError):
                continue
            lo, hi = (int(x) for x in re.match(r"(\d+)-(\d+)", group_of[g_key]).groups()) if re.match(r"\d+-\d+", group_of[g_key]) else (None, None)
            if lo is None:
                continue
            mid_birth = reference_year - (lo + hi) // 2
            decade = mid_birth // 10 * 10
            name = title(name_of[n_key])
            if not ok(name):
                continue
            cur = best.setdefault(decade, {})
            cur[name] = min(cur.get(name, 10**9), rank)
        for decade, names in best.items():
            ranked = [n for n, _ in sorted(names.items(), key=lambda kv: (kv[1], kv[0]))][:TOP]
            out.setdefault(str(decade), {})[sex] = ranked
    return {d: v for d, v in out.items() if v.get("F") and v.get("M")}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--out", default="src/engine/data/world/birth-country-names-by-decade.json")
    a = ap.parse_args()
    p = lambda f: os.path.join(a.dir, f)
    places = {
        "Norway": norway(p("ssb_data.json")),
        "Sweden": sweden(p("scb_data.json")),
        "Ireland": ireland(p("cso_VSA10.json"), p("cso_VSA11.json")),
        "Iceland": iceland(p("is_M.json"), p("is_F.json")),
    }
    doc = {
        "_source": "Statistics Norway table 10467 (CC BY 4.0); Statistics Sweden BE0001T05AR (CC0); Central Statistics Office Ireland VSA10/VSA11 (CC BY 4.0); Statistics Iceland MAN11105/MAN11115. Built by scripts/orw1517-build-birth-decade-names.py. Attribution lines are in NOTICE.",
        "_about": "ORW-1517: the most common given names by BIRTH DECADE and sex for the birth places whose statistics office publishes it. A person's decade is NAMES_REFERENCE_YEAR minus their age, and the nearest published decade is used. A place or decade not here keeps the recent-births list (birth-country-names.json), or the SSA name where that lacks the place too.",
        "places": {k: dict(sorted(v.items())) for k, v in places.items() if v},
    }
    json.dump(doc, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1, sort_keys=False)
    for k, v in doc["places"].items():
        print(k, {d: (len(x["F"]), len(x["M"])) for d, x in v.items()})


if __name__ == "__main__":
    sys.exit(main())
