"""analytics.reshape_columns: dataset, date and measure of each value column."""

from datetime import UTC, datetime
from types import SimpleNamespace

from django.test import TestCase

from analytics.reshape import ValueColumn
from analytics.reshape_columns import column_info
from datasets.models import Dataset, DatasetResource


def _dataset(name, temporal_type, resources):
    dataset = Dataset.objects.create(
        name=name, path=f"/data/{name}", active=True, is_global=True, type="raster",
        temporal_type=temporal_type,
    )
    for rname, when in resources:
        DatasetResource.objects.create(dataset=dataset, name=rname, path=f"{rname}.tif", temporal=when)
    return dataset


def utc(*args):
    return datetime(*args, tzinfo=UTC)


YEAR_SPLIT = {"outcome": "storm_count",
              "year": {"type": "categorical", "selected": [2004, 2005], "aggregate": False}}
KIND_SPLIT = {"outcome": "coverage",
              "kind": {"type": "categorical", "selected": ["a"], "aggregate": False}}


class ColumnInfoTests(TestCase):
    def setUp(self):
        self.yearly = _dataset("esa", "year", [("esa_2015", utc(2015, 1, 1)), ("esa_2020", utc(2020, 1, 1))])
        self.monthly = _dataset("ndvi", "year month", [("ndvi_201503", utc(2015, 3, 1))])
        self.undated_mask = _dataset("old", "year", [("old_2010", None)])
        self.static = _dataset("slope", None, [("slope_2017", None)])
        self.request = SimpleNamespace(data={"datasets": [
            {"dataset_id": d.id, "kwargs": None, "name": None}
            for d in (self.yearly, self.monthly, self.undated_mask, self.static)
        ] + [
            {"dataset_id": 99, "dataset_name": "ibtracs", "kwargs": YEAR_SPLIT, "name": "cyclones"},
            {"dataset_id": 98, "dataset_name": "landmark", "kwargs": KIND_SPLIT, "name": "lands"},
            {"dataset_name": "ucdp", "kwargs": {"outcome": "best"}},
        ]})

    def info(self, *cols):
        return column_info(self.request, ["feature_collection", "geom_id", "boundary.name", *cols])

    def test_raster_columns_are_dated_at_their_precision(self):
        self.assertEqual(self.info("esa_2015.mean", "ndvi_201503.max"), {
            "esa_2015.mean": ValueColumn("esa_2015.mean", "esa", "2015", "mean"),
            "ndvi_201503.max": ValueColumn("ndvi_201503.max", "ndvi", "2015-03", "max"),
        })

    def test_missing_temporal_falls_back_to_the_year_in_the_name_only_for_dated_datasets(self):
        info = self.info("old_2010.mean", "slope_2017.mean")
        self.assertEqual(info["old_2010.mean"].date, "2010")
        self.assertIsNone(info["slope_2017.mean"].date)
        self.assertEqual(info["slope_2017.mean"].dataset, "slope")

    def test_year_split_feature_version_is_dated_by_its_suffix(self):
        self.assertEqual(self.info("cyclones.ibtracs_filter_agg_2005")["cyclones.ibtracs_filter_agg_2005"],
                         ValueColumn("cyclones.ibtracs_filter_agg_2005", "cyclones", "2005", "ibtracs_filter_agg"))

    def test_other_splits_stay_in_the_measure(self):
        self.assertEqual(self.info("lands.lm_a")["lands.lm_a"],
                         ValueColumn("lands.lm_a", "lands", None, "lm_a"))

    def test_unnamed_old_version_and_unknown_columns_pass_through(self):
        info = self.info("ucdp_best.ged_filter_agg", "mystery.thing")
        self.assertEqual(info["ucdp_best.ged_filter_agg"],
                         ValueColumn("ucdp_best.ged_filter_agg", "ucdp_best", None, "ged_filter_agg"))
        self.assertEqual(info["mystery.thing"], ValueColumn("mystery.thing", "mystery", None, "thing"))

    def test_feature_columns_are_not_value_columns(self):
        self.assertEqual(self.info(), {})
