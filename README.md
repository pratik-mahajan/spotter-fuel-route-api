# Spotter Fuel Route Optimizer API

A fast Django API backed by PostGIS and Redis that takes start and finish locations within the contiguous USA, computes the driving route in a single OSRM call, finds cost-optimal fuel stops along the route using PostGIS spatial indexing, and returns the route + stops as GeoJSON along with total fuel spend.

## Key Design Decisions

- **Dataset Cleaning (`data/geocoded_fuel_stations.csv`):** Filtered the raw OPIS CSV (8,151 rows) to the **48 contiguous US states** (6,626 unique `OPIS Truckstop ID`s), trimmed whitespace, and deduplicated duplicate station IDs using the **average `Retail Price`**.
- **Zero-Call Station Lookup:** Pre-geocoded all stations offline using the official US Census Bureau Gazetteer (`data/us_cities.csv`) + Nominatim fallback for unmatched highway towns, stored in PostGIS as `Geography(Point, 4326)` with a **GiST spatial index**.
- **Minimal External API Calls (1 ideal, ≤ 3 max):**
  - `"City, State"` inputs resolve locally against `data/us_cities.csv` (0 external calls) → **1 OSRM call total**.
  - Raw `{lat, lng}` coordinate inputs → **1 OSRM call total**.
  - Arbitrary street addresses fall back to Nominatim (Redis-cached for 7 days) → **≤ 3 external calls** worst case.
- **Full-Resolution Route Geometry:** OSRM is called with `overview=full` (~34k vertices for LA → NY). The `simplified` overview has ~50 points cross-country, cuts corners, and measures ~6% short of the real driving distance, which would place stations too early and could strand the truck. The full line is used for all distance math; a Douglas-Peucker–thinned copy (~2.5k points) is what goes into the response and map.
- **PostGIS Corridor Matching:** Queries stations within a **15-mile** corridor via `ST_DWithin` against the GiST index, adaptively widening to **30 miles** only if a sparse highway gap exceeds the vehicle's range. Each station is located on the full line with `ST_LineLocatePoint`, and that position is converted to a driven-mile marker with a precomputed cumulative-distance table (`routing/services/mileposts.py`) scaled to OSRM's reported distance, so mile markers and trip length share one frame of reference. Corridor query: ~0.2 s for a cross-country route.
- **Optimal Fuel Algorithm:** Vehicle has a **500-mile max range** (50-gallon tank at **10 mpg**), starts full, and optimizes en-route fuel purchases with the provably globally optimal **Next-Cheaper-Station Greedy (partial refueling)** algorithm in `O(N)` time.

## Prerequisites

- Python 3.12+ and [`uv`](https://docs.astral.sh/uv/)
- Docker & Docker Compose (for PostGIS + Redis — no local GDAL/GEOS installation required)

## Quick Start

```bash
# 1. Start PostGIS + Redis
docker compose up -d

# 2. Install dependencies
uv sync

# 3. Copy env defaults (optional; defaults match docker-compose.yml)
cp .env.example .env

# 4. Run migrations & load the pre-geocoded US fuel stations into PostGIS
uv run python manage.py migrate
uv run python manage.py load_fuel_stations

# 5. Start the Django server
uv run python manage.py runserver
```

*(To regenerate `data/geocoded_fuel_stations.csv` from the raw OPIS CSV, run `uv run python manage.py geocode_fuel_prices`.)*

## API Usage

### `POST /api/route/`

**Request Body**

```json
{
  "start": "Los Angeles, CA",
  "finish": "New York, NY",
  "reserve_miles": 0
}
```

- `start` / `finish`: US `"City, State"`, full US street address, or `{"lat": 34.0522, "lng": -118.2437}`.
- `reserve_miles` *(optional, default `0`)*: Optional safety reserve subtracted from the 500-mile range (`0 <= reserve_miles < 500`).

**Response (`200 OK`)**

Returns:
- `route`: resolved `start` & `finish`, `distance_miles`, `duration_minutes`, `corridor_miles_used`, and encoded `polyline`.
- `fuel_summary`: `total_fuel_cost_usd`, `fuel_purchased_gallons`, `total_fuel_consumed_gallons`, `starting_fuel_gallons`, `mpg`, `max_range_miles`, `reserve_miles`, `stops_count`.
- `fuel_stops`: ordered list of optimal stops with `opis_id`, `name`, `address`, `city`, `state`, `coordinates`, `mile_marker`, `off_route_miles`, `price_per_gallon`, `gallons_purchased`, and `cost_usd`.
- `map_geojson`: standard GeoJSON `FeatureCollection` containing the route `LineString` and `Point` features for start, finish, and every fuel stop.
- `meta`: `cached` boolean and `external_api_calls` count.

**Error Responses**

- `400 Bad Request`: invalid JSON, missing fields, invalid `reserve_miles`, or non-US location.
- `422 Unprocessable Entity`: non-contiguous US location (e.g., AK/HI), unroutable pair, or no feasible fuel chain within range.
- `502 Bad Gateway`: upstream OSRM or Nominatim failure.

## Tests

```bash
docker compose up -d          # the corridor query tests run against PostGIS
uv run python manage.py test routing
```

- `test_optimizer.py`: worked examples plus a property test that checks the greedy against an exhaustive dynamic-programming search on 1,500 random routes (with and without a reserve, including infeasible ones).
- `test_mileposts.py`: fraction → mile conversion, including the longitude-shrinks-with-latitude case.
- `test_osrm.py`: full-geometry request, caching, error mapping (OSRM is mocked).
- `test_views.py`: validation, response shape, response cache, adaptive corridor widening (routing and DB mocked).
- `test_spatial.py`: corridor filter, ordering, dedupe and mile markers against real PostGIS.

## Assumptions & Limitations

- The truck **starts with a full tank that is already paid for**; only fuel bought en route is counted in `total_fuel_cost_usd`.
- Station coordinates are **city-level** (the dataset has addresses but no coordinates; geocoded via the Census gazetteer), so several stations can share one point and `off_route_miles` is approximate. The detour to and from a station is not added to the trip distance.
- Coverage follows the provided dataset. It has only 8 California stations, so e.g. San Francisco → Las Vegas correctly returns `422` (no station within the first 500 miles).
- Prices are treated as static; the optimizer may buy a small top-up at a station when that is the cheapest feasible plan.
- Uses the public OSRM demo server and Nominatim by default; both are rate-limited and not meant for production traffic (`OSRM_BASE_URL` / `NOMINATIM_BASE_URL` are configurable).

## Postman Demo & Map Visualization

Import `postman_collection.json` into Postman. Every `200 OK` response includes an embedded **Postman Visualizer** script—click the **Visualize** tab in Postman's response pane to render the interactive Leaflet map with the route polyline and clickable fuel-stop popups directly from `map_geojson`.
