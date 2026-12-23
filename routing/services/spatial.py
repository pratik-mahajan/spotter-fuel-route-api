from dataclasses import dataclass

from django.db import connection

from routing.constants import CORRIDOR_SIMPLIFY_TOLERANCE_DEG, METERS_PER_MILE
from routing.services.mileposts import MilepostIndex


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


# The full-resolution OSRM line (tens of thousands of vertices cross-country) is used
# for locating each station along the route. The corridor test and off-route distance
# use a lightly simplified copy (~50 m tolerance) since a 15-mile corridor doesn't need
# sub-street precision and geodesic distance against 30k segments is the slow part.
_CORRIDOR_SQL = """
WITH full_route AS (
    SELECT ST_GeomFromText(%s, 4326) AS geom
),
corridor AS (
    SELECT geom, ST_Simplify(geom, %s)::geography AS geog
    FROM full_route
)
SELECT
    s.opis_id,
    s.name,
    s.address,
    s.city,
    s.state,
    s.retail_price,
    s.lat,
    s.lng,
    ST_Distance(s.location, c.geog) / %s AS off_route_miles,
    ST_LineLocatePoint(c.geom, s.location::geometry) AS frac
FROM routing_fuelstation s, corridor c
WHERE ST_DWithin(s.location, c.geog, %s);
"""


def find_stations_along_route(
    linestring_wkt: str,
    mileposts: MilepostIndex,
    total_distance_miles: float,
    radius_miles: float,
) -> list[CandidateStation]:
    if total_distance_miles <= 0.0:
        return []

    radius_meters = radius_miles * METERS_PER_MILE
    with connection.cursor() as cursor:
        cursor.execute(
            _CORRIDOR_SQL,
            [linestring_wkt, CORRIDOR_SIMPLIFY_TOLERANCE_DEG, METERS_PER_MILE, radius_meters],
        )
        rows = cursor.fetchall()

    candidates = [
        CandidateStation(
            opis_id=int(row[0]),
            name=str(row[1]),
            address=str(row[2]),
            city=str(row[3]),
            state=str(row[4]),
            retail_price=float(row[5]),
            lat=float(row[6]),
            lng=float(row[7]),
            off_route_miles=float(row[8]),
            mile_marker=mileposts.miles_at_fraction(float(row[9])),
        )
        for row in rows
    ]
    candidates.sort(key=lambda c: (c.mile_marker, c.retail_price, c.opis_id))

    # Collapse stations at the exact same milepost (same city centroid) to the cheapest station
    deduped: list[CandidateStation] = []
    for candidate in candidates:
        if candidate.mile_marker <= 0.0 or candidate.mile_marker >= total_distance_miles:
            continue
        if deduped and abs(candidate.mile_marker - deduped[-1].mile_marker) < 0.01:
            continue  # sorted by price within a milepost, so the first one kept is cheapest
        deduped.append(candidate)

    return deduped
