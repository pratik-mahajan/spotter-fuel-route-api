from django.db import connection
from django.test import TestCase

from routing.models import FuelStation
from routing.services.mileposts import MilepostIndex
from routing.services.spatial import find_stations_along_route

# Due east along 40N from -100 to -98: ~106 miles. Many vertices, like a real OSRM line.
COORDS = [[-100.0 + i * 0.001, 40.0] for i in range(2001)]
WKT = "LINESTRING(" + ", ".join(f"{lng} {lat}" for lng, lat in COORDS) + ")"
TOTAL_MILES = 106.0


class CorridorQueryTests(TestCase):
    """Runs against PostGIS (docker compose up -d)."""

    @classmethod
    def setUpTestData(cls):
        rows = [
            # opis_id, lng, lat, price
            (1, -99.5, 40.0, 3.50),    # on the route, ~1/4 of the way
            (2, -99.0, 40.1, 3.40),    # ~7 miles north of the midpoint
            (3, -99.0, 40.1, 3.10),    # same point, cheaper -> wins the dedupe
            (4, -98.5, 40.5, 3.00),    # ~35 miles off-route: outside 15, outside 30
            (5, -98.5, 40.3, 3.00),    # ~21 miles off-route: outside 15, inside 30
            (6, -101.0, 40.0, 2.00),   # before the start
        ]
        for opis_id, lng, lat, price in rows:
            FuelStation.objects.create(
                opis_id=opis_id, name=f"S{opis_id}", address="", city="C", state="NE",
                retail_price=price, lat=lat, lng=lng,
            )
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE routing_fuelstation SET location = ST_SetSRID(ST_MakePoint(lng, lat), 4326)::geography"
            )

    def find(self, radius):
        return find_stations_along_route(WKT, MilepostIndex(COORDS, TOTAL_MILES), TOTAL_MILES, radius)

    def test_corridor_filters_by_distance_and_orders_by_milepost(self):
        self.assertEqual([s.opis_id for s in self.find(15)], [1, 3])
        self.assertEqual([s.opis_id for s in self.find(30)], [1, 3, 5])

    def test_mile_markers_and_off_route_distance(self):
        first, second = self.find(15)
        self.assertAlmostEqual(first.mile_marker, TOTAL_MILES * 0.25, delta=0.1)
        # The synthetic line follows a parallel, which simplifies to one 106-mile segment; as a
        # geography that is a great circle bowing ~0.2 mi north. Real road lines have short segments.
        self.assertAlmostEqual(first.off_route_miles, 0.0, delta=0.3)
        self.assertAlmostEqual(second.mile_marker, TOTAL_MILES * 0.5, delta=0.1)
        self.assertAlmostEqual(second.off_route_miles, 6.9, delta=0.4)
        self.assertAlmostEqual(second.retail_price, 3.10)
