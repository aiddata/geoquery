"""selection_availability: pair cursors where they can vouch, tasks where they cannot."""

import uuid
from datetime import timedelta

from django.contrib.gis.geos import Point
from django.db.models import F
from django.test import TestCase
from django.utils import timezone

from analytics.availability import selection_availability
from analytics.models import (
    Coverage,
    ExtractInputState,
    ExtractInvalidItem,
    ExtractTask,
    ExtractTaskBuildProgress,
    ExtractTaskLease,
    ProcessingOption,
)
from datasets.models import Dataset, DatasetResource
from features.models import FeatMap, Feature, FeatureCollection
from geoquery.testing import ReplicaReadsTestMixin


def settle():
    """Mark every input scope clean, as sync leaves them once reconciled."""
    ExtractInputState.objects.update(
        applied_generation=F("generation"),
        rewind_from=None,
        sync_pairs=False,
        reset_tasks=False,
        reset_coverage=False,
        bootstrap_pending=False,
    )


class SelectionAvailabilityTests(ReplicaReadsTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.dataset = Dataset.objects.create(
            name="ds", path="/data/ds", active=True, title="DS", is_global=True
        )
        cls.po = ProcessingOption.objects.create(
            dataset=cls.dataset, short_name="mean", function="rasterstats_default_mean", active=True
        )
        cls.resource = DatasetResource.objects.create(dataset=cls.dataset, name="r1", path="r1.tif")
        cls.fc = FeatureCollection.objects.create(name="fc", path="/data/fc", active=True)
        cls.fms = [
            FeatMap.objects.create(fc=cls.fc, geom=Feature.objects.create(shape=Point(i, 0)), name=f"F{i}")
            for i in range(3)
        ]
        cls.max_fm_id = max(fm.id for fm in cls.fms)

    def setUp(self):
        settle()

    def pair(self, po=None, cursor=None, resource=None, current=True, lap=1):
        po = po or self.po
        return ExtractTaskBuildProgress.objects.create(
            resource_ids=[(resource or self.resource).id],
            po=po,
            dataset_id=po.dataset_id,
            current=current,
            cursor_fm_id=self.max_fm_id if cursor is None else cursor,
            lap=lap,
        )

    def task(self, fm, po=None, status=1, resource=None):
        po = po or self.po
        return ExtractTask.objects.create(
            resource_ids=[(resource or self.resource).id],
            dataset_id=po.dataset_id, fm=fm, po=po, status=status,
        )

    def available(self, **kwargs):
        return selection_availability([self.fc.id], [self.po.id], **kwargs)

    # -- the cursor path -------------------------------------------------------

    def test_a_cursor_past_the_selection_answers_without_reading_tasks(self):
        self.pair()

        with self.assertNumQueries(2):
            result = self.available()

        self.assertEqual(result.total_features, 3)
        self.assertEqual(result.options, {(self.dataset.id, self.po.id): 3})
        self.assertEqual(result.datasets, {self.dataset.id: 3})
        self.assertEqual(result.live_dataset_ids, frozenset())
        self.assertEqual(result.coverage_fraction(self.dataset.id), 1.0)

    def test_the_furthest_current_pair_vouches_for_the_option(self):
        """A new resource's pair starting from 0 does not hide the years
        already processed: a feature counts once any resource has it."""
        self.pair()
        newer = DatasetResource.objects.create(dataset=self.dataset, name="r2", path="r2.tif")
        self.pair(cursor=0, resource=newer)
        settle()

        result = self.available()

        self.assertEqual(result.datasets, {self.dataset.id: 3})
        self.assertEqual(result.live_dataset_ids, frozenset())

    def test_a_retired_pair_vouches_for_nothing(self):
        self.pair(current=False)
        self.task(self.fms[0])

        result = self.available()

        self.assertEqual(result.datasets, {self.dataset.id: 1})
        self.assertIn(self.dataset.id, result.live_dataset_ids)

    def test_a_non_global_dataset_counts_only_covered_features(self):
        Dataset.objects.filter(pk=self.dataset.pk).update(is_global=False)
        for fm in self.fms[:2]:
            Coverage.objects.create(geom_id=fm.geom_id, dataset=self.dataset, status=1)
        Coverage.objects.create(geom_id=self.fms[2].geom_id, dataset=self.dataset, status=0)
        self.pair()
        settle()

        result = self.available()

        self.assertEqual(result.datasets, {self.dataset.id: 2})
        self.assertAlmostEqual(result.coverage_fraction(self.dataset.id), 0.667)
        self.assertEqual(result.live_dataset_ids, frozenset())

    def test_a_non_global_dataset_covering_nothing_is_absent(self):
        Dataset.objects.filter(pk=self.dataset.pk).update(is_global=False)
        self.pair()

        result = self.available()

        self.assertEqual(result.options, {})
        self.assertEqual(result.datasets, {})

    # -- laps (GEO-199) ---------------------------------------------------------

    def test_a_second_lap_pair_vouches_for_a_first_pass_selection_wherever_its_cursor_is(self):
        self.pair(cursor=0, lap=2)

        result = self.available()

        self.assertEqual(result.datasets, {self.dataset.id: 3})
        self.assertEqual(result.live_dataset_ids, frozenset())

    def test_a_second_lap_cursor_past_an_adm5_selection_vouches_for_it(self):
        FeatureCollection.objects.filter(pk=self.fc.pk).update(group_level=5)
        self.pair(lap=2)

        result = self.available()

        self.assertEqual(result.datasets, {self.dataset.id: 3})
        self.assertEqual(result.live_dataset_ids, frozenset())

    def test_a_second_lap_cursor_short_of_an_adm5_selection_reads_tasks(self):
        FeatureCollection.objects.filter(pk=self.fc.pk).update(group_level=5)
        self.pair(cursor=0, lap=2)
        self.task(self.fms[0])

        self.assert_reads_tasks(self.available())

    def test_a_first_lap_cursor_vouches_for_no_adm5_selection(self):
        FeatureCollection.objects.filter(pk=self.fc.pk).update(group_level=5)
        self.pair()
        self.task(self.fms[0])

        self.assert_reads_tasks(self.available())

    # -- falling back to the tasks ----------------------------------------------

    def assert_reads_tasks(self, result, expected=1):
        self.assertIn(self.dataset.id, result.live_dataset_ids)
        self.assertEqual(result.datasets.get(self.dataset.id, 0), expected)

    def test_a_cursor_short_of_the_selection_reads_tasks(self):
        self.pair(cursor=self.fms[0].id)
        self.task(self.fms[0])

        self.assert_reads_tasks(self.available())

    def test_an_option_without_a_current_pair_reads_tasks(self):
        self.task(self.fms[0])

        self.assert_reads_tasks(self.available())

    def test_one_unvouched_option_sends_its_whole_dataset_to_the_tasks(self):
        """The per-dataset count is a union over options, so it cannot be
        half from cursors and half from tasks."""
        other = ProcessingOption.objects.create(
            dataset=self.dataset, short_name="max", function="rasterstats_default_max", active=True
        )
        self.pair()
        self.task(self.fms[0], po=other)
        settle()

        result = selection_availability([self.fc.id], [self.po.id, other.id])

        self.assertIn(self.dataset.id, result.live_dataset_ids)
        self.assertEqual(result.options, {(self.dataset.id, other.id): 1})

    def test_a_dirty_dataset_reads_tasks(self):
        self.pair()
        self.task(self.fms[0])
        ExtractInputState.objects.filter(kind="dataset", object_id=self.dataset.id).update(
            generation=F("generation") + 1
        )

        self.assert_reads_tasks(self.available())

    def test_a_dataset_being_reset_reads_as_unprocessed(self):
        """The task read applies only_valid, as get_data does."""
        self.pair()
        self.task(self.fms[0])
        ExtractInputState.objects.filter(kind="dataset", object_id=self.dataset.id).update(
            reset_tasks=True
        )

        self.assert_reads_tasks(self.available(), expected=0)

    def test_a_pending_dataset_rewind_reads_tasks(self):
        self.pair()
        self.task(self.fms[0])
        ExtractInputState.objects.filter(kind="dataset", object_id=self.dataset.id).update(
            rewind_from=0
        )

        self.assert_reads_tasks(self.available())

    def test_pending_reset_items_on_the_dataset_read_tasks(self):
        self.pair()
        self.task(self.fms[0])
        ExtractInvalidItem.objects.create(
            scope_kind="dataset", scope_id=self.dataset.id, item_kind="option", item_id=self.po.id
        )

        self.assert_reads_tasks(self.available(), expected=0)

    def test_an_in_flight_lease_over_the_selection_reads_tasks(self):
        pair = self.pair()
        self.task(self.fms[0])
        ExtractTaskLease.objects.create(
            progress=pair, dataset_id=self.dataset.id, resource_ids=[self.resource.id],
            po_id=self.po.id, fm_ids=[self.fms[1].id], token=uuid.uuid4(),
            leased_until=timezone.now() + timedelta(minutes=5),
        )

        self.assert_reads_tasks(self.available())

    def test_a_lease_elsewhere_does_not(self):
        other_fc = FeatureCollection.objects.create(name="other", path="/data/other", active=True)
        elsewhere = FeatMap.objects.create(
            fc=other_fc, geom=Feature.objects.create(shape=Point(9, 9)), name="Elsewhere"
        )
        pair = self.pair()
        ExtractTaskLease.objects.create(
            progress=pair, dataset_id=self.dataset.id, resource_ids=[self.resource.id],
            po_id=self.po.id, fm_ids=[elsewhere.id], token=uuid.uuid4(),
            leased_until=timezone.now() + timedelta(minutes=5),
        )
        settle()

        self.assertEqual(self.available().live_dataset_ids, frozenset())

    def test_a_dirty_collection_reads_tasks_for_everything(self):
        self.pair()
        self.task(self.fms[0])
        ExtractInputState.objects.filter(kind="collection", object_id=self.fc.id).update(
            rewind_from=self.fms[0].id
        )

        self.assert_reads_tasks(self.available())

    def test_a_collection_with_no_input_state_reads_tasks(self):
        """A missing row is an initialization error, never clean."""
        self.pair()
        self.task(self.fms[0])
        ExtractInputState.objects.filter(kind="collection", object_id=self.fc.id).delete()

        self.assert_reads_tasks(self.available())

    def test_a_feature_with_a_pending_reset_reads_tasks_for_everything(self):
        self.pair()
        self.task(self.fms[0])
        ExtractInvalidItem.objects.create(
            scope_kind="collection", scope_id=self.fc.id, item_kind="feature", item_id=self.fms[1].id
        )

        self.assert_reads_tasks(self.available())

    def test_a_user_upload_reads_tasks(self):
        """Uploads are never leased, so no cursor speaks for them."""
        FeatureCollection.objects.filter(pk=self.fc.pk).update(is_user_upload=True)
        self.pair()
        self.task(self.fms[0])
        settle()

        self.assert_reads_tasks(self.available())

    def test_an_inactive_collection_reads_tasks(self):
        """The lease page skips inactive collections, so a cursor passing their
        features says nothing about them."""
        FeatureCollection.objects.filter(pk=self.fc.pk).update(active=False)
        self.pair()
        self.task(self.fms[0])
        settle()

        self.assert_reads_tasks(self.available())

    # -- the task read ------------------------------------------------------------

    def test_the_task_read_counts_options_and_their_union_in_one_pass(self):
        other = ProcessingOption.objects.create(
            dataset=self.dataset, short_name="max", function="rasterstats_default_max", active=True
        )
        self.task(self.fms[0])
        self.task(self.fms[1], po=other)
        self.task(self.fms[2], po=other, status=0)

        with self.assertNumQueries(3):
            result = selection_availability([self.fc.id], [self.po.id, other.id])

        self.assertEqual(
            result.options,
            {(self.dataset.id, self.po.id): 1, (self.dataset.id, other.id): 1},
        )
        self.assertEqual(result.datasets, {self.dataset.id: 2})

    def test_force_live_agrees_with_the_cursor_when_every_feature_is_done(self):
        self.pair()
        for fm in self.fms:
            self.task(fm)

        cursor = self.available()
        live = self.available(force_live=True)

        self.assertEqual(cursor.live_dataset_ids, frozenset())
        self.assertEqual(live.live_dataset_ids, frozenset({self.dataset.id}))
        self.assertEqual((cursor.options, cursor.datasets), (live.options, live.datasets))

    # -- edges ---------------------------------------------------------------------

    def test_no_options_still_counts_the_features(self):
        result = selection_availability([self.fc.id], [])

        self.assertEqual(result.total_features, 3)
        self.assertEqual(result.options, {})

    def test_no_collections_is_empty(self):
        self.assertEqual(selection_availability([], [self.po.id]).total_features, 0)
