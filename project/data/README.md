# Data

Raw files go in `raw/` and are not committed. Small slices cut from them are cached in `processed/`
(also not committed) and rebuilt on demand. Delete `processed/` to rebuild, for example after changing the date.

| File | Source | Used for |
|---|---|---|
| `raw/bts_ontime.csv` (or the monthly `.zip`) | BTS On-Time Performance. Monthly files: `https://transtats.bts.gov/PREZIP/On_Time_Reporting_Carrier_On_Time_Performance_1987_present_YYYY_M.zip` (about 27 MB zipped, 250 MB unzipped) | Real flights for one route and day |
| `raw/db1b_market.csv` (or the quarterly `.zip`) | BTS O&D Survey, DB1BMarket. `https://transtats.bts.gov/PREZIP/Origin_and_Destination_Survey_DB1BMarket_YYYY_Q.zip` (about 90 MB zipped, 1.7 GB unzipped) | Party sizes and fares (optional) |
| `raw/airports.csv` | OurAirports: `https://davidmegginson.github.io/ourairports-data/airports.csv` | Airport names and positions |

A `.zip` can be used as it is; the loaders read the CSV inside. Other paths can be set in `.env`
(`FLIGHTRESCUE_BTS`, `FLIGHTRESCUE_BTS_DATE`, `FLIGHTRESCUE_DB1B`).

## Using real flights

```bash
cd project
curl -o data/raw/bts_ontime.zip "https://transtats.bts.gov/PREZIP/On_Time_Reporting_Carrier_On_Time_Performance_1987_present_2024_1.zip"
curl -o data/raw/db1b_market.zip "https://transtats.bts.gov/PREZIP/Origin_and_Destination_Survey_DB1BMarket_2023_1.zip"   # optional
python main.py prepare-data --bts data/raw/bts_ontime.zip --date 2024-01-16 --db1b data/raw/db1b_market.zip
python main.py simulate --data-source bts
```

`prepare-data` reads the large files once (the O&D file takes a few minutes) and caches the slices. After
that the raw files are not needed to run scenarios. Without the O&D file, party sizes and transfer prices
stay synthetic. Without the BTS file, `--data-source bts` stops with a message that names the missing file.

## What is real and what is synthetic

Real: which flights exist on the day, their carriers, schedules and distances; party-size distribution and
carrier fares on the route (O&D Survey).

Synthetic: seat capacity (by stage length, because BTS has no seat data), load, all passengers and their
attributes, airline reserves, interline agreements. No real passenger data is used.
