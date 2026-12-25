"""Featured examples (GEO-30): GET /api/analytics/examples/ lists the share
links the landing page offers as examples, for what the viewer can open."""

import textwrap
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

import yaml
from django.test import SimpleTestCase, TestCase

from analytics import examples
from analytics.models import SharedRecipe
from analytics.tests.test_request_recipe import make_set, raster
from datasets.models import Dataset
from features.models import FeatureCollection
from geoquery.testing import ReplicaReadsTestMixin

CONFIG = """
examples:
  - slug: second
    title: Second
    summary: >-
      Listed after the first,
      in file order.
    link: /app/SecondLink
  - slug: first
    title: First
    summary: The first one.
    link: https://geoquery.example.org/app/FirstLink0
  - slug: private
    title: Private
    link: PrivateLnk
  - slug: no-such-link
    title: Share link that doesn't exist
    link: /app/NotSaved00
  - slug: broken
    title: Not a share link
    link: https://geoquery.example.org/datasets
  - slug: first
    title: Duplicate slug
    link: /app/FirstLink0

popouts:
  - example: first
    location: [-1, 7.5]
    image: /examples/first.webp
  - example: second
    location: [10, 20]
  - example: private
    location: [0, 0]
  - example: no-such-link
    location: [0, 0]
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


def recipe(fc_ids, datasets=()):
    return {"v": 1, "boundaries": {"fcIds": fc_ids, "featureIds": []}, "datasets": list(datasets)}


class FeaturedExamplesTests(ReplicaReadsTestMixin, TestCase):
    def setUp(self):
        adm1, _ = make_set("gha_adm1")
        adm2, _ = make_set("gha_adm2")
        hidden, _ = make_set("hidden_set")
        FeatureCollection.objects.filter(pk=hidden.pk).update(public=False)
        raster("ntl")
        Dataset.objects.create(name="acled", title="ACLED", path="/acled", type="feature",
                               processing_class="filter_and_agg", is_global=True, active=True, public=True)

        SharedRecipe.objects.create(id="FirstLink0", recipe=recipe([adm1.id], [
            {"datasetName": "ntl", "datasetType": "raster", "extractTypes": ["mean"], "resources": ["ntl_2020"]},
            {"datasetName": "acled", "datasetType": "feature", "customName": "acled_recent",
             "kwargs": {"outcome": "events"}},
            {"datasetName": "missing_dataset", "datasetType": "raster", "extractTypes": ["mean"]},
        ]))
        SharedRecipe.objects.create(id="SecondLink", recipe=recipe([adm2.id]))
        SharedRecipe.objects.create(id="PrivateLnk", recipe=recipe([adm1.id, hidden.id]))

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
        # Left out: the private one (a set the viewer can't see), a share link
        # that doesn't exist, a link that isn't a share link, unknown slugs,
        # and duplicates.
        self.assertEqual([p["slug"] for p in body["popouts"]], ["first", "second"])
        self.assertEqual(
            body["requests"],
            [
                {"slug": "second", "title": "Second", "summary": "Listed after the first, in file order.",
                 "link": "/app/SecondLink"},
                {"slug": "first", "title": "First", "summary": "The first one.", "link": "/app/FirstLink0"},
            ],
        )
        first, second = body["popouts"]
        self.assertEqual(first["title"], "First")
        self.assertEqual(first["link"], "/app/FirstLink0")
        self.assertEqual(first["image"], "/examples/first.webp")
        self.assertEqual(first["location"], [-1.0, 7.5])
        self.assertEqual(first["boundaries"], ["GHA_ADM1"])
        # Feature datasets too; only datasets the viewer can see are named
        self.assertEqual(first["datasets"], ["ntl title", "ACLED"])
        self.assertIsNone(second["image"])
        self.assertEqual(second["datasets"], [])

    def test_missing_config_lists_nothing(self):
        with mock.patch.object(examples, "CONFIG_PATH", Path(self.tmp.name) / "absent.yaml"):
            examples._cache = None
            self.assertEqual(
                self.client.get("/api/analytics/examples/").json(), {"popouts": [], "requests": []}
            )


class ShareLinkTests(SimpleTestCase):
    def test_share_links_are_read_from_urls_paths_and_ids(self):
        for link in ("https://geoquery.aiddata.wm.edu/app/AbC123xyz0", "/app/AbC123xyz0/", "AbC123xyz0"):
            self.assertEqual(examples.share_id_of(link), "AbC123xyz0", link)
        for link in ("", None, "/datasets", "https://geoquery.aiddata.wm.edu/app/short", "/app/has-dash000"):
            self.assertIsNone(examples.share_id_of(link), link)


class ShippedConfigTests(SimpleTestCase):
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
        for p in config["popouts"]:
            lon, lat = p["location"]
            self.assertTrue(-180 <= lon <= 180 and -90 <= lat <= 90, p["example"])
