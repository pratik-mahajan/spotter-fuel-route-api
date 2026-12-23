from django.test import SimpleTestCase

from routing.services.mileposts import MilepostIndex, _haversine_miles


class MilepostIndexTests(SimpleTestCase):
    def test_endpoints_map_to_zero_and_total(self):
        index = MilepostIndex([[-100.0, 40.0], [-99.0, 40.0], [-98.0, 41.0]], 200.0)
        self.assertAlmostEqual(index.miles_at_fraction(0.0), 0.0)
        self.assertAlmostEqual(index.miles_at_fraction(1.0), 200.0)

    def test_fraction_is_clamped(self):
        index = MilepostIndex([[-100.0, 40.0], [-99.0, 40.0]], 50.0)
        self.assertAlmostEqual(index.miles_at_fraction(-0.5), 0.0)
        self.assertAlmostEqual(index.miles_at_fraction(1.5), 50.0)

    def test_corrects_for_longitude_shrinking_with_latitude(self):
        # Leg 1: 1 degree north (~69 mi). Leg 2: 1 degree east at 60N (~34.5 mi).
        # Both legs are equal in degree space, so the planar midpoint (fraction 0.5) is the
        # corner, which is ~2/3 of the driven distance, not 1/2.
        coords = [[10.0, 59.0], [10.0, 60.0], [11.0, 60.0]]
        leg1 = _haversine_miles(10.0, 59.0, 10.0, 60.0)
        leg2 = _haversine_miles(10.0, 60.0, 11.0, 60.0)
        index = MilepostIndex(coords, leg1 + leg2)
        self.assertAlmostEqual(index.miles_at_fraction(0.5), leg1, places=6)
        self.assertGreater(index.miles_at_fraction(0.5) / (leg1 + leg2), 0.66)

    def test_scales_to_the_router_distance(self):
        coords = [[-100.0, 40.0], [-99.0, 40.0]]
        straight = _haversine_miles(-100.0, 40.0, -99.0, 40.0)
        index = MilepostIndex(coords, straight * 1.1)
        self.assertAlmostEqual(index.miles_at_fraction(0.5), straight * 0.55, places=6)

    def test_duplicate_vertices_do_not_break_lookup(self):
        index = MilepostIndex([[-100.0, 40.0], [-100.0, 40.0], [-99.0, 40.0]], 53.0)
        self.assertAlmostEqual(index.miles_at_fraction(0.5), 26.5, places=6)

    def test_monotonic(self):
        coords = [[-118.0 + i * 0.1, 34.0 + (i % 7) * 0.05] for i in range(200)]
        index = MilepostIndex(coords, 1500.0)
        values = [index.miles_at_fraction(f / 100) for f in range(101)]
        self.assertEqual(values, sorted(values))

    def test_rejects_degenerate_route(self):
        with self.assertRaises(ValueError):
            MilepostIndex([[-100.0, 40.0]], 10.0)
