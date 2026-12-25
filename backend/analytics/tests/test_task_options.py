"""Submitted dataset options: checked against the dataset's declared filters
before they become tasks (analytics.task_options), and written safely into
the filter processors' SQL whatever reaches them (processors.sql_filters).

Before this, range bounds and filter names went into the SQL as written, and
any submitted option reached the processing function as an argument.
"""

import math
from pathlib import Path
from types import SimpleNamespace

import geopandas as gpd
import shapely
from django.test import SimpleTestCase

from analytics.processors import cports_filter_agg as cp
from analytics.processors import sql_filters
from analytics.task_options import InvalidOptions, clean_task_kwargs
from analytics.tests.extract_helpers import raster_dir
from analytics.tests.test_services import SubmissionFixture
from analytics.services import NoExtractTasksError, create_request, resolve_request_plan

INJECTIONS = [
    "0 OR 1=1",
    "0) UNION SELECT * FROM sqlite_master --",
    "1; DROP TABLE t",
    "(WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n+1 FROM r) SELECT max(n) FROM r)",
]

FILTERS = {
    "Sector Name": {"type": "categorical", "categories": ["Energy", "Transport"], "aggregate": False},
    "year": {"type": "categorical", "categories": [2019, 2020], "aggregate": False},
    "active": {"type": "categorical", "categories": [True, False]},
    "value": {"type": "range", "min": 0, "max": 100, "aggregate": True},
}


def dataset(filters=FILTERS, outcomes=None):
    return SimpleNamespace(other={"filters": filters, "outcomes": outcomes or {"value": "Value"}})


def rng(start, end, **extra):
    return {"type": "range", "start": start, "end": end, **extra}


def cat(*selected, **extra):
    return {"type": "categorical", "selected": list(selected), **extra}


class CleanTaskKwargsTests(SimpleTestCase):
    def test_what_the_app_sends_passes_unchanged(self):
        kwargs = {
            "outcome": "value",
            "Sector Name": cat("Energy", aggregate=False),
            "year": cat(2019, 2020, aggregate=False),
            "active": cat(True, aggregate=True),
            "value": rng(0, 52.5, aggregate=True),
        }
        self.assertEqual(clean_task_kwargs(dataset(), kwargs), kwargs)

    def test_values_written_as_text_become_the_declared_values(self):
        cleaned = clean_task_kwargs(dataset(), {"year": cat("2020"), "value": rng("0", "12.5")})
        self.assertEqual(cleaned["year"]["selected"], [2020])
        self.assertEqual((cleaned["value"]["start"], cleaned["value"]["end"]), (0, 12.5))

    def test_a_boolean_category_is_not_matched_by_a_number(self):
        with self.assertRaises(InvalidOptions):
            clean_task_kwargs(dataset(), {"year": cat(True)})
        self.assertEqual(clean_task_kwargs(dataset(), {"active": cat(True)})["active"]["selected"], [True])

    def test_sql_in_range_bounds_is_rejected(self):
        for text in INJECTIONS:
            for kwargs in ({"value": rng(text, 10)}, {"value": rng(0, text)}):
                with self.subTest(kwargs=kwargs), self.assertRaises(InvalidOptions):
                    clean_task_kwargs(dataset(), kwargs)

    def test_non_numeric_bounds_are_rejected(self):
        for bound in (True, None, [1], {"a": 1}, math.nan, math.inf, "inf", "nan"):
            with self.subTest(bound=bound), self.assertRaises(InvalidOptions):
                clean_task_kwargs(dataset(), {"value": rng(bound, 10)})

    def test_undeclared_filter_names_are_rejected(self):
        for key in ('value" >= 0 OR "value', "Sector", "feat", "dataset_path", "name", "limit"):
            with self.subTest(key=key), self.assertRaises(InvalidOptions):
                clean_task_kwargs(dataset(), {key: rng(0, 1)})

    def test_undeclared_categories_are_rejected(self):
        for value in ("Mining", "Energy' OR '1'='1", None, ["Energy"]):
            with self.subTest(value=value), self.assertRaises(InvalidOptions):
                clean_task_kwargs(dataset(), {"Sector Name": cat(value)})

    def test_the_wrong_shape_is_rejected(self):
        bad = [
            {"value": cat("Energy")},  # a range filter sent as categories
            {"Sector Name": rng(0, 1)},  # and the other way round
            {"value": rng(0, 1, display="x")},  # a field filters don't take
            {"value": rng(0, 1, aggregate="yes")},
            {"Sector Name": {"type": "categorical", "selected": "Energy"}},
            {"value": 10},
            {"outcome": "deaths"},
            {"outcome": ["value"]},
        ]
        for kwargs in bad:
            with self.subTest(kwargs=kwargs), self.assertRaises(InvalidOptions):
                clean_task_kwargs(dataset(), kwargs)
        with self.assertRaises(InvalidOptions):
            clean_task_kwargs(dataset(), [("value", rng(0, 1))])

    def test_a_dataset_without_declared_options_takes_none(self):
        for other in (None, {}, {"filters": {}}, {"description": "x"}):
            with self.subTest(other=other), self.assertRaises(InvalidOptions):
                clean_task_kwargs(SimpleNamespace(other=other), {"limit": 0})


class SqlFiltersTests(SimpleTestCase):
    def test_identifiers_are_quoted_and_escaped(self):
        self.assertEqual(sql_filters.identifier("Sector Name"), '"Sector Name"')
        self.assertEqual(sql_filters.identifier('a" OR 1=1 --'), '"a"" OR 1=1 --"')
        for bad in ("", None, 3, "a\x00b"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                sql_filters.identifier(bad)

    def test_range_bounds_must_be_finite_numbers(self):
        self.assertEqual(sql_filters.range_clauses("v", rng(0, 2.5)), ['"v" >= 0', '"v" <= 2.5'])
        for bound in INJECTIONS + ["10", True, None, math.nan, math.inf]:
            with self.subTest(bound=bound), self.assertRaises(ValueError):
                sql_filters.range_clauses("v", rng(bound, 10))

    def test_category_values_are_quoted(self):
        self.assertEqual(
            sql_filters.in_clause("s", ["a'b", 2020, True]), """"s" IN ('a''b', '2020', 1)"""
        )


class ProcessorInjectionTests(SimpleTestCase):
    """A processor run on what a submission could once have stored."""

    def setUp(self):
        self.tmp = raster_dir()
        self.addCleanup(self.tmp.cleanup)
        gdf = gpd.GeoDataFrame(
            {"value": [100, 250], "Flow Class": ["ODA", "OOF"]},
            geometry=[shapely.Point(1, 1), shapely.Point(2, 2)],
            crs="EPSG:4326",
        )
        self.path = Path(self.tmp.name) / "cports.gpkg"
        gdf.to_file(self.path, layer=cp.TABLE_NAME, driver="GPKG")
        self.area = shapely.box(0, 0, 5, 5)

    def run_with(self, **filters):
        return cp.cports_v20_dynamic_filter_and_agg(self.area, self.path, "cp", **filters)

    def test_sql_in_a_range_bound_fails_before_any_query(self):
        for text in INJECTIONS:
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.run_with(value=rng(0, text))

    def test_a_quote_in_a_filter_name_stays_inside_the_name(self):
        # Once this closed the column name and ORed in a match for every row
        # (350). Escaped, it's one name that matches no column, which SQLite
        # reads as a string, and the range matches nothing.
        [(_, total)] = self.run_with(**{'value" >= 0 OR "value': rng(10_000, 20_000)})
        self.assertEqual(total, 0)

    def test_names_with_spaces_still_filter(self):
        [(_, total)] = self.run_with(**{"Flow Class": cat("ODA"), "value": rng(0, 500)})
        self.assertEqual(total, 100)


class SubmissionTests(SubmissionFixture):
    """create_request and resolve_request_plan, which the web app and MCP share."""

    def setUp(self):
        super().setUp()
        self.dataset.other = {"filters": {"value": FILTERS["value"]}}
        self.dataset.save(update_fields=["other"])

    def plan(self, kwargs):
        return resolve_request_plan(
            user=None, feature_ids=self.feature_ids, datasets=[self.spec(kwargs=kwargs)]
        )

    def test_declared_options_make_tasks(self):
        plan = self.plan({"value": rng(0, 10)})
        self.assertEqual(plan.warnings, [])
        self.assertEqual(plan.resolved[0].task_kwargs, {"value": rng(0, 10)})

    def test_an_injected_bound_skips_the_dataset_with_a_warning(self):
        plan = self.plan({"value": rng("0 OR 1=1", 10)})
        self.assertEqual(plan.resolved, [])
        self.assertEqual(
            plan.warnings, ["Skipped dataset 'ds': the start of 'value' must be a number."]
        )

    def test_nothing_valid_left_is_an_error(self):
        with self.assertRaises(NoExtractTasksError):
            create_request(
                user=None, contact="a@example.com", name=None,
                feature_ids=self.feature_ids,
                datasets=[self.spec(kwargs={"limit": 0})],
            )
