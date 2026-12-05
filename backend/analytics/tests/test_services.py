"""analytics.services — the submission rules, independent of HTTP.

RequestViewStandardSubmissionTest (test_views.py) already pins the web API's
side of this; these tests pin the parts the MCP server depends on directly:
that planning writes nothing, that warnings keep their exact wording, that
`source` is recorded, and that `requests_for_user` agrees with the account
history endpoint.
"""

import tempfile
from pathlib import Path

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser, Permission
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from allauth.account.models import EmailAddress

from analytics.models import (
    ExtractTask, ExtractTaskBuildProgress, ProcessingOption, Request, RequestMap,
)
from analytics.services import (
    NoExtractTasksError,
    create_request,
    materialize_request,
    request_links,
    request_progress,
    requested_resource_ids,
    requests_for_user,
    resolve_request_plan,
)
from catalog.models import Catalog
from datasets.models import Dataset, DatasetResource
from features.models import Feature, FeatMap, FeatureCollection
from guardian.shortcuts import assign_perm

User = get_user_model()


class SubmissionFixture(TestCase):
    """One dataset with two resources and two options, over two features."""

    def setUp(self):
        self.dataset = Dataset.objects.create(
            name="ds", path="/data/rasters/ds", type="raster", active=True, public=True
        )
        self.resources = [
            DatasetResource.objects.create(
                dataset=self.dataset, name=f"ds_{year}", path=f"{year}.tif", label=str(year)
            )
            for year in (2019, 2020)
        ]
        self.pos = [
            ProcessingOption.objects.create(
                dataset=self.dataset,
                short_name=short_name,
                function=f"f_{short_name}",
                active=True,
                public=True,
            )
            for short_name in ("mean", "sum")
        ]
        self.fc = FeatureCollection.objects.create(
            name="fc", path="/data/boundaries/fc.gpkg", active=True, public=True
        )
        self.features = [Feature.objects.create(shape="POINT(0 0)") for _ in range(2)]
        self.fms = [
            FeatMap.objects.create(fc=self.fc, geom=f) for f in self.features
        ]
        self.feature_ids = [f.id for f in self.features]

    def spec(self, **overrides):
        return {"datasetName": self.dataset.name, **overrides}


class ResolveRequestPlanTests(SubmissionFixture):
    def test_task_count_is_features_times_resources_times_options(self):
        plan = resolve_request_plan(None, self.feature_ids, [self.spec()])

        self.assertEqual(plan.task_count, 2 * 2 * 2)
        self.assertEqual(plan.warnings, [])

    def test_planning_creates_nothing(self):
        resolve_request_plan(None, self.feature_ids, [self.spec()])

        self.assertEqual(ExtractTask.objects.count(), 0)
        self.assertEqual(Request.objects.count(), 0)

    def test_extract_types_and_resources_narrow_the_plan(self):
        plan = resolve_request_plan(
            None,
            self.feature_ids,
            [self.spec(extractTypes=["mean"], resources=["ds_2020"])],
        )

        self.assertEqual(plan.task_count, 2)

    def test_unknown_dataset_is_skipped_with_the_exact_warning(self):
        plan = resolve_request_plan(
            None, self.feature_ids, [{"datasetName": "nope"}, self.spec()]
        )

        self.assertEqual(
            plan.warnings, ["Dataset 'nope' not found or not available."]
        )
        self.assertEqual(len(plan.resolved), 1)

    def test_missing_dataset_name_is_skipped_with_the_exact_warning(self):
        spec = {"extractTypes": ["mean"]}

        plan = resolve_request_plan(None, self.feature_ids, [spec])

        self.assertEqual(
            plan.warnings, [f"Skipped dataset missing datasetName: {spec}"]
        )

    def test_nothing_resolvable_warns_once_naming_the_dataset(self):
        plan = resolve_request_plan(
            None, self.feature_ids, [self.spec(extractTypes=["absent"])]
        )

        self.assertEqual(
            plan.warnings,
            ["No processing options, resources, or features found for dataset 'ds'."],
        )

    def test_warnings_keep_submission_order(self):
        plan = resolve_request_plan(
            None,
            self.feature_ids,
            [{"datasetName": "a"}, self.spec(), {"datasetName": "b"}],
        )

        self.assertEqual(
            plan.warnings,
            [
                "Dataset 'a' not found or not available.",
                "Dataset 'b' not found or not available.",
            ],
        )

    def test_private_dataset_is_invisible_without_a_grant(self):
        Dataset.objects.filter(pk=self.dataset.pk).update(public=False)

        plan = resolve_request_plan(None, self.feature_ids, [self.spec()])

        self.assertEqual(plan.resolved, [])

    def test_catalog_grant_makes_a_private_dataset_resolvable(self):
        Dataset.objects.filter(pk=self.dataset.pk).update(public=False)
        user = User.objects.create_user(
            username="u", email="u@example.com", password="x"
        )
        catalog = Catalog.objects.create(name="c")
        catalog.datasets.add(self.dataset)
        assign_perm("catalog.access_catalog", user, catalog)

        plan = resolve_request_plan(user, self.feature_ids, [self.spec()])

        self.assertEqual(len(plan.resolved), 1)

    def test_features_in_an_invisible_collection_produce_no_tasks(self):
        FeatureCollection.objects.filter(pk=self.fc.pk).update(public=False)

        plan = resolve_request_plan(None, self.feature_ids, [self.spec()])

        self.assertEqual(plan.resolved, [])


class CreateRequestTests(SubmissionFixture):
    def create(self, **overrides):
        kwargs = dict(
            user=None,
            contact="a@example.com",
            name="My export",
            feature_ids=self.feature_ids,
            datasets=[self.spec()],
        )
        kwargs.update(overrides)
        created = create_request(**kwargs)
        materialize_request(created.request)
        created.request.refresh_from_db()
        return created

    def test_creates_one_task_per_triple_and_one_request_map_row_each(self):
        created = self.create()

        self.assertEqual(created.task_count, 8)
        self.assertEqual(ExtractTask.objects.count(), 8)
        self.assertEqual(RequestMap.objects.filter(request=created.request).count(), 8)

    def test_request_map_rows_carry_the_dataset_id(self):
        created = self.create()

        dataset_ids = set(
            RequestMap.objects.filter(request=created.request).values_list(
                "dataset_id", flat=True
            )
        )
        self.assertEqual(dataset_ids, {self.dataset.id})

    def test_request_starts_queued_with_the_submitted_selection_recorded(self):
        created = self.create(selection_label="Ghana", selection_detail="ADM2")

        req = created.request
        self.assertEqual(req.status, -1)
        self.assertEqual(req.data["selection_label"], "Ghana")
        self.assertEqual(req.data["selection_detail"], "ADM2")
        self.assertEqual(req.data["feature_ids"], self.feature_ids)
        self.assertEqual(req.data["datasets"][0]["dataset_name"], "ds")

    def test_source_defaults_to_web_and_is_overridable(self):
        self.assertEqual(self.create().request.source, "web")
        self.assertEqual(self.create(source="mcp").request.source, "mcp")

    def test_resubmission_reuses_tasks_and_bumps_deprioritized_ones(self):
        self.create()
        ExtractTask.objects.update(priority=0)

        second = self.create()

        self.assertEqual(ExtractTask.objects.count(), 8)
        self.assertEqual(second.task_count, 8)
        self.assertEqual(
            set(ExtractTask.objects.values_list("priority", flat=True)), {1}
        )

    def test_already_high_priority_task_is_not_rewritten(self):
        self.create()
        ExtractTask.objects.update(priority=5)

        self.create()

        self.assertEqual(
            set(ExtractTask.objects.values_list("priority", flat=True)), {5}
        )

    def test_submission_defers_task_materialization(self):
        created = create_request(
            user=None,
            contact="a@example.com",
            name="My export",
            feature_ids=self.feature_ids,
            datasets=[self.spec()],
        )

        self.assertEqual(created.request.status, 4)
        self.assertEqual(created.request.data["dataset_specs"], [self.spec()])
        self.assertEqual(created.request.data["datasets"], [])
        self.assertEqual(ExtractTask.objects.count(), 0)
        self.assertEqual(RequestMap.objects.count(), 0)
        # task_count is still reported immediately -- it comes from the
        # resolved plan (features x resources x options), not from counting
        # rows that don't exist yet.
        self.assertEqual(created.task_count, 8)

    def test_materialize_request_raises_when_nothing_resolves(self):
        created = self.create()
        # Simulate the dataset becoming unavailable between submission and
        # materialization running.
        Dataset.objects.filter(pk=self.dataset.pk).update(public=False)

        with self.assertRaises(NoExtractTasksError):
            materialize_request(created.request, rerun=True)

    def test_materialize_request_is_idempotent_on_rerun(self):
        # Broker redelivery, or someone manually re-triggering a stuck
        # request, can run materialize_request twice for the same request.
        # Without a delete-then-recreate, the second run would duplicate
        # every RequestMap row and permanently inflate the request's total
        # task count relative to its completed count.
        created = create_request(
            user=None,
            contact="a@example.com",
            name="My export",
            feature_ids=self.feature_ids,
            datasets=[self.spec()],
        )

        materialize_request(created.request)
        created.request.refresh_from_db()
        self.assertTrue(materialize_request(created.request, rerun=True))

        self.assertEqual(ExtractTask.objects.count(), 8)
        self.assertEqual(
            RequestMap.objects.filter(request=created.request).count(), 8
        )

    def test_create_request_schedules_materialization_on_commit(self):
        from unittest import mock

        with (
            mock.patch(
                "analytics.tasks.requests.materialize_request_tasks.delay"
            ) as mock_delay,
            self.captureOnCommitCallbacks(execute=True),
        ):
            created = create_request(
                user=None,
                contact="a@example.com",
                name="My export",
                feature_ids=self.feature_ids,
                datasets=[self.spec()],
            )

        mock_delay.assert_called_once_with(str(created.request.id))

    def test_bulk_priority_bump_prunes_to_one_partition(self):
        """extract_tasks is LIST partitioned on dataset_id. An UPDATE that
        filters by id alone doesn't get the same partition-constraint
        propagation a SELECT does -- Postgres falls back to scanning every
        partition instead of pruning to the owning one (confirmed against
        production: 4.1s unpruned vs 0.2ms pruned for an equivalent single-row
        update). dataset_id must always ride along on this statement's WHERE
        clause, redundant with id or not, to get the fast plan.
        """
        self.create()
        ExtractTask.objects.update(priority=0)

        with CaptureQueriesContext(connection) as ctx:
            self.create()

        bump_queries = [
            q["sql"] for q in ctx.captured_queries
            if "UPDATE" in q["sql"] and "extract_tasks" in q["sql"] and "priority" in q["sql"]
        ]
        self.assertTrue(bump_queries, "expected at least one priority-bump UPDATE")
        for sql in bump_queries:
            self.assertIn(
                f"\"dataset_id\" = {self.dataset.id}", sql,
                f"priority-bump UPDATE missing dataset_id, can't be partition-pruned: {sql}",
            )

    def test_first_create_issues_no_per_task_priority_update(self):
        """Replaces an earlier test that asserted the opposite.

        Tasks created on demand used to default to priority=0 and get a
        follow-up UPDATE each. That UPDATE was made partition-pruned after a
        production incident (a "fairly small" request taking minutes on one
        unpruned ~seconds-each UPDATE per task, inside one long transaction
        that blocked other submissions), which made each statement fast but
        left one per task. _build_tasks now sets priority on the way in, so
        on a first-time submission the statement does not exist at all --
        there is nothing pre-existing to bump.
        """
        with CaptureQueriesContext(connection) as ctx:
            self.create()

        bump_queries = [
            q["sql"] for q in ctx.captured_queries
            if "UPDATE" in q["sql"] and "extract_tasks" in q["sql"] and "priority" in q["sql"]
        ]
        self.assertEqual(
            bump_queries, [],
            f"first create should set priority at insert, not by UPDATE: {bump_queries}",
        )
        self.assertEqual(
            set(ExtractTask.objects.values_list("priority", flat=True)), {1}
        )

    def test_materialization_query_count_does_not_scale_with_task_count(self):
        """The invariant the per-task path violated.

        Materialization is latency-bound, not work-bound: on production
        2026-10-01 a request's 1,935 tasks took 11m56s to materialize while
        the inserts themselves used 691ms of database time in total. The cost
        was ~2,900 statements each waiting on a PgBouncer server slot, so the
        thing to pin is the statement count, not the duration.

        Six extra resources take this dataset from 8 tasks to 32. The old
        per-task path would issue roughly 2 + 2*32 statements for the
        dataset loop alone; the bulk path issues four regardless.
        """
        for year in range(2021, 2027):
            DatasetResource.objects.create(
                dataset=self.dataset,
                name=f"ds_{year}",
                path=f"{year}.tif",
                label=str(year),
            )

        with CaptureQueriesContext(connection) as ctx:
            created = self.create()

        self.assertEqual(created.task_count, 32)
        self.assertEqual(ExtractTask.objects.count(), 32)

        task_statements = [
            q["sql"] for q in ctx.captured_queries if "extract_tasks" in q["sql"]
        ]
        self.assertLess(
            len(task_statements), 12,
            "extract_tasks statement count is scaling with task count: "
            + "\n".join(task_statements),
        )

    def test_materialization_in_batches_builds_the_same_tasks(self):
        # Batches of one task and one feature id: every statement in
        # _build_tasks and _feature_refs runs once per item, and the result
        # must be what one batch would give. A first request covers three of
        # the five features, so the second both reuses and creates tasks.
        from unittest import mock

        more = [Feature.objects.create(shape="POINT(1 1)") for _ in range(3)]
        for f in more:
            FeatMap.objects.create(fc=self.fc, geom=f)
        feature_ids = self.feature_ids + [f.id for f in more]

        with (
            mock.patch("analytics.services.TASK_BATCH", 1),
            mock.patch("analytics.services.FEATURE_ID_BATCH", 1),
        ):
            first = self.create(feature_ids=feature_ids[:3])
            second = self.create(feature_ids=feature_ids)

        # 5 features x 2 resources x 2 options
        self.assertEqual(second.task_count, 20)
        self.assertEqual(ExtractTask.objects.count(), 20)
        self.assertEqual(RequestMap.objects.filter(request=first.request).count(), 12)
        self.assertEqual(RequestMap.objects.filter(request=second.request).count(), 20)
        second.request.refresh_from_db()
        self.assertEqual(second.request.status, -1)
        self.assertEqual(second.request.data["task_count"], 20)

    def test_specs_share_one_feature_list(self):
        from unittest import mock

        from analytics import services

        with mock.patch.object(
            services, "_feature_refs", wraps=services._feature_refs
        ) as feature_refs:
            plan = resolve_request_plan(
                None, self.feature_ids, [self.spec(), self.spec(extractTypes=["mean"])]
            )

        feature_refs.assert_called_once()
        self.assertIs(plan.resolved[0].fms, plan.resolved[1].fms)

    def test_overlapping_specs_link_each_task_once(self):
        # Both specs ask for 2019: its tasks are reached twice, linked once.
        created = self.create(
            datasets=[
                self.spec(resources=["ds_2019"]),
                self.spec(resources=["ds_2019", "ds_2020"]),
            ]
        )

        self.assertEqual(ExtractTask.objects.count(), 8)
        links = RequestMap.objects.filter(request=created.request)
        self.assertEqual(links.count(), 8)
        self.assertEqual(links.values("task_id").distinct().count(), 8)
        self.assertEqual(created.request.data["task_count"], 8)

    def submitted(self):
        return create_request(
            user=None, contact="a@example.com", name="My export",
            feature_ids=self.feature_ids, datasets=[self.spec()],
        ).request

    def test_a_request_another_run_is_materializing_is_left_alone(self):
        from django.utils import timezone

        request = self.submitted()
        Request.objects.filter(id=request.id).update(process_time=timezone.now())

        self.assertFalse(materialize_request(request))

        request.refresh_from_db()
        self.assertEqual(request.status, 4)
        self.assertFalse(RequestMap.objects.filter(request=request).exists())
        self.assertEqual(ExtractTask.objects.count(), 0)

    def test_a_stale_claim_is_taken_over(self):
        from datetime import timedelta

        from django.utils import timezone

        from analytics.services import MATERIALIZE_CLAIM_STALE

        request = self.submitted()
        Request.objects.filter(id=request.id).update(
            process_time=timezone.now() - MATERIALIZE_CLAIM_STALE - timedelta(minutes=1)
        )

        self.assertTrue(materialize_request(request))

        request.refresh_from_db()
        self.assertEqual(request.status, -1)
        self.assertIsNone(request.process_time)
        self.assertEqual(RequestMap.objects.filter(request=request).count(), 8)

    def test_a_run_that_loses_its_claim_stops(self):
        # After its first batch, another run takes the request over.
        from datetime import timedelta
        from unittest import mock

        from django.utils import timezone

        from analytics import services

        request = self.submitted()
        theirs = timezone.now() + timedelta(seconds=30)
        real = services._build_task_batch
        calls = []

        def build_then_lose_the_claim(resolved, fms):
            calls.append(1)
            if len(calls) == 1:
                Request.objects.filter(id=request.id).update(process_time=theirs)
            return real(resolved, fms)

        with (
            mock.patch.object(services, "TASK_BATCH", 1),
            mock.patch.object(services, "_build_task_batch", side_effect=build_then_lose_the_claim),
        ):
            self.assertFalse(materialize_request(request))

        self.assertEqual(len(calls), 1, "no batch may run after the claim is lost")
        request.refresh_from_db()
        self.assertEqual(request.status, 4)
        self.assertEqual(request.process_time, theirs, "the other run's claim is left alone")

    def test_a_deferral_part_way_releases_the_claim(self):
        from unittest import mock

        from analytics import services
        from analytics.services import MaterializationDeferred

        request = self.submitted()
        real = services._guard_materialization
        calls = []

        def defer_the_second_batch(*args):
            calls.append(1)
            if len(calls) == 2:
                raise MaterializationDeferred("inputs are being reset")
            return real(*args)

        with (
            mock.patch.object(services, "TASK_BATCH", 1),
            mock.patch.object(services, "_guard_materialization", side_effect=defer_the_second_batch),
            self.assertRaises(MaterializationDeferred),
        ):
            materialize_request(request)

        request.refresh_from_db()
        self.assertEqual(request.status, 4)
        self.assertIsNone(request.process_time, "a retry must not wait for the claim to go stale")
        # The first batch, one feature's 4 tasks, committed linked.
        self.assertEqual(RequestMap.objects.filter(request=request).count(), 4)

        # The retry picks up where it can, reusing what was built.
        self.assertTrue(materialize_request(request))
        request.refresh_from_db()
        self.assertEqual(request.status, -1)
        self.assertEqual(RequestMap.objects.filter(request=request).count(), 8)
        self.assertEqual(ExtractTask.objects.count(), 8)

    def test_features_gone_by_their_batch_are_dropped(self):
        # A feature removed between resolving the plan and building its batch
        # is reread after the batch's guard and dropped.
        from unittest import mock

        from analytics import services

        request = self.submitted()
        real = services._fm_batches

        def remove_a_feature_then_batch(resolved):
            FeatMap.objects.filter(id=self.fms[0].id).delete()
            return real(resolved)

        with mock.patch.object(services, "_fm_batches", side_effect=remove_a_feature_then_batch):
            self.assertTrue(materialize_request(request))

        self.assertEqual(
            set(ExtractTask.objects.values_list("fm_id", flat=True)), {self.fms[1].id}
        )
        request.refresh_from_db()
        self.assertEqual(request.data["task_count"], 4)

    def test_a_copy_arriving_after_the_request_is_queued_leaves_it_alone(self):
        # A redelivered copy that passed the task's status check before
        # another run queued the request must not pull it back to 4.
        request = self.submitted()
        self.assertTrue(materialize_request(request))
        links = set(RequestMap.objects.filter(request=request).values_list("id", flat=True))

        self.assertFalse(materialize_request(request))

        request.refresh_from_db()
        self.assertEqual(request.status, -1)
        self.assertEqual(
            set(RequestMap.objects.filter(request=request).values_list("id", flat=True)), links
        )

    def test_a_resource_gone_between_batches_defers(self):
        # Gone after the plan was resolved, with its reset already finished,
        # so the input-state guard sees nothing (stood in for by a no-op here).
        from unittest import mock

        from analytics import services
        from analytics.services import MaterializationDeferred

        request = self.submitted()
        real = services._build_task_batch
        calls = []

        def build_then_drop_a_resource(resolved, fms):
            calls.append(1)
            result = real(resolved, fms)
            if len(calls) == 1:
                DatasetResource.objects.filter(id=self.resources[1].id).delete()
            return result

        with (
            mock.patch.object(services, "TASK_BATCH", 1),
            mock.patch.object(services, "_guard_materialization"),
            mock.patch.object(services, "_build_task_batch", side_effect=build_then_drop_a_resource),
            self.assertRaises(MaterializationDeferred),
        ):
            materialize_request(request)

        self.assertEqual(len(calls), 1)
        request.refresh_from_db()
        self.assertEqual(request.status, 4)
        self.assertIsNone(request.process_time)

    def test_nothing_resolvable_raises_with_the_warnings_attached(self):
        with self.assertRaises(NoExtractTasksError) as ctx:
            self.create(datasets=[{"datasetName": "nope"}])

        self.assertEqual(
            ctx.exception.warnings, ["Dataset 'nope' not found or not available."]
        )
        self.assertEqual(Request.objects.count(), 0)

    def test_response_dict_omits_warnings_when_there_are_none(self):
        self.assertNotIn("warnings", self.create().as_response_dict())

    def test_response_dict_includes_warnings_when_a_dataset_was_skipped(self):
        created = self.create(datasets=[self.spec(), {"datasetName": "nope"}])

        self.assertEqual(
            created.as_response_dict()["warnings"],
            ["Dataset 'nope' not found or not available."],
        )

    def test_response_dict_labels_the_status(self):
        data = self.create().as_response_dict()

        self.assertEqual(data["status"], -1)
        self.assertEqual(data["status_label"], "queued")


class RequestProgressAndLinksTests(SubmissionFixture):
    def setUp(self):
        super().setUp()
        self.created = create_request(
            user=None,
            contact="a@example.com",
            name=None,
            feature_ids=self.feature_ids,
            datasets=[self.spec(extractTypes=["mean"], resources=["ds_2020"])],
        )
        materialize_request(self.created.request)
        self.created.request.refresh_from_db()

    def test_progress_counts_completed_over_total(self):
        self.assertEqual(request_progress(self.created.request), (0, 2))

        task = ExtractTask.objects.first()
        ExtractTask.objects.filter(pk=task.pk).update(status=1)

        self.assertEqual(request_progress(self.created.request), (1, 2))

    def test_progress_does_not_bump_priorities(self):
        ExtractTask.objects.update(priority=0)

        request_progress(self.created.request)

        self.assertEqual(
            set(ExtractTask.objects.values_list("priority", flat=True)), {0}
        )

    def test_incomplete_request_has_no_links(self):
        self.assertEqual(request_links(self.created.request, None), {})

    def complete(self):
        req = self.created.request
        Request.objects.filter(pk=req.pk).update(status=1)
        req.refresh_from_db()
        return req

    def test_completed_request_links_to_download_docs_and_viz(self):
        req = self.complete()
        tester = User.objects.create_user(username="tester", email="t@x.test")
        tester.user_permissions.add(Permission.objects.get(codename="beta_tester"))

        links = request_links(req, tester)

        self.assertEqual(links["download_url"], f"http://localhost:8000/requests/{req.id}/{req.id}.zip")
        self.assertEqual(
            links["documentation_url"],
            f"http://localhost:8000/requests/{req.id}/{req.id}_documentation.html",
        )
        self.assertEqual(links["visualization_url"], f"http://localhost:5173/viz/{req.id}")

    def test_geopackage_is_linked_with_its_size_when_it_exists(self):
        req = self.complete()
        with tempfile.TemporaryDirectory() as tmp, self.settings(REQUESTS_DIR=Path(tmp)):
            self.assertNotIn("features_url", request_links(req, None))

            (Path(tmp) / str(req.id)).mkdir()
            (Path(tmp) / str(req.id) / "request_features.gpkg").write_bytes(b"x" * 42)
            links = request_links(req, None)

        self.assertEqual(
            links["features_url"],
            f"http://localhost:8000/requests/{req.id}/request_features.gpkg",
        )
        self.assertEqual(links["features_size"], 42)

    def test_viz_link_needs_the_visualize_feature(self):
        req = self.complete()
        plain = User.objects.create_user(username="plain", email="p@x.test")

        for viewer in (None, AnonymousUser(), plain):
            with self.subTest(viewer=viewer):
                links = request_links(req, viewer)
                self.assertIn("download_url", links)
                self.assertNotIn("visualization_url", links)


class RequestsForUserTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="u", email="u@example.com", password="x"
        )
        EmailAddress.objects.create(
            user=self.user, email="u@example.com", verified=True, primary=True
        )
        EmailAddress.objects.create(
            user=self.user, email="old@example.com", verified=True
        )
        self.owned = Request.objects.create(contact="u@example.com", user=self.user)
        self.by_email = Request.objects.create(contact="OLD@example.com")
        self.unverified = Request.objects.create(contact="other@example.com")
        Request.objects.create(contact="someone@else.test")

    def test_includes_fk_owned_and_verified_email_matches(self):
        ids = set(requests_for_user(self.user).values_list("id", flat=True))

        self.assertEqual(ids, {self.owned.id, self.by_email.id})

    def test_matches_the_account_history_endpoint(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("my-requests"))

        self.assertEqual(
            [r["id"] for r in response.json()],
            [str(r.id) for r in requests_for_user(self.user)],
        )


class GroupedDatasetRequestTests(TestCase):
    """A request for a grouped dataset shares the background pair's tasks.

    Background leases compute one task per (feature, bucket, option) whose
    resource_ids hold the whole bucket. Requests used to key on single
    resources, so they never matched and recomputed everything; now each
    requested resource maps to its bucket's current pair.
    """

    def setUp(self):
        from datetime import datetime, timezone as dt_timezone

        self.dataset = Dataset.objects.create(
            name="monthly", path="/data/rasters/monthly", type="raster",
            active=True, public=True, task_group_period="year",
        )

        def month(year, m):
            return DatasetResource.objects.create(
                dataset=self.dataset, name=f"monthly_{year}{m:02d}", path=f"{year}{m:02d}.tif",
                temporal=datetime(year, m, 1, tzinfo=dt_timezone.utc),
            )

        self.y2020 = [month(2020, m) for m in (1, 2, 3)]
        self.y2021 = [month(2021, 1)]
        self.pos = [
            ProcessingOption.objects.create(
                dataset=self.dataset, short_name=name, function=f"f_{name}",
                active=True, public=True,
            )
            for name in ("mean", "max")
        ]
        self.pairs = {}
        for po in self.pos:
            for bucket, resources in (("2020-01-01", self.y2020), ("2021-01-01", self.y2021)):
                self.pairs[(po.id, bucket)] = ExtractTaskBuildProgress.objects.create(
                    resource_ids=[r.id for r in resources], po=po, dataset_id=self.dataset.id,
                    bucket=bucket, task_group_period="year", current=True,
                )
        fc = FeatureCollection.objects.create(
            name="fc", path="/data/boundaries/fc.gpkg", active=True, public=True
        )
        self.features = [Feature.objects.create(shape="POINT(0 0)") for _ in range(2)]
        self.fms = [FeatMap.objects.create(fc=fc, geom=f) for f in self.features]

    def spec(self, resources, **overrides):
        return {
            "datasetName": self.dataset.name, "extractTypes": ["mean"],
            "resources": [r.name for r in resources], **overrides,
        }

    def submit(self, spec):
        created = create_request(
            user=None, contact="a@example.com", name=None,
            feature_ids=[f.id for f in self.features], datasets=[spec],
        )
        materialize_request(created.request)
        created.request.refresh_from_db()
        return created.request

    def linked(self, request):
        ids = RequestMap.objects.filter(request=request).values_list("task_id", flat=True)
        return list(ExtractTask.objects.filter(dataset_id=self.dataset.id, id__in=ids))

    def pair(self, bucket, po=None):
        return self.pairs[((po or self.pos[0]).id, bucket)]

    def test_plan_counts_one_task_per_feature_and_bucket(self):
        plan = resolve_request_plan(
            None, [f.id for f in self.features], [self.spec(self.y2020[:2] + self.y2021)]
        )

        self.assertEqual(plan.task_count, 2 * 2)

    def test_reuses_the_task_the_pair_already_completed(self):
        pair = self.pair("2020-01-01")
        done = [
            ExtractTask.objects.create(
                dataset_id=self.dataset.id, resource_ids=pair.resource_ids, fm=fm,
                po=self.pos[0], status=1, pair_id=pair.id, task_group_period="year",
            )
            for fm in self.fms
        ]

        request = self.submit(self.spec(self.y2020[:2]))

        self.assertEqual({t.id for t in self.linked(request)}, {t.id for t in done})
        self.assertEqual(ExtractTask.objects.count(), 2)

    def test_creates_the_pairs_task_when_it_does_not_exist(self):
        request = self.submit(self.spec(self.y2020[1:2]))

        tasks = self.linked(request)
        pair = self.pair("2020-01-01")
        self.assertEqual(len(tasks), 2)
        for task in tasks:
            self.assertEqual(task.resource_ids, pair.resource_ids)
            self.assertEqual(task.pair_id, pair.id)
            self.assertEqual(task.task_group_period, "year")
            self.assertEqual(task.priority, 1)
            self.assertIsNone(task.kwargs)

    def test_ignores_single_resource_tasks_of_a_grouped_dataset(self):
        ExtractTask.objects.create(
            dataset_id=self.dataset.id, resource_ids=[self.y2020[0].id], fm=self.fms[0],
            po=self.pos[0], status=1,
        )

        request = self.submit(self.spec(self.y2020[:1]))

        self.assertTrue(all(len(t.resource_ids) == 3 for t in self.linked(request)))

    def test_resource_without_a_current_pair_keeps_its_own_task(self):
        from datetime import datetime, timezone as dt_timezone

        late = DatasetResource.objects.create(
            dataset=self.dataset, name="monthly_202201", path="202201.tif",
            temporal=datetime(2022, 1, 1, tzinfo=dt_timezone.utc),
        )

        request = self.submit(self.spec([late]))

        tasks = self.linked(request)
        self.assertEqual([t.resource_ids for t in tasks], [[late.id], [late.id]])
        self.assertTrue(all(t.pair_id is None for t in tasks))

    def test_custom_kwargs_keep_single_resource_tasks(self):
        self.dataset.other = {"filters": {"band": {"type": "categorical", "categories": [1, 2]}}}
        self.dataset.save(update_fields=["other"])
        request = self.submit(
            self.spec(self.y2020[:2], kwargs={"band": {"type": "categorical", "selected": [2]}})
        )

        tasks = self.linked(request)
        self.assertEqual(len(tasks), 2 * 2)
        self.assertTrue(all(len(t.resource_ids) == 1 for t in tasks))

    def test_each_option_uses_its_own_pair(self):
        request = self.submit(self.spec(self.y2021, extractTypes=["mean", "max"]))

        pairs = {t.pair_id for t in self.linked(request)}
        self.assertEqual(
            pairs, {self.pair("2021-01-01").id, self.pair("2021-01-01", self.pos[1]).id}
        )

    def test_records_the_resources_asked_for(self):
        request = self.submit(self.spec(self.y2020[:2]))

        expected = {r.id for r in self.y2020[:2]}
        self.assertEqual(set(request.data["datasets"][0]["resource_ids"]), expected)
        self.assertEqual(requested_resource_ids(request), expected)

    def test_older_requests_keep_every_position(self):
        request = Request.objects.create(
            contact="a@example.com", status=1, data={"datasets": [{"dataset_name": "monthly"}]}
        )

        self.assertIsNone(requested_resource_ids(request))
