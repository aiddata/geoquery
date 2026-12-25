from django.conf import settings
from django.contrib.gis.geos import Polygon
from django.test import TestCase
from django.urls import reverse

from datasets.models import Dataset
from features.models import FeatureCollection
from geoquery.testing import ReplicaReadsTestMixin

GEOQUERY_PROVIDER = {
    "name": "GeoQuery", "roles": ["processor", "host"], "url": settings.FRONTEND_BASE_URL,
}


def make_dataset(**overrides):
    defaults = dict(
        active=True, public=True, name="test-dataset", path="test-dataset",
        type="raster", title="Test Dataset", description="A test dataset",
        tags=["climate"], source_name="Test Source", source_url="https://example.com",
    )
    defaults.update(overrides)
    return Dataset.objects.create(**defaults)


def make_feature_collection(**overrides):
    defaults = dict(
        active=True, public=True, name="test-boundaries", path="test-boundaries",
        title="Test Boundaries",
    )
    defaults.update(overrides)
    return FeatureCollection.objects.create(**defaults)


class StacCollectionListViewTests(ReplicaReadsTestMixin, TestCase):
    def test_returns_collections_and_links_envelope(self):
        make_dataset(name="ds-one", path="ds-one")
        make_feature_collection(name="fc-one", path="fc-one", title="Atlas - One", source_name="Atlas")

        response = self.client.get(reverse("stac_api:collection-list"))

        self.assertEqual(response.status_code, 200)
        data = response.json()
        ids = {c["id"] for c in data["collections"]}
        self.assertEqual(ids, {"ds-one", "atlas"})
        self.assertIn("links", data)

    def test_excludes_inactive_and_private(self):
        make_dataset(name="visible", path="visible")
        make_dataset(name="hidden", path="hidden", active=False)

        response = self.client.get(reverse("stac_api:collection-list"))

        ids = {c["id"] for c in response.json()["collections"]}
        self.assertEqual(ids, {"visible"})


class StacCollectionDetailViewTests(ReplicaReadsTestMixin, TestCase):
    def test_returns_dataset_backed_collection(self):
        make_dataset(name="ds-one", path="ds-one", title="DS One")

        response = self.client.get(
            reverse("stac_api:collection-detail", kwargs={"name": "ds-one"})
        )

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["type"], "Collection")
        self.assertEqual(data["id"], "ds-one")
        self.assertEqual(data["title"], "DS One")
        self.assertEqual(data["license"], "other")

    def test_license_and_cite_as_come_from_the_dataset(self):
        make_dataset(
            name="ds-licensed",
            path="ds-licensed",
            license="CC BY 4.0",
            license_url="https://creativecommons.org/licenses/by/4.0/",
            citation="Author, A. (2020). https://doi.org/10.5281/zenodo.12345",
        )

        response = self.client.get(
            reverse("stac_api:collection-detail", kwargs={"name": "ds-licensed"})
        )

        data = response.json()
        self.assertEqual(data["license"], "CC-BY-4.0")
        rels = {link["rel"]: link["href"] for link in data["links"]}
        self.assertEqual(
            rels["license"], "https://creativecommons.org/licenses/by/4.0/"
        )
        self.assertEqual(rels["cite-as"], "https://doi.org/10.5281/zenodo.12345")

    def test_no_citation_means_no_cite_as_link(self):
        make_dataset(name="ds-plain", path="ds-plain")

        response = self.client.get(
            reverse("stac_api:collection-detail", kwargs={"name": "ds-plain"})
        )

        rels = {link["rel"] for link in response.json()["links"]}
        self.assertNotIn("cite-as", rels)
        self.assertNotIn("license", rels)

    def test_missing_collection_returns_404(self):
        response = self.client.get(
            reverse("stac_api:collection-detail", kwargs={"name": "does-not-exist"})
        )

        self.assertEqual(response.status_code, 404)

    def test_dataset_without_spatial_extent_gets_whole_world_bbox(self):
        make_dataset(name="ds-one", path="ds-one")

        response = self.client.get(
            reverse("stac_api:collection-detail", kwargs={"name": "ds-one"})
        )

        self.assertEqual(response.json()["extent"]["spatial"]["bbox"], [[-180, -90, 180, 90]])

    def test_boundary_source_collection(self):
        make_feature_collection(
            name="gB_57dcd43_ABW_ADM0", path="a", title="geoBoundaries v6 - Aruba ADM0",
            source_name="geoBoundaries", source_url="https://www.geoboundaries.org",
            group_level=0, tags=["boundary", "geoboundaries_v6", "aruba"], license="CC BY 4.0",
            spatial_extent=Polygon.from_bbox((-70, 12, -69, 13)),
        )
        make_feature_collection(
            name="gB_57dcd43_ABW_ADM1", path="b", title="geoBoundaries v6 - Aruba ADM1",
            source_name="geoBoundaries", source_url="https://www.geoboundaries.org",
            group_level=1, tags=["boundary", "geoboundaries_v6"], license="CC BY 4.0",
            spatial_extent=Polygon.from_bbox((-71, 11, -69.5, 12.5)),
        )

        data = self.client.get(
            reverse("stac_api:collection-detail", kwargs={"name": "geoboundaries-v6"})
        ).json()

        self.assertEqual(data["title"], "geoBoundaries v6")
        self.assertTrue(data["description"].startswith("2 boundary sets from geoBoundaries."))
        self.assertEqual(data["extent"]["spatial"]["bbox"], [[-71.0, 11.0, -69.0, 13.0]])
        self.assertEqual(data["keywords"], ["boundary", "geoboundaries_v6"])
        self.assertEqual(data["license"], "CC-BY-4.0")
        self.assertEqual(data["providers"], [
            {"name": "geoBoundaries", "roles": ["producer"], "url": "https://www.geoboundaries.org"},
            GEOQUERY_PROVIDER,
        ])
        self.assertEqual(data["summaries"], {"geoquery:level": [0, 1]})

    def test_old_boundary_set_collection_url_redirects_to_its_item(self):
        make_feature_collection(name="fc-one", path="fc-one", title="Atlas - One", source_name="Atlas")

        response = self.client.get(reverse("stac_api:collection-detail", kwargs={"name": "fc-one"}))

        self.assertEqual(response.status_code, 301)
        self.assertTrue(response["Location"].endswith("/api/stac/v1/collections/atlas/items/fc-one/"))

    def test_dataset_with_full_metadata_returns_correct_shape(self):
        make_dataset(
            name="ds-full", path="ds-full",
            spatial_extent=Polygon.from_bbox((1, 2, 3, 4)),
            temporal_start="2020-01-01T00:00:00Z",
            temporal_end="2020-12-31T00:00:00Z",
            tags=["climate", "raster"],
            source_name="Test Source",
            source_url="https://example.com",
        )

        response = self.client.get(
            reverse("stac_api:collection-detail", kwargs={"name": "ds-full"})
        )

        data = response.json()
        self.assertEqual(data["extent"]["spatial"]["bbox"], [[1.0, 2.0, 3.0, 4.0]])
        self.assertEqual(
            data["extent"]["temporal"]["interval"],
            [["2020-01-01T00:00:00Z", "2020-12-31T00:00:00Z"]],
        )
        self.assertEqual(data["keywords"], ["climate", "raster"])
        self.assertEqual(
            data["providers"], [
                {"name": "Test Source", "roles": ["producer"], "url": "https://example.com"},
                GEOQUERY_PROVIDER,
            ]
        )


class StacCollectionSearchTests(ReplicaReadsTestMixin, TestCase):
    def setUp(self):
        make_dataset(
            name="rain", path="rain", title="Rainfall",
            spatial_extent=Polygon.from_bbox((0, 0, 10, 10)),
            temporal_start="2000-01-01T00:00:00Z", temporal_end="2010-01-01T00:00:00Z",
        )
        make_dataset(
            name="lights", path="lights", title="Night lights", tags=["economy"],
            spatial_extent=Polygon.from_bbox((50, 50, 60, 60)),
            temporal_start="2012-01-01T00:00:00Z", temporal_end="2020-01-01T00:00:00Z",
        )

    def ids(self, **params):
        data = self.client.get(reverse("stac_api:collection-list"), params).json()
        return [c["id"] for c in data["collections"]], data

    def test_free_text_matches_any_term_in_title_or_keywords(self):
        self.assertEqual(self.ids(q="rainfall")[0], ["rain"])
        self.assertEqual(self.ids(q="rainfall,economy")[0], ["lights", "rain"])
        self.assertEqual(self.ids(q="nothing")[0], [])

    def test_bbox_and_datetime(self):
        self.assertEqual(self.ids(bbox="1,1,2,2")[0], ["rain"])
        self.assertEqual(self.ids(datetime="2015-01-01T00:00:00Z/..")[0], ["lights"])

    def test_limit_pages_with_next_link(self):
        ids, data = self.ids(limit=1)
        self.assertEqual((ids, data["numberMatched"]), (["lights"], 2))
        following = next(link["href"] for link in data["links"] if link["rel"] == "next")
        data = self.client.get(following).json()
        self.assertEqual([c["id"] for c in data["collections"]], ["rain"])
        self.assertNotIn("next", {link["rel"] for link in data["links"]})

    def test_unrecognized_license_is_other_and_keeps_its_wording(self):
        make_dataset(name="odd", path="odd", license="License agreement", license_url="https://x.test/l")
        data = self.client.get(reverse("stac_api:collection-detail", kwargs={"name": "odd"})).json()
        self.assertEqual((data["license"], data["geoquery:license"]), ("other", "License agreement"))
        self.assertIn("license", {link["rel"] for link in data["links"]})
