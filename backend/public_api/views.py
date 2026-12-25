from django.db.models import Q
from drf_spectacular.utils import extend_schema
from rest_framework import generics
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from analytics.coverage import valid_coverage
from catalog.access import visible_datasets, visible_feature_collections
from datasets.models import Dataset
from features.models import FeatureCollection
from features.views import BoundaryPresetsView as _InternalBoundaryPresetsView

from .base import PublicApiBaseMixin
from .serializers import (
    PublicBoundaryDetailSerializer,
    PublicBoundaryPresetSerializer,
    PublicBoundarySerializer,
    PublicDatasetCategorySerializer,
    PublicDatasetCoverageRequestSerializer,
    PublicDatasetDetailSerializer,
    PublicDatasetSerializer,
)


class PublicDatasetListView(PublicApiBaseMixin, generics.ListAPIView):
    """GET /api/public/v1/datasets/ — flat list of the datasets the caller can see."""

    serializer_class = PublicDatasetSerializer
    pagination_class = None

    def get_queryset(self):
        return visible_datasets(self.request.user).order_by("type", "-date_updated")

    def list(self, request, *args, **kwargs):
        queryset = self.filter_queryset(self.get_queryset())
        serializer = self.get_serializer(queryset, many=True)
        return Response(serializer.data)


class PublicDatasetDetailView(PublicApiBaseMixin, generics.RetrieveAPIView):
    """GET /api/public/v1/datasets/{name}/ — a single dataset by name, with its extract types."""

    serializer_class = PublicDatasetDetailSerializer
    lookup_field = "name"
    queryset = Dataset.objects.none()  # for the schema only

    def get_queryset(self):
        return visible_datasets(self.request.user)


class PublicDatasetCategoryView(PublicApiBaseMixin, generics.ListAPIView):
    """GET /api/public/v1/datasets/categories/ — deduplicated dataset tags."""

    serializer_class = PublicDatasetCategorySerializer
    pagination_class = None

    def list(self, request, *args, **kwargs):
        tags = (
            Dataset.objects.filter(active=True, public=True)
            .exclude(tags__isnull=True)
            .exclude(tags=[])
            .values_list("tags", flat=True)
        )

        seen = set()
        categories = []
        for tag_list in tags:
            for tag in tag_list:
                if tag not in seen:
                    seen.add(tag)
                    categories.append({"tag": tag, "display": tag.replace("_", " ").title()})

        categories.sort(key=lambda c: c["display"])
        return Response(categories)


class PublicDatasetCoverageView(PublicApiBaseMixin, APIView):
    """POST /api/public/v1/datasets/coverage/

    Body: {"featureIds": [1, 2, 3, ...]}
    Returns datasets confirmed (status=1) to cover at least one of the given
    boundary IDs. POST (not GET) to avoid URL length limits for large
    selections, matching the internal datasets/coverage/ endpoint.

    Coverage rows are written by the processing workers' coverage chunks
    (analytics.coverage) with status 1 (inside the dataset's extent) or 0.
    Filtering on status=1 is what makes "covers this boundary" mean something,
    and rows whose dataset or collection is being re-covered are excluded
    until sync publishes the change (see analytics.coverage.valid_coverage).
    """

    @extend_schema(
        request=PublicDatasetCoverageRequestSerializer,
        responses=PublicDatasetSerializer(many=True),
    )
    def post(self, request):
        feature_ids = request.data.get("featureIds", [])
        # type(i) is int (not isinstance) so bool doesn't sneak through —
        # bool is a subclass of int in Python, so {"featureIds": [true]}
        # would otherwise silently coerce to [1].
        if not isinstance(feature_ids, list) or not all(type(i) is int for i in feature_ids):
            raise ValidationError({"featureIds": "must be a list of integers"})

        # Both querysets on the standby, as in datasets.views: the Coverage
        # lookup is compiled into the Dataset query as a subquery, and Django
        # refuses a subquery pinned to a different database.
        qs = Dataset.objects.using("replica").filter(active=True, public=True)
        if feature_ids:
            covered_ids = (
                valid_coverage("replica")
                .filter(geom_id__in=feature_ids)
                .values_list("dataset_id", flat=True)
                .distinct()
            )
            qs = qs.filter(Q(is_global=True) | Q(id__in=covered_ids))

        qs = qs.order_by("type", "-date_updated")
        return Response(PublicDatasetSerializer(qs, many=True).data)


class PublicBoundaryAutocompleteView(PublicApiBaseMixin, generics.ListAPIView):
    """GET /api/public/v1/boundaries/autocomplete/?q=&limit= — search active, public boundaries."""

    serializer_class = PublicBoundarySerializer
    pagination_class = None

    def get_queryset(self):
        query = self.request.query_params.get("q", "").strip()
        try:
            limit = int(self.request.query_params.get("limit", 10))
        except (ValueError, TypeError):
            raise ValidationError({"limit": "must be an integer"})

        # Shared with features.views.FeatureCollectionAutocompleteView via
        # FeatureCollection.search_active_public() — the active+public+search
        # filter rule lives in exactly one place. Only limit handling (with
        # this view's public-error-envelope validation) is public_api-specific.
        queryset = FeatureCollection.search_active_public(query)
        if limit > 0:
            queryset = queryset[:limit]
        return queryset

    def list(self, request, *args, **kwargs):
        queryset = self.filter_queryset(self.get_queryset())
        serializer = self.get_serializer(queryset, many=True)
        return Response(serializer.data)


class PublicBoundaryDetailView(PublicApiBaseMixin, generics.RetrieveAPIView):
    """GET /api/public/v1/boundaries/{name}/ — a single boundary by name, including its member feature IDs."""

    serializer_class = PublicBoundaryDetailSerializer
    lookup_field = "name"

    def get_queryset(self):
        return visible_feature_collections(self.request.user)


class PublicBoundaryPresetsView(PublicApiBaseMixin, APIView):
    """GET /api/public/v1/boundaries/presets/

    Reuses features.views.BoundaryPresetsView's cached YAML loader rather
    than duplicating the preset-loading/caching logic.
    """

    @extend_schema(responses=PublicBoundaryPresetSerializer(many=True))
    def get(self, request):
        presets = _InternalBoundaryPresetsView._load_presets()
        serializer = PublicBoundaryPresetSerializer(presets, many=True)
        return Response(serializer.data)
