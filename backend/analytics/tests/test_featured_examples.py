"""Featured examples (GEO-30): GET /api/analytics/examples/ lists what the
viewer can open; GET /api/analytics/examples/<slug>/recipe/ returns one as a
checked recipe, in a share link's shape."""

import textwrap
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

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
      Shown after the first,
      by sort order.
    location: [10, 20]
    boundaries: [gha_adm2]
    datasets:
      - dataset: ntl
        measures: [mean]
    sort_order: 2
  - slug: first
    title: First
    image: /examples/first.webp
    location: [-1, 7.5]
    boundaries: [gha_adm1]
    datasets:
      - dataset: ntl
        measures: [mean, gone_measure]
        periods: [ntl_2020, ntl_1999]
      - dataset: missing_dataset
        measures: [mean]
    sort_order: 1
  - slug: private
    title: Private
    location: [0, 0]
    boundaries: [gha_adm1, hidden_set]
  - slug: broken
    title: No location
    boundaries: [gha_adm1]
  - slug: first
    title: Duplicate slug
    location: [0, 0]
    boundaries: [gha_adm1]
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

    def test_lists_viewable_well_formed_examples_in_order(self):
        response = self.client.get("/api/analytics/examples/")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        # The private one needs a set the viewer can't see; the broken one has
        # no location; the duplicate slug is dropped.
        self.assertEqual([e["slug"] for e in body], ["first", "second"])
        first, second = body
        self.assertEqual(first["title"], "First")
        self.assertEqual(first["image"], "/examples/first.webp")
        self.assertEqual(first["location"], [-1.0, 7.5])
        self.assertEqual(first["boundaries"], ["GHA_ADM1"])
        # Only datasets the viewer can see are named on the card
        self.assertEqual(first["datasets"], ["ntl title"])
        self.assertEqual(second["summary"], "Shown after the first, by sort order.")
        self.assertIsNone(second["image"])

    def test_recipe_is_checked_like_a_share_link(self):
        response = self.client.get("/api/analytics/examples/first/recipe/")
        self.assertEqual(response.status_code, 200)
        body = response.json()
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

    def test_unknown_or_unviewable_examples_are_not_found(self):
        for slug in ("nope", "private", "broken"):
            response = self.client.get(f"/api/analytics/examples/{slug}/recipe/")
            self.assertEqual(response.status_code, 404, slug)

    def test_missing_config_lists_nothing(self):
        with mock.patch.object(examples, "CONFIG_PATH", Path(self.tmp.name) / "absent.yaml"):
            examples._cache = None
            self.assertEqual(self.client.get("/api/analytics/examples/").json(), [])


class ShippedConfigTests(TestCase):
    def test_shipped_examples_are_well_formed(self):
        examples._cache = None
        self.addCleanup(setattr, examples, "_cache", None)
        loaded = examples.load_examples()
        self.assertGreater(len(loaded), 0)
        for e in loaded:
            self.assertTrue(e["summary"], e["slug"])
            self.assertTrue(e["datasets"], e["slug"])
            lon, lat = e["location"]
            self.assertTrue(-180 <= lon <= 180 and -90 <= lat <= 90, e["slug"])
