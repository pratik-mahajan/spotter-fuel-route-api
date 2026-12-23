MAX_RANGE_MILES = 500.0
MPG = 10.0
TANK_CAPACITY_GALLONS = MAX_RANGE_MILES / MPG

DEFAULT_CORRIDOR_MILES = 15.0
WIDENED_CORRIDOR_MILES = 30.0
METERS_PER_MILE = 1609.344

# ~50 m. Used to thin the route line for the corridor test and the map response.
CORRIDOR_SIMPLIFY_TOLERANCE_DEG = 0.0005
DISPLAY_SIMPLIFY_TOLERANCE_DEG = 0.0005

GEOCODE_CACHE_TTL_SECONDS = 7 * 24 * 60 * 60
OSRM_CACHE_TTL_SECONDS = 24 * 60 * 60
ROUTE_RESPONSE_CACHE_TTL_SECONDS = 60 * 60

CONTIGUOUS_US_LAT_MIN = 24.3
CONTIGUOUS_US_LAT_MAX = 49.5
CONTIGUOUS_US_LNG_MIN = -125.0
CONTIGUOUS_US_LNG_MAX = -66.8

CONTIGUOUS_US_STATES: frozenset[str] = frozenset(
    {
        "AL", "AR", "AZ", "CA", "CO", "CT", "DE", "FL", "GA", "IA",
        "ID", "IL", "IN", "KS", "KY", "LA", "MA", "MD", "ME", "MI",
        "MN", "MO", "MS", "MT", "NC", "ND", "NE", "NH", "NJ", "NM",
        "NV", "NY", "OH", "OK", "OR", "PA", "RI", "SC", "SD", "TN",
        "TX", "UT", "VA", "VT", "WA", "WI", "WV", "WY",
    }
)

ALLOWED_US_ROUTE_STATES: frozenset[str] = CONTIGUOUS_US_STATES | {"DC"}

NON_CONTIGUOUS_US_STATES: frozenset[str] = frozenset(
    {"AK", "HI", "PR", "VI", "GU", "AS", "MP"}
)

STATE_NAME_TO_ABBR: dict[str, str] = {
    "ALABAMA": "AL",
    "ALASKA": "AK",
    "ARIZONA": "AZ",
    "ARKANSAS": "AR",
    "CALIFORNIA": "CA",
    "COLORADO": "CO",
    "CONNECTICUT": "CT",
    "DELAWARE": "DE",
    "DISTRICT OF COLUMBIA": "DC",
    "FLORIDA": "FL",
    "GEORGIA": "GA",
    "HAWAII": "HI",
    "IDAHO": "ID",
    "ILLINOIS": "IL",
    "INDIANA": "IN",
    "IOWA": "IA",
    "KANSAS": "KS",
    "KENTUCKY": "KY",
    "LOUISIANA": "LA",
    "MAINE": "ME",
    "MARYLAND": "MD",
    "MASSACHUSETTS": "MA",
    "MICHIGAN": "MI",
    "MINNESOTA": "MN",
    "MISSISSIPPI": "MS",
    "MISSOURI": "MO",
    "MONTANA": "MT",
    "NEBRASKA": "NE",
    "NEVADA": "NV",
    "NEW HAMPSHIRE": "NH",
    "NEW JERSEY": "NJ",
    "NEW MEXICO": "NM",
    "NEW YORK": "NY",
    "NORTH CAROLINA": "NC",
    "NORTH DAKOTA": "ND",
    "OHIO": "OH",
    "OKLAHOMA": "OK",
    "OREGON": "OR",
    "PENNSYLVANIA": "PA",
    "PUERTO RICO": "PR",
    "RHODE ISLAND": "RI",
    "SOUTH CAROLINA": "SC",
    "SOUTH DAKOTA": "SD",
    "TENNESSEE": "TN",
    "TEXAS": "TX",
    "UTAH": "UT",
    "VERMONT": "VT",
    "VIRGINIA": "VA",
    "WASHINGTON": "WA",
    "WEST VIRGINIA": "WV",
    "WISCONSIN": "WI",
    "WYOMING": "WY",
}
