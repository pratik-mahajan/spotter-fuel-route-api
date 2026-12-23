from typing import Any

from routing.services.geocoding import ResolvedLocation
from routing.services.osrm import RouteGeometry


def _feature(geometry_type: str, coordinates: list, **properties: Any) -> dict[str, Any]:
    return {
        "type": "Feature",
        "geometry": {"type": geometry_type, "coordinates": coordinates},
        "properties": properties,
    }


def build_route_geojson(
    route: RouteGeometry,
    start: ResolvedLocation,
    finish: ResolvedLocation,
    fuel_stops: list[dict[str, Any]],
) -> dict[str, Any]:
    """``fuel_stops`` are the serialized stops from the response body."""
    features = [
        _feature(
            "LineString",
            route.display_coordinates,
            role="route",
            distance_miles=round(route.distance_miles, 2),
            duration_minutes=round(route.duration_minutes, 1),
        ),
        _feature("Point", [start.lng, start.lat], role="start", label=start.label),
        _feature("Point", [finish.lng, finish.lat], role="finish", label=finish.label),
    ]
    for stop in fuel_stops:
        properties = {key: value for key, value in stop.items() if key != "coordinates"}
        point = [stop["coordinates"]["lng"], stop["coordinates"]["lat"]]
        features.append(_feature("Point", point, role="fuel_stop", **properties))

    return {"type": "FeatureCollection", "features": features}
