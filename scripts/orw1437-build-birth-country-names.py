#!/usr/bin/env python3
"""ORW-1437: derive the birth-country given-name table (src/engine/data/world/birth-country-names.json) from one CC0 file.

Input (fetched once by hand, not by the build; pass the path):
  --csv  common-forenames-by-country.csv from sigpwned/popular-names-by-country-dataset, release v1.2:
         https://github.com/sigpwned/popular-names-by-country-dataset/releases/tag/v1.2
         CC0-1.0. Compiled from Wikipedia's lists of most popular given names (week of 2023-07-08).

For every birth place the born-abroad table can deal (src/engine/data/world/born-abroad.json, `heritages.*.countries`), it records the
country's popular given names by sex (F, M), romanized, deduplicated, in the file's own rank order. A place the file does not cover is
listed in `uncovered`; a houseguest born there keeps the SSA name (worldNames.ts).

Caveat, recorded in the JSON (`_about`): these are the names of RECENT births (mostly 2010 to 2022), not names by birth decade. A
houseguest in their 20s or 30s born abroad is dealt a name popular among children born decades after them. It is still a name of the
right country and language, which the SSA US-birth table is not.

Places map to the file's ISO 3166-1 alpha-2 codes; England and Northern Ireland use the file's own GB regions, "United Kingdom" all GB
rows. Tone and accent marks are stripped from the file's own romanizations of non-Latin scripts (Romanization "O": pinyin, Korean, Greek),
the way the names are written in the US (Ruoxi, not Ruòxī); Latin-script names keep their accents (Sofía). Two-word given names (María José)
are left out, since the cast reads a name's first word as the given name; one typo in the file is corrected (FIXES). Standard library only.
"""
import argparse, csv, json, sys, unicodedata

PLACE_CODES = {
    "Afghanistan": "AF", "Australia": "AU", "Bangladesh": "BD", "Belize": "BZ", "Brazil": "BR", "Cabo Verde": "CV", "Cameroon": "CM",
    "Canada": "CA", "China": "CN", "Democratic Republic of the Congo": "CD", "Denmark": "DK", "Dominican Republic": "DO", "Egypt": "EG",
    "England": "GB", "Ethiopia": "ET", "Germany": "DE", "Ghana": "GH", "Greece": "GR", "Guatemala": "GT", "Guyana": "GY", "Haiti": "HT",
    "Hong Kong": "HK", "Iceland": "IS", "India": "IN", "Iran": "IR", "Iraq": "IQ", "Ireland": "IE", "Italy": "IT", "Jamaica": "JM",
    "Jordan": "JO", "Kenya": "KE", "Korea": "KR", "Lebanon": "LB", "Liberia": "LR", "Mexico": "MX", "Morocco": "MA", "Nepal": "NP",
    "Nigeria": "NG", "Northern Ireland": "GB", "Norway": "NO", "Pakistan": "PK", "Philippines": "PH", "Poland": "PL", "Puerto Rico": "PR",
    "Somalia": "SO", "South Africa": "ZA", "Sudan": "SD", "Sweden": "SE", "Syria": "SY", "Taiwan": "TW", "Trinidad and Tobago": "TT",
    "Turkey": "TR", "United Kingdom": "GB", "Vietnam": "VN", "Yemen": "YE",
}
GB_REGION = {"England": "England", "Northern Ireland": "Northern Ireland"}
FIXES = {"Leordo": "Leonardo"}  # a typo in the file's Mexico list


def plain(s):
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", required=True)
    ap.add_argument("--born-abroad", default="src/engine/data/world/born-abroad.json")
    ap.add_argument("--out", default="src/engine/data/world/birth-country-names.json")
    a = ap.parse_args()
    places = sorted({c["place"] for h in json.load(open(a.born_abroad))["heritages"].values() for c in h["countries"]})
    missing = [p for p in places if p not in PLACE_CODES]
    if missing:
        sys.exit(f"no country code for: {missing}")
    rows = list(csv.DictReader(open(a.csv, encoding="utf-8-sig")))
    out, uncovered = {}, []
    for p in places:
        code, region = PLACE_CODES[p], GB_REGION.get(p)
        sel = [r for r in rows if r["Country"] == code and (region is None or r["Region"] == region)]
        names = {"F": [], "M": []}
        for r in sel:
            sex = r["Gender"].strip().upper()
            n = (r["Romanized Name"] or r["Localized Name"]).strip()
            if r["Romanization"] == "O":
                n = plain(n)
            n = FIXES.get(n, n)
            if not n[:1].isupper():  # a fragment of a longer name in the file (thaniel, than): a real given name starts with a capital
                continue
            if " " in n:  # a two-word given name (María José): the cast reads a name's first word as the given name, so it is left out
                continue
            if sex in names and n and n not in names[sex]:
                names[sex].append(n)
        if names["F"] and names["M"]:
            out[p] = names
        else:
            uncovered.append(p)
    doc = {
        "_source": "sigpwned/popular-names-by-country-dataset v1.2, common-forenames-by-country.csv (CC0-1.0), compiled from Wikipedia's lists of most popular given names. Built by scripts/orw1437-build-birth-country-names.py.",
        "_about": "ORW-1437: popular given names by birth country and sex, for a houseguest born abroad who came to the US at 13 or older. These are names of RECENT births (mostly 2010-2022), not names by birth decade. A place in `uncovered` keeps the SSA name.",
        "countries": out,
        "uncovered": uncovered,
    }
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=1, ensure_ascii=False); f.write("\n")
    print(f"{len(out)} places covered, {len(uncovered)} uncovered: {uncovered}")


if __name__ == "__main__":
    main()
