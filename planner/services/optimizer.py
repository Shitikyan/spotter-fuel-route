"""Minimum-cost refuelling along a fixed route.

This is the classic "gas station problem" with a fixed path, which has an exact greedy
solution (no DP needed). Fuel is measured in miles of range. At each station ``i``:

1. If a station *cheaper* than ``i`` is reachable on a full tank, buy just enough fuel to
   reach the first such station and go there (never pay more than needed here).
2. Otherwise, if the destination is reachable on a full tank, buy just enough to finish.
3. Otherwise ``i`` is the cheapest option in range, so fill the tank completely and drive
   to the cheapest station in range (ties -> the farthest one).

Runs in O(n * k) for n stations and k stations per tank range; with numpy this is a few
milliseconds even for coast-to-coast routes.
"""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass

import numpy as np

from .exceptions import InfeasibleTrip


@dataclass(frozen=True)
class Candidate:
    key: int              # caller's identifier
    mile: float           # position along the route
    price: float          # USD / gallon


@dataclass(frozen=True)
class Purchase:
    candidate: Candidate
    gallons: float
    cost: float
    fuel_on_arrival_miles: float
    fuel_on_departure_miles: float


@dataclass(frozen=True)
class FuelPlan:
    purchases: list[Purchase]
    total_miles: float
    total_gallons: float          # gallons bought along the way
    initial_fuel_gallons: float   # fuel the vehicle started with
    initial_fuel_cost: float      # what that initial fuel is valued at (0 if pre-owned)
    billed_gallons: float         # every gallon included in total_cost
    total_cost: float


_EPS = 1e-9


def optimize_fuel_stops(
    candidates: list[Candidate],
    total_miles: float,
    range_miles: float,
    mpg: float,
    start_fuel_miles: float = 0.0,
    origin_grace_miles: float = 0.0,
) -> FuelPlan:
    """Compute the cheapest set of fuel purchases.

    ``start_fuel_miles``: fuel already in the tank (pre-paid, not billed).
    ``origin_grace_miles``: if the vehicle starts (nearly) empty, it may still drive this far
    to reach its first station; that fuel is billed at the first purchase's price so that
    the total cost covers every gallon the trip burns.
    """
    if range_miles <= 0 or mpg <= 0:
        raise ValueError('range_miles and mpg must be positive')
    start_fuel_miles = min(max(start_fuel_miles, 0.0), range_miles)
    grace = max(origin_grace_miles - start_fuel_miles, 0.0)

    # Same-mile ties: cheapest first, so "first cheaper station" is also the cheapest there.
    stations = sorted((c for c in candidates if 0.0 <= c.mile <= total_miles),
                      key=lambda c: (c.mile, c.price))
    miles = [c.mile for c in stations]

    purchases: list[Purchase] = []
    pos, fuel = 0.0, start_fuel_miles + grace
    price_here = float('inf')     # nothing can be bought at the origin itself
    current: Candidate | None = None
    next_idx = 0                  # stations[next_idx:] are still ahead of us

    while pos + fuel < total_miles - _EPS:
        can_buy = current is not None
        reach = pos + (range_miles if can_buy else fuel)
        hi = bisect_right(miles, reach + _EPS)
        in_range = stations[next_idx:hi]

        if not in_range and not (can_buy and total_miles <= reach + _EPS):
            gap_from = f'mile {pos:.0f}' if can_buy else 'the origin'
            raise InfeasibleTrip(
                f'No fuel station within reach after {gap_from} '
                f'(range {range_miles:.0f} mi). The route has a gap without stations.')

        cheaper = next((c for c in in_range if c.price < price_here - _EPS), None)
        if cheaper is not None:
            target_mile, nxt = cheaper.mile, cheaper
            buy = max(0.0, (target_mile - pos) - fuel)
        elif total_miles <= reach + _EPS:
            target_mile, nxt = total_miles, None
            buy = max(0.0, (total_miles - pos) - fuel)
        else:
            best_price = min(c.price for c in in_range)
            nxt = [c for c in in_range if c.price <= best_price + _EPS][-1]
            target_mile = nxt.mile
            buy = range_miles - fuel

        if buy > _EPS:
            assert current is not None
            gallons = buy / mpg
            purchases.append(Purchase(current, gallons, gallons * current.price, fuel, fuel + buy))
            fuel += buy

        fuel -= target_mile - pos
        pos = target_mile
        if nxt is None:
            break
        next_idx += in_range.index(nxt) + 1
        current, price_here = nxt, nxt.price

    # Fuel burnt before the first purchase is billed at that purchase's price, so that
    # total_cost always covers the whole trip (total_miles / mpg gallons).
    bought_gallons = sum(p.gallons for p in purchases)
    grace_gallons = min(grace, total_miles) / mpg
    grace_price = purchases[0].candidate.price if purchases else (stations[0].price if stations else 0.0)
    initial_cost = grace_gallons * grace_price
    return FuelPlan(
        purchases=purchases,
        total_miles=total_miles,
        total_gallons=bought_gallons,
        initial_fuel_gallons=start_fuel_miles / mpg + grace_gallons,
        initial_fuel_cost=initial_cost,
        billed_gallons=bought_gallons + grace_gallons,
        total_cost=sum(p.cost for p in purchases) + initial_cost,
    )



def select_stops_with_stop_cost(
    candidates: list[Candidate],
    total_miles: float,
    range_miles: float,
    mpg: float,
    stop_cost: float,
    start_fuel_miles: float = 0.0,
    origin_grace_miles: float = 0.0,
    resolution_gallons: float = 0.1,
) -> list[Candidate]:
    """Choose *which* stations to stop at when every stop also costs ``stop_cost`` USD.

    The pure-price optimum can include stops that buy a gallon to save a few cents; real
    drivers value their time. This DP minimises ``fuel cost + stop_cost * stops`` over a
    discretised tank (``resolution_gallons`` steps, consumption rounded *up* so every
    plan it finds is feasible). The caller then runs the exact greedy on the chosen
    stations to get precise amounts.

    State: cheapest cost to depart station i with fuel level h. Buying is
    ``min_{g<=h} dp[g] + (h-g)*p``, computed for all h at once with a running minimum,
    so each station is O(levels) in numpy -> a few ms for hundreds of stations.
    """
    stations = sorted((c for c in candidates if 0.0 <= c.mile <= total_miles),
                      key=lambda c: (c.mile, c.price))
    if not stations:
        return []
    q = resolution_gallons
    tank = range_miles / mpg
    levels = int(round(tank / q)) + 1
    k = np.arange(levels)
    inf = np.inf

    start_fuel_miles = min(max(start_fuel_miles, 0.0), range_miles)
    grace = max(origin_grace_miles - start_fuel_miles, 0.0)
    dp = np.full(levels, inf)
    dp[min(int(np.floor((start_fuel_miles + grace) / mpg / q + 1e-9)), levels - 1)] = 0.0

    def travel(arr: np.ndarray, miles: float) -> np.ndarray:
        steps = int(np.ceil(miles / mpg / q - 1e-9))
        out = np.full(levels, inf)
        if steps < levels:
            out[:levels - steps] = arr[steps:]
        return out

    bought: list[np.ndarray] = []     # per station: did we buy, for each departure level
    source: list[np.ndarray] = []     # per station: arrival level for each departure level
    steps_in: list[int] = []
    pos = 0.0
    for st in stations:
        steps_in.append(int(np.ceil((st.mile - pos) / mpg / q - 1e-9)))
        arr = travel(dp, st.mile - pos)
        pos = st.mile
        v = arr - k * q * st.price
        run_min = np.minimum.accumulate(v)
        argmin = np.maximum.accumulate(np.where(v <= run_min, k, 0))
        buy = run_min + k * q * st.price + stop_cost
        did_buy = buy < arr
        dp = np.where(did_buy, buy, arr)
        bought.append(did_buy)
        source.append(np.where(did_buy, argmin, k))

    final = travel(dp, total_miles - pos)
    if not np.isfinite(final).any():
        return stations  # discretisation too coarse for a tight gap: let the exact greedy decide

    # Walk back from the cheapest arrival level to recover the stations we bought at.
    level = int(np.argmin(final)) + int(np.ceil((total_miles - pos) / mpg / q - 1e-9))
    chosen = []
    for i in range(len(stations) - 1, -1, -1):
        if bought[i][level]:
            chosen.append(stations[i])
        level = int(source[i][level]) + steps_in[i]
    return chosen[::-1]
