"""The spoken names of airlines: the name a traveller says aloud ("Lufthansa", not "LUFTHANSA"), kept by hand,
and the list of airlines that still need one (docs/will-it-fly-plan.md, Question 5, answered 2026-11-17: every
airline some flight is grouped under, and every airline with 100 or more counted flights).

This module only holds and lists the names, and makes the fallback a partner line takes when no name is kept: the
airport's own name, title-cased (docs/nightly-site.md, "A missing spoken name"). A page that says one passes it
through `views.d()`.

    PYTHONPATH=src python -m timeline.names --model data/model-<date>
"""
import argparse
import sys
from pathlib import Path

from . import blend, counting
from .load import load

FLOOR = 100  # counted flights that make an airline needed even when no flight is grouped under it

# The name a traveller says aloud, by airline code: approved by the owner at the hand check, 2026-11-17 (LH, LO and LY
# are the approved lines' own). Three keep the airport's own name, title-cased: One Click (4L), Sky Up Nistru (4V) and
# Transaero (UN), which the drafter could not identify. The Royal Australian Air Force is "RAAF" (ASY), which reads in
# every sentence without "the".
SPOKEN_NAMES: dict[str, str] = {
    "3E": "Electra Airways", "3F": "FlyOne Armenia", "4L": "One Click",
    "4V": "Sky Up Nistru",
    "5F": "FlyOne", "6H": "Israir", "A3": "Aegean", "A4": "Azimuth", "AF": "Air France", "AM": "Aeromexico",
    "AR": "Aerolineas Argentinas", "ASY": "RAAF",
    "AZ": "ITA Airways", "B2": "Belavia", "BA": "British Airways", "BT": "airBaltic", "BZ": "Bluebird Airways",
    "C6": "Centrum Air", "CY": "Cyprus Airways", "DE": "Condor", "DL": "Delta", "E2": "Air Haifa",
    "EAF": "Electra Airways", "ENT": "Enter Air", "ET": "Ethiopian Airlines", "EW": "Eurowings", "EY": "Etihad",
    "FB": "Bulgaria Air", "GQ": "Sky Express", "H4": "HiSky Europe", "H7": "HiSky", "HH": "Qanot Sharq",
    "HM": "Air Seychelles", "HY": "Uzbekistan Airways", "I2": "Iberia Express", "IB": "Iberia", "IZ": "Arkia",
    "J2": "Azerbaijan Airlines", "KL": "KLM", "LH": "Lufthansa", "LO": "LOT", "LX": "Swiss", "LY": "El Al",
    "NO": "Neos", "OS": "Austrian Airlines", "QS": "Smartwings", "RO": "TAROM", "SK": "SAS",
    "SN": "Brussels Airlines", "TO": "Transavia", "TP": "TAP Air Portugal", "U8": "TUS Airways", "UA": "United",
    "UN": "Transaero",
    "UX": "Air Europa", "VS": "Virgin Atlantic", "W4": "Wizz Air Malta", "W6": "Wizz Air", "W9": "Wizz Air UK",
    "WZ": "Red Wings",
    # approved by the owner, 2026-12-10 (docs/nightly-site.md, "A missing spoken name")
    "AC": "Air Canada", "AI": "Air India", "FZ": "flydubai", "JU": "Air Serbia",
    "KLJ": "KlasJet", "QF": "Qantas", "TG": "Thai Airways", "VN": "Vietnam Airlines",
    # approved by the owner, 2026-12-16; the first airline the nightly publish emailed about ("KENIA AIRWAYS")
    "KQ": "Kenya Airways",
    # approved by the owner, 2026-12-18; the nightly publish's second email ("AMERICAN AIRLINES", "VUELING AIRLINES
    # S.A."), each at 101 counted flights
    "AA": "American Airlines", "VY": "Vueling",
    # approved by the owner, 2026-12-22, before any email about them ("CHINA EASTERN AIRLINES Co. Ltd", "EMIRATES"): 95
    # and 90 counted flights on that night's model
    "EK": "Emirates", "MU": "China Eastern",
}


def spoken(code: str) -> str | None:
    """The name a traveller says for airline `code`, or None when none is kept."""
    return SPOKEN_NAMES.get(code)


def fallback(published: str) -> str:
    """The name a partner line says for an airline with no kept name (docs/nightly-site.md, "A missing spoken name"):
    the airport's `published` name with runs of spaces closed up and each word given one capital ("KENIA  AIRWAYS"
    reads "Kenia Airways")."""
    return " ".join(word[:1].upper() + word[1:].lower() for word in published.split())


def needed(records: blend.Records, table: list[dict], flights_: list[counting.Flight]) -> list[tuple[str, str, int, str]]:
    """Each airline that needs a spoken name, sorted by code: (code, published name, counted flights, why). Why is
    "100 or more flights", "a grouping airline" (C8: some flight is grouped under it) or both. The count is the
    flights with a known result (C2: not "unknown"), closed or not, credited to every airline with a number on them,
    whoever the flight is grouped under. It is not the "so far" figure on the pages (C10's labels, the grouping
    airline only)."""
    by_id = {r["flight_id"]: r for r in table}
    counted = dict.fromkeys(records.published, 0)
    for f in flights_:
        if f.result != "unknown":
            for code in {by_id[fid]["airline"] for fid in f.numbers}:
                counted[code] += 1
    out = []
    for code in sorted(counted):
        reasons = ([f"{FLOOR} or more flights"] if counted[code] >= FLOOR else []) + \
                  (["a grouping airline"] if code in records.airlines else [])
        if reasons:
            out.append((code, records.published[code], counted[code], " and ".join(reasons)))
    return out


def waiting(records: blend.Records, table: list[dict], flights_: list[counting.Flight]) -> list[tuple[str, str, int, str]]:
    """The airlines waiting for a spoken name: the rows of `needed()` whose code has no kept name, in its order
    (docs/nightly-site.md, "A missing spoken name")."""
    return [row for row in needed(records, table, flights_) if spoken(row[0]) is None]


def main(argv: list[str] | None = None) -> int:
    """Print the airlines that need a spoken name, each with the one kept or "missing". Exit 1 when one is missing,
    2 with no model."""
    parser = argparse.ArgumentParser(prog="python -m timeline.names", description="The airlines that need a "
                                     "spoken name, and the names kept for them.")
    parser.add_argument("--model", type=Path, required=True, help="the model folder (data/model-<date>)")
    args = parser.parse_args(argv)
    if not (args.model / "flights.parquet").exists():
        print(f"no model under {args.model}; run model.build first", file=sys.stderr)
        return 2
    table, obs, snaps = load(args.model)
    missing = 0
    print("code  published name  flights with a known result, closed or not, counted for every airline with a number "
          "on the flight (not the figure on the pages)  why  spoken name")
    for code, published, flights_n, why in needed(blend.records(table, obs, snaps), table,
                                                  counting.flights(table, counting.last_sighting(snaps))):
        name = spoken(code)
        missing += name is None
        print(f"{code}  {published}  {flights_n:,} {'flight' if flights_n == 1 else 'flights'}  {why}  {name or 'missing'}")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
