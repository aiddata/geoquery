from django.conf import settings
from django.test import TestCase
from django.urls import reverse

from datasets.models import Dataset, DatasetResource
from features.models import FeatureCollection
from geoquery.testing import ReplicaReadsTestMixin
from stac_api.utils import to_rfc3339


def make_dataset(**overrides):
    defaults = dict(
        active=True, public=True, name="test-dataset", path="test-dataset",
        type="raster", title="Test Dataset",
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


class StacItemListViewTests(ReplicaReadsTestMixin, TestCase):
    def test_returns_itemcollection_envelope(self):
        dataset = make_dataset(name="ds-one", path="ds-one")
        DatasetResource.objects.create(dataset=dataset, name="ds-one-2020", path="/x/2020.tif")

        response = self.client.get(
            reverse("stac_api:item-list", kwargs={"name": "ds-one"})
        )

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["type"], "FeatureCollection")
        self.assertEqual([f["id"] for f in data["features"]], ["ds-one-2020"])
        self.assertEqual(data["numberMatched"], 1)
        self.assertEqual(data["numberReturned"], 1)

    def test_unknown_collection_returns_404(self):
        response = self.client.get(
            reverse("stac_api:item-list", kwargs={"name": "does-not-exist"})
        )
        self.assertEqual(response.status_code, 404)

    def test_boundary_source_lists_its_boundary_sets(self):
        make_feature_collection(name="fc-one", path="fc-one", title="Atlas - One", source_name="Atlas")
        make_feature_collection(name="fc-two", path="fc-two", title="Atlas - Two", source_name="Atlas")

        data = self.client.get(reverse("stac_api:item-list", kwargs={"name": "atlas"})).json()

        self.assertEqual([f["id"] for f in data["features"]], ["fc-one", "fc-two"])
        self.assertEqual(data["numberMatched"], 2)

    def test_pagination_next_link_present_when_more_items_remain(self):
        dataset = make_dataset(name="ds-one", path="ds-one")
        DatasetResource.objects.create(dataset=dataset, name="ds-one-a", path="/x/a.tif")
        DatasetResource.objects.create(dataset=dataset, name="ds-one-b", path="/x/b.tif")

        response = self.client.get(
            reverse("stac_api:item-list", kwargs={"name": "ds-one"}), {"limit": 1}
        )

        rels = {link["rel"] for link in response.json()["links"]}
        self.assertIn("next", rels)

    def test_no_next_link_on_final_page(self):
        dataset = make_dataset(name="ds-one", path="ds-one")
        DatasetResource.objects.create(dataset=dataset, name="ds-one-a", path="/x/a.tif")

        response = self.client.get(
            reverse("stac_api:item-list", kwargs={"name": "ds-one"}), {"limit": 100}
        )

        rels = {link["rel"] for link in response.json()["links"]}
        self.assertNotIn("next", rels)

    def test_no_next_link_when_limit_exactly_matches_remaining_items(self):
        dataset = make_dataset(name="ds-one", path="ds-one")
        DatasetResource.objects.create(dataset=dataset, name="ds-one-a", path="/x/a.tif")
        DatasetResource.objects.create(dataset=dataset, name="ds-one-b", path="/x/b.tif")

        response = self.client.get(
            reverse("stac_api:item-list", kwargs={"name": "ds-one"}), {"limit": 2, "offset": 0}
        )

        rels = {link["rel"] for link in response.json()["links"]}
        self.assertNotIn("next", rels)

    def test_malformed_limit_returns_400(self):
        make_dataset(name="ds-one", path="ds-one")

        response = self.client.get(
            reverse("stac_api:item-list", kwargs={"name": "ds-one"}), {"limit": "abc"}
        )

        self.assertEqual(response.status_code, 400)


class StacItemDetailViewTests(ReplicaReadsTestMixin, TestCase):
    def test_returns_dataset_resource_item(self):
        dataset = make_dataset(name="ds-one", path="ds-one")
        DatasetResource.objects.create(dataset=dataset, name="ds-one-2020", path="/x/2020.tif")

        response = self.client.get(
            reverse(
                "stac_api:item-detail", kwargs={"name": "ds-one", "item_id": "ds-one-2020"}
            )
        )

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["type"], "Feature")
        self.assertEqual(data["id"], "ds-one-2020")
        self.assertEqual(data["collection"], "ds-one")
        self.assertEqual(data["assets"], {})

    def test_via_link_points_at_the_customize_page(self):
        dataset = make_dataset(name="ds-one", path="ds-one")
        DatasetResource.objects.create(dataset=dataset, name="ds-one-2020", path="/x/2020.tif")

        response = self.client.get(
            reverse(
                "stac_api:item-detail", kwargs={"name": "ds-one", "item_id": "ds-one-2020"}
            )
        )

        via = next(link for link in response.json()["links"] if link["rel"] == "via")
        self.assertEqual(via["href"], f"{settings.FRONTEND_BASE_URL}/app")

    def test_unknown_item_returns_404(self):
        make_dataset(name="ds-one", path="ds-one")

        response = self.client.get(
            reverse("stac_api:item-detail", kwargs={"name": "ds-one", "item_id": "nope"})
        )

        self.assertEqual(response.status_code, 404)

    def test_boundary_item(self):
        make_feature_collection(
            name="gB_57dcd43_IND_ADM5", path="ind5", title="geoBoundaries v6 - India ADM5",
            source_name="geoBoundaries", group_level=5, feature_count=649710,
            other={"boundaryISO": "IND", "levelName": "Villages"},
        )

        response = self.client.get(
            reverse("stac_api:item-detail", kwargs={"name": "geoboundaries-v6", "item_id": "gB_57dcd43_IND_ADM5"})
        )

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["collection"], "geoboundaries-v6")
        props = data["properties"]
        self.assertEqual(props["geoquery:country"], "IND")
        self.assertEqual(props["geoquery:level"], 5)
        self.assertEqual(props["geoquery:level_name"], "Villages")
        self.assertEqual(props["geoquery:feature_count"], 649710)
        self.assertEqual(props["title"], "geoBoundaries v6 - India ADM5")

    def test_old_boundary_item_url_redirects(self):
        make_feature_collection(name="fc-one", path="fc-one", title="Atlas - One", source_name="Atlas")

        response = self.client.get(
            reverse("stac_api:item-detail", kwargs={"name": "fc-one", "item_id": "fc-one-item"})
        )

        self.assertEqual(response.status_code, 301)
        self.assertTrue(response["Location"].endswith("/collections/atlas/items/fc-one/"))

    def test_resource_without_own_geometry_or_datetime_falls_back_to_dataset(self):
        from django.contrib.gis.geos import Polygon

        dataset = make_dataset(
            name="ds-one", path="ds-one",
            spatial_extent=Polygon.from_bbox((1, 2, 3, 4)),
            temporal_start="2020-06-01T00:00:00Z",
        )
        DatasetResource.objects.create(dataset=dataset, name="ds-one-2020", path="/x/2020.tif")

        response = self.client.get(
            reverse(
                "stac_api:item-detail", kwargs={"name": "ds-one", "item_id": "ds-one-2020"}
            )
        )

        data = response.json()
        self.assertEqual(data["bbox"], [1.0, 2.0, 3.0, 4.0])
        self.assertEqual(data["properties"]["datetime"], "2020-06-01T00:00:00Z")

    def test_resource_and_dataset_without_temporal_falls_back_to_dataset_date_added(self):
        dataset = make_dataset(name="ds-one", path="ds-one")
        DatasetResource.objects.create(dataset=dataset, name="ds-one-2020", path="/x/2020.tif")

        response = self.client.get(
            reverse(
                "stac_api:item-detail", kwargs={"name": "ds-one", "item_id": "ds-one-2020"}
            )
        )

        data = response.json()
        self.assertIsNotNone(data["properties"]["datetime"])
        self.assertEqual(data["properties"]["datetime"], to_rfc3339(dataset.date_added))
