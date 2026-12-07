"""Typed protocol messages exchanged on the event bus (Contract-Net style)."""

from __future__ import annotations

import time
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class MessageType(str, Enum):
    DISRUPTION_NOTICE = "DISRUPTION_NOTICE"
    CALL_FOR_CAPACITY = "CALL_FOR_CAPACITY"
    AIRLINE_OFFER = "AIRLINE_OFFER"
    PASSENGER_BID = "PASSENGER_BID"
    REJECT = "REJECT"
    PROVISIONAL_MATCH = "PROVISIONAL_MATCH"
    SEAT_HOLD = "SEAT_HOLD"
    CONSTRAINT_CHECK = "CONSTRAINT_CHECK"
    COMMIT = "COMMIT"
    RELEASE = "RELEASE"
    # Operational events outside the core negotiation sequence
    ESCALATION = "ESCALATION"
    HUMAN_DECISION = "HUMAN_DECISION"
    AGENT_FAILURE = "AGENT_FAILURE"
    TIMEOUT = "TIMEOUT"  # an agent did not answer in time (message lost or late)
    RETRY = "RETRY"  # the coordinator re-sends a request after a timeout
    AGENT_RECOVERED = "AGENT_RECOVERED"  # a suspected agent answered again
    SEAT_LOSS = "SEAT_LOSS"  # inventory shrank during negotiation (e.g. aircraft swap)
    FLIGHT_DELAYED = "FLIGHT_DELAYED"  # a booked flight will land late; connections it breaks are replanned
    PLAN_MODIFIED = "PLAN_MODIFIED"  # the controller replaced the proposed itinerary
    DEMAND_REPORT = "DEMAND_REPORT"  # exchange -> one airline: how its own flights did last round
    OFFER_REJECTED = "OFFER_REJECTED"  # the exchange refused an offer that breaks the offer contract
    PASSENGER_REQUEST = "PASSENGER_REQUEST"  # a passenger acted through self-service (airline portal or chatbot)
    PARTNER_REFUSAL = "PARTNER_REFUSAL"  # an airline kept requested seats from other carriers' passengers
    RENEGOTIATION = "RENEGOTIATION"  # groups stranded by a refusal get another negotiation (second chance)
    RUN_STARTED = "RUN_STARTED"
    RUN_FINISHED = "RUN_FINISHED"
    WAITLISTED = "WAITLISTED"  # no seat fits yet: the group waits for new capacity instead of being stranded
    CAPACITY_ADDED = "CAPACITY_ADDED"  # airlines added flights (e.g. recovery flights once the weather clears)


class Message(BaseModel):
    type: MessageType
    sender: str
    recipient: str = "*"  # "*" means broadcast
    payload: dict[str, Any] = Field(default_factory=dict)
    ts: float = Field(default_factory=time.time)
    seq: int = 0  # assigned by the bus
    run_id: str | None = None
