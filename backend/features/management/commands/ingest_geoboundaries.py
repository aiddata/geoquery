import concurrent.futures
import json
import re
from pathlib import Path

import pandas as pd
import geopandas as gpd
import shapely
from django.contrib.gis.geos import GEOSGeometry
from analytics.management.commands.base import BaseIngestCommand
from django.db import transaction
from loguru import logger

from features.matviews import update_simplified_geometries
from features.models import FeatMap, Feature, FeatureCollection

# boundaryCanonical values that name no unit type. "gbOpen" is the release
# family, filled in where the canonical name was missing.
_NOT_CANONICAL = {"", "unknown", "gbopen", "nan"}


_VERSION_IN_TITLE = re.compile(r"geoBoundaries\s+(v\d+)", re.IGNORECASE)


def version_tag(adm_meta):
    """The release tag for a boundary set, e.g. "geoboundaries_v6", or None.

    Taken from metadata "other.version" when present, otherwise from the
    title ("geoBoundaries v6 - Ghana ADM1"). Lets boundary presets match one
    release, so sets from different releases never mix.
    """
    version = (adm_meta.get("other") or {}).get("version")
    if not version:
        match = _VERSION_IN_TITLE.search(adm_meta.get("title") or "")
        version = match.group(1) if match else None
    if not version:
        return None
    version = str(version).strip().lower()
    return f"geoboundaries_{version if version.startswith('v') else 'v' + version}"


def collection_tags(adm_meta):
    """The metadata tags, plus the release tag when the version is known."""
    tags = list(adm_meta.get("tags") or [])
    tag = version_tag(adm_meta)
    if tag and tag not in tags:
        tags.append(tag)
    return tags


def collection_title(adm_meta):
    """The metadata title, with the unit type in parentheses when known.

    "geoBoundaries v6 - Ghana ADM2" becomes "geoBoundaries v6 - Ghana ADM2
    (District)", so the levels of a country are told apart by what they are
    rather than only by number. The unit type is levelName, the clean English
    name the geo-datasets pipeline adds to the metadata ("District" where
    geoBoundaries' boundaryCanonical is "wuleswali"). Metadata without one
    falls back to boundaryCanonical. Every ADM0 is a "Country": its
    boundaryCanonical is the country's formal name ("Republic of Fiji"), not
    a unit type like the other levels'. Mirrored for existing collections by
    features migrations 0015, 0016 and 0017; keep them in step.
    """
    title = adm_meta["title"]
    other = adm_meta.get("other") or {}
    level_name = str(other.get("levelName") or "").strip()
    if level_name:
        return f"{title} ({level_name})"
    if other.get("boundaryType") == "ADM0":
        return f"{title} (Country)"
    canonical = str(other.get("boundaryCanonical") or "").strip()
    if canonical.lower() in _NOT_CANONICAL:
        return title
    return f"{title} ({canonical})"


class Command(BaseIngestCommand):
    help = "Ingest geoBoundaries data into the features database"

    def add_arguments(self, parser):
        parser.add_argument(
            "--data-dir",
            type=str,
            default="/data/boundaries/geoboundaries/",
            help="Data dir for downloaded files",
        )
        parser.add_argument(
            "--commit",
            type=str,
            default="gb80",
            help="geoBoundaries release ID, the subdirectory of --data-dir holding the downloaded files (e.g., gb80)",
        )
        parser.add_argument(
            "--iso3",
            nargs="+",
            help="Specific ISO3 codes to download (e.g., `--iso3 GHA AFG`. Note the space separation and no `=` after --iso3). Defaults to all available in data dir if not specified.",
        )
        parser.add_argument(
            "--active",
            action="store_true",
            help="Set feature collections as active (false by default)",
        )
        parser.add_argument(
            "--public",
            action="store_true",
            help="Set feature collections as public (false by default)",
        )
        parser.add_argument(
            "--workers",
            type=int,
            default=8,
            help="Max worker threads used when running concurrently (default: 8)",
        )
        parser.add_argument(
            "--sequential",
            action="store_true",
            help="Run with sequential processing (default: false, concurrent processing is used)",
        )
        parser.add_argument(
            "--skip-existing",
            action="store_true",
            help="Skip feature collections that already exist (default: false)",
        )
        parser.add_argument(
            "--reload-geometry",
            action="store_true",
            help="When updating an existing collection, wipe and re-ingest features. Without this flag, only metadata is updated. (default: false)",
        )
        parser.add_argument(
            "--refresh-views",
            action="store_true",
            help="Skip updating the simplified-geometry tables during ingest by default (run `manage.py rebuild_simplified_geometries` afterwards)",
        )

    def handle(self, *args, **options):
        self.iso3_list = options.get("iso3")
        self.set_active = options["active"]
        self.set_public = options["public"]
        self.run_sequential = options["sequential"]
        self.data_dir = Path(options["data_dir"])
        self.commit = options["commit"]
        self.data_path = self.data_dir / self.commit
        self.skip_existing = options["skip_existing"]
        self.reload_geometry = options["reload_geometry"]
        self.max_workers = options["workers"]
        self.refresh_views = options["refresh_views"]

        self.stdout.write(
            self.style.SUCCESS(
                f"Starting geoBoundaries ingest with active={self.set_active}, public={self.set_public}"
            )
        )

        # Filter by ISO3 if specified, reference available ISO3 codes from the geoBoundaries data_path
        if self.iso3_list is None:
            ingest_items = [
                i.stem for i in self.data_path.rglob("*.gpkg") if (i.parent / f"{i.stem}.json").exists()]
        else:
            ingest_items = [
                i.stem for i in self.data_path.rglob("*.gpkg") if (i.parent / f"{i.stem}.json").exists() and i.stem.split("-")[1] in self.iso3_list
            ]

        ingest_items = sorted(ingest_items)

        if len(ingest_items) == 0:
            self.stdout.write(
                self.style.WARNING("No items found to process. Exiting.")
            )
            return

        self.stdout.write(
            self.style.SUCCESS(f"Found {len(ingest_items)} items to process")
        )

        # Process items
        if self.run_sequential:
            self.process_sequential(ingest_items)
        else:
            self.process_concurrent(ingest_items)

        self.stdout.write(self.style.SUCCESS("Finished geoBoundaries ingest"))

    def process_sequential(self, ingest_items):
        """Process items sequentially."""
        for item in ingest_items:
            try:
                self.ingest_gb_item(item)
            except Exception as e:
                logger.error(f"Error processing {item}: {e}")
                self.stderr.write(
                    self.style.ERROR(f"Error processing {item}: {e}")
                )

    def process_concurrent(self, ingest_items):
        """Process items concurrently."""
        with concurrent.futures.ThreadPoolExecutor(max_workers=self.max_workers) as executor:
            futures = [
                executor.submit(self.ingest_gb_item, item) for item in ingest_items
            ]

            errors = []
            for result in concurrent.futures.as_completed(futures):
                if result.exception() is not None:
                    errors.append(result.exception())

            if len(errors) > 0:
                unique_errors = set([str(x) for x in errors])
                self.stderr.write(
                    self.style.ERROR(
                        f"{len(errors)} exceptions occurred ({len(unique_errors)} unique)"
                    )
                )
                for err in unique_errors:
                    self.stderr.write(self.style.ERROR(f"  - {err}"))

    @transaction.atomic
    def ingest_gb_item(self, fname):
        """Ingest a single geoBoundaries item."""
        # item = json.loads((self.data_path / f"{fname}.json").read_text())
        iso3 = fname.split("-")[1]
        boundary_type = fname.split("-")[2]
        fc_name = f"gB_{self.commit}_{iso3}_{boundary_type}"

        # Check if already exists
        if (
            self.skip_existing
            and FeatureCollection.objects.filter(name=fc_name).exists()
        ):
            self.stdout.write(self.style.WARNING(f"Skipping existing: {fc_name}"))
            return

        self.stdout.write(f"Processing: {fc_name}")

        # Process geodata
        gpkg_path = self.data_path / f"{fname}.gpkg"

        logger.debug(f"Reading {gpkg_path}")
        try:
            gdf = gpd.read_file(gpkg_path)
        except Exception as e:
            logger.error(f"Failed to read {gpkg_path}: {e}")
            self.stderr.write(
                self.style.ERROR(f"Failed to read {gpkg_path}: {e}")
            )
            return

        # Read metadata
        json_path = gpkg_path.with_suffix(".json")
        adm_meta = json.loads(json_path.read_text())

        # Calculate spatial extent
        logger.debug(f"Calculating bounding box for {fc_name}")
        spatial_extent_wkt = shapely.box(*gdf.total_bounds).wkt

        # Create or update FeatureCollection
        fc, created = FeatureCollection.objects.update_or_create(
            name=fc_name,
            defaults={
                "active": self.set_active,
                "public": self.set_public,
                "path": str(gpkg_path),
                "file_extension": ".gpkg",
                "title": collection_title(adm_meta),
                "description": adm_meta["description"],
                "details": adm_meta.get("details", ""),
                "tags": collection_tags(adm_meta),
                "citation": adm_meta["citation"],
                "source_name": adm_meta["source_name"],
                "source_url": adm_meta["source_url"],
                # geoBoundaries releases every Open product under CC BY 4.0.
                # Taken from the per-boundary metadata when it carries one so a
                # future non-Open product is not mislabelled.
                "license": adm_meta.get("license") or "CC BY 4.0",
                "license_url": (
                    adm_meta.get("license_url")
                    or "https://creativecommons.org/licenses/by/4.0/"
                ),
                "other": adm_meta["other"],
                "ingest_src": adm_meta["ingest_src"],
                "is_global": adm_meta["is_global"],
                "spatial_extent": GEOSGeometry(spatial_extent_wkt),
                "group_name": adm_meta["group_name"],
                "group_title": adm_meta["group_title"],
                "group_class": adm_meta["group_class"],
                "group_level": adm_meta["group_level"],
            },
        )

        action = "Created" if created else "Updated"
        self.stdout.write(self.style.SUCCESS(f"{action} FeatureCollection: {fc_name}"))

        if not created and not self.reload_geometry:
            self.stdout.write(f"  Metadata updated, skipping geometry reload (use --reload-geometry to replace features)")
            return

        # Wipe existing features before reload
        if not created:
            geom_ids = list(FeatMap.objects.filter(fc=fc).values_list("geom_id", flat=True))
            FeatMap.objects.filter(fc=fc).delete()
            Feature.objects.filter(id__in=geom_ids).delete()
            self.stdout.write(f"  Cleared existing features for {fc_name}")

        # Insert features
        logger.debug(f"Inserting features for {fc_name}")
        for idx, row in gdf.iterrows():
            row_data = row.copy()

            # clean NaN values in row fields
            for col in row_data.index:
                if pd.isna(row_data[col]):
                    row_data[col] = None

            # Create Feature (geometry)
            feature_geom = Feature.objects.create(shape=GEOSGeometry(row_data.geometry.wkt))

            # Create FeatMap (links FC to Feature with attributes)
            FeatMap.objects.create(
                fc=fc,
                geom=feature_geom,
                name=row_data.get("shapeName"),
                attr=row_data.drop(["geometry"]).to_dict(),
                parent=None,
            )

        feature_count = FeatMap.objects.filter(fc=fc).count()
        self.stdout.write(
            self.style.SUCCESS(f"  Inserted {feature_count} features for {fc_name}")
        )

        # Inside the atomic block, so the simplified rows commit with the
        # features they were derived from.
        if self.refresh_views:
            update_simplified_geometries(fc.id)
            self.stdout.write(f"  Updated simplified geometries for {fc_name}")

        logger.info(f"Successfully ingested {fc_name}")
