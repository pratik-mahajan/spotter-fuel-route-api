from dataclasses import dataclass

import httpx
import polyline
from django.conf import settings
from django.core.cache import cache

from routing.constants import (
    DISPLAY_SIMPLIFY_TOLERANCE_DEG,
    METERS_PER_MILE,
    OSRM_CACHE_TTL_SECONDS,
)
from routing.services.geocoding import ResolvedLocation


class RoutingError(Exception):
    def __init__(self, message: str, status_code: int = 502) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


@dataclass(frozen=True)
class RouteGeometry:
    distance_miles: float
    duration_minutes: float
    coordinates: list[list[float]]  # full-resolution GeoJSON [lng, lat] pairs, used for all math
    linestring_wkt: str
    display_coordinates: list[list[float]]  # simplified copy for the map / response payload
    encoded_polyline: str  # encodes display_coordinates


def simplify_coordinates(coordinates: list[list[float]], tolerance: float) -> list[list[float]]:
    """Iterative Douglas-Peucker. Only used to shrink the response payload, never for distances."""
    n = len(coordinates)
    if n <= 2:
        return list(coordinates)

    keep = [False] * n
    keep[0] = keep[-1] = True
    tol_sq = tolerance * tolerance
    stack = [(0, n - 1)]
    while stack:
        first, last = stack.pop()
        ax, ay = coordinates[first]
        bx, by = coordinates[last]
        dx, dy = bx - ax, by - ay
        seg_sq = dx * dx + dy * dy
        max_sq, index = -1.0, -1
        for i in range(first + 1, last):
            px, py = coordinates[i]
            if seg_sq == 0.0:
                d_sq = (px - ax) ** 2 + (py - ay) ** 2
            else:
                t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / seg_sq))
                d_sq = (px - ax - t * dx) ** 2 + (py - ay - t * dy) ** 2
            if d_sq > max_sq:
                max_sq, index = d_sq, i
        if index != -1 and max_sq > tol_sq:
            keep[index] = True
            stack.append((first, index))
            stack.append((index, last))

    return [c for c, k in zip(coordinates, keep) if k]


def _build_route_geometry(
    distance_meters: float,
    duration_seconds: float,
    coordinates: list[list[float]],
    encoded_display: str | None = None,
) -> RouteGeometry:
    linestring_wkt = "LINESTRING(" + ", ".join(f"{lng} {lat}" for lng, lat in coordinates) + ")"
    if encoded_display is None:
        display = simplify_coordinates(coordinates, DISPLAY_SIMPLIFY_TOLERANCE_DEG)
        encoded = polyline.encode([(lat, lng) for lng, lat in display])
    else:
        encoded = encoded_display
        display = [[lng, lat] for lat, lng in polyline.decode(encoded)]
    return RouteGeometry(
        distance_miles=distance_meters / METERS_PER_MILE,
        duration_minutes=duration_seconds / 60.0,
        coordinates=coordinates,
        linestring_wkt=linestring_wkt,
        display_coordinates=display,
        encoded_polyline=encoded,
    )


_osrm_client = httpx.Client(
    transport=httpx.HTTPTransport(retries=1),
    headers={"User-Agent": settings.NOMINATIM_USER_AGENT},
    timeout=settings.HTTP_TIMEOUT_SECONDS,
)


def fetch_route(start: ResolvedLocation, finish: ResolvedLocation) -> tuple[RouteGeometry, int]:
    cache_key = (
        f"osrm:v2:{start.lat:.4f},{start.lng:.4f}:{finish.lat:.4f},{finish.lng:.4f}"
    )
    cached = cache.get(cache_key)
    if cached is not None:
        return (
            _build_route_geometry(
                cached["distance_meters"],
                cached["duration_seconds"],
                [[lng, lat] for lat, lng in polyline.decode(cached["polyline6"], 6)],
                cached["display_polyline"],
            ),
            0,
        )

    url = (
        f"{settings.OSRM_BASE_URL}/route/v1/driving/"
        f"{start.lng},{start.lat};{finish.lng},{finish.lat}"
    )
    try:
        response = _osrm_client.get(
            url,
            params={
                # "simplified" returns ~50 points for a cross-country trip, which cuts
                # corners and understates mile markers by ~6%. Full geometry is required
                # for mileposts to line up with OSRM's reported distance.
                "overview": "full",
                "geometries": "geojson",
            },
        )
        response.raise_for_status()
        data = response.json()
    except httpx.HTTPError as exc:
        raise RoutingError(f"Routing service request failed: {exc}", status_code=502) from exc

    code = data.get("code")
    routes = data.get("routes") or []
    if code == "NoRoute" or not routes:
        raise RoutingError(
            "No drivable route found between start and finish locations.",
            status_code=422,
        )
    if code != "Ok":
        raise RoutingError(
            f"Routing service returned error: {data.get('message') or code}",
            status_code=502,
        )

    primary = routes[0]
    coordinates = primary["geometry"]["coordinates"]
    if len(coordinates) < 2:
        raise RoutingError("Routing service returned invalid route geometry.", status_code=502)

    distance_meters = float(primary["distance"])
    duration_seconds = float(primary["duration"])

    route = _build_route_geometry(distance_meters, duration_seconds, coordinates)
    cache.set(
        cache_key,
        {
            "distance_meters": distance_meters,
            "duration_seconds": duration_seconds,
            "polyline6": polyline.encode([(lat, lng) for lng, lat in coordinates], 6),
            "display_polyline": route.encoded_polyline,
        },
        timeout=OSRM_CACHE_TTL_SECONDS,
    )

    return route, 1
