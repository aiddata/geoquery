import json
from pathlib import Path

import geopandas as gpd
import shapely
from django.contrib.gis.geos import GEOSGeometry
from analytics.management.commands.base import BaseIngestCommand
from django.db import transaction
from loguru import logger

from features.feature_names import feature_name
from features.matviews import update_simplified_geometries
from features.models import FeatMap, Feature, FeatureCollection

# TIGER names a feature in NAMELSAD ("Kiowa County"); NAME drops the type
# ("Kiowa"), which leaves pairs like Baltimore city / Baltimore County alike.
DEFAULT_NAME_FIELD = "NAMELSAD"


class Command(BaseIngestCommand):
    help = "Ingest TIGER  data into the features database"

    def add_arguments(self, parser):
        parser.add_argument(
            "--path",
            default="/data/boundaries/tiger/ingest_2025_county.json",
            help="Path to the target ingest json",
        )
        parser.add_argument(
            "--active",
            action="store_true",
            help="Set feature collections as active",
        )
        parser.add_argument(
            "--public",
            action="store_true",
            help="Set feature collections as public",
        )
        parser.add_argument(
            "--skip-existing",
            action="store_true",
            help="Skip feature collections that already exist",
        )

    def handle(self, *args, **options):
        self.path = options.get("path")
        self.set_active = options["active"]
        self.set_public = options["public"]
        self.skip_existing = options["skip_existing"]

        with open(self.path, "r") as file:
            self.ingest_dict = json.load(file)

        self.stdout.write(
            self.style.SUCCESS(
                f"Starting TIGER ingest with active={self.set_active}, public={self.set_public}"
            )
        )

        self.ingest_tiger_item()

        self.stdout.write(self.style.SUCCESS("Finished TIGER ingest"))

    @transaction.atomic
    def ingest_tiger_item(self):
        """Ingest TIGER item."""

        fc_name = self.ingest_dict["name"]
        # Configures the ingest, not a FeatureCollection field
        name_field = self.ingest_dict.pop("name_field", None) or DEFAULT_NAME_FIELD

        # Check if already exists
        if (
            self.skip_existing
            and FeatureCollection.objects.filter(name=fc_name).exists()
        ):
            self.stdout.write(self.style.WARNING(f"Skipping existing: {fc_name}"))
            return

        self.stdout.write(f"Processing: {fc_name}")

        # Download and process geodata
        gpkg_path = Path(self.ingest_dict["path"])
        logger.debug(f"Reading {gpkg_path}")
        try:
            gdf = gpd.read_file(gpkg_path)
        except Exception as e:
            logger.error(f"Failed to read {gpkg_path}: {e}")
            self.stderr.write(
                self.style.ERROR(f"Failed to read {gpkg_path}: {e}")
            )
            raise

        # Calculate spatial extent
        logger.debug(f"Calculating bounding box for {gpkg_path}")
        spatial_extent_wkt = shapely.box(*gdf.total_bounds).wkt
        self.ingest_dict["spatial_extent"] = spatial_extent_wkt
        # Create or update FeatureCollection
        fc, created = FeatureCollection.objects.update_or_create(
            name=fc_name,
            defaults=self.ingest_dict,
        )

        action = "Created" if created else "Updated"
        self.stdout.write(self.style.SUCCESS(f"{action} FeatureCollection: {fc_name}"))

        # Delete existing features if updating
        if not created:
            FeatMap.objects.filter(fc=fc).delete()
            self.stdout.write(f"  Cleared existing features for {fc_name}")

        # Insert features
        logger.debug(f"Inserting features for {fc_name}")
        for idx, row in gdf.iterrows():
            # Create Feature (geometry)
            feature_geom = Feature.objects.create(shape=GEOSGeometry(row.geometry.wkt))

            # Create FeatMap (links FC to Feature with attributes)
            FeatMap.objects.create(
                fc=fc,
                geom=feature_geom,
                name=feature_name(row.get(name_field)),
                attr=row.drop(["geometry"]).to_dict(),
                parent=None,
            )

        feature_count = FeatMap.objects.filter(fc=fc).count()
        self.stdout.write(
            self.style.SUCCESS(f"  Inserted {feature_count} features for {fc_name}")
        )

        # Inside the atomic block, so the simplified rows commit with the
        # features they were derived from.
        update_simplified_geometries(fc.id)
        self.stdout.write(f"  Updated simplified geometries for {fc_name}")

        logger.info(f"Successfully ingested {fc_name}")
