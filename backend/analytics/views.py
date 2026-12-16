from datetime import timedelta

from django.conf import settings
from django.core.validators import validate_email
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from rest_framework import status
from rest_framework.authentication import SessionAuthentication
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.deletion import is_placeholder_email
from accounts.features import CUSTOM_BOUNDARIES, has_feature
from analytics.tasks.ingest import dispatch_ingest
from analytics.tasks.email import GeoEmail
from features.selection import selection_feature_ids
from analytics.throttles import RequestSubmitThrottle, RequestTokenThrottle, ShareCreateThrottle
from .models import LegacyRequest, Request, RequestToken, RequestUpload, SharedRecipe
from .examples import visible_examples
from .recipe import InvalidRecipe, check_recipe, normalize_recipe, request_recipe, share_id
from .services import (
    STATUS_LABELS as _STATUS_LABELS,
    NoExtractTasksError,
    RequestTooLarge,
    create_request,
    legacy_request_links,
    legacy_requests_for_user,
    request_links,
    requests_for_user,
)


class RequestView(APIView):
    """
    GET  /api/analytics/requests/?email=  — list requests submitted by an email address
    POST /api/analytics/requests/         — submit a new extraction request
    """

    # DRF enforces CSRF only for session-authenticated requests, so anonymous
    # submissions still work without a token while logged-in submissions must
    # send X-CSRFToken (the frontend fetch wrapper handles this).
    authentication_classes = [SessionAuthentication]
    permission_classes = [AllowAny]
    throttle_classes = [RequestSubmitThrottle]

    def get(self, request):
        return Response({"error": "Not found"}, status=status.HTTP_404_NOT_FOUND)

    @transaction.atomic
    def post(self, request):
        name = (request.data.get("name") or "").strip()
        email = (request.data.get("email") or "").strip()
        user = request.user if request.user.is_authenticated else None
        feature_ids = request.data.get("featureIds") or []
        fc_ids = request.data.get("fcIds")
        datasets = request.data.get("datasets") or []
        custom_boundary = request.data.get("customBoundary")

        if not email:
            return Response(
                {"error": "email is required"}, status=status.HTTP_400_BAD_REQUEST
            )
        try:
            validate_email(email)
        except ValidationError:
            return Response(
                {"error": "a valid email address is required"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not isinstance(feature_ids, list) or not all(
            isinstance(i, int) for i in feature_ids
        ):
            return Response(
                {"error": "featureIds must be a list of integers"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if fc_ids is not None and (
            not isinstance(fc_ids, list) or not all(type(i) is int for i in fc_ids)
        ):
            return Response(
                {"error": "fcIds must be a list of integers"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not datasets:
            return Response(
                {"error": "at least one dataset is required"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # ── Custom boundary submission path ───────────────────────────────────────
        if custom_boundary:
            if not has_feature(user, CUSTOM_BOUNDARIES):
                return Response(
                    {"error": "Custom boundary requests are not enabled for this account."},
                    status=status.HTTP_403_FORBIDDEN,
                )
            geojson_fc = custom_boundary.get("features")
            if not geojson_fc or geojson_fc.get("type") != "FeatureCollection":
                return Response(
                    {
                        "error": "customBoundary.features must be a GeoJSON FeatureCollection"
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
            features_list = geojson_fc.get("features") or []
            if not features_list:
                return Response(
                    {"error": "customBoundary.features has no features"},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            max_features = getattr(settings, "CUSTOM_BOUNDARY_MAX_FEATURES", 100_000)
            if len(features_list) > max_features:
                return Response(
                    {
                        "error": f"Custom boundary may not exceed {max_features:,} features."
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
            selection_label = (request.data.get("selectionLabel") or "").strip() or None
            selection_detail = (request.data.get("selectionDetail") or "").strip() or None
            upload_metadata = {
                "fileName": custom_boundary.get("fileName"),
                "featureCount": custom_boundary.get("featureCount"),
                "operations": custom_boundary.get("operations") or [],
            }

            # The upload is saved with the request, not only sent in the job's
            # message, so reset_stale_requests can run the ingest again if a
            # worker is cut off partway (GEO-188).
            with transaction.atomic():
                req = Request.objects.create(
                    contact=email,
                    custom_name=name or None,
                    user=user,
                    source="web_custom",
                    status=3,
                    data={
                        "selection_label": selection_label,
                        "selection_detail": selection_detail,
                        "is_custom_boundary": True,
                        "boundary_file_name": upload_metadata.get("fileName"),
                        "boundary_operations": upload_metadata.get("operations") or [],
                        "boundary_feature_count": upload_metadata.get("featureCount"),
                        "upload_metadata": upload_metadata,
                    },
                )
                RequestUpload.objects.create(request=req, geojson=geojson_fc, datasets=datasets)
                request_id = req.id
                transaction.on_commit(lambda: dispatch_ingest(request_id))

            return Response(
                {
                    "id": str(req.id),
                    "name": req.custom_name,
                    "status": req.status,
                    "status_label": _STATUS_LABELS.get(req.status, "unknown"),
                    "submit_time": req.submit_time,
                    "task_count": None,
                },
                status=status.HTTP_201_CREATED,
            )

        # ── Standard boundary submission path ─────────────────────────────────────
        # Whole boundary sets come as their ids alone (GEO-225); the request
        # still stores the feature list, as before
        feature_ids = selection_feature_ids(user, fc_ids or [], feature_ids)
        if not feature_ids:
            return Response(
                {"error": "featureIds or fcIds is required"}, status=status.HTTP_400_BAD_REQUEST
            )

        # Everything from here -- visibility resolution, task reuse, warning
        # wording, the Request row itself -- lives in analytics.services so the
        # MCP server creates requests exactly the way the web app does.
        try:
            created = create_request(
                user=user,
                contact=email,
                name=name,
                feature_ids=feature_ids,
                fc_ids=fc_ids,
                datasets=datasets,
                selection_label=(request.data.get("selectionLabel") or "").strip()
                or None,
                selection_detail=(request.data.get("selectionDetail") or "").strip()
                or None,
                source="web",
            )
        except RequestTooLarge as exc:
            return Response(
                {
                    "error": str(exc),
                    "feature_count": exc.feature_count,
                    "max_features": exc.limit,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        except NoExtractTasksError as exc:
            return Response(
                {
                    "error": "No extract tasks found for the submitted datasets.",
                    "warnings": exc.warnings,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response(created.as_response_dict(), status=status.HTTP_201_CREATED)


def request_datasets(req_data: dict) -> list[dict]:
    """A request's datasets for its page.

    ``datasets`` is written when the request is materialized into tasks;
    before that (just after submission, or while materialization is
    deferred) the submitted ``dataset_specs`` stand in, in the same shape.
    """
    if req_data.get("datasets"):
        return req_data["datasets"]
    return [
        {
            "dataset_name": (spec.get("datasetName") or "").strip(),
            "dataset_type": (spec.get("datasetType") or "").strip() or None,
            "extract_types": spec.get("extractTypes") or [],
            "resources": spec.get("resources") or [],
            "resource_labels": spec.get("resourceLabels") or [],
            "kwargs": spec.get("kwargs") or None,
            "name": spec.get("name") or None,
        }
        for spec in req_data.get("dataset_specs") or []
        if (spec.get("datasetName") or "").strip()
    ]


class RequestDetailView(APIView):
    """
    GET /api/analytics/requests/{id}/ — retrieve a single request by UUID
    """

    # Session auth only so request_links can see the viewer; access is still
    # by UUID alone, and a GET is never CSRF-checked.
    authentication_classes = [SessionAuthentication]
    permission_classes = [AllowAny]

    def get(self, request, pk):
        from django.db.models import Count

        try:
            req = Request.objects.annotate(task_count=Count("requestmap")).get(id=pk)
        except Request.DoesNotExist:
            return Response({"error": "Not found"}, status=status.HTTP_404_NOT_FOUND)

        req_data = req.data or {}

        is_custom = req_data.get("is_custom_boundary", False)

        # Resolve boundary metadata: prefer request.data fields (new requests),
        # fall back to fc.upload_metadata for requests submitted before ingest stored them.
        boundary_operations = req_data.get("boundary_operations")
        boundary_file_name = req_data.get("boundary_file_name")
        boundary_feature_count = req_data.get("boundary_feature_count")
        if is_custom and boundary_operations is None:
            fc_id = req_data.get("fc_id")
            if fc_id:
                try:
                    from features.models import FeatureCollection

                    fc = FeatureCollection.objects.filter(id=fc_id).first()
                    if fc and fc.upload_metadata:
                        boundary_operations = fc.upload_metadata.get("operations") or []
                        boundary_file_name = (
                            boundary_file_name or fc.upload_metadata.get("fileName")
                        )
                        boundary_feature_count = (
                            boundary_feature_count
                            or fc.upload_metadata.get("featureCount")
                        )
                except Exception:
                    pass
        if boundary_operations is None:
            boundary_operations = []

        data = {
            "id": str(req.id),
            "name": req.custom_name,
            "status": req.status,
            "status_label": _STATUS_LABELS.get(req.status, "unknown"),
            "submit_time": req.submit_time,
            "complete_time": req.complete_time,
            "task_count": req.task_count,
            "data": {
                "selection_label": req_data.get("selection_label"),
                "selection_detail": req_data.get("selection_detail"),
                "feature_ids": req_data.get("feature_ids", []),
                "datasets": request_datasets(req_data),
                "is_custom_boundary": is_custom,
                "boundary_file_name": boundary_file_name,
                "boundary_feature_count": boundary_feature_count,
                "boundary_operations": boundary_operations,
            },
        }

        data.update(request_links(req, request.user))

        return Response(data)


class RequestRecipeView(APIView):
    """
    GET /api/analytics/requests/{id}/recipe/ — a past request as a recipe for
    "Use as template" (GEO-126), checked against the catalog as the viewer
    sees it, with what no longer applies listed. Access is by UUID alone, as
    for the request itself. Requests with a custom upload have no recipe.
    """

    authentication_classes = [SessionAuthentication]
    permission_classes = [AllowAny]

    def get(self, request, pk):
        req = Request.objects.filter(id=pk).first()
        if req is None:
            return Response({"error": "Not found"}, status=status.HTTP_404_NOT_FOUND)
        if (req.data or {}).get("is_custom_boundary"):
            return Response(
                {"error": "Requests with a custom upload can't be used as a template."},
                status=status.HTTP_409_CONFLICT,
            )
        return Response(request_recipe(request.user, req))


class SharedRecipeCreateView(APIView):
    """
    POST /api/analytics/shares/ {"recipe": {...}} — save a request recipe as a
    share link (GEO-126). The id comes from the recipe, so sharing the same
    request again returns the same link. One write per share, not per change.
    """

    authentication_classes = [SessionAuthentication]
    permission_classes = [AllowAny]
    throttle_classes = [ShareCreateThrottle]

    def post(self, request):
        try:
            recipe = normalize_recipe(request.data.get("recipe"))
        except InvalidRecipe as exc:
            return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        # 10 characters; on the (vanishingly unlikely) clash with a different
        # recipe, the longer id
        for length in (10, 16):
            sid = share_id(recipe, length)
            shared, created = SharedRecipe.objects.get_or_create(id=sid, defaults={"recipe": recipe})
            if shared.recipe == recipe:
                return Response(
                    {"id": sid, "path": f"/app/{sid}"},
                    status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
                )
        return Response({"error": "Could not save the link."}, status=status.HTTP_409_CONFLICT)


class SharedRecipeDetailView(APIView):
    """
    GET /api/analytics/shares/{id}/ — a share link's recipe, checked against
    the catalog as the viewer sees it now, with what no longer applies listed
    (the same shape as a request's recipe).
    """

    authentication_classes = [SessionAuthentication]
    permission_classes = [AllowAny]

    def get(self, request, sid):
        shared = SharedRecipe.objects.filter(id=sid).first()
        if shared is None:
            return Response({"error": "This link doesn't exist."}, status=status.HTTP_404_NOT_FOUND)
        return Response({**check_recipe(request.user, shared.recipe), "created_at": shared.created_at})


class FeaturedExamplesView(APIView):
    """
    GET /api/analytics/examples/ — the featured examples (GEO-30) the viewer
    can open, from config/featured_examples.yaml, for the landing page:
    {"popouts": [...], "requests": [...]}, the map's cards and the panel's links,
    each with its share link.
    """

    authentication_classes = [SessionAuthentication]
    permission_classes = [AllowAny]

    def get(self, request):
        return Response(visible_examples(request.user))


class RequestTokenView(APIView):
    """
    POST /api/analytics/request-token/ — issue or refresh a magic-link token for an email
    """

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [RequestTokenThrottle]

    def post(self, request):
        email = (request.data.get("email") or "").strip().lower()
        if not email:
            return Response(
                {"error": "email is required"}, status=status.HTTP_400_BAD_REQUEST
            )
        try:
            validate_email(email)
        except ValidationError:
            return Response(
                {"error": "a valid email address is required"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        # A deleted account's placeholder (accounts.deletion) would list that
        # account's anonymized requests
        if is_placeholder_email(email):
            return Response(
                {"error": "a valid email address is required"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        expiry_months = getattr(settings, "TOKEN_EXPIRY_MONTHS", 6)
        expires_at = timezone.now() + timedelta(days=30 * expiry_months)

        _, raw_token = RequestToken.create_for_email(email=email, expires_at=expires_at)

        base_url = getattr(
            settings, "FRONTEND_BASE_URL", "http://localhost:5173"
        ).rstrip("/")
        magic_link = f"{base_url}/requests/{raw_token}"

        subject = "Your GeoQuery request history link"
        message = (
            f"Here is your personal link to view your GeoQuery request history:\n\n"
            f"{magic_link}\n\n"
            f"This link will expire on {expires_at.strftime('%B %d, %Y')}.\n\n"
            f"If you did not request this link, you can safely ignore this email."
        )
        send_status, _, exc = GeoEmail().send_email(email, subject, message)
        if not send_status:
            return Response(
                {"error": "Failed to send email. Please try again later."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        return Response(
            {"detail": "Link sent. Check your email."}, status=status.HTTP_200_OK
        )


class RequestHistoryView(APIView):
    """
    GET /api/analytics/history/<token>/ — return request history for a valid token
    """

    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request, token):
        try:
            token_obj = RequestToken.objects.get(token=RequestToken.hash_token(token))
        except RequestToken.DoesNotExist:
            return Response(
                {"error": "Invalid or expired link."}, status=status.HTTP_404_NOT_FOUND
            )

        if token_obj.is_expired:
            return Response(
                {"error": "This link has expired. Please request a new one."},
                status=status.HTTP_410_GONE,
            )

        # iexact, not an exact match: contact is whatever the submitter typed,
        # so a case difference would hide a user's own requests from their own
        # history link while requests_for_user (which matches case-insensitively)
        # still showed them.
        qs = Request.objects.filter(contact__iexact=token_obj.email).order_by(
            "-submit_time"
        )
        data = [
            {
                "id": str(r.id),
                "name": r.custom_name,
                "status": r.status,
                "status_label": _STATUS_LABELS.get(r.status, "unknown"),
                "submit_time": r.submit_time,
            }
            for r in qs
        ]
        return Response(data)


class MyRequestsView(APIView):
    """
    GET /api/analytics/my-requests/ — request history for the logged-in user
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        qs = requests_for_user(request.user)
        data = [
            {
                "id": str(r.id),
                "name": r.custom_name,
                "status": r.status,
                "status_label": _STATUS_LABELS.get(r.status, "unknown"),
                "submit_time": r.submit_time,
            }
            for r in qs
        ]
        return Response(data)


def _legacy_row(obj):
    """List representation of a legacy request.

    ``status_label`` is hardcoded because only completed requests are
    imported, and ``is_legacy`` is the flag the UI keys its treatment off.
    """
    return {
        "id": obj.id,
        "name": obj.custom_name,
        "submit_time": obj.submit_time,
        "complete_time": obj.complete_time,
        "dataset_count": obj.dataset_count,
        "status_label": "completed",
        "is_legacy": True,
    }


class LegacyMyRequestsView(APIView):
    """
    GET /api/analytics/legacy-requests/ — legacy history for the logged-in user
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(
            # defer("data"): _legacy_row reads five columns, but the model
            # carries the full release+raster JSON. Without this, a user with
            # hundreds of archived requests drags hundreds of JSON blobs out
            # of Postgres per page load, all discarded. defer rather than only
            # so adding a key to _legacy_row cannot silently cause per-row
            # queries instead.
            [
                _legacy_row(r)
                for r in legacy_requests_for_user(request.user).defer("data")
            ]
        )


class LegacyRequestHistoryView(APIView):
    """
    GET /api/analytics/legacy-history/<token>/ — legacy history for a valid token

    Shares RequestToken with the current-request history view, so a single
    magic link covers both halves of a user's history.
    """

    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request, token):
        try:
            token_obj = RequestToken.objects.get(token=RequestToken.hash_token(token))
        except RequestToken.DoesNotExist:
            return Response(
                {"error": "Invalid or expired link."}, status=status.HTTP_404_NOT_FOUND
            )

        if token_obj.is_expired:
            return Response(
                {"error": "This link has expired. Please request a new one."},
                status=status.HTTP_410_GONE,
            )

        # iexact, mirroring RequestHistoryView: contact is whatever the
        # submitter typed, so an exact match would hide a user's own requests
        # from their own history link. defer("data") for the reason given in
        # LegacyMyRequestsView.
        qs = (
            LegacyRequest.objects.filter(contact__iexact=token_obj.email)
            .defer("data")
            .order_by("-submit_time")
        )
        return Response([_legacy_row(r) for r in qs])


class LegacyRequestDetailView(APIView):
    """
    GET /api/analytics/legacy-requests/<id>/ — one legacy request by ObjectId

    AllowAny, matching RequestDetailView: holding the id is the capability.
    """

    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request, pk):
        try:
            # defer("data") for the reason given in LegacyMyRequestsView: the
            # payload never returns it, and rows carry up to 252 datasets of
            # file lists.
            obj = LegacyRequest.objects.defer("data").get(pk=pk)
        except LegacyRequest.DoesNotExist:
            return Response({"error": "Not found"}, status=status.HTTP_404_NOT_FOUND)

        data = _legacy_row(obj)
        data.update(
            {
                "boundary_title": obj.boundary_title,
                "boundary_name": obj.boundary_name,
                "boundary_group": obj.boundary_group,
                "dataset_titles": obj.dataset_titles,
            }
        )
        data.update(legacy_request_links(obj))
        return Response(data)


# --- Reshaped results downloads (GEO-182) ---------------------------------

# Bytes buffered before a chunk of the reshaped CSV is sent.
RESHAPE_CHUNK_BYTES = 64 * 1024


def _reshaped_chunks(csv_path, shape, request_obj):
    """The reshaped CSV as encoded chunks, read one input row at a time.

    Raises ValueError (before anything is yielded) if the columns cannot be
    reshaped; the view turns that into a 409.
    """
    import csv
    import io

    from analytics import reshape
    from analytics.reshape_columns import column_info

    f = open(csv_path, newline="", encoding="utf-8")
    try:
        reader = csv.DictReader(f)
        header = reader.fieldnames or []
        layout = reshape.make_layout(header, column_info(request_obj, header))
    except BaseException:
        f.close()
        raise
    if shape == "long":
        out_header, rows = reshape.long_header(layout), reshape.long_rows
    else:
        out_header, rows = reshape.panel_header(layout), reshape.panel_rows

    def chunks():
        with f:
            buf = io.StringIO()
            writer = csv.writer(buf)
            writer.writerow(out_header)
            for row in reader:
                writer.writerows(rows(row, layout))
                if buf.tell() >= RESHAPE_CHUNK_BYTES:
                    yield buf.getvalue().encode("utf-8")
                    buf.seek(0)
                    buf.truncate()
            if buf.tell():
                yield buf.getvalue().encode("utf-8")

    return chunks()


async def _async_chunks(sync_chunks):
    """Serve a synchronous chunk generator from an async iterator.

    Under ASGI, Django reads a *synchronous* streaming iterator into a list
    before sending any of it, which for a large results file would hold the
    whole reshaped CSV in memory. Pulling each chunk in a worker thread keeps
    it streaming.
    """
    from asgiref.sync import sync_to_async

    get = sync_to_async(lambda: next(sync_chunks, None), thread_sensitive=False)
    while (chunk := await get()) is not None:
        yield chunk


def request_reshape(request, pk):
    """GET /api/analytics/requests/{id}/reshape/?shape=long|panel

    The request's results CSV reshaped as it streams: ``long`` has one row per
    value, ``panel`` one row per feature per date (analytics.reshape). Access
    is by UUID alone, like RequestDetailView. Only completed requests whose
    results CSV is on disk can be reshaped.
    """
    from django.http import HttpResponseNotAllowed, JsonResponse, StreamingHttpResponse

    from analytics.reshape import SHAPES

    if request.method != "GET":
        return HttpResponseNotAllowed(["GET"])
    shape = request.GET.get("shape")
    if shape not in SHAPES:
        return JsonResponse({"error": f"shape must be one of: {', '.join(SHAPES)}"}, status=400)

    req = Request.objects.filter(id=pk).first()
    csv_path = settings.REQUESTS_DIR / str(pk) / f"{pk}_results.csv"
    if req is None or req.status != 1 or not csv_path.is_file():
        return JsonResponse({"error": "Not found"}, status=404)

    try:
        chunks = _reshaped_chunks(csv_path, shape, req)
    except ValueError as exc:
        return JsonResponse({"error": f"These results can't be reshaped: {exc}"}, status=409)

    response = StreamingHttpResponse(_async_chunks(chunks), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{pk}_results_{shape}.csv"'
    return response
