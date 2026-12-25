import json
import os
import runpy
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from django.contrib.gis.geos import Point
from django.core.exceptions import ImproperlyConfigured
from django.db import connection
from django.test import SimpleTestCase, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import NoReverseMatch, reverse

from analytics.models import ExtractTask, ProcessingOption
from datasets.models import Dataset
from features.models import FeatMap, Feature, FeatureCollection
from geoquery.testing import ReplicaReadsTestMixin
from stats.builder import StatsBuilder


class StatsDataViewTests(ReplicaReadsTestMixin, TestCase):
    """The stats endpoint must not query the database on request.

    It serves a snapshot built every 30 minutes by default by build_stats_report. The page
    previously polled a live endpoint for queue counts, which ran a GROUP BY
    over ~280M extract_tasks rows -- a global aggregate no filter can prune --
    at ~16s and millions of block reads per call. That made the page 504 as
    soon as two requests overlapped, and survived two attempted fixes because
    the slow path was the poll, not the page. The live-collect fallback reads
    through the "replica" alias.
    """

    def test_snapshot_is_served_without_touching_the_database(self):
        payload = {"total": 7, "status_counts": {}, "extract_counts": {}}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "geoquery_stats.json"
            path.write_text(json.dumps(payload), encoding="utf-8")

            with override_settings(STATS_REPORT_PATH=str(path)):
                # Zero queries is the point: anything else means the endpoint
                # is doing work per request again.
                with self.assertNumQueries(0):
                    response = self.client.get(reverse("stats-data"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["total"], 7)

    def test_missing_snapshot_falls_back_to_a_live_collect(self):
        with tempfile.TemporaryDirectory() as tmp:
            with override_settings(STATS_REPORT_PATH=str(Path(tmp) / "absent.json")):
                response = self.client.get(reverse("stats-data"))

        self.assertEqual(response.status_code, 200)
        self.assertIn("extract_counts", response.json())

    def test_corrupt_snapshot_falls_back_rather_than_erroring(self):
        # A half-written file must not take the page down.
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "geoquery_stats.json"
            path.write_text("{not valid json", encoding="utf-8")
            with override_settings(STATS_REPORT_PATH=str(path)):
                response = self.client.get(reverse("stats-data"))

        self.assertEqual(response.status_code, 200)
        self.assertIn("extract_counts", response.json())

    def test_there_is_no_live_queue_endpoint(self):
        # Regression guard. Reintroducing a per-request queue endpoint puts the
        # 280M-row aggregate back on the page load path.
        with self.assertRaises(NoReverseMatch):
            reverse("stats-workers")
        self.assertEqual(self.client.get("/stats/workers/").status_code, 404)

    def test_django_no_longer_claims_the_stats_page_path(self):
        # /stats belongs to the SvelteKit app now. If Django answers it, the
        # app route is shadowed and users get a dead page instead.
        self.assertEqual(self.client.get("/stats/").status_code, 404)


class StatsBuilderTests(ReplicaReadsTestMixin, TestCase):
    # StatsBuilder reads through the "replica" alias.

    def test_payload_carries_the_queue_counts_the_page_renders(self):
        data = StatsBuilder().collect()

        self.assertIn("extract_counts", data)
        for key in ("completed", "pending", "claimed", "processing", "error", "total"):
            self.assertIn(key, data["extract_counts"])
            self.assertIsInstance(data["extract_counts"][key], int)

        self.assertIn("status_counts", data)
        self.assertIn("generated_at", data)

    def test_build_writes_json_atomically(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "geoquery_stats.json"
            status = StatsBuilder(out).build()

            self.assertEqual(status, "Success")
            self.assertIn("extract_counts", json.loads(out.read_text()))
            # the temp file used for the atomic replace must not survive
            self.assertEqual(list(Path(tmp).glob("*.tmp")), [])

    def test_extract_counts_and_calendar_rollups_share_one_scan_per_dataset(self):
        fc = FeatureCollection.objects.create(name="stats", path="/data/stats")
        fm = FeatMap.objects.create(
            fc=fc, geom=Feature.objects.create(shape=Point(0, 0)), name="stats"
        )
        datasets = [
            Dataset.objects.create(name=f"stats-{i}", path=f"/data/stats-{i}")
            for i in range(2)
        ]  # Inactive/private datasets still count.
        dates = [
            datetime(2024, 12, 31, 23, 59, tzinfo=timezone.utc),
            datetime(2025, 1, 1, tzinfo=timezone.utc),
            datetime(2025, 1, 31, tzinfo=timezone.utc),
            datetime(2025, 2, 1, tzinfo=timezone.utc),
        ]
        for dataset in datasets:
            po = ProcessingOption.objects.create(
                dataset=dataset, short_name="mean", function="mean"
            )
            rows = [(1, date) for date in dates] + [
                (1, dates[0]), (1, None), (0, None), (2, None),
                (3, None), (-1, dates[1]), (99, None),
            ]
            for i, (status, complete_time) in enumerate(rows):
                ExtractTask.objects.create(
                    dataset_id=dataset.id, po=po, fm=fm, resource_ids=[i],
                    status=status, complete_time=complete_time,
                )

        with CaptureQueriesContext(connection) as queries:
            data = StatsBuilder().collect()

        self.assertEqual(data["extract_counts"], {
            "completed": 12, "pending": 2, "claimed": 2,
            "processing": 2, "error": 2, "total": 22,
        })
        self.assertEqual(data["extract_time_series"], {
            "day": [
                {"date": "2024-12-31", "count": 4},
                {"date": "2025-01-01", "count": 2},
                {"date": "2025-01-31", "count": 2},
                {"date": "2025-02-01", "count": 2},
            ],
            "month": [
                {"date": "2024-12", "count": 4},
                {"date": "2025-01", "count": 4},
                {"date": "2025-02", "count": 2},
            ],
            "year": [
                {"date": "2024", "count": 4},
                {"date": "2025", "count": 6},
            ],
        })
        scans = [q["sql"] for q in queries if 'FROM "extract_tasks"' in q["sql"]]
        self.assertEqual(len(scans), len(datasets))
        for dataset, sql in zip(datasets, scans):
            self.assertIn(f'"dataset_id" = {dataset.id}', sql)
            self.assertIn("GROUP BY", sql)

    def test_empty_extract_series(self):
        self.assertEqual(
            StatsBuilder().collect()["extract_time_series"],
            {"day": [], "month": [], "year": []},
        )


class StatsScheduleTests(SimpleTestCase):
    def load_settings(self, interval=None):
        env = os.environ.copy()
        env.pop("STATS_REPORT_INTERVAL_SECONDS", None)
        if interval is not None:
            env["STATS_REPORT_INTERVAL_SECONDS"] = str(interval)
        with mock.patch.dict(os.environ, env, clear=True):
            return runpy.run_path(
                str(Path(__file__).resolve().parents[1] / "geoquery" / "settings.py")
            )

    def test_default_is_every_30_minutes_and_expires_before_next_tick(self):
        entry = self.load_settings()["CELERY_BEAT_SCHEDULE"]["build-stats-report"]
        self.assertEqual(entry["schedule"], 1800)
        self.assertGreater(entry["options"]["expires"], 0)
        self.assertLess(entry["options"]["expires"], entry["schedule"])

    def test_interval_and_expiry_are_configurable(self):
        for interval in (1, 125, 7200):
            with self.subTest(interval=interval):
                entry = self.load_settings(interval)["CELERY_BEAT_SCHEDULE"]["build-stats-report"]
                self.assertEqual(entry["schedule"], interval)
                self.assertGreater(entry["options"]["expires"], 0)
                self.assertLess(entry["options"]["expires"], interval)

    def test_zero_interval_disables_the_report(self):
        loaded = self.load_settings(0)
        self.assertFalse(loaded["STATS_REPORT_ENABLED"])
        self.assertNotIn("build-stats-report", loaded["CELERY_BEAT_SCHEDULE"])
        # Only the stats entry goes; the rest of the schedule is untouched.
        self.assertIn("sync-extract-work", loaded["CELERY_BEAT_SCHEDULE"])

    def test_negative_interval_is_rejected(self):
        with self.assertRaisesMessage(ImproperlyConfigured, "STATS_REPORT_INTERVAL_SECONDS"):
            self.load_settings(-1)


@override_settings(STATS_REPORT_ENABLED=False)
class StatsDisabledTests(ReplicaReadsTestMixin, TestCase):
    """With the report disabled nothing may run the extract_tasks aggregate."""

    def test_existing_snapshot_is_still_served(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "geoquery_stats.json"
            path.write_text(json.dumps({"total": 7}), encoding="utf-8")
            with override_settings(STATS_REPORT_PATH=str(path)):
                with self.assertNumQueries(0):
                    response = self.client.get(reverse("stats-data"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["total"], 7)

    def test_missing_snapshot_is_not_built_live(self):
        with tempfile.TemporaryDirectory() as tmp:
            with override_settings(STATS_REPORT_PATH=str(Path(tmp) / "absent.json")):
                with mock.patch.object(StatsBuilder, "collect") as collect:
                    response = self.client.get(reverse("stats-data"))

        collect.assert_not_called()
        self.assertEqual(response.status_code, 503)

    def test_queued_task_does_not_build(self):
        from analytics.tasks.maintenance import build_stats_report

        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "geoquery_stats.json"
            with override_settings(STATS_REPORT_PATH=str(out)):
                with mock.patch.object(StatsBuilder, "build") as build:
                    result = build_stats_report()

        build.assert_not_called()
        self.assertEqual(result, {"status": "Disabled"})
        self.assertFalse(out.exists())


class LegacyCountInSnapshotTests(ReplicaReadsTestMixin, TestCase):
    # StatsBuilder reads through the "replica" alias.

    def test_snapshot_counts_legacy_requests_separately(self):
        from analytics.models import LegacyRequest

        LegacyRequest.objects.create(
            id="a" * 24,
            contact="alice@example.com",
            custom_name="Legacy",
            submit_time=datetime(2018, 1, 1, tzinfo=timezone.utc),
            complete_time=datetime(2018, 1, 1, 1, tzinfo=timezone.utc),
            boundary_title="Kenya ADM1",
            boundary_name="ken_adm1_gadm28",
            boundary_group="ken_gadm28",
            dataset_titles=["Population"],
            dataset_count=1,
            data={},
        )

        snapshot = StatsBuilder().collect()

        self.assertEqual(snapshot["legacy_request_count"], 1)
        # Legacy rows live in their own table and must not inflate the
        # current system's figures: no Request rows exist here.
        self.assertEqual(snapshot["total"], 0)
        self.assertEqual(sum(snapshot["status_counts"].values()), 0)


class StatsSummaryTests(ReplicaReadsTestMixin, TestCase):
    """Turnaround, most-requested lists and availability counts in the snapshot."""

    def setUp(self):
        from analytics.models import Request

        self.Request = Request
        self.public_ds = Dataset.objects.create(name="pop", title="Population", path="/d/pop", active=True, public=True)
        self.private_ds = Dataset.objects.create(name="secret", title="Secret", path="/d/secret", active=True, public=False)
        self.public_fc = FeatureCollection.objects.create(name="gha", title="Ghana ADM1", path="/b/gha", active=True, public=True)
        self.upload_fc = FeatureCollection.objects.create(
            name="mine", title="My upload", path="/b/mine", active=True, public=True, is_user_upload=True
        )
        self.public_geom = Feature.objects.create(shape=Point(0, 0))
        self.upload_geom = Feature.objects.create(shape=Point(1, 1))
        FeatMap.objects.create(fc=self.public_fc, geom=self.public_geom, name="a")
        FeatMap.objects.create(fc=self.upload_fc, geom=self.upload_geom, name="b")

    def request(self, *, datasets=(), geoms=(), status=1, took=None):
        r = self.Request.objects.create(
            contact="a@b.c", status=status,
            data={"datasets": [{"dataset_name": n} for n in datasets], "feature_ids": [g.id for g in geoms]},
        )
        if took is not None:
            end = datetime.now(timezone.utc)
            self.Request.objects.filter(id=r.id).update(submit_time=end - took, complete_time=end)
        return r

    def test_status_counts_group_every_request_and_add_up_to_the_total(self):
        # One request per status code, plus one the groups don't name (3,
        # ingesting) and one with no status at all.
        for status in (-2, -1, 0, 1, 2, 3, 4, None):
            self.request(status=status)

        data = StatsBuilder().collect()

        self.assertEqual(
            data["status_counts"],
            {"completed": 1, "pending": 1, "materializing": 1, "processing": 2, "error": 1, "other": 2},
        )
        self.assertEqual(sum(data["status_counts"].values()), data["total"])

    def test_availability_counts_only_public_active_inputs(self):
        data = StatsBuilder().collect()
        self.assertEqual(data["datasets_available"], 1)
        self.assertEqual(data["boundary_sets_available"], 1)  # the upload is left out
        self.assertEqual(data["boundary_features_available"], 1)  # and so are its features

    def test_turnaround_is_median_and_p90_of_recent_completions(self):
        from datetime import timedelta

        for hours in (1, 2, 3, 4, 10):
            self.request(took=timedelta(hours=hours))
        self.request(status=-1)  # unfinished: not counted
        turnaround = StatsBuilder().collect()["turnaround"]
        self.assertEqual(turnaround["count"], 5)
        self.assertEqual(turnaround["median_seconds"], 3 * 3600)
        self.assertEqual(turnaround["p90_seconds"], 10 * 3600)

    def test_turnaround_with_no_recent_completions(self):
        self.assertEqual(
            StatsBuilder().collect()["turnaround"],
            {"days": 30, "count": 0, "median_seconds": None, "p90_seconds": None},
        )

    def test_most_requested_counts_requests_and_hides_private_inputs(self):
        self.request(datasets=["pop", "secret"], geoms=[self.public_geom, self.upload_geom])
        self.request(datasets=["pop", "pop"], geoms=[self.public_geom])
        data = StatsBuilder().collect()
        # Each request counts once per dataset or collection, however often it names it.
        self.assertEqual(data["top_datasets"], [{"name": "pop", "title": "Population", "requests": 2}])
        self.assertEqual(
            data["top_boundary_sets"], [{"id": self.public_fc.id, "title": "Ghana ADM1", "requests": 2}]
        )


class StatusEndpointTests(ReplicaReadsTestMixin, TestCase):
    def setUp(self):
        from analytics.models import Request

        self.Request = Request
        self.tmp = tempfile.TemporaryDirectory()
        self.snapshot = Path(self.tmp.name) / "geoquery_stats.json"
        self.snapshot.write_text("{}", encoding="utf-8")
        self.settings = override_settings(
            STATS_REPORT_PATH=str(self.snapshot), STATUS_BACKLOG_MINUTES=60,
            STATS_REPORT_INTERVAL_SECONDS=3600, STATS_REPORT_ENABLED=True,
        )
        self.settings.enable()

    def tearDown(self):
        self.settings.disable()
        self.tmp.cleanup()

    def status(self):
        response = self.client.get(reverse("stats-status"))
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_healthy_with_a_short_queue(self):
        self.Request.objects.create(contact="a@b.c", status=-1)
        body = self.status()
        self.assertEqual(body["state"], "healthy")
        self.assertEqual(body["unfinished_requests"], 1)

    def test_backlogged_when_a_request_has_waited_too_long(self):
        from datetime import timedelta

        r = self.Request.objects.create(contact="a@b.c", status=0)
        self.Request.objects.filter(id=r.id).update(submit_time=datetime.now(timezone.utc) - timedelta(minutes=61))
        self.assertEqual(self.status()["state"], "backlogged")

    def test_finished_requests_never_count_as_a_backlog(self):
        from datetime import timedelta

        for status in (1, -2):
            r = self.Request.objects.create(contact="a@b.c", status=status)
            self.Request.objects.filter(id=r.id).update(submit_time=datetime.now(timezone.utc) - timedelta(days=9))
        self.assertEqual(self.status()["state"], "healthy")

    def test_delayed_when_the_snapshot_has_not_been_rebuilt(self):
        old = datetime.now(timezone.utc).timestamp() - 4 * 3600
        os.utime(self.snapshot, (old, old))
        self.assertEqual(self.status()["state"], "delayed")


class PeopleCountTests(ReplicaReadsTestMixin, TestCase):
    """Users by email address and organizations by email domain."""

    def legacy(self, contact, n):
        from analytics.models import LegacyRequest

        LegacyRequest.objects.create(
            id=str(n) * 24, contact=contact, custom_name="Legacy",
            submit_time=datetime(2018, 1, 1, tzinfo=timezone.utc),
            complete_time=datetime(2018, 1, 1, 1, tzinfo=timezone.utc),
            boundary_title="Kenya ADM1", boundary_name="ken_adm1_gadm28",
            boundary_group="ken_gadm28", dataset_titles=["Population"],
            dataset_count=1, data={},
        )

    def test_users_and_organizations_span_current_and_earlier_requests(self):
        from analytics.models import Request

        for contact in ("Ann@uni.edu", " ann@uni.edu ", "bo@uni.edu", "cy@gmail.com", "", None, "not-an-email"):
            Request.objects.create(contact=contact, status=1, data={})
        self.legacy("ann@uni.edu", 1)  # already counted
        self.legacy("dee@agency.org", 2)  # only in earlier versions

        data = StatsBuilder().collect()

        # ann (case and spaces ignored), bo, cy, dee
        self.assertEqual(data["users"], 4)
        # uni.edu, gmail.com, agency.org
        self.assertEqual(data["organizations"], 3)

    def test_legacy_requests_have_their_own_series_and_a_cutover(self):
        from analytics.models import Request

        self.legacy("dee@agency.org", 2)
        r = Request.objects.create(contact="a@b.c", status=1, data={})
        Request.objects.filter(id=r.id).update(submit_time=datetime(2026, 5, 4, 12, tzinfo=timezone.utc))

        data = StatsBuilder().collect()

        self.assertEqual(data["legacy_time_series"]["submit_time"]["year"], [{"date": "2018", "count": 1}])
        self.assertEqual(data["time_series"]["submit_time"]["year"], [{"date": "2026", "count": 1}])
        self.assertEqual(data["cutover"], "2026-05-04")
