import csv
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import connection, transaction

from routing.models import FuelStation


class Command(BaseCommand):
    help = "Bulk load pre-geocoded US fuel stations into PostGIS and populate GiST-indexed geography."

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--input",
            type=str,
            default=str(settings.DATA_DIR / "geocoded_fuel_stations.csv"),
            help="Path to pre-geocoded fuel stations CSV.",
        )

    def handle(self, *args, **options) -> None:
        input_path = Path(options["input"])
        if not input_path.exists():
            raise FileNotFoundError(
                f"{input_path} not found. Run 'manage.py geocode_fuel_prices' first."
            )

        stations: list[FuelStation] = []
        with input_path.open(newline="", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                rack_raw = row["rack_id"].strip()
                stations.append(
                    FuelStation(
                        opis_id=int(row["opis_id"]),
                        name=row["name"],
                        address=row["address"],
                        city=row["city"],
                        state=row["state"],
                        rack_id=int(rack_raw) if rack_raw else None,
                        retail_price=Decimal(row["retail_price"]),
                        lat=float(row["lat"]),
                        lng=float(row["lng"]),
                    )
                )

        with transaction.atomic():
            FuelStation.objects.all().delete()
            FuelStation.objects.bulk_create(stations, batch_size=1000)
            with connection.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE routing_fuelstation
                    SET location = ST_SetSRID(ST_MakePoint(lng, lat), 4326)::geography;
                    ANALYZE routing_fuelstation;
                    """
                )

        self.stdout.write(
            self.style.SUCCESS(
                f"Loaded {len(stations)} fuel stations into PostGIS with GiST-indexed geography."
            )
        )
