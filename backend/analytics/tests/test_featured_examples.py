"""Featured examples (GEO-30): GET /api/analytics/examples/ lists what the
viewer can open; GET /api/analytics/examples/<slug>/recipe/ returns one as a
checked recipe, in a share link's shape."""

import textwrap
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

import yaml
from django.test import TestCase

from analytics import examples
from analytics.tests.test_request_recipe import make_set, raster
from features.models import FeatureCollection
from geoquery.testing import ReplicaReadsTestMixin

CONFIG = """
examples:
  - slug: second
    title: Second
    summary: >-
      Listed after the first,
      in file order.
    boundaries: [gha_adm2]
    datasets:
      - dataset: ntl
        measures: [mean]
  - slug: first
    title: First
    summary: The first one.
    boundaries: [gha_adm1]
    datasets:
      - dataset: ntl
        measures: [mean, gone_measure]
        periods: [ntl_2020, ntl_1999]
      - dataset: missing_dataset
        measures: [mean]
  - slug: link-only
    title: Only by its link
    boundaries: [gha_adm1]
  - slug: private
    title: Private
    boundaries: [gha_adm1, hidden_set]
  - slug: broken
    title: No boundaries
  - slug: first
    title: Duplicate slug
    boundaries: [gha_adm1]

popouts:
  - example: first
    location: [-1, 7.5]
    image: /examples/first.webp
  - example: second
    location: [10, 20]
  - example: private
    location: [0, 0]
  - example: link-only
  - example: nope
    location: [0, 0]
  - example: first
    location: [5, 5]

example_requests:
  - second
  - private
  - nope
  - first
  - second
"""


class FeaturedExamplesTests(ReplicaReadsTestMixin, TestCase):
    def setUp(self):
        self.adm1, _ = make_set("gha_adm1")
        self.adm2, _ = make_set("gha_adm2")
        hidden, _ = make_set("hidden_set")
        FeatureCollection.objects.filter(pk=hidden.pk).update(public=False)
        raster("ntl")

        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        path = Path(self.tmp.name) / "featured_examples.yaml"
        path.write_text(textwrap.dedent(CONFIG))
        patcher = mock.patch.object(examples, "CONFIG_PATH", path)
        patcher.start()
        self.addCleanup(patcher.stop)
        examples._cache = None
        self.addCleanup(setattr, examples, "_cache", None)

    def test_lists_popouts_and_requests_separately_in_file_order(self):
        response = self.client.get("/api/analytics/examples/")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        # Left out: the private one (a set the viewer can't see), a popout
        # without a location, unknown slugs, and duplicates.
        self.assertEqual([p["slug"] for p in body["popouts"]], ["first", "second"])
        self.assertEqual(
            body["requests"],
            [
                {"slug": "second", "title": "Second", "summary": "Listed after the first, in file order."},
                {"slug": "first", "title": "First", "summary": "The first one."},
            ],
        )
        first, second = body["popouts"]
        self.assertEqual(first["title"], "First")
        self.assertEqual(first["image"], "/examples/first.webp")
        self.assertEqual(first["location"], [-1.0, 7.5])
        self.assertEqual(first["boundaries"], ["GHA_ADM1"])
        # Only datasets the viewer can see are named on the card
        self.assertEqual(first["datasets"], ["ntl title"])
        self.assertIsNone(second["image"])

    def test_recipe_is_checked_like_a_share_link(self):
        response = self.client.get("/api/analytics/examples/first/recipe/")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["title"], "First")
        self.assertEqual(body["recipe"]["boundaries"], {"fcIds": [self.adm1.id], "featureIds": []})
        self.assertEqual([fc["id"] for fc in body["boundary_sets"]], [self.adm1.id])
        [ds] = body["recipe"]["datasets"]
        self.assertEqual(ds["datasetName"], "ntl")
        self.assertEqual(ds["customName"], "ntl title")
        self.assertEqual(ds["datasetType"], "raster")
        self.assertEqual(ds["extractTypes"], ["mean"])
        self.assertEqual(ds["resources"], ["ntl_2020"])
        # Period labels come from the catalog, not the resource names
        self.assertEqual(ds["resourceLabels"], ["2020"])
        self.assertEqual(
            body["dropped"]["datasets"],
            [{"name": "missing_dataset", "title": "missing_dataset", "reason": "unavailable"}],
        )
        [opts] = body["dropped"]["options"]
        self.assertEqual((opts["measures"], opts["periods"]), (["gone_measure"], ["ntl_1999"]))

    def test_an_example_opens_by_link_without_a_popout_or_panel_entry(self):
        response = self.client.get("/api/analytics/examples/link-only/recipe/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["title"], "Only by its link")

    def test_unknown_or_unviewable_examples_are_not_found(self):
        for slug in ("nope", "private", "broken"):
            response = self.client.get(f"/api/analytics/examples/{slug}/recipe/")
            self.assertEqual(response.status_code, 404, slug)

    def test_missing_config_lists_nothing(self):
        with mock.patch.object(examples, "CONFIG_PATH", Path(self.tmp.name) / "absent.yaml"):
            examples._cache = None
            self.assertEqual(
                self.client.get("/api/analytics/examples/").json(), {"popouts": [], "requests": []}
            )


class ShippedConfigTests(TestCase):
    def test_shipped_config_is_well_formed(self):
        examples._cache = None
        self.addCleanup(setattr, examples, "_cache", None)
        with open(examples.CONFIG_PATH) as f:
            raw = yaml.safe_load(f)
        config = examples.load_config()
        # Nothing in the shipped file is dropped as malformed or unknown
        self.assertEqual(len(config["examples"]), len(raw["examples"]))
        self.assertEqual(len(config["popouts"]), len(raw["popouts"]))
        self.assertEqual(len(config["requests"]), len(raw["example_requests"]))
        for e in config["examples"].values():
            self.assertTrue(e["summary"], e["slug"])
            self.assertTrue(e["datasets"], e["slug"])
        for p in config["popouts"]:
            lon, lat = p["location"]
            self.assertTrue(-180 <= lon <= 180 and -90 <= lat <= 90, p["example"])
