"""Custom boundary ingests survive being cut off (GEO-188).

On 2026-12-03 a rollout replaced the background workers while a 707-feature
upload was being ingested. Celery had acknowledged the job, so it never ran
again, and the upload existed only in the job's message. Now the upload is
saved with the request, the ingest is safe to run again, and
reset_stale_requests runs stalled ones again (or, eventually, fails them
with a message).
"""

from datetime import timedelta
from unittest import mock

from django.contrib.auth.models import Permission
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from analytics import ingest as ingest_module
from analytics.ingest import _collection_for, ingest_custom_boundary
from analytics.management.commands.reset_stale_requests import (
    MAX_INGEST_ATTEMPTS,
    _redispatch_stale_ingests,
)
from analytics.models import ExtractTask, ProcessingOption, Request, RequestMap, RequestUpload
from analytics.tasks.ingest import UPLOAD_LOST, ingest_custom_boundary_task
from analytics.tests.test_ingest import make_geojson_fc
from datasets.models import Dataset, DatasetResource
from features.models import FeatMap, FeatureCollection

DELAY = "analytics.tasks.ingest.ingest_custom_boundary_task.delay"


class IngestFixture(TestCase):
    def setUp(self):
        self.dataset = Dataset.objects.create(
            name="ds", path="/data/ds", active=True, public=True,
            other={"filters": {"band": {"type": "categorical", "categories": [1, 2]}}},
        )
        self.resources = [
            DatasetResource.objects.create(dataset=self.dataset, name=f"ds-r{i}", path=f"r{i}.tif")
            for i in (1, 2)
        ]
        ProcessingOption.objects.create(
            dataset=self.dataset, short_name="mean", function="rasterstats_default_mean",
            active=True, public=True,
        )
        self.datasets = [{"datasetName": "ds"}]

    def make_request(self, geojson=None, datasets=None, **upload):
        req = Request.objects.create(
            contact="a@example.com", source="web_custom", status=3, data={"upload_metadata": {}}
        )
        RequestUpload.objects.create(
            request=req,
            geojson=geojson or make_geojson_fc(3),
            datasets=datasets if datasets is not None else self.datasets,
            **upload,
        )
        return req

    def age(self, req, minutes=60, heartbeat_minutes=None):
        """Backdate a request's submission and its upload's heartbeat."""
        then = timezone.now() - timedelta(minutes=minutes)
        Request.objects.filter(pk=req.pk).update(submit_time=then)
        beat = None if heartbeat_minutes is None else timezone.now() - timedelta(minutes=heartbeat_minutes)
        RequestUpload.objects.filter(request=req).update(heartbeat_at=beat)


class SubmissionSavesUploadTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user(username="tester", email="t@example.com")
        user.user_permissions.add(Permission.objects.get(codename="beta_tester"))
        self.client.force_login(user)
        self.features = make_geojson_fc(2)
        self.payload = {
            "email": "t@example.com",
            "datasets": [{"datasetName": "ds"}],
            "customBoundary": {"fileName": "up.geojson", "featureCount": 2, "features": self.features},
        }

    @mock.patch(DELAY)
    def test_the_upload_is_saved_and_only_the_id_is_queued(self, delay):
        with self.captureOnCommitCallbacks(execute=True):
            resp = self.client.post(
                reverse("request-list-create"), data=self.payload, content_type="application/json"
            )

        self.assertEqual(resp.status_code, 201)
        upload = RequestUpload.objects.get(request_id=resp.json()["id"])
        self.assertEqual(upload.geojson, self.features)
        self.assertEqual(upload.datasets, [{"datasetName": "ds"}])
        self.assertEqual(upload.attempts, 1)
        self.assertIsNotNone(upload.heartbeat_at)
        delay.assert_called_once_with(resp.json()["id"])
        self.assertNotIn("FeatureCollection", str(Request.objects.get().data))


class IngestTaskTests(IngestFixture):
    def test_ingests_the_saved_upload_and_drops_it(self):
        req = self.make_request()

        ingest_custom_boundary_task(str(req.id))

        req.refresh_from_db()
        self.assertEqual(req.status, -1)
        self.assertEqual(RequestMap.objects.filter(request=req).count(), 3 * 2)
        self.assertFalse(RequestUpload.objects.filter(request=req).exists())

    def test_a_message_from_before_uploads_were_saved_still_works(self):
        req = Request.objects.create(contact="a@example.com", status=3, data={})

        ingest_custom_boundary_task(str(req.id), make_geojson_fc(2), self.datasets, None)

        req.refresh_from_db()
        self.assertEqual(req.status, -1)
        self.assertEqual(req.data["task_count"], 2 * 2)

    def test_without_a_saved_upload_the_request_fails_with_a_message(self):
        req = Request.objects.create(contact="a@example.com", status=3, data={})

        ingest_custom_boundary_task(str(req.id))

        req.refresh_from_db()
        self.assertEqual((req.status, req.data["error"]), (-2, UPLOAD_LOST))

    def test_a_request_no_longer_ingesting_is_left_alone(self):
        req = self.make_request()
        Request.objects.filter(pk=req.pk).update(status=-2)

        ingest_custom_boundary_task(str(req.id))

        self.assertFalse(FeatureCollection.objects.exists())
        self.assertEqual(Request.objects.get(pk=req.pk).status, -2)

    def test_options_the_dataset_doesnt_declare_are_skipped(self):
        bad = [{"datasetName": "ds", "kwargs": {"limit": 0}}]
        req = self.make_request(datasets=bad)

        ingest_custom_boundary_task(str(req.id))

        req.refresh_from_db()
        self.assertEqual(req.status, -2)
        self.assertFalse(ExtractTask.objects.exists())

    def test_declared_options_make_tasks(self):
        good = [{"datasetName": "ds", "kwargs": {"band": {"type": "categorical", "selected": [2]}}}]
        req = self.make_request(datasets=good)

        ingest_custom_boundary_task(str(req.id))

        req.refresh_from_db()
        self.assertEqual(req.status, -1)
        self.assertTrue(all(t.kwargs == good[0]["kwargs"] for t in ExtractTask.objects.all()))


class RerunTests(IngestFixture):
    def test_a_run_cut_off_after_the_features_reuses_them(self):
        req = self.make_request()
        # The first attempt got as far as the collection, then was killed
        _collection_for(req, make_geojson_fc(3))
        fc_id = Request.objects.get(pk=req.pk).data["fc_id"]

        ingest_custom_boundary_task(str(req.id))

        req.refresh_from_db()
        self.assertEqual(req.status, -1)
        self.assertEqual(FeatureCollection.objects.count(), 1)
        self.assertEqual(req.data["fc_id"], fc_id)
        self.assertEqual(FeatMap.objects.filter(fc_id=fc_id).count(), 3)
        self.assertEqual(ExtractTask.objects.count(), 3 * 2)

    def test_a_run_cut_off_partway_through_the_tasks_finishes_them(self):
        req = self.make_request()
        # The first attempt made the collection and one of its six tasks
        _collection_for(req, make_geojson_fc(3))
        fms = list(FeatMap.objects.filter(fc_id=Request.objects.get(pk=req.pk).data["fc_id"]))
        ExtractTask.objects.create(
            dataset_id=self.dataset.id, resource_ids=[self.resources[0].id], fm=fms[0],
            po=ProcessingOption.objects.get(), priority=1,
        )

        ingest_custom_boundary_task(str(req.id))

        req.refresh_from_db()
        self.assertEqual(req.status, -1)
        self.assertEqual(ExtractTask.objects.count(), 3 * 2)
        self.assertEqual(RequestMap.objects.filter(request=req).count(), 3 * 2)

    def test_running_again_after_success_changes_nothing(self):
        req = self.make_request()
        ingest_custom_boundary_task(str(req.id))
        RequestUpload.objects.create(request=req, geojson=make_geojson_fc(3), datasets=self.datasets)

        ingest_custom_boundary_task(str(req.id))

        self.assertEqual(FeatureCollection.objects.count(), 1)
        self.assertEqual(ExtractTask.objects.count(), 3 * 2)
        self.assertEqual(RequestMap.objects.filter(request=req).count(), 3 * 2)

    def test_the_last_step_is_skipped_if_another_attempt_finished_first(self):
        req = self.make_request()
        upload = RequestUpload.objects.get(request=req)
        _collection_for(req, upload.geojson)
        Request.objects.filter(pk=req.pk).update(status=-1)

        self.assertEqual(ingest_custom_boundary(upload.geojson, upload.datasets, req), (0, []))
        self.assertFalse(RequestMap.objects.exists())

    def test_long_ingests_keep_their_heartbeat_fresh(self):
        # 5 features x 2 resources = 10 tasks, inserted 3 at a time
        req = self.make_request(geojson=make_geojson_fc(5))
        with mock.patch.object(ingest_module, "TASK_BATCH", 3), mock.patch.object(
            ingest_module, "heartbeat", wraps=ingest_module.heartbeat
        ) as beat:
            ingest_custom_boundary(make_geojson_fc(5), self.datasets, req)
        # after the features, after each full batch (3), and after the dataset
        self.assertEqual(beat.call_count, 1 + 3 + 1)
        self.assertEqual(ExtractTask.objects.count(), 10)


class StaleIngestRecoveryTests(IngestFixture):
    @mock.patch(DELAY)
    def test_a_stalled_ingest_is_sent_again(self, delay):
        req = self.make_request(attempts=1)
        self.age(req, heartbeat_minutes=45)

        result = _redispatch_stale_ingests(30)

        self.assertEqual(result, {"count": 1, "redispatched": 1, "failed": 0})
        delay.assert_called_once_with(str(req.id))
        self.assertEqual(RequestUpload.objects.get(request=req).attempts, 2)

    @mock.patch(DELAY)
    def test_an_ingest_still_working_is_left_alone(self, delay):
        req = self.make_request(attempts=1)
        self.age(req, minutes=120, heartbeat_minutes=5)

        self.assertEqual(_redispatch_stale_ingests(30)["count"], 0)
        delay.assert_not_called()

    @mock.patch(DELAY)
    def test_a_new_request_is_left_alone(self, delay):
        self.make_request(attempts=1)

        self.assertEqual(_redispatch_stale_ingests(30)["count"], 0)
        delay.assert_not_called()

    @mock.patch(DELAY)
    def test_after_the_last_attempt_it_fails_with_a_message(self, delay):
        req = self.make_request(attempts=MAX_INGEST_ATTEMPTS)
        self.age(req, heartbeat_minutes=45)

        result = _redispatch_stale_ingests(30)

        self.assertEqual(result["failed"], 1)
        delay.assert_not_called()
        req.refresh_from_db()
        self.assertEqual(req.status, -2)
        self.assertIn("Please submit the request again", req.data["error"])
        self.assertFalse(RequestUpload.objects.filter(request=req).exists())

    @mock.patch(DELAY)
    def test_a_request_whose_upload_was_never_saved_fails(self, delay):
        req = Request.objects.create(contact="a@example.com", status=3, data={})
        self.age(req)

        self.assertEqual(_redispatch_stale_ingests(30)["failed"], 1)
        req.refresh_from_db()
        self.assertEqual((req.status, req.data["error"]), (-2, UPLOAD_LOST))

    @mock.patch(DELAY)
    def test_dry_run_changes_nothing(self, delay):
        req = self.make_request(attempts=1)
        self.age(req, heartbeat_minutes=45)

        self.assertEqual(_redispatch_stale_ingests(30, dry_run=True)["count"], 1)
        delay.assert_not_called()
        self.assertEqual(RequestUpload.objects.get(request=req).attempts, 1)
