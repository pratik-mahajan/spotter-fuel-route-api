import json
from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from routing.services.osrm import _build_route_geometry
from routing.tests.helpers import LOCMEM_CACHE, station

# Straight line due east along 40N; ~1,200 miles long according to the "router".
ROUTE = _build_route_geometry(
    distance_meters=1200 * 1609.344,
    duration_seconds=20 * 3600,
    coordinates=[[-110.0 + i * 0.01, 40.0] for i in range(2000)],
)


@override_settings(CACHES=LOCMEM_CACHE, ALLOWED_HOSTS=["testserver"])
class RouteViewTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def post(self, body):
        return self.client.post("/api/route/", json.dumps(body), content_type="application/json")

    def test_rejects_get(self):
        self.assertEqual(self.client.get("/api/route/").status_code, 405)

    def test_rejects_bad_json_and_missing_fields(self):
        bad = self.client.post("/api/route/", "{nope", content_type="application/json")
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(self.post({"start": "Denver, CO"}).status_code, 400)

    def test_rejects_out_of_range_reserve(self):
        for reserve in (-1, 500, float("nan")):
            body = {"start": "Denver, CO", "finish": "Chicago, IL", "reserve_miles": reserve}
            self.assertEqual(self.post(body).status_code, 400)

    def test_rejects_non_contiguous_location(self):
        response = self.post({"start": "Honolulu, HI", "finish": "Denver, CO"})
        self.assertEqual(response.status_code, 422)

    @mock.patch("routing.views.find_stations_along_route")
    @mock.patch("routing.views.fetch_route", return_value=(ROUTE, 1))
    def test_happy_path_shape_and_cache(self, fetch_route, find_stations):
        find_stations.return_value = [station(1, 300, 3.5), station(2, 450, 3.1), station(3, 900, 3.3)]
        body = {"start": "Denver, CO", "finish": "Chicago, IL"}

        first = self.post(body)
        self.assertEqual(first.status_code, 200, first.content)
        data = first.json()
        self.assertEqual(data["meta"], {"cached": False, "external_api_calls": 1})
        self.assertEqual(data["route"]["distance_miles"], 1200.0)
        self.assertEqual(data["route"]["corridor_miles_used"], 15.0)
        self.assertEqual(data["fuel_summary"]["stops_count"], len(data["fuel_stops"]))
        self.assertGreater(data["fuel_summary"]["total_fuel_cost_usd"], 0)
        roles = [f["properties"]["role"] for f in data["map_geojson"]["features"]]
        self.assertEqual(roles[:3], ["route", "start", "finish"])
        self.assertEqual(roles.count("fuel_stop"), len(data["fuel_stops"]))
        # Map payload is the thinned line, not the 2,000-vertex original.
        self.assertLess(len(data["map_geojson"]["features"][0]["geometry"]["coordinates"]), 10)

        second = self.post(body)
        self.assertEqual(second.json()["meta"], {"cached": True, "external_api_calls": 0})
        self.assertEqual(fetch_route.call_count, 1)

    @mock.patch("routing.views.find_stations_along_route")
    @mock.patch("routing.views.fetch_route", return_value=(ROUTE, 1))
    def test_widens_corridor_only_when_narrow_one_is_infeasible(self, fetch_route, find_stations):
        narrow = [station(1, 300, 3.5)]  # 900-mile gap after it
        wide = [station(1, 300, 3.5), station(2, 700, 3.2)]
        find_stations.side_effect = [narrow, wide]

        response = self.post({"start": "Denver, CO", "finish": "Chicago, IL"})

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["route"]["corridor_miles_used"], 30.0)
        radii = [c.args[3] for c in find_stations.call_args_list]
        self.assertEqual(radii, [15.0, 30.0])

    @mock.patch("routing.views.find_stations_along_route", return_value=[])
    @mock.patch("routing.views.fetch_route", return_value=(ROUTE, 1))
    def test_infeasible_route_is_422(self, fetch_route, find_stations):
        response = self.post({"start": "Denver, CO", "finish": "Chicago, IL"})
        self.assertEqual(response.status_code, 422)
        self.assertIn("No fuel station", response.json()["error"])

    @mock.patch("routing.views.find_stations_along_route")
    @mock.patch("routing.views.fetch_route")
    def test_short_trip_skips_station_lookup(self, fetch_route, find_stations):
        short = _build_route_geometry(300 * 1609.344, 5 * 3600, [[-105.0, 39.7], [-100.0, 39.7]])
        fetch_route.return_value = (short, 1)
        response = self.post({"start": "Denver, CO", "finish": "Chicago, IL"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["fuel_stops"], [])
        find_stations.assert_not_called()
