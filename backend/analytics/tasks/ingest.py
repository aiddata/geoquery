import logging

from celery import shared_task
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from analytics.ingest import INGESTING, ingest_custom_boundary
from analytics.models import Request, RequestUpload
from analytics.background_metrics import observe_job, record_request_outcome

logger = logging.getLogger(__name__)

UPLOAD_LOST = (
    "The uploaded boundary was lost before it could be processed. "
    "Please submit the request again."
)


def dispatch_ingest(request_id) -> None:
    """Send a custom boundary request's ingest to a worker, counting the
    attempt (reset_stale_requests gives up after a few)."""
    RequestUpload.objects.filter(request_id=request_id).update(
        attempts=F("attempts") + 1, heartbeat_at=timezone.now()
    )
    ingest_custom_boundary_task.delay(str(request_id))


def fail_ingest(req: Request, message: str) -> bool:
    """Mark the request failed, unless it has already left status 3 (another
    attempt finished it). Returns whether it was marked."""
    with transaction.atomic():
        locked = Request.objects.select_for_update().filter(pk=req.pk, status=INGESTING).first()
        if locked is None:
            return False
        locked.status = -2
        locked.data = {**(locked.data or {}), "error": message}
        locked.save(update_fields=["status", "data"])
        RequestUpload.objects.filter(request_id=locked.pk).delete()
    record_request_outcome(locked.submit_time, "failed")
    return True


@shared_task
@observe_job("boundary_ingest")
def ingest_custom_boundary_task(req_id, geojson_fc=None, datasets=None, user_id=None):
    """
    Ingest a custom boundary GeoJSON for an existing Request (status=3 on entry).

    Reads the upload saved with the request (RequestUpload). Messages queued
    before uploads were saved carry the GeoJSON and datasets themselves;
    those are saved first, so they can be retried too.

    Safe to run more than once: a request no longer at status 3 is skipped,
    and an interrupted earlier attempt's collection is reused.

    On success sets the request to status=-1 (queued).
    On failure sets status=-2 (error) and records the error message in req.data.
    """
    try:
        req = Request.objects.get(id=req_id)
    except Request.DoesNotExist:
        logger.error("ingest_custom_boundary_task: Request %s not found", req_id)
        return
    if req.status != INGESTING:
        logger.info("ingest_custom_boundary_task: request %s is no longer ingesting", req_id)
        return

    if geojson_fc is not None:
        upload, _ = RequestUpload.objects.get_or_create(
            request=req,
            defaults={"geojson": geojson_fc, "datasets": datasets or [], "attempts": 1},
        )
    else:
        upload = RequestUpload.objects.filter(request=req).first()
        if upload is None:
            logger.error("ingest_custom_boundary_task: request %s has no saved upload", req_id)
            fail_ingest(req, UPLOAD_LOST)
            return

    user = req.user
    if user is None and user_id is not None:
        user = get_user_model().objects.filter(id=user_id).first()

    try:
        task_count, warnings = ingest_custom_boundary(upload.geojson, upload.datasets, req, user)
        logger.info(
            "Ingested custom boundary for request %s: %d tasks, %d warnings",
            req_id,
            task_count,
            len(warnings),
        )
    except ValueError as exc:
        logger.warning("Custom boundary ingestion failed for request %s: %s", req_id, exc)
        fail_ingest(req, str(exc))
    except Exception as exc:
        logger.exception("Unexpected error ingesting custom boundary for request %s", req_id)
        fail_ingest(req, str(exc))
        raise
