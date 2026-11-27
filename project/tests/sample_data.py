"""Tiny files in the real BTS formats, with consistent local times, for the data tests."""

from __future__ import annotations

import csv
import zipfile
from pathlib import Path

# local-time offset from Chicago, in minutes, and distance from ORD
TZ = {"ORD": 0, "DEN": -60, "LAS": -120, "SFO": -120, "EWR": 60}
MILES = {("ORD", "SFO"): 1846, ("ORD", "DEN"): 888, ("DEN", "SFO"): 967, ("ORD", "LAS"): 1514, ("LAS", "SFO"): 414,
         ("ORD", "EWR"): 719, ("EWR", "SFO"): 2565}  # fmt: skip
ELAPSED = {("ORD", "SFO"): 270, ("ORD", "DEN"): 150, ("DEN", "SFO"): 150, ("ORD", "LAS"): 240, ("LAS", "SFO"): 95,
           ("ORD", "EWR"): 120, ("EWR", "SFO"): 360}  # fmt: skip
HEADER = ["Year", "FlightDate", "Reporting_Airline", "Flight_Number_Reporting_Airline", "Origin", "Dest", "CRSDepTime",
          "CRSArrTime", "CRSElapsedTime", "Distance", "Cancelled", "Diverted", ""]  # fmt: skip


def _hhmm(minutes: int) -> str:
    minutes %= 1440
    return f"{minutes // 60:02d}{minutes % 60:02d}"


def _row(date, carrier, num, o, d, dep_local, cancelled=0.0, diverted=0.0):
    elapsed = ELAPSED[(o, d)]
    arr_local = dep_local + elapsed + TZ[d] - TZ[o]
    return [date[:4], date, carrier, str(num), o, d, _hhmm(dep_local), _hhmm(arr_local), f"{elapsed}.00",
            f"{MILES[(o, d)]}.00", f"{cancelled:.2f}", f"{diverted:.2f}", ""]  # fmt: skip


def bts_rows(date: str = "2024-01-16") -> list[list]:
    rows = []
    n = 100
    for carrier in ("UA", "AA"):  # nonstops, three of them in the morning
        for dep in (6 * 60, 8 * 60, 9 * 60, 12 * 60, 15 * 60, 19 * 60):
            n += 1
            rows.append(_row(date, carrier, n, "ORD", "SFO", dep))
    for carrier in ("UA", "AA"):  # one-stops through the sensible hubs, and through a far-away one
        for hub in ("DEN", "LAS", "EWR"):
            for dep in (8 * 60, 13 * 60):
                n += 1
                rows.append(_row(date, carrier, n, "ORD", hub, dep))
                n += 1
                rows.append(_row(date, carrier, n, hub, "SFO", dep + ELAPSED[("ORD", hub)] + 70 + TZ[hub] - TZ["ORD"] * 0))
    rows.append(_row(date, "UA", 900, "ORD", "SFO", 10 * 60, cancelled=1.0))  # cancelled: must be dropped
    rows.append(_row(date, "UA", 901, "ORD", "SFO", 11 * 60, diverted=1.0))  # diverted: must be dropped
    rows.append(_row(date, "WN", 902, "ORD", "SFO", 7 * 60))  # a third carrier, only one flight
    rows.append(_row("2024-01-17", "UA", 103, "ORD", "SFO", 8 * 60))  # another day
    return rows


def write_bts_csv(path: Path, date: str = "2024-01-16") -> Path:
    with path.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(HEADER)
        w.writerows(bts_rows(date))
    return path


def write_bts_zip(path: Path) -> Path:
    csv_path = path.with_suffix(".csv")
    write_bts_csv(csv_path)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("readme.html", "<html></html>")  # the real zips also hold a readme
        z.write(csv_path, "On_Time_Sample.csv")
    return path


DB1B_HEADER = ["Origin", "Dest", "MktCoupons", "Passengers", "MktFare", "BulkFare", "RPCarrier"]


def db1b_rows() -> list[list]:
    rows = []
    for i in range(40):  # UA: mostly singles and pairs, fares 200-399
        rows.append(["ORD", "SFO", 1 if i % 4 else 2, 1 if i % 3 else 2, 200 + 5 * i, 0.0, "UA"])
    for i in range(10):  # AA
        rows.append(["ORD", "SFO", 1, 1 + i % 4, 300 + 10 * i, 0.0, "AA"])
    rows.append(["ORD", "SFO", 1, 1, 5.0, 0.0, "UA"])  # junk fare
    rows.append(["ORD", "SFO", 1, 1, 150.0, 1.0, "UA"])  # bulk fare
    rows.append(["ORD", "SFO", 1, 40, 250.0, 0.0, "UA"])  # a bulk record, not a party
    rows.append(["LAX", "JFK", 1, 1, 400.0, 0.0, "DL"])  # another market
    return rows


def write_db1b_csv(path: Path) -> Path:
    with path.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(DB1B_HEADER)
        w.writerows(db1b_rows())
    return path
