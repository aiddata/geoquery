"""Background jobs are acknowledged when they finish (GEO-189).

A job cut off by a rollout is delivered again, so every job must be safe to
run twice. This file is the record of that review: a new task fails
test_every_task_has_been_reviewed until it is added below with the reason it
is safe, or opted out with acks_late=False.
"""

from django.conf import settings
from django.test import SimpleTestCase

from geoquery.celery import app

# Delivered again if cut off. Each is safe to run twice, or concurrently with
# a run that was cut off but whose work is still committing.
REDELIVERED = {
    "analytics.tasks.ingest.ingest_custom_boundary_task":
        "resumable since GEO-188: reuses its collection, inserts tasks ignoring "
        "existing rows, and links the request only while it is still ingesting",
    "analytics.tasks.requests.materialize_request_tasks":
        "replaces the request's RequestMap rows and moves it 4 -> -1 in one "
        "transaction; a request no longer at 4 is left alone",
    "visualize.tasks.compute_selection":
        "queues the selection's missing tasks in one transaction, skipping "
        "tasks that already exist",
    "features.tasks.update_simplified_geometries_task":
        "deletes and rebuilds one collection's rows in one transaction",
    "datasets.tasks.ensure_dataset_partitions_task":
        "creates only the partitions that are missing",
    "datasets.tasks.ensure_all_dataset_partitions_task":
        "creates only the partitions that are missing",
    "datasets.tasks.build_data_docs_task":
        "builds into a temporary file and renames it over the bundle",
    "analytics.tasks.maintenance.build_stats_report":
        "writes a temporary file and renames it over the snapshot; a late "
        "redelivery expires like any late tick",
    "analytics.tasks.maintenance.sync_extract_work":
        "consumes durable change records in short transactions; concurrent "
        "runs skip each other's scopes",
    "analytics.tasks.maintenance.free_stale_processing_tasks":
        "resets only tasks still stale",
    "analytics.tasks.maintenance.manage_processing_task_errors":
        "resets only tasks still errored and under the attempt limit",
    "analytics.tasks.maintenance.reset_stale_requests":
        "acts only on requests and paths still stale; a re-sent ingest gets a "
        "fresh heartbeat, so the rerun skips it",
    "visualize.tasks.sweep_export_gists":
        "deletes only gists past their TTL",
    "mcp_server.tasks.purge_expired_oauth_state":
        "deletes only expired rows",
    "celery.backend_cleanup":
        "deletes only expired results",
}

# Acknowledged on start: a cut-off run is lost, not repeated.
ACKNOWLEDGED_ON_START = {
    "analytics.tasks.maintenance.run_user_outreach":
        "sends email, which a rerun would send again",
    "analytics.tasks.maintenance.process_user_requests":
        "a build can outlast the consumer timeout; its claim is reaped and "
        "the next tick builds the request again",
}


def our_tasks():
    # Celery registers its own built-ins (celery.chord, celery.group, ...);
    # backend_cleanup is the only one the beat schedule runs.
    return {
        name: task
        for name, task in app.tasks.items()
        if not name.startswith("celery.") or name == "celery.backend_cleanup"
    }


class CeleryDeliveryTests(SimpleTestCase):
    def test_jobs_are_acknowledged_when_they_finish(self):
        self.assertTrue(settings.CELERY_TASK_ACKS_LATE)
        self.assertEqual(settings.CELERY_WORKER_PREFETCH_MULTIPLIER, 1)

    def test_a_job_whose_pool_process_dies_is_not_requeued(self):
        # Requeueing a job that runs out of memory every time would replay it
        # forever. A killed pod still returns its messages.
        self.assertFalse(getattr(settings, "CELERY_TASK_REJECT_ON_WORKER_LOST", False))

    def test_every_task_has_been_reviewed(self):
        app.loader.import_default_modules()
        self.assertEqual(
            sorted(our_tasks()),
            sorted({**REDELIVERED, **ACKNOWLEDGED_ON_START}),
            "A task was added or removed. Add it to REDELIVERED with why it is "
            "safe to run twice, or give it acks_late=False and add it to "
            "ACKNOWLEDGED_ON_START.",
        )

    def test_each_task_acknowledges_as_reviewed(self):
        app.loader.import_default_modules()
        tasks = our_tasks()
        for name in REDELIVERED:
            with self.subTest(name):
                self.assertTrue(tasks[name].acks_late)
        for name in ACKNOWLEDGED_ON_START:
            with self.subTest(name):
                self.assertFalse(tasks[name].acks_late)
