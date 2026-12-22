from dataclasses import dataclass

from django.db import connection

from routing.constants import METERS_PER_MILE


@dataclass(frozen=True)
class CandidateStation:
    opis_id: int
    name: str
    address: str
    city: str
    state: str
    retail_price: float
    lat: float
    lng: float
    mile_marker: float
    off_route_miles: float


_CORRIDOR_SQL = """
WITH route AS (
    SELECT ST_GeomFromText(%s, 4326) AS geom
),
matched AS (
    SELECT
        s.opis_id,
        s.name,
        s.address,
        s.city,
        s.state,
        s.retail_price,
        s.lat,
        s.lng,
        ST_Distance(s.location, route.geom::geography) / %s AS off_route_miles,
        LEAST(1.0, GREATEST(0.0, ST_LineLocatePoint(route.geom, s.location::geometry))) AS frac,
        route.geom AS route_geom
    FROM routing_fuelstation s, route
    WHERE ST_DWithin(s.location, route.geom::geography, %s)
)
SELECT
    opis_id,
    name,
    address,
    city,
    state,
    retail_price,
    lat,
    lng,
    off_route_miles,
    ST_Length(ST_LineSubstring(route_geom, 0.0, frac)::geography) / %s AS mile_marker
FROM matched
ORDER BY mile_marker ASC, retail_price ASC, opis_id ASC;
"""


def find_stations_along_route(
    linestring_wkt: str,
    total_distance_miles: float,
    radius_miles: float,
) -> list[CandidateStation]:
    if total_distance_miles <= 0.0:
        return []

    radius_meters = radius_miles * METERS_PER_MILE
    with connection.cursor() as cursor:
        cursor.execute(
            _CORRIDOR_SQL,
            [linestring_wkt, METERS_PER_MILE, radius_meters, METERS_PER_MILE],
        )
        rows = cursor.fetchall()

    # Collapse stations at the exact same milepost (same city centroid) to the cheapest station
    deduped: list[CandidateStation] = []
    for row in rows:
        mile_marker = float(row[9])
        if mile_marker <= 0.0 or mile_marker >= total_distance_miles:
            continue

        candidate = CandidateStation(
            opis_id=int(row[0]),
            name=str(row[1]),
            address=str(row[2]),
            city=str(row[3]),
            state=str(row[4]),
            retail_price=float(row[5]),
            lat=float(row[6]),
            lng=float(row[7]),
            off_route_miles=float(row[8]),
            mile_marker=mile_marker,
        )

        if deduped and abs(candidate.mile_marker - deduped[-1].mile_marker) < 0.01:
            if (candidate.retail_price, candidate.opis_id) < (
                deduped[-1].retail_price,
                deduped[-1].opis_id,
            ):
                deduped[-1] = candidate
            continue

        deduped.append(candidate)

    return deduped
