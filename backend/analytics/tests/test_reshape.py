"""analytics.reshape: long and panel rows from one wide results row."""

from django.test import SimpleTestCase

from analytics.reshape import (
    ValueColumn,
    long_header,
    long_rows,
    make_layout,
    panel_header,
    panel_rows,
    year_from_text,
)

HEADER = ["feature_collection", "geom_id", "boundary.name",
          "esa_2015.mean", "esa_2020.mean", "viirs_2015.sum", "slope.mean"]
INFO = {
    "esa_2015.mean": ValueColumn("esa_2015.mean", "esa", "2015", "mean"),
    "esa_2020.mean": ValueColumn("esa_2020.mean", "esa", "2020", "mean"),
    "viirs_2015.sum": ValueColumn("viirs_2015.sum", "viirs", "2015", "sum"),
    "slope.mean": ValueColumn("slope.mean", "slope", None, "mean"),
}
ROW = {"feature_collection": "gb_adm1", "geom_id": "7", "boundary.name": "Kabul",
       "esa_2015.mean": "0.4", "esa_2020.mean": "", "viirs_2015.sum": "12", "slope.mean": "3.5"}


class LayoutTests(SimpleTestCase):
    def test_feature_columns_keep_order_and_dates_are_the_union(self):
        layout = make_layout(HEADER, INFO)
        self.assertEqual(layout.feature_columns, ["feature_collection", "geom_id", "boundary.name"])
        self.assertEqual(layout.dates, ["2015", "2020"])
        self.assertEqual(layout.series, [("esa", "mean"), ("viirs", "sum"), ("slope", "mean")])

    def test_two_columns_for_one_value_are_refused(self):
        info = dict(INFO, **{"esa_2020.mean": ValueColumn("esa_2020.mean", "esa", "2015", "mean")})
        with self.assertRaises(ValueError):
            make_layout(HEADER, info)


class LongTests(SimpleTestCase):
    def test_one_row_per_value_skipping_empty_cells(self):
        layout = make_layout(HEADER, INFO)
        self.assertEqual(long_header(layout), [
            "feature_collection", "geom_id", "boundary.name", "dataset", "date", "measure", "value"])
        self.assertEqual(list(long_rows(ROW, layout)), [
            ["gb_adm1", "7", "Kabul", "esa", "2015", "mean", "0.4"],
            ["gb_adm1", "7", "Kabul", "viirs", "2015", "sum", "12"],
            ["gb_adm1", "7", "Kabul", "slope", "", "mean", "3.5"],
        ])


class PanelTests(SimpleTestCase):
    def test_one_row_per_date_with_undated_values_repeated(self):
        layout = make_layout(HEADER, INFO)
        self.assertEqual(panel_header(layout), [
            "feature_collection", "geom_id", "boundary.name", "date",
            "esa.mean", "viirs.sum", "slope.mean"])
        self.assertEqual(list(panel_rows(ROW, layout)), [
            ["gb_adm1", "7", "Kabul", "2015", "0.4", "12", "3.5"],
            ["gb_adm1", "7", "Kabul", "2020", "", "", "3.5"],
        ])

    def test_no_dated_columns_gives_one_row_per_feature(self):
        layout = make_layout(["geom_id", "slope.mean"], {"slope.mean": INFO["slope.mean"]})
        self.assertEqual(list(panel_rows({"geom_id": "1", "slope.mean": "2"}, layout)),
                         [["1", "", "2"]])

    def test_mixed_precision_dates_are_separate_rows(self):
        info = {
            "a.mean": ValueColumn("a.mean", "a", "2015", "mean"),
            "b.mean": ValueColumn("b.mean", "b", "2015-03", "mean"),
        }
        layout = make_layout(["geom_id", "a.mean", "b.mean"], info)
        self.assertEqual(list(panel_rows({"geom_id": "1", "a.mean": "1", "b.mean": "2"}, layout)), [
            ["1", "2015", "1", ""],
            ["1", "2015-03", "", "2"],
        ])


class YearFromTextTests(SimpleTestCase):
    def test_last_year_wins(self):
        self.assertEqual(year_from_text("ghsl_2023_release_2015"), 2015)
        self.assertIsNone(year_from_text("slope", None))
