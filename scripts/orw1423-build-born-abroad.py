#!/usr/bin/env python3
"""ORW-1423: derive the born-abroad table (src/engine/data/world/born-abroad.json) from one public-domain US government file.

Input (fetched once by hand, not by the build; pass the paths):
  --pums  US Census Bureau American Community Survey 2024 1-year Public Use Microdata Sample, person records, whole US:
          https://www2.census.gov/programs-surveys/acs/data/pums/2024/1-Year/csv_pus.zip  (psam_pusa.csv + psam_pusb.csv inside)
  --dict  its data dictionary, for the place-of-birth labels:
          https://www2.census.gov/programs-surveys/acs/tech_docs/pums/data_dict/PUMS_Data_Dictionary_2024.csv
Public domain. Every rate is a person-weighted (PWGTP) share over one survey, so every heritage row comes from the same
source. (The ACS S0201 group profiles were the first choice; their API now asks for a key, and the microdata also gives
the cast's own age bands, which S0201 does not.)

For each of the game's 20 heritages (src/engine/diversityConstants.ts) and each cast age band, it records:
  - abroad: the weighted share of adults born outside the 50 states and DC. Foreign-born for every heritage; for
    Puerto Rican also born on the island (US citizens by birth, a separate labelled case, `island`).
  - countries: where those people were born, the weighted shares of the birth places that hold at least MIN_COUNTRY of
    the heritage's born-abroad people (renormalised; the long tail is dropped and its mass reported as `droppedShare`).
  - arrival: the age at which they came to the US (AGEP - (2024 - YOEP)), as shares of four bands.
Which records count as which heritage is written into the JSON (`definitions`), in the order the rules are tried.
Only the standard library is used.
"""
import argparse, csv, io, json, sys, zipfile
from collections import defaultdict

SURVEY_YEAR = 2024
BANDS = [("20s", 21, 29), ("30s", 30, 39), ("40plus", 40, 64)]  # the cast's age bands (diversityConstants AGE_BANDS; the 40+ cast tops out in the 50s)
ARRIVAL = [("0-5", 0, 5), ("6-12", 6, 12), ("13-17", 13, 17), ("18+", 18, 200)]
MIN_COUNTRY = 0.02
PUERTO_RICO_POBP = "072"
AMERICAS = range(300, 400)  # PUMS POBP 300-399: the Americas outside the US

CARIBBEAN = {"300", "301", "302", "308", "310", "314", "322", "325", "329", "330", "335", "336", "359"}
MIDDLE_EASTERN = {"402", "406", "416", "417", "421", "425", "427", "429", "434", "435", "465", "483", "484", "495", "496", "499"}
EUROPEAN = {
    "Irish American": {"050"}, "Italian American": {"051"}, "Polish American": {"142"},
    "German American": {"032", "122", "194", "929"}, "Greek American": {"046"},
    "Scandinavian American": {"020", "049", "082", "089", "098"},
}
SOUTH_ASIAN = {"4015", "4016", "4018", "4019", "4021"}

DEFINITIONS = [
    "Hispanic origin (HISP) first: 02 Mexican American, 03 Puerto Rican, 05 Dominican American; any other Hispanic origin is none of the 20.",
    "Then, not Hispanic, detailed Asian race alone (RAC2P): 4000 Chinese American, 4008 Filipino American, 4003 Korean American, 4014 Vietnamese American, 4015/4016/4018/4019/4021 South Asian American (Asian Indian, Bangladeshi, Nepalese, Pakistani, Sri Lankan).",
    "Then first ancestry (ANC1P): 553 Nigerian American; the West Indian codes (" + ", ".join(sorted(CARIBBEAN)) + ") Caribbean American; the Middle Eastern and North African codes (" + ", ".join(sorted(MIDDLE_EASTERN)) + ") Middle Eastern American.",
    "Then race alone (RAC1P): 2 Black American; 3, 4 or 5 Native American; 9 (two or more races) multiracial.",
    "Native American born-abroad places are limited to the Americas (POBP 300-399; the codes outside them, chiefly India, read as a race-coding slip for 'Indian').",
    "A birth place the survey only names as a region ('Africa', 'Other Asia, Not Specified') is dropped; ', Not Specified' is trimmed from a named country.",
    "Then white alone (RAC1P 1) by first ancestry: " + "; ".join(f"{h} {', '.join(sorted(c))}" for h, c in EUROPEAN.items()) + ".",
]

def heritage(r):
    hisp = r["HISP"]
    if hisp != "01":
        return {"02": "Mexican American", "03": "Puerto Rican", "05": "Dominican American"}.get(hisp)
    rac2, anc, rac1 = r["RAC2P"], r["ANC1P"], r["RAC1P"]
    asian = {"4000": "Chinese American", "4008": "Filipino American", "4003": "Korean American", "4014": "Vietnamese American"}.get(rac2)
    if asian: return asian
    if rac2 in SOUTH_ASIAN: return "South Asian American"
    if anc == "553": return "Nigerian American"
    if anc in CARIBBEAN: return "Caribbean American"
    if anc in MIDDLE_EASTERN: return "Middle Eastern American"
    if rac1 == "2": return "Black American"
    if rac1 in ("3", "4", "5"): return "Native American"
    if rac1 == "9": return "multiracial"
    if rac1 == "1":
        for h, codes in EUROPEAN.items():
            if anc in codes: return h
    return None

def band_of(age):
    for b, lo, hi in BANDS:
        if lo <= age <= hi: return b
    return None

def arrival_of(age, yoep):
    a = max(0, age - (SURVEY_YEAR - yoep))
    for b, lo, hi in ARRIVAL:
        if lo <= a <= hi: return b
    return ARRIVAL[-1][0]

REGIONS = {"Africa", "Asia", "Europe", "Americas", "Oceania", "South America", "Central America", "Caribbean", "West Indies", "Eastern Africa", "Western Africa", "Northern Africa"}

def pobp_labels(path):
    out = {}
    for r in csv.reader(open(path, newline="", encoding="utf-8-sig")):
        if len(r) > 6 and r[0] == "VAL" and r[1] == "POBP": out[r[4]] = r[-1].strip().rstrip("/").strip()
    return out

def place_of(label):
    """The card's place name, or None when the survey only names a region."""
    name = label.replace(", Not Specified", "").strip()
    if name.startswith("Other ") or name in REGIONS or "Not Specified" in name: return None
    return name

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pums", required=True)
    ap.add_argument("--dict", required=True)
    ap.add_argument("--out", default="src/engine/data/world/born-abroad.json")
    a = ap.parse_args()
    labels = pobp_labels(a.dict)
    total = defaultdict(float)          # (heritage, band) -> weighted adults
    abroad = defaultdict(float)         # (heritage, band) -> weighted born abroad
    countries = defaultdict(lambda: defaultdict(float))  # heritage -> pobp -> weight (all bands)
    arrival = defaultdict(lambda: defaultdict(float))    # heritage -> arrival band -> weight
    records = defaultdict(int)          # (heritage, band) -> unweighted records
    us_total = defaultdict(float); us_abroad = defaultdict(float)
    with zipfile.ZipFile(a.pums) as z:
        for name in sorted(n for n in z.namelist() if n.endswith(".csv")):
            with z.open(name) as raw:
                for r in csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8", newline="")):
                    age = int(r["AGEP"]); b = band_of(age)
                    if b is None: continue
                    w = float(r["PWGTP"]); h = heritage(r)
                    foreign = r["NATIVITY"] == "2"
                    us_total[b] += w
                    if foreign: us_abroad[b] += w
                    if h is None: continue
                    island = h == "Puerto Rican" and r["POBP"] == PUERTO_RICO_POBP
                    total[(h, b)] += w; records[(h, b)] += 1
                    if h == "Native American" and foreign and int(r["POBP"]) not in AMERICAS: foreign = False
                    if foreign or island:
                        abroad[(h, b)] += w
                        countries[h][r["POBP"]] += w
                        if r["YOEP"].strip(): arrival[h][arrival_of(age, int(r["YOEP"]))] += w
    heritages = {}
    for h in sorted({k[0] for k in total}):
        rows = {}
        for b, _, _ in BANDS:
            t = total[(h, b)]
            rows[b] = {"abroad": round(abroad[(h, b)] / t, 4) if t else 0, "records": records[(h, b)]}
        cs = defaultdict(float)
        for k, v in countries[h].items():
            if place_of(labels.get(k, k)): cs[place_of(labels.get(k, k))] += v
        csum = sum(countries[h].values())
        kept = {k: v for k, v in cs.items() if csum and v / csum >= MIN_COUNTRY}
        ksum = sum(kept.values())
        asum = sum(arrival[h].values())
        heritages[h] = {
            "bands": rows,
            "countries": [{"place": k, "share": round(v / ksum, 4)} for k, v in sorted(kept.items(), key=lambda kv: -kv[1])],
            "droppedShare": round(1 - ksum / csum, 4) if csum else 0,
            "arrival": {b: round(arrival[h][b] / asum, 4) if asum else 0 for b, _, _ in ARRIVAL},
        }
        if h == "Puerto Rican": heritages[h]["island"] = True
    doc = {
        "_source": "US Census Bureau, American Community Survey 2024 1-year PUMS, person records (csv_pus.zip), weighted by PWGTP. Public domain. Built by scripts/orw1423-build-born-abroad.py.",
        "_about": "ORW-1423: the share of each heritage's adults born outside the 50 states and DC, by cast age band; where they were born; and the age they came. Puerto Rican counts birth on the island (US citizens by birth), labelled `island`.",
        "surveyYear": SURVEY_YEAR,
        "bands": {b: [lo, hi] for b, lo, hi in BANDS},
        "arrivalBands": {b: [lo, hi] for b, lo, hi in ARRIVAL},
        "minCountryShare": MIN_COUNTRY,
        "definitions": DEFINITIONS,
        "usAdults": {b: round(us_abroad[b] / us_total[b], 4) for b, _, _ in BANDS},
        "heritages": heritages,
    }
    with open(a.out, "w") as f:
        json.dump(doc, f, indent=1, ensure_ascii=False); f.write("\n")
    for h, v in heritages.items():
        print(h, {b: (x["abroad"], x["records"]) for b, x in v["bands"].items()}, [c["place"] for c in v["countries"][:4]], file=sys.stderr)
    print("US", doc["usAdults"], file=sys.stderr)

if __name__ == "__main__":
    main()
