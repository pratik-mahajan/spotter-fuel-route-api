import hashlib
import json
from typing import Any

from django.core.cache import cache
from django.http import HttpRequest, JsonResponse
from django.views.decorators.csrf import csrf_exempt

from routing.constants import (
    DEFAULT_CORRIDOR_MILES,
    MAX_RANGE_MILES,
    MPG,
    ROUTE_RESPONSE_CACHE_TTL_SECONDS,
    WIDENED_CORRIDOR_MILES,
)
from routing.services.geocoding import LocationValidationError, resolve_location
from routing.services.geojson import build_route_geojson
from routing.services.optimizer import FuelPlan, InfeasibleRouteError, optimize_fuel_stops
from routing.services.mileposts import MilepostIndex
from routing.services.osrm import RouteGeometry, RoutingError, fetch_route
from routing.services.spatial import find_stations_along_route


def _response_cache_key(start_raw: Any, finish_raw: Any, reserve_miles: float) -> str:
    canonical = json.dumps(
        {
            "start": start_raw.strip().lower() if isinstance(start_raw, str) else start_raw,
            "finish": finish_raw.strip().lower() if isinstance(finish_raw, str) else finish_raw,
            "reserve_miles": round(reserve_miles, 3),
        },
        sort_keys=True,
    )
    return f"route_resp:v2:{hashlib.sha256(canonical.encode('utf-8')).hexdigest()}"


def _plan_with_adaptive_corridor(
    route: RouteGeometry,
    reserve_miles: float,
) -> tuple[FuelPlan, float]:
    distance_miles = route.distance_miles
    usable_range = MAX_RANGE_MILES - reserve_miles
    if distance_miles <= usable_range:
        return (
            optimize_fuel_stops([], distance_miles, reserve_miles=reserve_miles),
            DEFAULT_CORRIDOR_MILES,
        )

    mileposts = MilepostIndex(route.coordinates, distance_miles)
    candidates = find_stations_along_route(
        route.linestring_wkt, mileposts, distance_miles, DEFAULT_CORRIDOR_MILES
    )
    try:
        return (
            optimize_fuel_stops(candidates, distance_miles, reserve_miles=reserve_miles),
            DEFAULT_CORRIDOR_MILES,
        )
    except InfeasibleRouteError:
        widened = find_stations_along_route(
            route.linestring_wkt, mileposts, distance_miles, WIDENED_CORRIDOR_MILES
        )
        return (
            optimize_fuel_stops(widened, distance_miles, reserve_miles=reserve_miles),
            WIDENED_CORRIDOR_MILES,
        )


@csrf_exempt
def route_optimize_view(request: HttpRequest) -> JsonResponse:
    if request.method != "POST":
        return JsonResponse({"error": "Method not allowed. Use POST."}, status=405)

    try:
        payload = json.loads(request.body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return JsonResponse({"error": "Request body must be valid JSON."}, status=400)

    if not isinstance(payload, dict):
        return JsonResponse({"error": "JSON body must be an object."}, status=400)

    if "start" not in payload or "finish" not in payload:
        return JsonResponse(
            {"error": "Both 'start' and 'finish' fields are required."},
            status=400,
        )

    raw_reserve = payload.get("reserve_miles", 0)
    try:
        reserve_miles = float(raw_reserve)
    except (TypeError, ValueError):
        return JsonResponse({"error": "'reserve_miles' must be a valid number."}, status=400)

    if reserve_miles < 0.0 or reserve_miles >= MAX_RANGE_MILES:
        return JsonResponse(
            {"error": f"'reserve_miles' must be between 0 and {int(MAX_RANGE_MILES) - 1}."},
            status=400,
        )

    cache_key = _response_cache_key(payload["start"], payload["finish"], reserve_miles)
    cached_body = cache.get(cache_key)
    if cached_body is not None:
        response_data = {
            **cached_body,
            "meta": {
                "cached": True,
                "external_api_calls": 0,
            },
        }
        return JsonResponse(response_data, status=200)

    try:
        start_loc, start_calls = resolve_location(payload["start"], "start")
        finish_loc, finish_calls = resolve_location(payload["finish"], "finish")
        route, route_calls = fetch_route(start_loc, finish_loc)
        plan, corridor_miles = _plan_with_adaptive_corridor(route, reserve_miles)
    except LocationValidationError as exc:
        return JsonResponse({"error": exc.message}, status=exc.status_code)
    except RoutingError as exc:
        return JsonResponse({"error": exc.message}, status=exc.status_code)
    except InfeasibleRouteError as exc:
        return JsonResponse({"error": str(exc)}, status=422)

    external_calls = start_calls + finish_calls + route_calls
    fuel_stops_data = [
        {
            "stop_number": stop.stop_number,
            "opis_id": stop.station.opis_id,
            "name": stop.station.name,
            "address": stop.station.address,
            "city": stop.station.city,
            "state": stop.station.state,
            "coordinates": {
                "lat": round(stop.station.lat, 6),
                "lng": round(stop.station.lng, 6),
            },
            "mile_marker": round(stop.station.mile_marker, 2),
            "off_route_miles": round(stop.station.off_route_miles, 2),
            "price_per_gallon": round(stop.station.retail_price, 4),
            "gallons_purchased": round(stop.gallons_purchased, 2),
            "cost_usd": round(stop.cost_usd, 2),
        }
        for stop in plan.stops
    ]

    base_body = {
        "route": {
            "start": {
                "label": start_loc.label,
                "lat": round(start_loc.lat, 6),
                "lng": round(start_loc.lng, 6),
                "resolved_via": start_loc.source,
            },
            "finish": {
                "label": finish_loc.label,
                "lat": round(finish_loc.lat, 6),
                "lng": round(finish_loc.lng, 6),
                "resolved_via": finish_loc.source,
            },
            "distance_miles": round(route.distance_miles, 2),
            "duration_minutes": round(route.duration_minutes, 1),
            "corridor_miles_used": corridor_miles,
            "polyline": route.encoded_polyline,
        },
        "fuel_summary": {
            "total_fuel_cost_usd": round(plan.total_fuel_cost_usd, 2),
            "fuel_purchased_gallons": round(plan.fuel_purchased_gallons, 2),
            "total_fuel_consumed_gallons": round(plan.total_fuel_consumed_gallons, 2),
            "starting_fuel_gallons": round(plan.starting_fuel_gallons, 2),
            "mpg": MPG,
            "max_range_miles": MAX_RANGE_MILES,
            "reserve_miles": reserve_miles,
            "effective_range_miles": plan.effective_range_miles,
            "stops_count": len(plan.stops),
        },
        "fuel_stops": fuel_stops_data,
        "map_geojson": build_route_geojson(route, start_loc, finish_loc, plan.stops),
    }

    cache.set(cache_key, base_body, timeout=ROUTE_RESPONSE_CACHE_TTL_SECONDS)

    return JsonResponse(
        {
            **base_body,
            "meta": {
                "cached": False,
                "external_api_calls": external_calls,
            },
        },
        status=200,
    )
