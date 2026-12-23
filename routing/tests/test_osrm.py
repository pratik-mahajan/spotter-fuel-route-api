from unittest import mock

import httpx
from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from routing.services import osrm
from routing.services.geocoding import ResolvedLocation
from routing.tests.helpers import LOCMEM_CACHE

START = ResolvedLocation(label="A", lat=34.05, lng=-118.24, source="test")
FINISH = ResolvedLocation(label="B", lat=36.17, lng=-115.14, source="test")

# A wiggly line: lots of vertices that a 50 m tolerance should mostly drop.
COORDS = [[-118.24 + i * 0.001, 34.05 + (0.00001 if i % 2 else 0.0)] for i in range(3101)]


def _osrm_response(payload: dict, status: int = 200) -> httpx.Response:
    return httpx.Response(status, json=payload, request=httpx.Request("GET", "http://osrm"))


OK_PAYLOAD = {
    "code": "Ok",
    "routes": [{"distance": 1609.344 * 200, "duration": 3 * 3600, "geometry": {"coordinates": COORDS}}],
}


class SimplifyCoordinatesTests(SimpleTestCase):
    def test_keeps_endpoints_and_drops_collinear_noise(self):
        out = osrm.simplify_coordinates(COORDS, 0.0005)
        self.assertEqual(out[0], COORDS[0])
        self.assertEqual(out[-1], COORDS[-1])
        self.assertLess(len(out), 10)

    def test_keeps_real_corners(self):
        corner = [[0.0, 0.0], [1.0, 0.0], [1.0, 1.0]]
        self.assertEqual(osrm.simplify_coordinates(corner, 0.0005), corner)

    def test_short_input_returned_as_is(self):
        self.assertEqual(osrm.simplify_coordinates([[0.0, 0.0]], 0.1), [[0.0, 0.0]])


@override_settings(CACHES=LOCMEM_CACHE)
class FetchRouteTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def test_requests_full_geometry_and_keeps_every_vertex_for_math(self):
        with mock.patch.object(osrm._osrm_client, "get", return_value=_osrm_response(OK_PAYLOAD)) as get:
            route, calls = osrm.fetch_route(START, FINISH)

        self.assertEqual(calls, 1)
        self.assertEqual(get.call_args.kwargs["params"]["overview"], "full")
        self.assertEqual(len(route.coordinates), len(COORDS))
        self.assertTrue(route.linestring_wkt.startswith("LINESTRING(-118.24 34.05"))
        self.assertLess(len(route.display_coordinates), len(route.coordinates))
        self.assertAlmostEqual(route.distance_miles, 200.0)
        self.assertAlmostEqual(route.duration_minutes, 180.0)

    def test_second_call_is_served_from_cache(self):
        with mock.patch.object(osrm._osrm_client, "get", return_value=_osrm_response(OK_PAYLOAD)) as get:
            first, _ = osrm.fetch_route(START, FINISH)
            second, calls = osrm.fetch_route(START, FINISH)

        self.assertEqual(get.call_count, 1)
        self.assertEqual(calls, 0)
        self.assertEqual(len(second.coordinates), len(first.coordinates))
        self.assertEqual(second.encoded_polyline, first.encoded_polyline)
        for (a_lng, a_lat), (b_lng, b_lat) in zip(first.coordinates, second.coordinates):
            self.assertAlmostEqual(a_lng, b_lng, places=5)
            self.assertAlmostEqual(a_lat, b_lat, places=5)

    def test_no_route_maps_to_422(self):
        with mock.patch.object(
            osrm._osrm_client, "get", return_value=_osrm_response({"code": "NoRoute"}, status=400)
        ):
            with self.assertRaises(osrm.RoutingError) as ctx:
                osrm.fetch_route(START, FINISH)
        self.assertEqual(ctx.exception.status_code, 422)

    def test_other_osrm_errors_map_to_502(self):
        for payload, status in [({"code": "InvalidQuery"}, 400), ({}, 503)]:
            with self.subTest(status=status), mock.patch.object(
                osrm._osrm_client, "get", return_value=_osrm_response(payload, status)
            ):
                with self.assertRaises(osrm.RoutingError) as ctx:
                    osrm.fetch_route(START, FINISH)
                self.assertEqual(ctx.exception.status_code, 502)

    def test_upstream_failure_maps_to_502(self):
        with mock.patch.object(osrm._osrm_client, "get", side_effect=httpx.ConnectError("boom")):
            with self.assertRaises(osrm.RoutingError) as ctx:
                osrm.fetch_route(START, FINISH)
        self.assertEqual(ctx.exception.status_code, 502)
