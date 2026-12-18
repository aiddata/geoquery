"""describe_columns: what each payload column is, for labels, units and links."""

from django.test import TestCase

from analytics.models import ProcessingOption
from mcp_server.data.columns import CELL_UNIT, describe_columns

from .factories import World


class DescribeColumnsTests(TestCase):
    def setUp(self):
        self.world = World()
        self.world.dataset.variable_description = "Radiance (nW cm^-2 sr^-1)"
        self.world.dataset.save()

    def test_a_measure_takes_the_datasets_unit_and_its_own_label(self):
        po = self.world.pos["mean"]
        po.description = "Average light intensity {{{The average radiance, in nW.}}}"
        po.save()

        info = describe_columns(["esa_lc_2015.mean"])["esa_lc_2015.mean"]

        self.assertEqual(info.measure_label, "Average light intensity")
        self.assertEqual(info.unit, "Radiance (nW cm^-2 sr^-1)")
        self.assertEqual((info.dataset_name, info.period, info.measure), ("esa_landcover", "esa_lc_2015", "mean"))
        self.assertEqual(info.track, "esa_landcover.mean")

    def test_without_a_label_the_short_name_stands_in(self):
        info = describe_columns(["esa_lc_2015.mean"])["esa_lc_2015.mean"]

        self.assertEqual(info.measure_label, "mean")

    def test_a_count_counts_grid_cells(self):
        info = describe_columns(["esa_lc_2015.count"])["esa_lc_2015.count"]

        self.assertEqual(info.unit, CELL_UNIT)

    def test_a_categorical_class_is_labelled_by_its_class(self):
        ProcessingOption.objects.create(
            dataset=self.world.dataset, short_name="categorical", function="categorical_zonal_stats", active=True
        )

        info = describe_columns(["esa_lc_2015.categorical_tree_cover"])["esa_lc_2015.categorical_tree_cover"]

        self.assertEqual(info.measure_label, "tree cover")
        self.assertEqual(info.unit, CELL_UNIT)
        self.assertEqual(info.measure, "categorical")

    def test_a_formula_is_its_own_track_with_no_unit(self):
        info = describe_columns(["~[a] - [b]"])["~[a] - [b]"]

        self.assertEqual(info.measure_label, "[a] - [b]")
        self.assertIsNone(info.unit)
        self.assertIsNone(info.dataset_name)
        self.assertEqual(info.track, "~[a] - [b]")

    def test_no_unit_recorded_is_none_not_empty(self):
        self.world.dataset.variable_description = ""
        self.world.dataset.save()

        self.assertIsNone(describe_columns(["esa_lc_2015.mean"])["esa_lc_2015.mean"].unit)

    def test_a_suffixed_result_of_another_option_is_a_variant_not_a_class(self):
        """A task with its own settings is stored as <short name>_<hash>, and a
        split filter as <short name>_<value>: still the option's measure and
        unit, not a class counted in grid cells."""
        self.world.pos["count"].delete()
        ProcessingOption.objects.create(
            dataset=self.world.dataset, short_name="event_count", function="acled_filter_agg", active=True
        )

        info = describe_columns(["esa_lc_2015.event_count_Battles"])["esa_lc_2015.event_count_Battles"]

        self.assertEqual(info.measure_label, "event_count (Battles)")
        self.assertEqual(info.unit, "Radiance (nW cm^-2 sr^-1)")
        self.assertEqual(info.measure, "event_count")
