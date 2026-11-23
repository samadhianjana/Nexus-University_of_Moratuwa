"""Loaders for the public datasets. Raw files go in project/data/raw/ and are not committed.

- BTS On-Time Performance: https://www.transtats.bts.gov/DatabaseInfo.asp?QO_VQ=EFI&Yv0x=D
- BTS Origin and Destination Survey (DB1B/DB1C): https://www.bts.gov/topics/airlines-and-airports/origin-and-destination-survey-data
- OurAirports: https://ourairports.com/data/
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from ..config import RAW_DATA_DIR
from ..models import Flight


def _hhmm_to_minutes(v) -> int:
    v = int(v) % 2400
    return (v // 100) * 60 + v % 100


def load_bts_ontime(path: Path | None = None, hub: str = "ORD", window_hours: int = 12) -> list[Flight]:
    """Load one operating day of BTS On-Time Performance for a hub.

    TODO: filter to flights within `window_hours` either side of the disruption,
    and attach capacity from an aircraft-type lookup (synthetic if unavailable).
    """
    path = path or RAW_DATA_DIR / "bts_ontime.csv"
    if not path.exists():
        raise FileNotFoundError(f"BTS file not found at {path}. Download it into {RAW_DATA_DIR}.")
    df = pd.read_csv(path, low_memory=False)
    df = df[(df["Origin"] == hub) | (df["Dest"] == hub)]
    flights = []
    for _, r in df.iterrows():
        flights.append(
            Flight(
                flight_id=f"{r['Reporting_Airline']}{r['Flight_Number_Reporting_Airline']}",
                carrier=str(r["Reporting_Airline"]),
                origin=str(r["Origin"]),
                dest=str(r["Dest"]),
                dep=_hhmm_to_minutes(r["CRSDepTime"]),
                arr=_hhmm_to_minutes(r["CRSArrTime"]),
                capacity=180,  # TODO: replace with synthetic per-aircraft capacity
                booked=0,
                cancelled=bool(r.get("Cancelled", 0)),
            )
        )
    return flights


def load_od_distributions(path: Path | None = None) -> dict:
    """Learn distributions (nonstop vs connecting share, city pairs, fares) from DB1B/DB1C.

    TODO: implement. Only aggregate distributions are used; no individual records.
    """
    raise NotImplementedError


def load_airports(path: Path | None = None) -> pd.DataFrame:
    path = path or RAW_DATA_DIR / "airports.csv"
    if not path.exists():
        raise FileNotFoundError(f"OurAirports file not found at {path}.")
    return pd.read_csv(path, usecols=["ident", "iata_code", "name", "latitude_deg", "longitude_deg", "iso_country"])
