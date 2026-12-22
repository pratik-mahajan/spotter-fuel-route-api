import csv
import time
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

import httpx
from django.conf import settings
from django.core.management.base import BaseCommand

from routing.constants import CONTIGUOUS_US_STATES
from routing.services.geocoding import lookup_city_state_offline


class Command(BaseCommand):
    help = (
        "Clean fuel-prices CSV (contiguous US only, average Retail Price per OPIS ID) "
        "and pre-geocode stations offline using us_cities.csv + Nominatim fallback."
    )

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--input",
            type=str,
            default=str(settings.DATA_DIR / "fuel-prices-for-be-assessment.csv"),
            help="Path to raw OPIS fuel prices CSV.",
        )
        parser.add_argument(
            "--output",
            type=str,
            default=str(settings.DATA_DIR / "geocoded_fuel_stations.csv"),
            help="Path to write cleaned, pre-geocoded CSV.",
        )
        parser.add_argument(
            "--nominatim-delay",
            type=float,
            default=1.05,
            help="Seconds between Nominatim fallback calls (respecting 1 req/sec policy).",
        )

    def handle(self, *args, **options) -> None:
        input_path = Path(options["input"])
        output_path = Path(options["output"])
        delay = float(options["nominatim_delay"])

        grouped: dict[int, list[dict[str, str]]] = defaultdict(list)
        skipped_non_us = 0

        with input_path.open(newline="", encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                state = row["State"].strip().upper()
                if state not in CONTIGUOUS_US_STATES:
                    skipped_non_us += 1
                    continue
                opis_id = int(row["OPIS Truckstop ID"].strip())
                grouped[opis_id].append(row)

        self.stdout.write(
            f"Loaded {len(grouped)} unique contiguous-US stations "
            f"(skipped {skipped_non_us} non-contiguous/Canadian rows)."
        )

        # Deduplicate each OPIS ID using average retail price
        canonical: list[dict[str, object]] = []
        unique_cities: set[tuple[str, str]] = set()
        for opis_id in sorted(grouped.keys()):
            rows = grouped[opis_id]
            first = rows[0]
            prices = [Decimal(r["Retail Price"].strip()) for r in rows]
            avg_price = (sum(prices) / Decimal(len(prices))).quantize(
                Decimal("0.00001"), rounding=ROUND_HALF_UP
            )
            city = " ".join(first["City"].strip().split())
            state = first["State"].strip().upper()
            rack_raw = first["Rack ID"].strip()
            canonical.append(
                {
                    "opis_id": opis_id,
                    "name": " ".join(first["Truckstop Name"].strip().split()),
                    "address": " ".join(first["Address"].strip().split()),
                    "city": city,
                    "state": state,
                    "rack_id": int(rack_raw) if rack_raw else "",
                    "retail_price": str(avg_price),
                }
            )
            unique_cities.add((city, state))

        # Geocode unique (city, state) pairs offline first
        city_coords: dict[tuple[str, str], tuple[float, float]] = {}
        missing_cities: list[tuple[str, str]] = []
        for city, state in sorted(unique_cities):
            match = lookup_city_state_offline(city, state)
            if match is not None:
                city_coords[(city, state)] = (match[0], match[1])
            else:
                missing_cities.append((city, state))

        self.stdout.write(
            f"Offline gazetteer matched {len(city_coords)}/{len(unique_cities)} "
            f"unique (City, State) pairs; {len(missing_cities)} need Nominatim fallback."
        )

        # Fallback to Nominatim for remaining unmatched small towns/variants
        still_missing: list[tuple[str, str]] = []
        with httpx.Client(
            headers={"User-Agent": settings.NOMINATIM_USER_AGENT},
            timeout=settings.HTTP_TIMEOUT_SECONDS,
        ) as client:
            for idx, (city, state) in enumerate(missing_cities, start=1):
                coords = self._lookup_nominatim(client, city, state)
                if coords is not None:
                    city_coords[(city, state)] = coords
                else:
                    still_missing.append((city, state))
                if idx < len(missing_cities):
                    time.sleep(delay)

        written = 0
        dropped = 0
        fieldnames = [
            "opis_id",
            "name",
            "address",
            "city",
            "state",
            "rack_id",
            "retail_price",
            "lat",
            "lng",
        ]
        with output_path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            for item in canonical:
                key = (str(item["city"]), str(item["state"]))
                coords = city_coords.get(key)
                if coords is None:
                    dropped += 1
                    continue
                writer.writerow(
                    {
                        **item,
                        "lat": f"{coords[0]:.6f}",
                        "lng": f"{coords[1]:.6f}",
                    }
                )
                written += 1

        self.stdout.write(
            self.style.SUCCESS(
                f"Wrote {written} pre-geocoded stations to {output_path} "
                f"(unmatched cities: {len(still_missing)}, dropped stations: {dropped})."
            )
        )
        if still_missing:
            self.stdout.write(f"Unmatched (City, State): {still_missing}")

    def _lookup_nominatim(
        self, client: httpx.Client, city: str, state: str
    ) -> tuple[float, float] | None:
        try:
            resp = client.get(
                f"{settings.NOMINATIM_BASE_URL}/search",
                params={
                    "q": f"{city}, {state}, USA",
                    "countrycodes": "us",
                    "format": "jsonv2",
                    "limit": 1,
                },
            )
            resp.raise_for_status()
            data = resp.json()
            if data:
                return float(data[0]["lat"]), float(data[0]["lon"])
        except httpx.HTTPError as exc:
            self.stderr.write(f"Nominatim failed for {city}, {state}: {exc}")
        return None
