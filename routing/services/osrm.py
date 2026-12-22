from dataclasses import dataclass

import httpx
import polyline
from django.conf import settings
from django.core.cache import cache

from routing.constants import METERS_PER_MILE, OSRM_CACHE_TTL_SECONDS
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
    coordinates: list[list[float]]  # GeoJSON [lng, lat] pairs
    linestring_wkt: str
    encoded_polyline: str


def _build_route_geometry(
    distance_meters: float,
    duration_seconds: float,
    coordinates: list[list[float]],
) -> RouteGeometry:
    linestring_wkt = "LINESTRING(" + ", ".join(f"{lng} {lat}" for lng, lat in coordinates) + ")"
    encoded = polyline.encode([(lat, lng) for lng, lat in coordinates])
    return RouteGeometry(
        distance_miles=distance_meters / METERS_PER_MILE,
        duration_minutes=duration_seconds / 60.0,
        coordinates=coordinates,
        linestring_wkt=linestring_wkt,
        encoded_polyline=encoded,
    )


_osrm_client = httpx.Client(
    transport=httpx.HTTPTransport(retries=1),
    headers={"User-Agent": settings.NOMINATIM_USER_AGENT},
    timeout=settings.HTTP_TIMEOUT_SECONDS,
)


def fetch_route(start: ResolvedLocation, finish: ResolvedLocation) -> tuple[RouteGeometry, int]:
    cache_key = (
        f"osrm:v1:{start.lat:.4f},{start.lng:.4f}:{finish.lat:.4f},{finish.lng:.4f}"
    )
    cached = cache.get(cache_key)
    if cached is not None:
        return (
            _build_route_geometry(
                cached["distance_meters"],
                cached["duration_seconds"],
                cached["coordinates"],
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
                "overview": "simplified",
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

    cache.set(
        cache_key,
        {
            "distance_meters": distance_meters,
            "duration_seconds": duration_seconds,
            "coordinates": coordinates,
        },
        timeout=OSRM_CACHE_TTL_SECONDS,
    )

    return _build_route_geometry(distance_meters, duration_seconds, coordinates), 1
