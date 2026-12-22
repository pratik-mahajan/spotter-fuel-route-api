from dataclasses import dataclass

from routing.constants import MAX_RANGE_MILES, MPG
from routing.services.spatial import CandidateStation

_EPS = 1e-6


class InfeasibleRouteError(Exception):
    pass


@dataclass(frozen=True)
class FuelStop:
    stop_number: int
    station: CandidateStation
    gallons_purchased: float
    cost_usd: float


@dataclass(frozen=True)
class FuelPlan:
    stops: list[FuelStop]
    total_fuel_cost_usd: float
    fuel_purchased_gallons: float
    total_fuel_consumed_gallons: float
    starting_fuel_gallons: float
    effective_range_miles: float


def optimize_fuel_stops(
    stations: list[CandidateStation],
    total_distance_miles: float,
    reserve_miles: float = 0.0,
) -> FuelPlan:
    usable_range = MAX_RANGE_MILES - reserve_miles
    if usable_range <= 0.0:
        raise ValueError("reserve_miles must be less than MAX_RANGE_MILES.")

    total_consumed_gallons = total_distance_miles / MPG
    starting_fuel_gallons = MAX_RANGE_MILES / MPG

    if total_distance_miles <= usable_range + _EPS:
        return FuelPlan(
            stops=[],
            total_fuel_cost_usd=0.0,
            fuel_purchased_gallons=0.0,
            total_fuel_consumed_gallons=total_consumed_gallons,
            starting_fuel_gallons=starting_fuel_gallons,
            effective_range_miles=usable_range,
        )

    reachable_from_start = [
        i for i, station in enumerate(stations) if station.mile_marker <= usable_range + _EPS
    ]
    if not reachable_from_start:
        raise InfeasibleRouteError(
            f"No fuel station found within the first {usable_range:.1f} miles of the route."
        )

    # Initial tank is full (free to burn); drive to the cheapest station reachable from mile 0
    idx = min(
        reachable_from_start,
        key=lambda i: (stations[i].retail_price, -stations[i].mile_marker),
    )
    fuel_miles = usable_range - stations[idx].mile_marker

    stops: list[FuelStop] = []
    total_cost = 0.0
    total_purchased_gallons = 0.0

    while True:
        cur = stations[idx]
        dist_to_finish = total_distance_miles - cur.mile_marker

        ahead = [
            j
            for j in range(idx + 1, len(stations))
            if stations[j].mile_marker - cur.mile_marker <= usable_range + _EPS
        ]

        # Case A: First strictly cheaper station within usable_range -> buy just enough to reach it
        cheaper_idx = next(
            (j for j in ahead if stations[j].retail_price < cur.retail_price - _EPS),
            None,
        )
        if cheaper_idx is not None:
            needed_miles = stations[cheaper_idx].mile_marker - cur.mile_marker
            buy_miles = max(0.0, needed_miles - fuel_miles)
            if buy_miles > _EPS:
                gallons = buy_miles / MPG
                cost = gallons * cur.retail_price
                stops.append(
                    FuelStop(
                        stop_number=len(stops) + 1,
                        station=cur,
                        gallons_purchased=gallons,
                        cost_usd=cost,
                    )
                )
                total_cost += cost
                total_purchased_gallons += gallons
                fuel_miles += buy_miles
            fuel_miles -= needed_miles
            idx = cheaper_idx
            continue

        # Case B: No cheaper station ahead and destination is reachable -> buy just enough to finish
        if dist_to_finish <= usable_range + _EPS:
            buy_miles = max(0.0, dist_to_finish - fuel_miles)
            if buy_miles > _EPS:
                gallons = buy_miles / MPG
                cost = gallons * cur.retail_price
                stops.append(
                    FuelStop(
                        stop_number=len(stops) + 1,
                        station=cur,
                        gallons_purchased=gallons,
                        cost_usd=cost,
                    )
                )
                total_cost += cost
                total_purchased_gallons += gallons
            return FuelPlan(
                stops=stops,
                total_fuel_cost_usd=total_cost,
                fuel_purchased_gallons=total_purchased_gallons,
                total_fuel_consumed_gallons=total_consumed_gallons,
                starting_fuel_gallons=starting_fuel_gallons,
                effective_range_miles=usable_range,
            )

        # Case C: Current station is cheapest within range -> fill to full and move to cheapest ahead
        if not ahead:
            raise InfeasibleRouteError(
                f"No fuel station found within {usable_range:.1f} miles after mile {cur.mile_marker:.1f}."
            )

        buy_miles = max(0.0, usable_range - fuel_miles)
        if buy_miles > _EPS:
            gallons = buy_miles / MPG
            cost = gallons * cur.retail_price
            stops.append(
                FuelStop(
                    stop_number=len(stops) + 1,
                    station=cur,
                    gallons_purchased=gallons,
                    cost_usd=cost,
                )
            )
            total_cost += cost
            total_purchased_gallons += gallons
            fuel_miles = usable_range

        next_idx = min(
            ahead,
            key=lambda j: (stations[j].retail_price, -stations[j].mile_marker),
        )
        fuel_miles -= stations[next_idx].mile_marker - cur.mile_marker
        idx = next_idx
