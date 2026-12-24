"""Endpoints for reading values and making requests. See public_api.data."""

from django.http import HttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import generics, status
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from analytics.services import requests_for_user
from catalog.access import visible_datasets
from datasets.models import DatasetResource

from . import data as services
from .authentication import SUBMIT_SCOPE, scopes_of
from .base import PublicApiBaseMixin
from .serializers import (
    AvailableQuerySerializer,
    AvailableSerializer,
    CitationsQuerySerializer,
    CitationsSerializer,
    DataQuerySerializer,
    MeSerializer,
    PageQuerySerializer,
    PublicResourceSerializer,
    RequestListSerializer,
    RequestPreviewSerializer,
    RequestSelectionSerializer,
    RequestStatusSerializer,
    RequestSubmitSerializer,
)
from .throttling import AnonDataDayThrottle, AnonDataThrottle, PublicApiThrottle, SubmitThrottle


def _params(serializer_class, source):
    serializer = serializer_class(data=source)
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


class DataMixin(PublicApiBaseMixin):
    """For calls that read values: open to all, but signed-out
    callers have a small allowance (public_api.limits)."""

    throttle_classes = [PublicApiThrottle, AnonDataThrottle, AnonDataDayThrottle]


class DatasetResourcesView(PublicApiBaseMixin, generics.ListAPIView):
    """GET /api/public/v1/datasets/{name}/resources/ — a dataset's files, usually one per year."""

    serializer_class = PublicResourceSerializer
    pagination_class = None
    queryset = DatasetResource.objects.none()  # for the schema only

    def get_queryset(self):
        dataset = generics.get_object_or_404(
            visible_datasets(self.request.user), name=self.kwargs["name"]
        )
        return dataset.resources.order_by("temporal", "name")


class AvailableView(DataMixin, APIView):
    """GET /api/public/v1/available/?boundaries= — datasets already extracted for these
    boundaries, so readable now from data/ without a request."""

    @extend_schema(parameters=[AvailableQuerySerializer], responses=AvailableSerializer)
    def get(self, request):
        params = _params(AvailableQuerySerializer, request.query_params)
        return Response(services.available(request.user, params["boundaries"]))


class DataView(DataMixin, APIView):
    """GET /api/public/v1/data/ — values already extracted, or a finished request's.

    Values that haven't been extracted aren't computed here: submit a request.
    Each column says how many features are unprocessed (a request would fill
    them) and how many have no value (the source has none there).
    """

    @extend_schema(
        parameters=[DataQuerySerializer],
        responses={
            (200, "application/json"): OpenApiTypes.OBJECT,
            (200, "text/csv"): OpenApiTypes.STR,
            (200, "application/geo+json"): OpenApiTypes.OBJECT,
        },
    )
    def get(self, request):
        params = _params(DataQuerySerializer, request.query_params)
        output, shape = params["output"], params["shape"]
        values = services.read_values(
            request.user,
            boundaries=params["boundaries"],
            dataset=params.get("dataset"),
            extract_type=params.get("extract_type"),
            years=params["years"],
            resources=params["resources"],
            request_id=str(params["request_id"]) if "request_id" in params else None,
            formula=params.get("formula"),
        )
        if output == "csv":
            return HttpResponse(services.table_csv(values, shape), content_type="text/csv; charset=utf-8")
        if output == "geojson":
            return Response(services.values_geojson(request.user, values), content_type="application/geo+json")
        return Response(
            {
                "shape": shape,
                "columns": values["columns"],
                "rows": services.table_rows(values, shape),
                "attribution": values["attribution"],
            }
        )


class CitationsView(PublicApiBaseMixin, APIView):
    """GET /api/public/v1/citations/ — how to cite datasets, boundaries or a request."""

    @extend_schema(parameters=[CitationsQuerySerializer], responses=CitationsSerializer)
    def get(self, request):
        params = _params(CitationsQuerySerializer, request.query_params)
        return Response(
            services.citations(
                request.user, params["datasets"], params["boundaries"],
                params.get("request_id"), params["style"],
            )
        )


class SignedInMixin(PublicApiBaseMixin):
    permission_classes = [IsAuthenticated]


class MeView(SignedInMixin, APIView):
    """GET /api/public/v1/me/ — the account a token or API key belongs to."""

    @extend_schema(responses=MeSerializer)
    def get(self, request):
        user = request.user
        return Response(
            {
                "username": user.get_username(),
                "name": user.get_full_name(),
                "email": user.email,
                "scopes": scopes_of(request.auth),
            }
        )


class RequestPreviewView(SignedInMixin, APIView):
    """POST /api/public/v1/requests/preview/ — what a request would involve. Creates nothing."""

    @extend_schema(request=RequestSelectionSerializer, responses=RequestPreviewSerializer)
    def post(self, request):
        return Response(services.preview(request.user, _params(RequestSelectionSerializer, request.data)))


class RequestListView(SignedInMixin, APIView):
    """Your requests, newest first (GET), or a new one (POST).

    A new request starts processing at once, and its results get a permanent
    page that anyone with the link can open.
    """

    def get_throttles(self):
        throttles = super().get_throttles()
        if self.request.method == "POST":
            throttles.append(SubmitThrottle())
        return throttles

    @extend_schema(
        parameters=[
            OpenApiParameter("limit", int, description="1 to 100; default 20."),
            OpenApiParameter("offset", int),
        ],
        responses=RequestListSerializer,
    )
    def get(self, request):
        params = _params(PageQuerySerializer, request.query_params)
        limit, offset = min(params.get("limit", 20), 100), params["offset"]
        owned = requests_for_user(request.user)
        return Response(
            {
                "total": owned.count(),
                "requests": [
                    services.request_summary(r, request.user) for r in owned[offset : offset + limit]
                ],
            }
        )

    @extend_schema(request=RequestSubmitSerializer, responses={201: RequestStatusSerializer})
    def post(self, request):
        if SUBMIT_SCOPE not in scopes_of(request.auth):
            raise PermissionDenied("This API key or token isn't allowed to submit requests.")
        created = services.submit(request.user, _params(RequestSubmitSerializer, request.data))
        return Response(created, status=status.HTTP_201_CREATED)


class RequestDetailView(PublicApiBaseMixin, APIView):
    """GET /api/public/v1/requests/{id}/ — a request's progress, and its files once completed.

    Open to anyone with the id, as its page on the site is.
    """

    @extend_schema(responses=RequestStatusSerializer)
    def get(self, request, request_id):
        return Response(services.status_of(services.find_request(request_id), request.user))
