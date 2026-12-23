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
from routing.errors import ApiError, InfeasibleRouteError
from routing.services.geocoding import ResolvedLocation, resolve_location
from routing.services.geojson import build_route_geojson
from routing.services.mileposts import MilepostIndex
from routing.services.optimizer import FuelPlan, FuelStop, optimize_fuel_stops
from routing.services.osrm import RouteGeometry, fetch_route
from routing.services.spatial import find_stations_along_route


@csrf_exempt
def route_optimize_view(request: HttpRequest) -> JsonResponse:
    if request.method != "POST":
        return JsonResponse({"error": "Method not allowed. Use POST."}, status=405)

    try:
        start, finish, reserve_miles = _parse_request(request)
        cache_key = _response_cache_key(start, finish, reserve_miles)
        body, external_calls = cache.get(cache_key), 0
        cached = body is not None
        if not cached:
            body, external_calls = _build_response(start, finish, reserve_miles)
            cache.set(cache_key, body, timeout=ROUTE_RESPONSE_CACHE_TTL_SECONDS)
    except ApiError as exc:
        return JsonResponse({"error": str(exc)}, status=exc.status_code)

    meta = {"cached": cached, "external_api_calls": external_calls}
    return JsonResponse({**body, "meta": meta})


def _parse_request(request: HttpRequest) -> tuple[Any, Any, float]:
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ApiError("Request body must be valid JSON.") from None

    if not isinstance(payload, dict):
        raise ApiError("JSON body must be an object.")
    if "start" not in payload or "finish" not in payload:
        raise ApiError("Both 'start' and 'finish' fields are required.")

    try:
        reserve_miles = float(payload.get("reserve_miles", 0))
    except (TypeError, ValueError):
        raise ApiError("'reserve_miles' must be a valid number.") from None
    if not 0.0 <= reserve_miles < MAX_RANGE_MILES:
        raise ApiError(f"'reserve_miles' must be between 0 and {int(MAX_RANGE_MILES) - 1}.")

    return payload["start"], payload["finish"], reserve_miles


def _response_cache_key(start: Any, finish: Any, reserve_miles: float) -> str:
    canonical = json.dumps(
        {
            "start": start.strip().lower() if isinstance(start, str) else start,
            "finish": finish.strip().lower() if isinstance(finish, str) else finish,
            "reserve_miles": round(reserve_miles, 3),
        },
        sort_keys=True,
    )
    return f"route_resp:v2:{hashlib.sha256(canonical.encode('utf-8')).hexdigest()}"


def _build_response(
    raw_start: Any, raw_finish: Any, reserve_miles: float
) -> tuple[dict[str, Any], int]:
    start, start_calls = resolve_location(raw_start, "start")
    finish, finish_calls = resolve_location(raw_finish, "finish")
    route, route_calls = fetch_route(start, finish)
    plan, corridor_miles = _plan_with_adaptive_corridor(route, reserve_miles)
    fuel_stops = [_serialize_stop(stop) for stop in plan.stops]

    body = {
        "route": {
            "start": _serialize_location(start),
            "finish": _serialize_location(finish),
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
        "fuel_stops": fuel_stops,
        "map_geojson": build_route_geojson(route, start, finish, fuel_stops),
    }
    return body, start_calls + finish_calls + route_calls


def _plan_with_adaptive_corridor(
    route: RouteGeometry, reserve_miles: float
) -> tuple[FuelPlan, float]:
    distance = route.distance_miles
    if distance <= MAX_RANGE_MILES - reserve_miles:
        return optimize_fuel_stops([], distance, reserve_miles), DEFAULT_CORRIDOR_MILES

    mileposts = MilepostIndex(route.coordinates, distance)

    def plan_within(corridor_miles: float) -> tuple[FuelPlan, float]:
        stations = find_stations_along_route(
            route.linestring_wkt, mileposts, distance, corridor_miles
        )
        return optimize_fuel_stops(stations, distance, reserve_miles), corridor_miles

    try:
        return plan_within(DEFAULT_CORRIDOR_MILES)
    except InfeasibleRouteError:
        return plan_within(WIDENED_CORRIDOR_MILES)


def _serialize_location(location: ResolvedLocation) -> dict[str, Any]:
    return {
        "label": location.label,
        "lat": round(location.lat, 6),
        "lng": round(location.lng, 6),
        "resolved_via": location.source,
    }


def _serialize_stop(stop: FuelStop) -> dict[str, Any]:
    station = stop.station
    return {
        "stop_number": stop.stop_number,
        "opis_id": station.opis_id,
        "name": station.name,
        "address": station.address,
        "city": station.city,
        "state": station.state,
        "coordinates": {"lat": round(station.lat, 6), "lng": round(station.lng, 6)},
        "mile_marker": round(station.mile_marker, 2),
        "off_route_miles": round(station.off_route_miles, 2),
        "price_per_gallon": round(station.retail_price, 4),
        "gallons_purchased": round(stop.gallons_purchased, 2),
        "cost_usd": round(stop.cost_usd, 2),
    }
