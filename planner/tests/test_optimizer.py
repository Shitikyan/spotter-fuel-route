import random

import numpy as np
from django.test import SimpleTestCase
from scipy.optimize import linprog

from planner.services.exceptions import InfeasibleTrip
from planner.services.optimizer import Candidate, optimize_fuel_stops, plan_purchases, select_stops

R, MPG = 500.0, 10.0


def c(key, mile, price):
    return Candidate(key=key, mile=mile, price=price)


def lp_optimum(stations, total, start_fuel):
    """Exact minimum fuel cost via linear programming (fuel in miles, buy_i >= 0)."""
    stations = sorted(stations, key=lambda s: s.mile)
    n = len(stations)
    cost = [s.price / MPG for s in stations]
    a_ub, b_ub = [], []
    for i, s in enumerate(stations):
        # arrive at i with fuel >= 0:  f0 + sum_{j<i} b_j - x_i >= 0
        a_ub.append([-1.0 if j < i else 0.0 for j in range(n)])
        b_ub.append(start_fuel - s.mile)
        # after buying at i fuel <= R: f0 + sum_{j<=i} b_j - x_i <= R
        a_ub.append([1.0 if j <= i else 0.0 for j in range(n)])
        b_ub.append(R - start_fuel + s.mile)
    a_ub.append([-1.0] * n)  # reach the destination: f0 + sum b >= D
    b_ub.append(start_fuel - total)
    res = linprog(cost, A_ub=a_ub, b_ub=b_ub, bounds=[(0, None)] * n, method='highs')
    return res.fun if res.success else None


class GreedyOptimizerTests(SimpleTestCase):
    def test_buys_only_enough_to_reach_cheaper_station(self):
        plan = optimize_fuel_stops([c(1, 0, 3.0), c(2, 300, 2.0)], 600, R, MPG, origin_grace_miles=15)
        self.assertEqual([p.candidate.key for p in plan.purchases], [1, 2])
        self.assertAlmostEqual(plan.purchases[0].gallons, 28.5)   # 300 mi - 15 mi grace
        self.assertAlmostEqual(plan.purchases[1].gallons, 30.0)
        self.assertAlmostEqual(plan.total_cost, 28.5 * 3 + 30 * 2 + 1.5 * 3)  # grace billed at stop 1
        self.assertAlmostEqual(plan.billed_gallons, 60.0)

    def test_fills_up_when_cheapest_in_range(self):
        stations = [c(1, 0, 2.0), c(2, 400, 3.0), c(3, 800, 4.0)]
        plan = optimize_fuel_stops(stations, 1000, R, MPG, origin_grace_miles=15)
        self.assertAlmostEqual(plan.purchases[0].fuel_on_departure_miles, 500)
        self.assertAlmostEqual(plan.total_cost, 48.5 * 2 + 40 * 3 + 10 * 4 + 1.5 * 2)

    def test_full_tank_short_trip_needs_no_stops(self):
        plan = optimize_fuel_stops([c(1, 100, 3.0)], 400, R, MPG, start_fuel_miles=500)
        self.assertEqual(plan.purchases, [])
        self.assertEqual(plan.total_cost, 0)

    def test_gap_longer_than_range_is_infeasible(self):
        with self.assertRaises(InfeasibleTrip):
            optimize_fuel_stops([c(1, 0, 3.0), c(2, 600, 3.0)], 900, R, MPG, origin_grace_miles=15)

    def test_no_station_near_origin_is_infeasible_when_empty(self):
        with self.assertRaises(InfeasibleTrip):
            optimize_fuel_stops([c(1, 40, 3.0)], 300, R, MPG, origin_grace_miles=15)

    def test_matches_linear_programming_optimum_on_random_routes(self):
        rng = random.Random(42)
        checked = 0
        for _ in range(300):
            total = rng.uniform(100, 3000)
            stations = [c(i, rng.uniform(0, total), round(rng.uniform(2.8, 4.5), 3))
                        for i in range(rng.randint(3, 40))]
            start = rng.choice([0.0, 120.0, 500.0])
            expected = lp_optimum(stations, total, start)
            try:
                plan = optimize_fuel_stops(stations, total, R, MPG, start_fuel_miles=start)
            except InfeasibleTrip:
                self.assertIsNone(expected)
                continue
            self.assertIsNotNone(expected)
            self.assertAlmostEqual(plan.total_cost, expected, places=6)
            checked += 1
        self.assertGreater(checked, 50)


class StopCostSelectionTests(SimpleTestCase):
    def _route(self, seed=7, n=120, total=2800.0):
        rng = random.Random(seed)
        stations = [c(i, rng.uniform(0, total), round(rng.uniform(2.9, 3.6), 3)) for i in range(n)]
        stations.append(c(-1, 0.0, 3.3))
        return stations, total

    def test_zero_stop_cost_keeps_optimal_cost(self):
        stations, total = self._route()
        best = optimize_fuel_stops(stations, total, R, MPG, origin_grace_miles=15)
        chosen = select_stops(stations, total, R, MPG, 0.0, origin_grace_miles=15)
        plan = optimize_fuel_stops(chosen, total, R, MPG, origin_grace_miles=15)
        # Discretised to 0.1 gal: within a few cents of the exact optimum.
        self.assertLess(plan.total_cost - best.total_cost, 1.0)

    def test_higher_stop_cost_means_fewer_stops(self):
        stations, total = self._route()
        stops = []
        for stop_cost in (0.5, 5, 50):
            chosen = select_stops(stations, total, R, MPG, stop_cost, origin_grace_miles=15)
            stops.append(len(optimize_fuel_stops(chosen, total, R, MPG, origin_grace_miles=15).purchases))
        self.assertEqual(stops, sorted(stops, reverse=True))
        self.assertLessEqual(stops[-1], int(np.ceil(total / R)) + 1)


class DetourTests(SimpleTestCase):
    """Stop cost + detour fuel: DP choice vs. brute force over every subset of stations."""

    def _brute_force(self, stations, total, stop_cost):
        best = float('inf')
        for mask in range(1, 1 << len(stations)):
            subset = [s for i, s in enumerate(stations) if mask >> i & 1]
            try:
                plan = plan_purchases(subset, total, R, MPG, origin_grace_miles=15)
            except InfeasibleTrip:
                continue
            best = min(best, plan.total_cost + stop_cost * len(plan.purchases))
        return best

    def test_dp_matches_brute_force(self):
        rng = random.Random(3)
        checked = 0
        for _ in range(40):
            total = rng.uniform(600, 1300)
            stations = [Candidate(0, 0.0, round(rng.uniform(3.0, 3.6), 3), rng.choice([0.5, 4.0]))]
            stations += [Candidate(i, rng.uniform(0, total), round(rng.uniform(2.6, 3.6), 3),
                                   rng.choice([0.5, 0.5, 3.0, 8.0])) for i in range(1, 8)]
            stop_cost = rng.choice([0.0, 5.0])
            brute = self._brute_force(stations, total, stop_cost)
            if brute == float('inf'):
                continue
            plan = plan_purchases(select_stops(stations, total, R, MPG, stop_cost, origin_grace_miles=15),
                                  total, R, MPG, origin_grace_miles=15)
            got = plan.total_cost + stop_cost * len(plan.purchases)
            self.assertGreaterEqual(got, brute - 1e-6)
            self.assertLess(got - brute, 0.75)      # 0.1-gal discretisation
            checked += 1
        self.assertGreater(checked, 20)

    def test_detour_fuel_is_bought_and_billed(self):
        stations = [Candidate(0, 0.0, 3.0, 0.5), Candidate(1, 400.0, 3.0, 10.0)]
        plan = plan_purchases(stations, 800.0, R, MPG, origin_grace_miles=15)
        self.assertAlmostEqual(plan.detour_miles, 10.5)
        self.assertAlmostEqual(plan.total_miles, 810.5)
        self.assertAlmostEqual(plan.billed_gallons, 81.05)
        self.assertAlmostEqual(plan.total_cost, 81.05 * 3.0)
        self.assertEqual([p.candidate.mile for p in plan.purchases], [0.0, 400.0])   # real route miles

    def test_unused_stop_drops_its_detour(self):
        # Stop 1 is not needed (stop 0 can fill enough to finish): its detour is not counted.
        stations = [Candidate(0, 0.0, 3.0, 0.5), Candidate(1, 100.0, 3.5, 10.0)]
        plan = plan_purchases(stations, 300.0, R, MPG, origin_grace_miles=15)
        self.assertEqual(len(plan.purchases), 1)
        self.assertAlmostEqual(plan.detour_miles, 0.5)


class MilpComparisonTests(SimpleTestCase):
    """Larger random trips (60 stations, detours, $5 per stop) against an exact MILP (HiGHS)."""

    def _milp(self, stations, total, stop_cost, grace_gal=1.5, tank=50.0):
        from scipy.optimize import Bounds, LinearConstraint, milp
        c = sorted(stations, key=lambda s: (s.mile, s.price))
        n = len(c)
        rows, lo, hi = [], [], []

        def row(entries, low, high):
            r = np.zeros(3 * n)
            for idx, coef in entries:
                r[idx] = coef
            rows.append(r)
            lo.append(low)
            hi.append(high)

        for i, s in enumerate(c):           # vars: gallons x_i, stop y_i, fuel after f_i
            h = s.detour_miles / 2 / MPG
            gap = (s.mile - (c[i - 1].mile if i else 0.0)) / MPG - (0 if i else grace_gal)
            prev = [(2 * n + i - 1, 1)] if i else []
            row(prev + [(n + i, -h)], gap, np.inf)
            row(prev + [(n + i, -h), (i, 1)], -np.inf, tank + gap)
            row(prev + [(i, 1), (n + i, -2 * h), (2 * n + i, -1)], gap, gap)
            row([(i, 1), (n + i, -tank)], -np.inf, 0)
        row([(3 * n - 1, 1)], (total - c[-1].mile) / MPG, np.inf)
        sol = milp(np.concatenate([[s.price for s in c], [stop_cost] * n, [0] * n]),
                   constraints=LinearConstraint(np.array(rows), lo, hi),
                   integrality=np.concatenate([np.zeros(n), np.ones(n), np.zeros(n)]),
                   bounds=Bounds(np.zeros(3 * n), np.concatenate([[tank] * n, [1] * n, [tank] * n])))
        return sol.fun if sol.success else None

    def test_matches_milp_optimum(self):
        from planner.services.optimizer import prune_stops
        rng = random.Random(11)
        checked = 0
        for _ in range(15):
            total = rng.uniform(1500, 2800)
            stations = [Candidate(0, 0.0, 3.3, 0.5)] + [
                Candidate(i, rng.uniform(0, total), round(rng.uniform(2.7, 3.7), 3),
                          rng.choice([0.5, 0.5, 0.5, 2.0, 6.0, 10.0])) for i in range(1, 60)]
            exact = self._milp(stations, total, 5.0)
            if exact is None:
                continue
            chosen = select_stops(stations, total, R, MPG, 5.0, origin_grace_miles=15)
            plan = prune_stops(chosen, 5.0, total, R, MPG, origin_grace_miles=15)
            ours = sum(p.cost for p in plan.purchases) + 5.0 * len(plan.purchases)
            self.assertGreaterEqual(ours, exact - 1e-4)
            self.assertLess(ours - exact, 0.25)
            checked += 1
        self.assertGreater(checked, 10)
