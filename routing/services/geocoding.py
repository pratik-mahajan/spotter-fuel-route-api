import csv
import hashlib
import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import httpx
from django.conf import settings
from django.core.cache import cache

from routing.constants import (
    ALLOWED_US_ROUTE_STATES,
    CONTIGUOUS_US_LAT_MAX,
    CONTIGUOUS_US_LAT_MIN,
    CONTIGUOUS_US_LNG_MAX,
    CONTIGUOUS_US_LNG_MIN,
    GEOCODE_CACHE_TTL_SECONDS,
    NON_CONTIGUOUS_US_STATES,
    STATE_NAME_TO_ABBR,
)


class LocationValidationError(Exception):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


@dataclass(frozen=True)
class ResolvedLocation:
    label: str
    lat: float
    lng: float
    source: str


_PREFIX_REPLACEMENTS: tuple[tuple[str, str], ...] = (
    ("ST ", "SAINT "),
    ("FT ", "FORT "),
    ("MT ", "MOUNT "),
    ("N ", "NORTH "),
    ("S ", "SOUTH "),
    ("E ", "EAST "),
    ("W ", "WEST "),
)

_TRAILING_USA_RE = re.compile(r",\s*(?:usa|us|united states(?: of america)?)\s*$", re.IGNORECASE)
_CLEAN_CITY_RE = re.compile(r"[.'`]")
_WHITESPACE_RE = re.compile(r"\s+")


def normalize_city_name(city: str) -> str:
    ascii_city = (
        unicodedata.normalize("NFKD", city.strip())
        .encode("ascii", "ignore")
        .decode("ascii")
        .upper()
    )
    cleaned = _CLEAN_CITY_RE.sub("", ascii_city)
    cleaned = cleaned.replace("-", " ")
    return _WHITESPACE_RE.sub(" ", cleaned)


def city_lookup_variants(city: str) -> list[str]:
    base = normalize_city_name(city)
    variants = [base]
    for short, full in _PREFIX_REPLACEMENTS:
        if base.startswith(short):
            variants.append(full + base[len(short) :])
        elif base.startswith(full):
            variants.append(short + base[len(full) :])
    if base.startswith("MC "):
        variants.append("MC" + base[3:])
    return variants


def is_within_contiguous_us(lat: float, lng: float) -> bool:
    return (
        CONTIGUOUS_US_LAT_MIN <= lat <= CONTIGUOUS_US_LAT_MAX
        and CONTIGUOUS_US_LNG_MIN <= lng <= CONTIGUOUS_US_LNG_MAX
    )


@lru_cache(maxsize=1)
def load_us_city_gazetteer() -> dict[tuple[str, str], tuple[float, float, str]]:
    gazetteer_path = settings.DATA_DIR / "us_cities.csv"
    index: dict[tuple[str, str], tuple[float, float, str]] = {}
    with gazetteer_path.open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            state = row["state"].strip().upper()
            city_display = row["city"].strip()
            lat = float(row["lat"])
            lng = float(row["lng"])
            key = (normalize_city_name(city_display), state)
            if key not in index:
                index[key] = (lat, lng, f"{city_display}, {state}")
    return index


def lookup_city_state_offline(city: str, state: str) -> tuple[float, float, str] | None:
    gazetteer = load_us_city_gazetteer()
    state_code = state.strip().upper()
    for variant in city_lookup_variants(city):
        match = gazetteer.get((variant, state_code))
        if match is not None:
            return match
    return None


def _parse_state_abbr(raw_state: str) -> str | None:
    token = _WHITESPACE_RE.sub(" ", raw_state.strip().upper())
    if len(token) == 2 and (token in ALLOWED_US_ROUTE_STATES or token in NON_CONTIGUOUS_US_STATES):
        return token
    return STATE_NAME_TO_ABBR.get(token)


def _try_resolve_local_city_state(text: str) -> ResolvedLocation | None:
    stripped = _TRAILING_USA_RE.sub("", text.strip())
    parts = [p.strip() for p in stripped.split(",")]
    if len(parts) != 2:
        return None
    city_part, state_part = parts
    if not city_part or any(ch.isdigit() for ch in city_part):
        return None

    state_abbr = _parse_state_abbr(state_part)
    if state_abbr is None:
        return None
    if state_abbr in NON_CONTIGUOUS_US_STATES:
        raise LocationValidationError(
            f"'{text}' is outside the contiguous USA; only drivable contiguous US routes are supported.",
            status_code=422,
        )

    match = lookup_city_state_offline(city_part, state_abbr)
    if match is None:
        return None
    lat, lng, display = match
    return ResolvedLocation(label=display, lat=lat, lng=lng, source="offline_gazetteer")


def _geocode_via_nominatim(text: str, field_name: str) -> tuple[ResolvedLocation, int]:
    normalized = _WHITESPACE_RE.sub(" ", text.strip().lower())
    cache_key = f"geocode:v1:{hashlib.sha256(normalized.encode('utf-8')).hexdigest()}"
    cached = cache.get(cache_key)
    if cached is not None:
        return ResolvedLocation(**cached), 0

    try:
        response = httpx.get(
            f"{settings.NOMINATIM_BASE_URL}/search",
            params={
                "q": text,
                "format": "jsonv2",
                "addressdetails": 1,
                "limit": 1,
            },
            headers={"User-Agent": settings.NOMINATIM_USER_AGENT},
            timeout=settings.HTTP_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        results = response.json()
    except httpx.HTTPError as exc:
        raise LocationValidationError(
            f"Geocoding service failed for {field_name}: {exc}",
            status_code=502,
        ) from exc

    if not results:
        raise LocationValidationError(
            f"Could not find {field_name} location '{text}'.",
            status_code=400,
        )

    hit = results[0]
    address = hit.get("address") or {}
    country_code = str(address.get("country_code", "")).lower()
    if country_code != "us":
        raise LocationValidationError(
            f"{field_name.capitalize()} location '{text}' must be within the USA.",
            status_code=400,
        )

    iso_state = str(address.get("ISO3166-2-lvl4", "")).upper()
    state_code = iso_state.split("-", 1)[1] if iso_state.startswith("US-") else None
    if state_code is None and address.get("state"):
        state_code = STATE_NAME_TO_ABBR.get(str(address["state"]).strip().upper())

    lat = float(hit["lat"])
    lng = float(hit["lon"])

    if state_code in NON_CONTIGUOUS_US_STATES or not is_within_contiguous_us(lat, lng):
        raise LocationValidationError(
            f"{field_name.capitalize()} location '{text}' is outside the contiguous USA; only drivable contiguous US routes are supported.",
            status_code=422,
        )

    resolved = ResolvedLocation(
        label=str(hit.get("display_name") or text),
        lat=lat,
        lng=lng,
        source="nominatim",
    )
    cache.set(
        cache_key,
        {
            "label": resolved.label,
            "lat": resolved.lat,
            "lng": resolved.lng,
            "source": resolved.source,
        },
        timeout=GEOCODE_CACHE_TTL_SECONDS,
    )
    return resolved, 1


def resolve_location(raw_input: Any, field_name: str) -> tuple[ResolvedLocation, int]:
    if isinstance(raw_input, dict):
        if "lat" not in raw_input or ("lng" not in raw_input and "lon" not in raw_input):
            raise LocationValidationError(
                f"{field_name} coordinate object must include 'lat' and 'lng'.",
                status_code=400,
            )
        try:
            lat = float(raw_input["lat"])
            lng = float(raw_input["lng"] if "lng" in raw_input else raw_input["lon"])
        except (TypeError, ValueError) as exc:
            raise LocationValidationError(
                f"{field_name} coordinates 'lat' and 'lng' must be valid numbers.",
                status_code=400,
            ) from exc

        if not (-90.0 <= lat <= 90.0 and -180.0 <= lng <= 180.0):
            raise LocationValidationError(
                f"{field_name} coordinates ({lat}, {lng}) are out of range.",
                status_code=400,
            )
        if not is_within_contiguous_us(lat, lng):
            raise LocationValidationError(
                f"{field_name.capitalize()} coordinates ({lat}, {lng}) must be within the contiguous USA.",
                status_code=400,
            )
        return (
            ResolvedLocation(
                label=f"{lat:.4f}, {lng:.4f}",
                lat=lat,
                lng=lng,
                source="coordinates",
            ),
            0,
        )

    if not isinstance(raw_input, str) or not raw_input.strip():
        raise LocationValidationError(
            f"{field_name} must be a non-empty US location string or a {{'lat', 'lng'}} object.",
            status_code=400,
        )

    text = raw_input.strip()
    local_match = _try_resolve_local_city_state(text)
    if local_match is not None:
        return local_match, 0

    return _geocode_via_nominatim(text, field_name)
