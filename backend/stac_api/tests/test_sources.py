from django.test import TestCase

from datasets.models import Dataset, DatasetResource
from features.models import FeatureCollection
from geoquery.testing import ReplicaReadsTestMixin
from stac_api.sources import (
    all_collection_sources,
    get_collection_source,
    get_item,
    get_items_for_collection,
    boundary_set_location,
    boundary_sources,
    is_boundary_source,
    is_feature_collection,
    item_stac_id,
)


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


class IsFeatureCollectionTests(TestCase):
    def test_true_for_a_feature_collection(self):
        fc = make_feature_collection(name="fc-one", path="fc-one")
        self.assertTrue(is_feature_collection(fc))

    def test_false_for_a_dataset(self):
        dataset = make_dataset(name="ds-one", path="ds-one")
        self.assertFalse(is_feature_collection(dataset))


class GetCollectionSourceTests(ReplicaReadsTestMixin, TestCase):
    def test_finds_a_dataset_by_name(self):
        make_dataset(name="ds-one", path="ds-one")
        self.assertIsInstance(get_collection_source("ds-one"), Dataset)

    def test_finds_a_boundary_source_by_id(self):
        make_feature_collection(name="fc-one", path="fc-one", title="Atlas - Study Area", source_name="Atlas")
        self.assertTrue(is_boundary_source(get_collection_source("atlas")))

    def test_a_boundary_set_is_not_a_collection(self):
        make_feature_collection(name="fc-one", path="fc-one")
        self.assertIsNone(get_collection_source("fc-one"))

    def test_returns_none_when_not_found(self):
        self.assertIsNone(get_collection_source("does-not-exist"))

    def test_ignores_inactive_dataset(self):
        make_dataset(name="hidden", path="hidden", active=False)
        self.assertIsNone(get_collection_source("hidden"))

    def test_ignores_private_feature_collection(self):
        make_feature_collection(name="hidden-fc", path="hidden-fc", public=False, source_name="Hidden")
        self.assertIsNone(get_collection_source("hidden"))

    def test_dataset_wins_the_tiebreak_on_a_name_collision(self):
        make_dataset(name="shared-name", path="ds-path")
        make_feature_collection(name="fc", path="fc-path", title="Shared Name")

        self.assertIsInstance(get_collection_source("shared-name"), Dataset)

class AllCollectionSourcesTests(ReplicaReadsTestMixin, TestCase):
    def test_combines_datasets_and_boundary_sources(self):
        make_dataset(name="ds-one", path="ds-one")
        make_feature_collection(name="fc-one", path="fc-one", title="Atlas - One", source_name="Atlas")
        make_feature_collection(name="fc-two", path="fc-two", title="Atlas - Two", source_name="Atlas")

        names = {s.name for s in all_collection_sources()}

        self.assertEqual(names, {"ds-one", "atlas"})

    def test_excludes_inactive_and_private(self):
        make_dataset(name="visible", path="visible")
        make_dataset(name="hidden", path="hidden", active=False)

        names = {s.name for s in all_collection_sources()}

        self.assertEqual(names, {"visible"})

    def test_orders_combined_results_by_name_interleaved(self):
        make_dataset(name="b-thing", path="b-thing")
        make_feature_collection(name="fc", path="fc", title="A Thing")
        make_dataset(name="c-thing", path="c-thing")

        names = [s.name for s in all_collection_sources()]

        self.assertEqual(names, ["a-thing", "b-thing", "c-thing"])

class GetItemsForCollectionTests(ReplicaReadsTestMixin, TestCase):
    def test_returns_dataset_resources_for_a_dataset(self):
        dataset = make_dataset(name="ds-one", path="ds-one")
        DatasetResource.objects.create(dataset=dataset, name="ds-one-2020", path="/x/2020.tif")

        items = get_items_for_collection(dataset)

        self.assertEqual([i.name for i in items], ["ds-one-2020"])

    def test_returns_the_boundary_sets_of_a_boundary_source(self):
        make_feature_collection(name="fc-one", path="fc-one", title="Atlas - One", source_name="Atlas")
        make_feature_collection(name="fc-two", path="fc-two", title="Atlas - Two", source_name="Atlas")

        items = get_items_for_collection(get_collection_source("atlas"))

        self.assertEqual([i.name for i in items], ["fc-one", "fc-two"])

class ItemStacIdTests(TestCase):
    def test_dataset_resource_uses_its_own_name(self):
        dataset = make_dataset(name="ds-one", path="ds-one")
        resource = DatasetResource.objects.create(dataset=dataset, name="ds-one-2020", path="/x/2020.tif")

        self.assertEqual(item_stac_id(resource), "ds-one-2020")

    def test_boundary_set_uses_its_own_name(self):
        fc = make_feature_collection(name="fc-one", path="fc-one")

        self.assertEqual(item_stac_id(fc), "fc-one")

class GetItemTests(ReplicaReadsTestMixin, TestCase):
    def test_finds_a_dataset_resource_item_by_stac_id(self):
        dataset = make_dataset(name="ds-one", path="ds-one")
        DatasetResource.objects.create(dataset=dataset, name="ds-one-2020", path="/x/2020.tif")

        item = get_item(dataset, "ds-one-2020")

        self.assertIsNotNone(item)
        self.assertEqual(item.name, "ds-one-2020")

    def test_finds_a_boundary_set_item(self):
        make_feature_collection(name="fc-one", path="fc-one", title="Atlas - One", source_name="Atlas")

        self.assertEqual(get_item(get_collection_source("atlas"), "fc-one").name, "fc-one")

    def test_returns_none_when_item_not_found(self):
        dataset = make_dataset(name="ds-one", path="ds-one")

        self.assertIsNone(get_item(dataset, "nope"))


class BoundarySourcesTests(ReplicaReadsTestMixin, TestCase):
    def test_groups_sets_by_source_with_the_shared_title_prefix(self):
        for iso in ("ABW", "AFG"):
            make_feature_collection(
                name=f"gB_57dcd43_{iso}_ADM0", path=f"p-{iso}",
                title=f"geoBoundaries v6 - {iso} ADM0 (Country)", source_name="geoBoundaries",
            )

        [source] = boundary_sources()

        self.assertEqual((source.name, source.title), ("geoboundaries-v6", "geoBoundaries v6"))
        self.assertEqual(len(source.members), 2)

    def test_a_new_geoboundaries_build_is_a_separate_source(self):
        make_feature_collection(name="gB_57dcd43_ABW_ADM0", path="a", title="geoBoundaries v6 - Aruba",
                                source_name="geoBoundaries")
        make_feature_collection(name="gB_99aa00b_ABW_ADM0", path="b", title="geoBoundaries v7 - Aruba",
                                source_name="geoBoundaries")

        self.assertEqual([s.name for s in boundary_sources()], ["geoboundaries-v6", "geoboundaries-v7"])

    def test_title_falls_back_to_the_source_name(self):
        make_feature_collection(name="tiger", path="tiger", title="US CENSUS TIGER/Line 2025 COUNTY",
                                source_name="United States Census Bureau")

        [source] = boundary_sources()

        self.assertEqual((source.name, source.title), ("united-states-census-bureau", "United States Census Bureau"))

    def test_colliding_ids_get_a_suffix(self):
        make_feature_collection(name="a", path="a", title="Same - One", source_name="Source A")
        make_feature_collection(name="b", path="b", title="Same - Two", source_name="Source B")

        self.assertEqual(sorted(s.name for s in boundary_sources()), ["same", "same-2"])

    def test_locates_a_boundary_set_by_name(self):
        make_feature_collection(name="fc-one", path="fc-one", title="Atlas - One", source_name="Atlas")

        self.assertEqual(boundary_set_location("fc-one"), ("atlas", "fc-one"))
        self.assertIsNone(boundary_set_location("nope"))
