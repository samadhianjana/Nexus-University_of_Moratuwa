"""Loaders for the public datasets. Raw files go in project/data/raw/ and are not committed.

- BTS On-Time Performance: https://www.transtats.bts.gov/DatabaseInfo.asp?QO_VQ=EFI&Yv0x=D
  (monthly zips: https://transtats.bts.gov/PREZIP/On_Time_Reporting_Carrier_On_Time_Performance_1987_present_YYYY_M.zip)
- BTS Origin and Destination Survey, DB1BMarket:
  https://transtats.bts.gov/PREZIP/Origin_and_Destination_Survey_DB1BMarket_YYYY_Q.zip
- OurAirports: https://ourairports.com/data/

The raw files are large (a month of On-Time data is 250 MB, a quarter of DB1B 1.7 GB), so each loader streams
the file once, keeps only what it needs, and caches that small slice in project/data/processed/. Both zip
files and plain CSV files are accepted.

Times: BTS gives every time in the local time of its airport. `timeline_offsets` works out each airport's
offset from the origin using the data itself (arrival minus departure minus scheduled elapsed time), so all
legs can be placed on one timeline.
"""

from __future__ import annotations

import json
import zipfile
from contextlib import contextmanager
from pathlib import Path

import pandas as pd

from ..config import PROCESSED_DATA_DIR, RAW_DATA_DIR
from ..models import Flight

BTS_COLUMNS = [
    "FlightDate", "Reporting_Airline", "Flight_Number_Reporting_Airline", "Origin", "Dest",
    "CRSDepTime", "CRSArrTime", "CRSElapsedTime", "Distance", "Cancelled", "Diverted",
]  # fmt: skip
DB1B_COLUMNS = ["Origin", "Dest", "MktCoupons", "Passengers", "MktFare", "BulkFare", "RPCarrier"]
CHUNK_ROWS = 500_000
DAY = 24 * 60


def _hhmm_to_minutes(v) -> int:
    v = int(v) % 2400
    return (v // 100) * 60 + v % 100


@contextmanager
def _open_table(path: Path):
    """A readable CSV stream from a .csv file or from the first .csv inside a .zip."""
    path = Path(path)
    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as z:
            names = [n for n in z.namelist() if n.lower().endswith(".csv")]
            if not names:
                raise ValueError(f"{path} contains no CSV file")
            with z.open(names[0]) as f:
                yield f
    else:
        with open(path, "rb") as f:
            yield f


def _chunks(path: Path, usecols: list[str]):
    with _open_table(path) as f:
        yield from pd.read_csv(f, usecols=usecols, chunksize=CHUNK_ROWS, low_memory=False, encoding="latin-1")


def _require(path: Path, what: str) -> Path:
    if not Path(path).exists():
        raise FileNotFoundError(f"{what} not found at {path}. See data/README.md for the download links.")
    return Path(path)


# ---------------------------------------------------------------------------- BTS On-Time Performance


def read_bts_day(path: Path | None = None, date: str | None = None, cache_dir: Path | None = None) -> pd.DataFrame:
    """All flown-as-scheduled flights of one operating day (cancelled and diverted flights are dropped).

    `date` is YYYY-MM-DD. If it is None the first date in the file is used. The day is cached in
    `data/processed/bts_<date>.csv`, so the big file is read once per date.
    """
    cache_dir = Path(cache_dir) if cache_dir else PROCESSED_DATA_DIR
    if date is None and not Path(path or RAW_DATA_DIR / "bts_ontime.csv").exists():
        # No date and no raw file: use the slice `prepare-data` cut, when there is exactly one. Without this,
        # the data README's steps (prepare-data with --date, then simulate) failed unless the date was in .env.
        slices = sorted(cache_dir.glob("bts_*.csv")) if cache_dir.exists() else []
        if len(slices) == 1:
            date = slices[0].stem[len("bts_") :]
        elif len(slices) > 1:
            raise ValueError(
                f"several cached BTS days in {cache_dir} ({', '.join(s.stem[4:] for s in slices)}): "
                "set FLIGHTRESCUE_BTS_DATE or pass --date"
            )
    if date is not None:
        cached = cache_dir / f"bts_{date}.csv"
        if cached.exists():  # the small slice is enough: the big raw file does not have to be present
            return pd.read_csv(cached)
    path = _require(path or RAW_DATA_DIR / "bts_ontime.csv", "BTS On-Time Performance file")
    parts: list[pd.DataFrame] = []
    for chunk in _chunks(path, BTS_COLUMNS):
        if date is None:
            date = str(chunk["FlightDate"].min())
        parts.append(chunk[chunk["FlightDate"] == date])
    day = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=BTS_COLUMNS)
    day = day[(day["Cancelled"].fillna(0) == 0) & (day["Diverted"].fillna(0) == 0)]
    day = day.dropna(subset=["CRSDepTime", "CRSArrTime", "CRSElapsedTime", "Origin", "Dest"]).reset_index(drop=True)
    if day.empty:
        raise ValueError(f"no flights for {date} in {path}")
    cache_dir.mkdir(parents=True, exist_ok=True)
    day.to_csv(cache_dir / f"bts_{date}.csv", index=False)
    return day


def timeline_offsets(day: pd.DataFrame, origin: str) -> dict[str, int]:
    """Local-time offset in minutes of every airport reachable nonstop from `origin`, relative to `origin`.

    For a flight origin -> X: local arrival = local departure + elapsed time + (tz(X) - tz(origin)), so the
    offset is arrival - departure - elapsed (mod 24 h). The most common value over the day's flights is used.
    """
    out = {origin: 0}
    f = day[day["Origin"] == origin]
    if f.empty:
        return out
    dep = f["CRSDepTime"].map(_hhmm_to_minutes)
    arr = f["CRSArrTime"].map(_hhmm_to_minutes)
    delta = (arr - dep - f["CRSElapsedTime"].astype(int)) % DAY
    delta = delta.where(delta <= DAY // 2, delta - DAY)  # wrap into (-12 h, +12 h]
    for airport, d in delta.groupby(f["Dest"]):
        out[str(airport)] = int(d.mode().iloc[0])
    return out


def flights_on_timeline(day: pd.DataFrame, offsets: dict[str, int], carriers: set[str] | None = None) -> list[Flight]:
    """Flights between airports that have an offset, with departure and arrival in minutes on the origin's
    local timeline (arrival can pass 1440 for late flights). Seats are not in BTS: capacity comes from the
    distance (see `capacity_for`) and booked seats are set later by the scenario generator."""
    out: list[Flight] = []
    seen: set[str] = set()
    for r in day.itertuples(index=False):
        if r.Origin not in offsets or r.Dest not in offsets:
            continue
        carrier = str(r.Reporting_Airline)
        if carriers is not None and carrier not in carriers:
            continue
        dep = _hhmm_to_minutes(r.CRSDepTime) - offsets[r.Origin]
        arr = dep + int(r.CRSElapsedTime)
        fid = f"{carrier}{int(r.Flight_Number_Reporting_Airline)}"
        if fid in seen:  # a flight number can serve two legs in a day; keep ids unique
            fid = f"{fid}_{r.Origin}{r.Dest}"
        if fid in seen:
            continue
        seen.add(fid)
        out.append(Flight(fid, carrier, str(r.Origin), str(r.Dest), dep, arr, capacity_for(float(r.Distance)), 0))
    return out


def capacity_for(distance_miles: float) -> int:
    """Seats by stage length. BTS has no aircraft or seat data, so this is a stated modelling assumption."""
    if distance_miles < 400:
        return 76  # regional jet
    if distance_miles < 900:
        return 124
    if distance_miles < 1800:
        return 160
    return 180


def load_bts_ontime(path: Path | None = None, hub: str = "ORD", date: str | None = None) -> list[Flight]:
    """One operating day of BTS flights that touch `hub`, on the hub's local timeline."""
    day = read_bts_day(path, date)
    at_hub = day[(day["Origin"] == hub) | (day["Dest"] == hub)]
    offsets = timeline_offsets(day, hub)
    # flights into the hub come from airports whose offset is known from the hub's departures
    return flights_on_timeline(at_hub, offsets)


# ---------------------------------------------------------------------------- BTS O&D Survey (DB1B)


def load_od_distributions(path: Path | None = None, origin: str = "ORD", dest: str = "SFO", cache_dir: Path | None = None) -> dict:
    """Aggregate distributions for one market from DB1BMarket. Only aggregates are kept, no records.

    Returns the share of nonstop itineraries, the distribution of passengers per record (used as party
    size: the Survey is a 10% ticket sample and a record can cover several travellers on one ticket), and
    fare quantiles overall and per ticketing carrier. Bulk and implausible fares (under $20 or over $3000
    one way) are dropped. The result is cached in `data/processed/`.
    """
    cache_dir = Path(cache_dir) if cache_dir else PROCESSED_DATA_DIR
    cache = cache_dir / f"db1b_{origin}_{dest}.json"
    if cache.exists():
        return json.loads(cache.read_text())
    path = _require(path or RAW_DATA_DIR / "db1b_market.csv", "DB1B Market file")
    parts = []
    for chunk in _chunks(path, DB1B_COLUMNS):
        parts.append(chunk[(chunk["Origin"] == origin) & (chunk["Dest"] == dest)])
    df = pd.concat(parts, ignore_index=True)
    if df.empty:
        raise ValueError(f"no {origin}-{dest} records in {path}")
    result = distributions_from_records(df)
    result.update({"origin": origin, "dest": dest})
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(result, indent=2))
    return result


def distributions_from_records(df: pd.DataFrame) -> dict:
    nonstop = float((df["MktCoupons"] == 1).mean())
    sizes = df["Passengers"].clip(lower=1).round().astype(int)
    sizes = sizes[sizes <= 9]  # larger values are bulk records, not parties
    size_dist = {int(k): float(v) for k, v in sizes.value_counts(normalize=True).sort_index().items()}
    fares = df[(df["BulkFare"].fillna(0) == 0) & df["MktFare"].between(20, 3000)]
    qs = [0.1, 0.25, 0.5, 0.75, 0.9]
    by_carrier = {
        str(c): {"records": int(len(g)), "median_fare": float(g["MktFare"].median())}
        for c, g in fares.groupby("RPCarrier")
        if len(g) >= 5
    }
    return {
        "records": int(len(df)),
        "nonstop_share": round(nonstop, 4),
        "party_size_share": size_dist,
        "fare_quantiles": {str(q): float(fares["MktFare"].quantile(q)) for q in qs} if len(fares) else {},
        "carriers": by_carrier,
    }


# ---------------------------------------------------------------------------- OurAirports


def load_airports(path: Path | None = None) -> pd.DataFrame:
    """Airports that have an IATA code, with name, position and country."""
    path = _require(path or RAW_DATA_DIR / "airports.csv", "OurAirports file")
    df = pd.read_csv(path, usecols=["ident", "type", "iata_code", "name", "latitude_deg", "longitude_deg", "iso_country", "scheduled_service"])
    return df[df["iata_code"].notna()].reset_index(drop=True)
