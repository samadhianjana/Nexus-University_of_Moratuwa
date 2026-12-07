"""Central configuration: objective weights, protocol timings and paths."""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
RAW_DATA_DIR = DATA_DIR / "raw"
PROCESSED_DATA_DIR = DATA_DIR / "processed"  # small slices cut from the raw files; rebuilt on demand
# Real-data inputs for `data_source="bts"`. A BTS On-Time file (.csv or the monthly .zip), the operating day
# to use (YYYY-MM-DD; default: the first date in the file) and an optional DB1B Market file.
BTS_PATH = Path(os.getenv("FLIGHTRESCUE_BTS", RAW_DATA_DIR / "bts_ontime.csv"))
BTS_DATE = os.getenv("FLIGHTRESCUE_BTS_DATE") or None
DB1B_PATH = Path(os.getenv("FLIGHTRESCUE_DB1B", RAW_DATA_DIR / "db1b_market.csv"))
# Message traces and benchmark.json. A relative path is taken from the project folder, like FLIGHTRESCUE_DB.
RUNS_DIR = PROJECT_ROOT / os.getenv("FLIGHTRESCUE_RUNS_DIR", "runs")

# How fast the market sells seats during a disruption, as a share of each flight's capacity per minute. One rate
# for every method: the stale-data planner's out-of-date snapshot, the sales during a federated negotiation and
# the sales during an outage all use it. 0.2%/min is 12% of a flight per hour: generous for a disruption day
# (stranded travellers rebook themselves too), and an assumption, not a measured value. The earlier 1%/min
# (60% of a flight per hour) is kept as the high-demand sensitivity case.
MARKET_SALES_PER_MINUTE = 0.002
HIGH_MARKET_SALES_PER_MINUTE = 0.01


@dataclass
class ObjectiveWeights:
    """Weights for J(R) = l1*N_stranded + l2*sum(Delay) + l3*Cost + l4*Fairness + l5*GroupSplit + l6*ConnRisk.

    The stranded-passenger term carries the largest weight so that cost
    minimisation cannot lead the system to abandon expensive travellers.
    """

    stranded: float = 1000.0
    delay: float = 1.0
    cost: float = 0.05
    fairness: float = 50.0
    group_split: float = 300.0
    connection_risk: float = 100.0

    def as_dict(self) -> dict[str, float]:
        return asdict(self)


PRESET_WEIGHTS: dict[str, ObjectiveWeights] = {
    "passenger_first": ObjectiveWeights(),
    "cost_control": ObjectiveWeights(cost=0.5, delay=0.5),
    "resilience": ObjectiveWeights(connection_risk=400.0),
}


@dataclass
class ProtocolConfig:
    hold_ttl_seconds: float = 45.0
    max_rounds: int = 5
    human_approval_cost_threshold: float = 2000.0
    # Simulated network. Latency is logical time, so runs stay fast and reproducible.
    message_delay_seconds: float = 0.0  # mean one-way latency; each message varies 0.5x to 1.5x
    message_loss_probability: float = 0.0  # chance a request to an agent is dropped
    agent_timeout_seconds: float = 5.0  # a reply later than this counts as a timeout
    max_retries: int = 2  # re-sends after the first attempt before an agent is declared failed
    # Who picks seats first: default (accessibility, deadline, group size) | largest_first | deadline_first | fifo
    priority: str = "default"
    # Limits for "economy" interline partners. None means no limit.
    economy_seat_cap: int | None = None  # most seats the original carrier may place on one partner
    economy_price_cap: float | None = None  # highest transfer price per seat a partner may charge
    # How the exchange matches groups to offered seats each round. "optimal": one CP-SAT assignment over every
    # group's bids and the seats offered (best J(R) for the round); "greedy": priority order, first fit.
    matching: str = "optimal"
    # Changes of plane the exchange offers (see routing.py). 1: direct flights and one-stop transit itineraries,
    # ranked together so a direct flight wins unless a connection gets the passenger there clearly sooner or no
    # direct seat is left. 0: direct flights only (fewer options, no missed-connection risk). Never more than 1.
    max_connections: int = 1
    # Safer connections: a change of plane within 30 min of the hub's minimum connection time ("tight") counts as
    # one more connection in the passenger's ranking and in J(R), so a safer one wins when arrivals are close.
    # Measured on 10 seeds x 6 scenarios: tight connections roughly halve, recovery and delay unchanged.
    # False: any legal connection, ranked by the number of connections only.
    safe_connections: bool = True
    # Optional hard limit on the wait at the hub, in minutes. None (the default): no limit; long waits are only
    # labelled. A 240 min limit cost up to 1.5 points of recovery and ~30 min of mean delay in the same test,
    # because a long wait was often still the earliest way to arrive.
    max_layover_minutes: int | None = None
    # Airlines may release their private reserve seats at RESERVE_PREMIUM x base price when the exchange reports
    # that demand exceeds what was offered (from round 2). False: reserves are never released.
    reserve_release: bool = True
    # From round 2 the exchange sends each airline a private demand report on its own flights only: seats offered,
    # seats taken, and seats still wanted by unserved groups (from their bids and the unoffered flights they said
    # they would accept). The airline then targets its next offer: more seats, and reserve seats at the premium,
    # only where demand was left unmet; no wider disclosure where nobody took its seats. False: the airline only
    # hears a blanket "seats are scarce" from round 2. Off by default: in the benchmark it kept recovery and cost
    # unchanged and exposed less reserve, but was slightly worse with three airlines hit at once.
    demand_feedback: bool = False
    # The market does not stop during recovery: between negotiation rounds other customers buy free seats on every
    # flight, at this share of capacity per minute (see MARKET_SALES_PER_MINUTE above). Seats held
    # or booked by the exchange are safe; only unheld free seats are sold. 0 = a frozen market (the default).
    background_sales_per_minute: float = 0.0
    round_minutes: float = 2.0  # logical length of one negotiation round (call, offers, bids, holds)
    # If the exchange's coordinator goes down, another party (any airline) takes over after this long: the
    # protocol state lives in the seat holds and the message log, not in one central system.
    failover_minutes: float = 2.0
    # Groups with no acceptable offer may be offered an overnight itinerary with compensation: the passenger
    # agent states its private ask, which is added to the plan's cost (the controller sees it). False: no vouchers.
    vouchers: bool = True
    # A group that agreed it may be split (keep_together false, never an assisted group) and fits on no single
    # itinerary may be spread over several; the split always goes to the controller. False: never split.
    group_splitting: bool = True


@dataclass
class Settings:
    weights: ObjectiveWeights = field(default_factory=ObjectiveWeights)
    protocol: ProtocolConfig = field(default_factory=ProtocolConfig)
    host: str = os.getenv("FLIGHTRESCUE_HOST", "127.0.0.1")
    port: int = int(os.getenv("FLIGHTRESCUE_PORT", "8000"))
    # Relative paths are resolved against project/. ":memory:" gives a throwaway database.
    db_path: str = os.getenv("FLIGHTRESCUE_DB", "runs/flightrescue.db")

    def __post_init__(self) -> None:
        if self.db_path != ":memory:" and not Path(self.db_path).is_absolute():
            self.db_path = str(PROJECT_ROOT / self.db_path)
    # Optional: only used for policy interpretation and explanations, never for feasibility.
    llm_api_key: str | None = os.getenv("LLM_API_KEY") or None


settings = Settings()
