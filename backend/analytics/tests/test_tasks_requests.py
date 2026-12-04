from unittest import mock

from django.test import TestCase

from analytics.models import ExtractTask, Request, RequestMap
from analytics.services import create_request
from analytics.tasks.requests import materialize_request_tasks
from datasets.models import Dataset, DatasetResource
from features.models import Feature, FeatMap, FeatureCollection
from analytics.models import ProcessingOption


class MaterializeRequestTasksTest(TestCase):
    def setUp(self):
        self.dataset = Dataset.objects.create(
            name="ds", path="/data/ds", active=True, public=True
        )
        self.resource = DatasetResource.objects.create(
            dataset=self.dataset, name="ds-r1", path="r1.tif"
        )
        self.po = ProcessingOption.objects.create(
            dataset=self.dataset,
            short_name="mean",
            function="rasterstats_default_mean",
            active=True,
            public=True,
        )
        self.fc = FeatureCollection.objects.create(
            name="fc", path="/data/fc", active=True, public=True
        )
        self.feature = Feature.objects.create(shape="POINT(0 0)")
        self.fm = FeatMap.objects.create(fc=self.fc, geom=self.feature)

    def submit(self):
        return create_request(
            user=None,
            contact="a@example.com",
            name=None,
            feature_ids=[self.feature.id],
            datasets=[{"datasetName": self.dataset.name}],
        )

    def test_missing_request_logs_and_returns(self):
        # Must not raise for a request_id that doesn't exist (e.g. a retried
        # task after the request was somehow deleted).
        materialize_request_tasks("00000000-0000-0000-0000-000000000000")

    def test_a_request_no_longer_materializing_is_skipped_before_any_work(self):
        # A copy of the message delivered after the request failed (or was
        # materialized) must not resolve it again: for a request that failed
        # for being too large, that is the work that ran workers out of memory.
        created = self.submit()
        Request.objects.filter(id=created.request.id).update(status=-2)

        with mock.patch("analytics.tasks.requests.materialize_request") as materialize:
            materialize_request_tasks(str(created.request.id))

        materialize.assert_not_called()
        created.request.refresh_from_db()
        self.assertEqual(created.request.status, -2)

    def test_a_failure_part_way_unlinks_the_request(self):
        # Batches commit as they go; a failed request keeps no links, so its
        # unfinished tasks are left for a reset to delete.
        from analytics import services

        second = Feature.objects.create(shape="POINT(1 1)")
        FeatMap.objects.create(fc=self.fc, geom=second)
        created = create_request(
            user=None, contact="a@example.com", name=None,
            feature_ids=[self.feature.id, second.id],
            datasets=[{"datasetName": self.dataset.name}],
        )
        real = services._build_task_batch
        calls = []

        def fail_the_second_batch(resolved, fms):
            calls.append(1)
            if len(calls) == 2:
                raise RuntimeError("boom")
            return real(resolved, fms)

        with (
            mock.patch.object(services, "TASK_BATCH", 1),
            mock.patch.object(services, "_build_task_batch", side_effect=fail_the_second_batch),
            self.assertRaises(RuntimeError),
        ):
            materialize_request_tasks(str(created.request.id))

        created.request.refresh_from_db()
        self.assertEqual(created.request.status, -2)
        self.assertFalse(RequestMap.objects.filter(request=created.request).exists())

    def test_a_copy_that_fails_beside_a_live_run_leaves_its_request_alone(self):
        # Another run holds the claim and has linked some tasks; a copy that
        # fails (here before it even claims) must not fail the request or
        # delete the other run's links.
        from django.utils import timezone

        created = self.submit()
        materialize_request_tasks(str(created.request.id))
        links = RequestMap.objects.filter(request=created.request).count()
        Request.objects.filter(id=created.request.id).update(status=4, process_time=timezone.now())

        with (
            mock.patch(
                "analytics.tasks.requests.materialize_request", side_effect=RuntimeError("boom")
            ),
            self.assertRaises(RuntimeError),
        ):
            materialize_request_tasks(str(created.request.id))

        created.request.refresh_from_db()
        self.assertEqual(created.request.status, 4)
        self.assertEqual(RequestMap.objects.filter(request=created.request).count(), links)

    def test_success_creates_tasks_and_queues_the_request(self):
        created = self.submit()

        materialize_request_tasks(str(created.request.id))

        created.request.refresh_from_db()
        self.assertEqual(created.request.status, -1)
        self.assertEqual(ExtractTask.objects.count(), 1)
        self.assertEqual(RequestMap.objects.count(), 1)

    def test_success_schedules_the_completion_sweep(self):
        created = self.submit()

        with (
            mock.patch("analytics.tasks.maintenance.process_user_requests.delay") as mock_sweep,
            self.captureOnCommitCallbacks(execute=True),
        ):
            materialize_request_tasks(str(created.request.id))

        mock_sweep.assert_called_once_with()

    def test_no_extract_tasks_sets_error_status(self):
        created = self.submit()
        Dataset.objects.filter(pk=self.dataset.pk).update(public=False)

        materialize_request_tasks(str(created.request.id))

        created.request.refresh_from_db()
        self.assertEqual(created.request.status, -2)
        self.assertIn("error", created.request.data)
        self.assertIn("error_detail", created.request.data)

    def test_unexpected_exception_sets_error_status_and_reraises(self):
        created = self.submit()

        with mock.patch(
            "analytics.tasks.requests.materialize_request",
            side_effect=RuntimeError("boom"),
        ):
            with self.assertRaises(RuntimeError):
                materialize_request_tasks(str(created.request.id))

        created.request.refresh_from_db()
        self.assertEqual(created.request.status, -2)
        self.assertEqual(created.request.data["error"], "boom")
