from typing import Any

from routing.services.geocoding import ResolvedLocation
from routing.services.optimizer import FuelStop
from routing.services.osrm import RouteGeometry


def build_route_geojson(
    route: RouteGeometry,
    start: ResolvedLocation,
    finish: ResolvedLocation,
    stops: list[FuelStop],
) -> dict[str, Any]:
    features: list[dict[str, Any]] = [
        {
            "type": "Feature",
            "geometry": {
                "type": "LineString",
                "coordinates": route.display_coordinates,
            },
            "properties": {
                "role": "route",
                "distance_miles": round(route.distance_miles, 2),
                "duration_minutes": round(route.duration_minutes, 1),
            },
        },
        {
            "type": "Feature",
            "geometry": {
                "type": "Point",
                "coordinates": [start.lng, start.lat],
            },
            "properties": {
                "role": "start",
                "label": start.label,
            },
        },
        {
            "type": "Feature",
            "geometry": {
                "type": "Point",
                "coordinates": [finish.lng, finish.lat],
            },
            "properties": {
                "role": "finish",
                "label": finish.label,
            },
        },
    ]

    for stop in stops:
        station = stop.station
        features.append(
            {
                "type": "Feature",
                "geometry": {
                    "type": "Point",
                    "coordinates": [station.lng, station.lat],
                },
                "properties": {
                    "role": "fuel_stop",
                    "stop_number": stop.stop_number,
                    "opis_id": station.opis_id,
                    "name": station.name,
                    "address": station.address,
                    "city": station.city,
                    "state": station.state,
                    "price_per_gallon": round(station.retail_price, 4),
                    "gallons_purchased": round(stop.gallons_purchased, 2),
                    "cost_usd": round(stop.cost_usd, 2),
                    "mile_marker": round(station.mile_marker, 2),
                    "off_route_miles": round(station.off_route_miles, 2),
                },
            }
        )

    return {
        "type": "FeatureCollection",
        "features": features,
    }
