"""ibtracs_v04r01_dynamic_filter_and_agg: storms crossing a feature."""

from pathlib import Path

import geopandas as gpd
import shapely
from django.test import SimpleTestCase

from analytics.processors import ibtracs_filter_agg as ib
from analytics.tests.extract_helpers import raster_dir

YEARS = {"type": "categorical", "selected": [2004, 2005], "aggregate": False}


class IbtracsFilterAggTests(SimpleTestCase):
    def setUp(self):
        self.tmp = raster_dir()
        self.addCleanup(self.tmp.cleanup)
        rows = [
            # sid, year, category, hours, geometry
            ("A", 2005, 3, 6.0, shapely.LineString([(0, 0), (2, 2)])),
            ("A", 2005, 3, 6.0, shapely.LineString([(2, 2), (4, 4)])),
            ("B", 2004, 1, 3.0, shapely.LineString([(2.5, 0), (2.5, 5)])),
            ("C", 2005, 4, 6.0, shapely.LineString([(10, 10), (11, 11)])),
            ("D", 2004, 2, 6.0, shapely.MultiLineString([[(179, 50), (180, 51)], [(-180, 51), (-179, 52)]])),
        ]
        sid, year, category, hours, geoms = zip(*rows)
        gdf = gpd.GeoDataFrame(
            {"sid": sid, "year": year, "category": category, "hours": hours},
            geometry=list(geoms), crs="EPSG:4326",
        )
        self.path = Path(self.tmp.name) / "ib.gpkg"
        gdf.to_file(self.path, layer=ib.TABLE_NAME, driver="GPKG", promote_to_multi=True)
        self.box = shapely.box(1, 1, 3, 3)
        self.empty = shapely.box(100, -60, 101, -59)

    def run_one(self, feat, **kwargs):
        [(column, value)] = ib.ibtracs_v04r01_dynamic_filter_and_agg(feat, self.path, "cy", **kwargs)
        self.assertEqual(column, "cy")
        return value

    def test_storm_counted_once_per_feature(self):
        self.assertEqual(self.run_one(self.box), 2)

    def test_storm_hours_sum_crossing_segments(self):
        self.assertEqual(self.run_one(self.box, outcome="storm_hours"), 15.0)

    def test_category_range_filter(self):
        self.assertEqual(
            self.run_one(self.box, category={"type": "range", "start": 3, "end": 5, "aggregate": True}), 1)

    def test_year_gives_one_column_per_value(self):
        result = ib.ibtracs_v04r01_dynamic_filter_and_agg(self.box, self.path, "cy", year=YEARS)
        self.assertEqual(result, [("cy_2004", 1), ("cy_2005", 1)])

    def test_no_candidates_returns_zeros(self):
        self.assertEqual(ib._candidate_rowids(self.path, self.empty), [])
        self.assertEqual(self.run_one(self.empty), 0)
        result = ib.ibtracs_v04r01_dynamic_filter_and_agg(self.empty, self.path, "cy", year=YEARS)
        self.assertEqual(result, [("cy_2004", 0), ("cy_2005", 0)])

    def test_storm_hours_zero_is_float(self):
        [(_, value)] = ib.ibtracs_v04r01_dynamic_filter_and_agg(self.empty, self.path, "cy", outcome="storm_hours")
        self.assertIsInstance(value, float)
        [(_, value)] = ib.ibtracs_v04r01_dynamic_filter_and_agg(None, self.path, "cy", outcome="storm_hours")
        self.assertIsInstance(value, float)

    def test_antimeridian_feature(self):
        both_sides = shapely.MultiPolygon([shapely.box(178, 49, 180, 53), shapely.box(-180, 49, -178, 53)])
        self.assertEqual(self.run_one(both_sides), 1)
        self.assertEqual(self.run_one(shapely.box(-179.5, 51.2, -178, 53)), 1)

    def test_unknown_outcome(self):
        with self.assertRaises(ValueError):
            ib.ibtracs_v04r01_dynamic_filter_and_agg(self.box, self.path, "cy", outcome="deaths")

    def test_missing_index_falls_back_to_a_full_scan(self):
        with self.assertLogs(ib.logger, "WARNING"):
            self.assertIsNone(ib._candidate_rowids(Path(self.tmp.name) / "nope.gpkg", self.box))
