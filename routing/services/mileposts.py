"""Convert a position along the route polyline into a driven-mile marker.

PostGIS ``ST_LineLocatePoint`` returns a *planar* fraction of the line's length
in degree space, which is not proportional to driven miles (a degree of
longitude shrinks with latitude). We precompute two cumulative-length arrays
over the route vertices, one planar (matching PostGIS) and one geodesic
(haversine), then map the planar fraction onto the geodesic distance. The
result is scaled so the last vertex lands exactly on OSRM's reported distance,
so mile markers share the same frame of reference as the trip total.
"""

from bisect import bisect_right
from math import asin, cos, hypot, radians, sin, sqrt

EARTH_RADIUS_MILES = 3958.7613


def _haversine_miles(lng1: float, lat1: float, lng2: float, lat2: float) -> float:
    phi1, phi2 = radians(lat1), radians(lat2)
    dphi = phi2 - phi1
    dlmb = radians(lng2 - lng1)
    a = sin(dphi / 2.0) ** 2 + cos(phi1) * cos(phi2) * sin(dlmb / 2.0) ** 2
    return 2.0 * EARTH_RADIUS_MILES * asin(min(1.0, sqrt(a)))


class MilepostIndex:
    def __init__(self, coordinates: list[list[float]], total_distance_miles: float) -> None:
        if len(coordinates) < 2:
            raise ValueError("Route needs at least two coordinates.")

        planar = [0.0]
        geodesic = [0.0]
        for (lng1, lat1), (lng2, lat2) in zip(coordinates, coordinates[1:]):
            planar.append(planar[-1] + hypot(lng2 - lng1, lat2 - lat1))
            geodesic.append(geodesic[-1] + _haversine_miles(lng1, lat1, lng2, lat2))

        self._planar = planar
        self._geodesic = geodesic
        self._planar_total = planar[-1]
        geodesic_total = geodesic[-1]
        self._scale = total_distance_miles / geodesic_total if geodesic_total > 0.0 else 0.0

    def miles_at_fraction(self, fraction: float) -> float:
        fraction = min(1.0, max(0.0, fraction))
        target = fraction * self._planar_total
        i = bisect_right(self._planar, target) - 1
        i = min(max(i, 0), len(self._planar) - 2)
        seg = self._planar[i + 1] - self._planar[i]
        t = (target - self._planar[i]) / seg if seg > 0.0 else 0.0
        miles = self._geodesic[i] + t * (self._geodesic[i + 1] - self._geodesic[i])
        return miles * self._scale
