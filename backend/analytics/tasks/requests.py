import logging

from celery import shared_task
from django.db import transaction

from analytics.background_metrics import observe_job, record_request_outcome
from analytics.models import Request, RequestMap
from analytics.query_tags import tagged
from analytics.services import MaterializationDeferred, NoExtractTasksError, materialize_request

logger = logging.getLogger(__name__)

# How long a request whose inputs are mid-reset waits before trying again.
# reset_stale_requests re-dispatches stranded status=4 requests as well, so a
# lost retry message only costs latency.
DEFERRED_RETRY_SECONDS = 60


@shared_task
@tagged("materialize")
@observe_job("materialize")
def materialize_request_tasks(request_id):
    """Build ExtractTasks and RequestMap rows for a Request submitted at
    status=4 (materializing), then move it to status=-1 (queued).

    materialize_request's status update is a request.save(...) call, which
    fires analytics.signals.on_request_submitted -- that's what actually
    schedules the processing-dispatch chain once materialization finishes;
    this task doesn't need to do it explicitly.

    On failure sets status=-2 (error) and records the error message in
    request.data, the same shape analytics.tasks.ingest.
    ingest_custom_boundary_task already uses for this Request's sibling
    async-prep path (custom boundary ingestion, status=3 instead of 4).
    """
    try:
        req = Request.objects.get(id=request_id)
    except Request.DoesNotExist:
        logger.error("materialize_request_tasks: Request %s not found", request_id)
        return
    if req.status != 4:
        # Delivered again after another run finished or failed it (a
        # redelivered message, or a duplicate re-dispatch). Checked before any
        # work: a request that failed for being too large would otherwise be
        # resolved all over again by every copy of its message.
        logger.info(
            "materialize_request_tasks: Request %s is at status %s, not 4; skipping",
            request_id, req.status,
        )
        return

    try:
        if materialize_request(req):
            logger.info("Materialized tasks for request %s", request_id)
        else:
            logger.info("Request %s is being materialized by another run; skipping", request_id)
    except MaterializationDeferred as exc:
        # Not the user's error: leave the request at status=4 and come back.
        logger.info("Deferring materialization of request %s: %s", request_id, exc)
        try:
            materialize_request_tasks.apply_async(
                (request_id,), countdown=DEFERRED_RETRY_SECONDS, retry=False
            )
        except Exception:
            logger.warning(
                "Could not schedule a retry for request %s; reset_stale_requests "
                "will re-dispatch it", request_id, exc_info=True,
            )
        return
    except NoExtractTasksError as exc:
        logger.warning(
            "No extract tasks resolvable for request %s at materialization "
            "time: %s",
            request_id, exc.warnings,
        )
        with transaction.atomic():
            updated = _unclaimed(request_id).update(
                status=-2,
                data={**req.data, "error": str(exc), "error_detail": exc.warnings},
            )
            if updated and req.status != -2:
                record_request_outcome(req.submit_time, "failed")
        return
    except Exception as exc:
        logger.exception("Unexpected error materializing request %s", request_id)
        with transaction.atomic():
            updated = _unclaimed(request_id).update(
                status=-2, data={**req.data, "error": str(exc)}
            )
            if updated:
                if req.status != -2:
                    record_request_outcome(req.submit_time, "failed")
                # Batches commit as they go, so a failure part way leaves some
                # tasks linked. Unlinked, a failed request's unfinished tasks
                # are left for a reset to delete instead of computed for nothing.
                RequestMap.objects.filter(request_id=request_id).delete()
        raise


def _unclaimed(request_id):
    """The request, if it is still materializing and no run holds its claim.

    A failing run releases its own claim before its error reaches the
    handlers above, so this is the request as this run left it. A claim still
    held belongs to another run, still at work: its request is not failed, nor
    its links deleted, by a copy that failed beside it.
    """
    return Request.objects.filter(id=request_id, status=4, process_time__isnull=True)
