from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("routing", "0001_initial"),
    ]

    operations = [
        migrations.RunSQL(
            sql="""
                CREATE EXTENSION IF NOT EXISTS postgis;
                ALTER TABLE routing_fuelstation
                    ADD COLUMN IF NOT EXISTS location geography(Point, 4326);
                CREATE INDEX IF NOT EXISTS routing_fuelstation_location_gist_idx
                    ON routing_fuelstation USING GIST (location);
            """,
            reverse_sql="""
                DROP INDEX IF EXISTS routing_fuelstation_location_gist_idx;
                ALTER TABLE routing_fuelstation DROP COLUMN IF EXISTS location;
            """,
        ),
    ]
