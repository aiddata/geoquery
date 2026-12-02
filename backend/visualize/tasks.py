from celery import shared_task
from django.conf import settings

from .export import GistExporter


@shared_task
def sweep_export_gists():
    """Delete Colab export gists older than the configured TTL.

    Runs on a schedule because Colab fetches the gist server-side after the
    redirect, so there's no point at which we can safely delete it inline.
    """
    if not getattr(settings, "GITHUB_GIST_TOKEN", ""):
        return {"skipped": "GITHUB_GIST_TOKEN not configured"}
    max_age = getattr(settings, "EXPORT_GIST_TTL_SECONDS", 3600)
    return GistExporter.sweep_old_gists(max_age)


@shared_task(ignore_result=True)
def compute_selection(user_id, feature_ids, datasets):
    """Queue the extract tasks a visualize-step selection still needs.

    The work a submission's materialization would do, minus the Request:
    see analytics.services.queue_plan_tasks. Runs here rather than in the
    view because a large selection can touch tens of thousands of tasks.
    A selection whose inputs are mid-reset is simply dropped: the page asks
    again on its next load.
    """
    from django.contrib.auth import get_user_model
    from django.contrib.auth.models import AnonymousUser

    from analytics.services import MaterializationDeferred, queue_plan_tasks, resolve_request_plan

    user = get_user_model().objects.filter(pk=user_id).first() if user_id else None
    plan = resolve_request_plan(user or AnonymousUser(), feature_ids, datasets)
    try:
        return queue_plan_tasks(plan)
    except MaterializationDeferred:
        return 0
