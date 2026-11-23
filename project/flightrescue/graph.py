"""Time-based flight graph (NetworkX) and itinerary enumeration."""

from __future__ import annotations

from typing import Callable, Iterable

import networkx as nx

from .models import Flight

ConnectionCheck = Callable[[Flight, Flight], bool]


def build_flight_graph(flights: Iterable[Flight]) -> nx.MultiDiGraph:
    """Airports are nodes; each non-cancelled flight is an edge carrying the Flight object."""
    g = nx.MultiDiGraph()
    for f in flights:
        if not f.cancelled:
            g.add_edge(f.origin, f.dest, key=f.flight_id, flight=f)
    return g


def candidate_itineraries(
    g: nx.MultiDiGraph,
    origin: str,
    dest: str,
    earliest_dep: int,
    connection_ok: ConnectionCheck,
    max_legs: int = 2,
) -> list[list[Flight]]:
    """Enumerate direct and one-stop itineraries departing at or after `earliest_dep`.

    TODO: extend to more legs with a time-expanded graph if needed.
    """
    results: list[list[Flight]] = []
    if origin not in g:
        return results
    for _, mid, data in g.out_edges(origin, data=True):
        f1: Flight = data["flight"]
        if f1.dep < earliest_dep:
            continue
        if mid == dest:
            results.append([f1])
        elif max_legs >= 2:
            for _, end, data2 in g.out_edges(mid, data=True):
                f2: Flight = data2["flight"]
                if end == dest and connection_ok(f1, f2):
                    results.append([f1, f2])
    results.sort(key=lambda legs: legs[-1].arr)
    return results
