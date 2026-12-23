from dataclasses import dataclass

from routing.constants import MAX_RANGE_MILES, MPG, TANK_CAPACITY_GALLONS
from routing.errors import InfeasibleRouteError
from routing.services.spatial import CandidateStation

_EPS = 1e-6


@dataclass(frozen=True)
class FuelStop:
    stop_number: int
    station: CandidateStation
    gallons_purchased: float

    @property
    def cost_usd(self) -> float:
        return self.gallons_purchased * self.station.retail_price


@dataclass(frozen=True)
class FuelPlan:
    stops: list[FuelStop]
    total_fuel_consumed_gallons: float
    effective_range_miles: float
    starting_fuel_gallons: float = TANK_CAPACITY_GALLONS

    @property
    def total_fuel_cost_usd(self) -> float:
        return sum(stop.cost_usd for stop in self.stops)

    @property
    def fuel_purchased_gallons(self) -> float:
        return sum(stop.gallons_purchased for stop in self.stops)


def optimize_fuel_stops(
    stations: list[CandidateStation],
    total_distance_miles: float,
    reserve_miles: float = 0.0,
) -> FuelPlan:
    """Cheapest set of stops for a truck that starts with a full, already-paid-for tank.

    ``stations`` must be sorted by mile marker. Fuel is tracked in miles of range.
    """
    usable_range = MAX_RANGE_MILES - reserve_miles
    if usable_range <= 0.0:
        raise ValueError("reserve_miles must be less than MAX_RANGE_MILES.")

    stops: list[FuelStop] = []
    plan = FuelPlan(
        stops=stops,
        total_fuel_consumed_gallons=total_distance_miles / MPG,
        effective_range_miles=usable_range,
    )
    if total_distance_miles <= usable_range + _EPS:
        return plan

    def reachable(from_mile: float, first: int) -> list[int]:
        return [
            i
            for i in range(first, len(stations))
            if stations[i].mile_marker - from_mile <= usable_range + _EPS
        ]

    def cheapest(indexes: list[int]) -> int:  # ties go to the station furthest along
        return min(indexes, key=lambda i: (stations[i].retail_price, -stations[i].mile_marker))

    ahead = reachable(0.0, 0)
    if not ahead:
        raise InfeasibleRouteError(
            f"No fuel station found within the first {usable_range:.1f} miles of the route."
        )

    idx = cheapest(ahead)
    fuel = usable_range - stations[idx].mile_marker

    while True:
        here = stations[idx]
        to_finish = total_distance_miles - here.mile_marker
        ahead = reachable(here.mile_marker, idx + 1)
        next_idx = next(
            (i for i in ahead if stations[i].retail_price < here.retail_price - _EPS), None
        )

        if next_idx is not None:
            # Case A: cheaper fuel within one tank -> buy just enough to reach it
            fuel_needed = stations[next_idx].mile_marker - here.mile_marker
        elif to_finish <= usable_range + _EPS:
            # Case B: nothing cheaper ahead, finish in range -> buy just enough to finish
            fuel_needed = to_finish
        elif ahead:
            # Case C: this is the cheapest fuel in range -> fill up, go to the next cheapest
            fuel_needed = usable_range
            next_idx = cheapest(ahead)
        else:
            raise InfeasibleRouteError(
                f"No fuel station found within {usable_range:.1f} miles after mile {here.mile_marker:.1f}."
            )

        if fuel_needed - fuel > _EPS:
            stops.append(FuelStop(len(stops) + 1, here, (fuel_needed - fuel) / MPG))
            fuel = fuel_needed

        if next_idx is None:
            return plan
        fuel -= stations[next_idx].mile_marker - here.mile_marker
        idx = next_idx
