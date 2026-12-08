"""What a tool says in its text content block.

Every one of these is a fact a client reported missing from its side of the
connection: a model that is only shown ``content`` must still get the values,
the feature names and the dataset names the payload carries.
"""

import asyncio

from django.test import TestCase, TransactionTestCase
from fastmcp import Client

from features.models import FeatureCollection
from mcp_server.server import build_server
from mcp_server.tools.common import fmt_number

from .factories import World, make_dataset


class FmtNumberTests(TestCase):
    def test_large_whole_numbers_are_never_scientific_notation(self):
        self.assertEqual(fmt_number(18054321.0), "18,054,321")

    def test_fractions_keep_useful_digits(self):
        self.assertEqual(fmt_number(0.4567891), "0.4568")

    def test_very_small_numbers_stay_readable(self):
        self.assertEqual(fmt_number(0.0000123), "1.23e-05")

    def test_missing_is_not_rendered_as_a_number(self):
        self.assertEqual(fmt_number(None), "n/a")


class ToolTextTests(TransactionTestCase):
    # Tools read through the "replica" alias; the data is committed, so that
    # connection sees it.
    databases = {"default", "replica"}

    def setUp(self):
        self.world = World().fill().simplify()
        self.mcp = build_server(auth=None, user_resolver=lambda: None)

    def call(self, name, args=None):
        async def main():
            async with Client(self.mcp) as client:
                return await client.call_tool(name, args or {})

        return asyncio.run(main()).content[0].text

    def test_get_boundary_names_its_features_as_its_description_promises(self):
        text = self.call("get_boundary", {"name": self.world.fc.name})

        self.assertIn("Northshire", text)
        self.assertIn(f"[{self.world.features[0].id}]", text)
        self.assertIn("geoBoundaries", text)

    def test_list_available_data_names_the_requestable_datasets(self):
        make_dataset(name="worldpop", title="WorldPop")

        text = self.call("list_available_data", {"boundaries": [self.world.fc.name]})

        self.assertIn("1 more available by export", text)
        self.assertIn("worldpop", text)

    def test_list_available_data_tabulates_what_is_ready_without_a_json_copy(self):
        text = self.call("list_available_data", {"boundaries": [self.world.fc.name]})

        self.assertIn(
            "dataset,title,extract_types,years,resources,coverage_fraction,source,license",
            text,
        )
        self.assertIn("esa_landcover,ESA Land Cover,", text)
        self.assertIn("ESA CCI Data Policy", text)
        self.assertNotIn("Structured data (JSON)", text)
        self.assertNotIn("Defourny", text)  # full citations come with the data
        self.assertIn("get_citations", text)

    def test_search_boundaries_tabulates_each_set_with_its_source(self):
        FeatureCollection.objects.filter(pk=self.world.fc.pk).update(
            source_name="Test Survey", license="CC BY 4.0"
        )

        text = self.call("search_boundaries", {"query": self.world.fc.name})

        self.assertIn("name,title,group,level,bbox,source,license", text)
        self.assertIn("Test Survey,CC BY 4.0", text)
        self.assertNotIn("Structured data (JSON)", text)

    def test_search_datasets_text_carries_descriptions(self):
        make_dataset(name="rain", title="Rainfall", description="Monthly rainfall totals.")

        text = self.call("search_datasets", {"query": "rainfall"})

        self.assertIn("Monthly rainfall totals.", text)
        self.assertNotIn("Structured data (JSON)", text)

    def test_get_dataset_text_explains_each_extract_type(self):
        text = self.call("get_dataset", {"name": "esa_landcover"})

        self.assertIn("- mean: mean of pixel values", text)
        self.assertIn("Source: ESA CCI", text)
        self.assertNotIn("Structured data (JSON)", text)

    def test_get_dataset_lists_resources_as_csv_when_asked(self):
        text = self.call("get_dataset", {"name": "esa_landcover", "include_resources": True})

        self.assertIn("name,label,year", text)
        self.assertIn("esa_lc_2015", text)

    def test_get_data_text_carries_the_full_references(self):
        """claude.ai shows its model only this text: without the references
        here, the citations it is told to relay never reach it."""
        text = self.call(
            "get_data",
            {"boundaries": [self.world.fc.name], "dataset": "esa_landcover", "extract_type": "mean"},
        )

        self.assertIn("References:", text)
        self.assertIn("Defourny, P. (2017). Land Cover Maps v2.0.7.", text)
        self.assertIn("Runfola, D. et al. (2020). geoBoundaries.", text)
        self.assertIn("Goodman, S.", text)  # GeoQuery itself

    def test_get_citations_lists_each_reference_once(self):
        text = self.call(
            "get_citations",
            {"datasets": ["esa_landcover"], "boundaries": [self.world.fc.name]},
        )

        self.assertEqual(text.count("Defourny, P. (2017)"), 1)

    def test_show_map_summary_never_uses_scientific_notation(self):
        self.world.extract(
            self.world.fms[1],
            self.world.pos["mean"],
            self.world.resources[2020],
            18054321.0,
        )

        text = self.call(
            "show_map",
            {
                "boundaries": [self.world.fc.name],
                "dataset": "esa_landcover",
                "extract_type": "mean",
                "column": "esa_lc_2020.mean",
            },
        )

        self.assertIn("18,054,321", text)
        self.assertNotIn("e+07", text)
