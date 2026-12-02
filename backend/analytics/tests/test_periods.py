from django.test import SimpleTestCase

from analytics.periods import summarize_periods


class SummarizePeriodsTests(SimpleTestCase):
    def test_consecutive_years_become_ranges(self):
        labels = [str(y) for y in [2000, 2001, 2002, 2003, 2010, 2012, 2013]]
        self.assertEqual(summarize_periods(labels), "2000–2003, 2010, 2012–2013 (7 years)")

    def test_years_are_sorted_and_deduplicated(self):
        self.assertEqual(summarize_periods(["2002", "2000", "2001", "2001"]), "2000–2002 (3 years)")

    def test_a_single_year_is_listed_as_is(self):
        self.assertIsNone(summarize_periods(["2010"]))

    def test_months_run_across_years(self):
        labels = [f"{y}{m:02d}" for y in range(1998, 2024) for m in range(1, 13)]
        self.assertEqual(
            summarize_periods(labels), "January 1998 – December 2023 (312 months)"
        )

    def test_a_gap_in_months_starts_a_new_range(self):
        labels = ["201011", "201012", "201101", "201104"]
        self.assertEqual(
            summarize_periods(labels), "November 2010 – January 2011, April 2011 (4 months)"
        )

    def test_the_same_months_each_year_read_as_a_season(self):
        labels = [f"{y}{m:02d}" for y in range(2000, 2021) for m in (1, 2, 3, 7)]
        self.assertEqual(
            summarize_periods(labels),
            "January–March, July of each year, 2000–2020 (84 months)",
        )

    def test_a_single_month_is_named(self):
        self.assertEqual(summarize_periods(["202403"]), "March 2024")

    def test_other_labels_are_left_alone(self):
        self.assertIsNone(summarize_periods(["2010", "2011-Q1"]))
        self.assertIsNone(summarize_periods(["201013"]))
        self.assertIsNone(summarize_periods([]))
