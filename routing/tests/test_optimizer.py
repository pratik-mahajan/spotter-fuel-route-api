import random

from django.test import SimpleTestCase

from routing.constants import MAX_RANGE_MILES, MPG
from routing.services.optimizer import InfeasibleRouteError, optimize_fuel_stops
from routing.tests.helpers import station


def brute_force_cost(stations, total_miles: int, reserve_miles: int) -> float | None:
    """Exact DP over (station, fuel level) in 10-mile (1-gallon) units.

    Independent of the greedy: at every station try every possible purchase amount.
    Returns None when no feasible plan exists.
    """
    unit = 10
    capacity = int((MAX_RANGE_MILES - reserve_miles) // unit)
    points = [(0, None)] + [(int(s.mile_marker) // unit, s.retail_price) for s in stations]
    points.append((total_miles // unit, None))

    best = {capacity: 0.0}  # fuel units in tank -> min cost so far; start full for free
    for i in range(len(points) - 1):
        here, price = points[i]
        leg = points[i + 1][0] - here
        after_buy = dict(best)
        if price is not None:
            for fuel, cost in best.items():
                for target in range(fuel + 1, capacity + 1):
                    c = cost + (target - fuel) * price
                    if c < after_buy.get(target, float("inf")):
                        after_buy[target] = c
        best = {}
        for fuel, cost in after_buy.items():
            if fuel >= leg and cost < best.get(fuel - leg, float("inf")):
                best[fuel - leg] = cost
        if not best:
            return None
    return min(best.values())


class OptimizerExamplesTests(SimpleTestCase):
    def test_trip_within_range_needs_no_stops(self):
        plan = optimize_fuel_stops([station(1, 100, 3.0)], 450.0)
        self.assertEqual(plan.stops, [])
        self.assertEqual(plan.total_fuel_cost_usd, 0.0)
        self.assertAlmostEqual(plan.total_fuel_consumed_gallons, 45.0)

    def test_buys_only_enough_to_finish(self):
        plan = optimize_fuel_stops([station(1, 300, 3.0)], 600.0)
        self.assertEqual(len(plan.stops), 1)
        # Arrive at mile 300 with 200 miles left in the tank; need 300 more -> buy 100 miles.
        self.assertAlmostEqual(plan.stops[0].gallons_purchased, 100 / MPG)
        self.assertAlmostEqual(plan.total_fuel_cost_usd, 10 * 3.0)

    def test_drives_past_expensive_station_to_cheaper_one(self):
        stations = [station(1, 100, 4.0), station(2, 400, 3.0)]
        plan = optimize_fuel_stops(stations, 700.0)
        self.assertEqual([s.station.opis_id for s in plan.stops], [2])
        self.assertAlmostEqual(plan.total_fuel_cost_usd, 20 * 3.0)

    def test_fills_up_at_cheap_station_when_nothing_cheaper_is_in_range(self):
        stations = [station(1, 100, 2.5), station(2, 500, 4.0)]
        plan = optimize_fuel_stops(stations, 900.0)
        ids = [s.station.opis_id for s in plan.stops]
        # Arrive at mile 100 with 400 miles left: top the tank off with the cheap fuel (10 gal),
        # then buy only what's needed to finish at the expensive one (30 gal).
        self.assertEqual(ids, [1, 2])
        self.assertAlmostEqual(plan.stops[0].gallons_purchased, 10.0)
        self.assertAlmostEqual(plan.stops[1].gallons_purchased, 30.0)
        self.assertAlmostEqual(plan.total_fuel_cost_usd, 10 * 2.5 + 30 * 4.0)

    def test_gap_longer_than_range_is_infeasible(self):
        with self.assertRaises(InfeasibleRouteError):
            optimize_fuel_stops([station(1, 100, 3.0), station(2, 700, 3.0)], 1000.0)

    def test_no_station_within_first_tank_is_infeasible(self):
        with self.assertRaises(InfeasibleRouteError):
            optimize_fuel_stops([station(1, 520, 3.0)], 900.0)

    def test_reserve_shrinks_usable_range(self):
        stations = [station(1, 450, 3.0)]
        optimize_fuel_stops(stations, 800.0, reserve_miles=0)
        with self.assertRaises(InfeasibleRouteError):
            optimize_fuel_stops(stations, 800.0, reserve_miles=100)

    def test_fuel_bought_plus_starting_tank_covers_the_trip(self):
        stations = [station(i, m, p) for i, (m, p) in enumerate(
            [(120, 3.4), (260, 3.1), (410, 3.6), (590, 2.9), (800, 3.3), (1010, 3.0)]
        )]
        plan = optimize_fuel_stops(stations, 1300.0)
        self.assertAlmostEqual(
            plan.fuel_purchased_gallons, plan.total_fuel_consumed_gallons - plan.starting_fuel_gallons
        )
        self.assertEqual([s.stop_number for s in plan.stops], list(range(1, len(plan.stops) + 1)))


class OptimizerMatchesBruteForceTests(SimpleTestCase):
    def test_greedy_cost_equals_exhaustive_search_on_random_routes(self):
        rng = random.Random(1234)
        prices = [2.9, 3.0, 3.2, 3.5, 3.9, 4.1]
        for case in range(1500):
            total_units = rng.randint(51, 250)
            count = min(rng.randint(1, 25), total_units - 1)
            units = sorted(rng.sample(range(1, total_units), count))
            stations = [station(i, u * 10.0, rng.choice(prices)) for i, u in enumerate(units)]
            reserve = rng.choice([0, 0, 100])

            expected = brute_force_cost(stations, total_units * 10, reserve)
            try:
                got = optimize_fuel_stops(stations, total_units * 10.0, reserve).total_fuel_cost_usd
            except InfeasibleRouteError:
                got = None

            with self.subTest(case=case):
                if expected is None:
                    self.assertIsNone(got)
                else:
                    self.assertIsNotNone(got)
                    self.assertAlmostEqual(got, expected, places=6)
