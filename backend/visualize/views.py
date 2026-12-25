from django.conf import settings
from django.http import HttpResponseRedirect, JsonResponse
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.features import NOTEBOOK_EXPORT, VISUALIZE, has_feature
from analytics.models import Request
from catalog.access import (
    visible_feature_collections,
    visible_processing_options,
)

from .data import (
    build_explore_available,
    build_explore_data,
    build_request_data,
    build_selection_data,
)
from analytics.services import FEATURES_GPKG
from features.selection import selection_feature_ids

from .export import GistExporter
from .tasks import compute_selection

BETA_ONLY = {"error": "This feature is in beta and not enabled for this account."}


class RequestVisualizationDataView(APIView):
    """
    GET /api/visualize/request/<uuid:id>/

    Returns the data payload for rendering a request visualization in the
    frontend /viz/<id> route. Reads from the DB (extract_data + join chain),
    so improvements to the renderer apply retroactively to all past requests.
    """

    # Authentication left at the project default so the beta gate can see
    # the signed-in user.
    permission_classes = [AllowAny]

    def get(self, request, id):
        if not has_feature(request.user, VISUALIZE):
            return Response(BETA_ONLY, status=403)
        try:
            req = Request.objects.get(id=id)
        except Request.DoesNotExist:
            return Response({"error": "Request not found"}, status=404)

        return Response(build_request_data(req))


class ExploreAvailableView(APIView):
    """
    GET /api/visualize/explore/available/?fc=1,2,3

    Returns datasets + processing options that have completed extracts for
    the given FC IDs. Used to populate the option picker in /viz/explore.
    """

    # Authentication left at the project default so catalog grants resolve.
    permission_classes = [AllowAny]

    def get(self, request):
        if not has_feature(request.user, VISUALIZE):
            return Response(BETA_ONLY, status=403)
        fc_param = request.query_params.get("fc", "").strip()
        if not fc_param:
            return Response({"error": "fc parameter is required"}, status=400)
        try:
            fc_ids = [int(v) for v in fc_param.split(",") if v.strip()]
        except ValueError:
            return Response({"error": "fc must be a comma-separated list of integers"}, status=400)

        # The ids arrive straight from the caller, so narrow them to what this
        # user may see before they reach the builder. processing_options is a
        # small table, so materializing the allowed ids beats nesting a
        # three-level subquery inside the ExtractTask aggregate.
        fc_ids = list(
            visible_feature_collections(request.user)
            .filter(id__in=fc_ids)
            .values_list("id", flat=True)
        )
        po_ids = list(visible_processing_options(request.user).values_list("id", flat=True))

        return Response(build_explore_available(fc_ids, po_ids))


class ExploreDataView(APIView):
    """
    GET /api/visualize/explore/?fc=1,2&po=3,4

    Returns the visualization payload for an ad-hoc selection of feature
    collections and processing options. Same shape as the request viz payload
    minus request-specific fields (request_id, request_status, etc.).
    """

    # Authentication left at the project default so catalog grants resolve.
    permission_classes = [AllowAny]

    def get(self, request):
        if not has_feature(request.user, VISUALIZE):
            return Response(BETA_ONLY, status=403)
        fc_param = request.query_params.get("fc", "").strip()
        po_param = request.query_params.get("po", "").strip()
        if not fc_param or not po_param:
            return Response({"error": "fc and po parameters are required"}, status=400)
        try:
            fc_ids = [int(v) for v in fc_param.split(",") if v.strip()]
            po_ids = [int(v) for v in po_param.split(",") if v.strip()]
        except ValueError:
            return Response({"error": "fc and po must be comma-separated integers"}, status=400)

        # Narrow both caller-supplied lists before they reach the builder. An
        # empty list yields an empty-but-well-shaped payload, which the frontend
        # renderer already handles; a 403 would not be.
        fc_ids = list(
            visible_feature_collections(request.user)
            .filter(id__in=fc_ids)
            .values_list("id", flat=True)
        )
        po_ids = list(
            visible_processing_options(request.user)
            .filter(id__in=po_ids)
            .values_list("id", flat=True)
        )

        return Response(build_explore_data(fc_ids, po_ids))


class SelectionDataView(APIView):
    """
    POST /api/visualize/selection/
        {"fcIds": [...], "featureIds": [...], "datasets": [...], "compute": true,
         "columns": [...], "valuesOnly": true}

    The visualize step's data: values computed so far for the boundaries and
    datasets chosen in the request steps, with no request submitted.
    ``datasets`` takes the same entries as ``POST /api/analytics/requests/``.
    Whole boundary sets are sent as ``fcIds`` alone; ``featureIds`` narrows
    one set to the features picked on the map (GEO-225).

    The response lists the columns, ``feature_fcs`` (each set's feature
    ids), ``values`` (per feature id), ``progress`` (tasks done, failed and
    pending), ``unavailable`` (datasets that can't be shown before
    submitting) and ``warnings``.

    With ``compute``, whatever is still pending is queued at request priority
    (``compute_selection``), so the page can poll without it until done.

    With ``columns``, ``values`` holds those columns only; the page asks for
    what it shows. ``columns`` and ``layers`` still list every column.
    Without it, every value is sent. With ``valuesOnly`` too, the response is
    just ``{"features": {id: {column: value}}}``: for filling in a column the
    page already lists. With ``progressOnly``, it is just ``{"progress": ...,
    "unavailable": [...]}``, and nothing is queued: how much of a selection
    can be shown right away. With ``namesOnly``, it is just ``{"names": {id:
    name}}``, for the charts.
    """

    # Authentication left at the project default so catalog grants resolve.
    permission_classes = [AllowAny]

    def post(self, request):
        if not has_feature(request.user, VISUALIZE):
            return Response(BETA_ONLY, status=403)
        body = request.data if isinstance(request.data, dict) else {}
        try:
            fc_ids = [int(v) for v in body.get("fcIds") or []]
            feature_ids = [int(v) for v in body.get("featureIds") or []]
        except (TypeError, ValueError):
            return Response({"error": "fcIds and featureIds must be lists of integers"}, status=400)
        datasets = body.get("datasets")
        if not fc_ids or not isinstance(datasets, list) or not datasets:
            return Response({"error": "fcIds and datasets are required"}, status=400)
        if not all(isinstance(d, dict) for d in datasets):
            return Response({"error": "datasets must be a list of objects"}, status=400)
        columns = body.get("columns")
        if columns is not None and (
            not isinstance(columns, list) or not all(isinstance(c, str) for c in columns)
        ):
            return Response({"error": "columns must be a list of strings"}, status=400)
        values_only = body.get("valuesOnly") is True
        if values_only and columns is None:
            return Response({"error": "valuesOnly needs columns"}, status=400)

        fc_ids = list(
            visible_feature_collections(request.user)
            .filter(id__in=fc_ids)
            .values_list("id", flat=True)
        )
        progress_only = body.get("progressOnly") is True
        names_only = body.get("namesOnly") is True
        # Whole boundary sets come as their ids alone (GEO-225)
        feature_ids = selection_feature_ids(request.user, fc_ids, feature_ids, using="replica")
        if not feature_ids:
            return Response({"error": "The selection has no features"}, status=400)
        payload = build_selection_data(
            request.user, fc_ids, feature_ids, datasets, columns=columns, values_only=values_only,
            progress_only=progress_only, names_only=names_only,
        )
        if values_only or progress_only or names_only:
            return Response(payload)
        payload["computing"] = False
        if body.get("compute") is True and payload.get("progress", {}).get("pending"):
            compute_selection.delay(
                request.user.pk if request.user.is_authenticated else None,
                feature_ids,
                [d for d in datasets if not d.get("kwargs")],
            )
            payload["computing"] = True
        return Response(payload)


def request_export(request, id):
    if not has_feature(request.user, NOTEBOOK_EXPORT):
        return JsonResponse(BETA_ONLY, status=403)
    fmt = request.GET.get("format", "").strip()
    if fmt not in ("colab", "marimo"):
        return JsonResponse({"error": "format must be 'colab' or 'marimo'"}, status=400)

    try:
        req = Request.objects.get(id=id)
    except Request.DoesNotExist:
        return JsonResponse({"error": "Request not found"}, status=404)

    if req.status != 1:
        return JsonResponse({"error": "Request is not completed"}, status=400)

    base = getattr(settings, "DOWNLOAD_BASE_URL", "").rstrip("/")
    if not base:
        return JsonResponse({"error": "DOWNLOAD_BASE_URL is not configured"}, status=503)

    download_url = f"{base}/requests/{req.id}/{req.id}.zip"
    features_url = f"{base}/requests/{req.id}/{FEATURES_GPKG}"

    try:
        exporter = GistExporter(
            request_id=str(req.id),
            request_name=req.custom_name or "",
            download_url=download_url,
            features_url=features_url,
        )
        redirect_url = exporter.export(fmt)
    except (RuntimeError, ValueError) as e:
        return JsonResponse({"error": str(e)}, status=503)

    return HttpResponseRedirect(redirect_url)
