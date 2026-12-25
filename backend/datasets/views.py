from django.conf import settings
from django.db.models import Q
from django.http import Http404
from django.utils.text import slugify
from rest_framework import generics
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from analytics.coverage import valid_coverage
from catalog.access import visible_datasets, visible_feature_collections

from features.models import FeatureCollection

from .measures import group_measure_description
from .models import Dataset
from .serializers import DatasetDetailSerializer, DatasetSummarySerializer, group_of


def _replica_datasets(user):
    """Catalog reads off the standby.

    Datasets and their catalog membership are written by admins and the ingest
    command, never by the request path, so nothing here is read-after-write.
    """
    return visible_datasets(user, Dataset.objects.using("replica"))


class DatasetListView(generics.ListAPIView):
    """List the datasets visible to the caller, with no feature filtering."""

    serializer_class = DatasetSummarySerializer

    def get_queryset(self):
        return _replica_datasets(self.request.user).order_by("type", "-date_updated")

    def list(self, request, *args, **kwargs):
        """Return a flat list (no pagination wrapper) to match the frontend expectation."""
        queryset = self.filter_queryset(self.get_queryset())
        serializer = self.get_serializer(queryset, many=True)
        return Response(serializer.data)


class DatasetCoverageView(APIView):
    """POST /api/datasets/coverage/

    Body: {"featureIds": [1, 2, 3, ...], "fcIds": [4, 5]}
    Returns global datasets, and datasets whose extent is confirmed (coverage
    status 1) to contain at least one of the given features. Coverage being
    recomputed after an extent or geometry change is not served; see
    analytics.coverage.valid_coverage.

    With fcIds (the selected boundary sets), each dataset also carries
    covered_boundary_sets: the fcIds it covers by the same rule, applied to
    each set's selected features separately (GEO-127). Global datasets cover
    every set.

    fcIds without featureIds asks about whole boundary sets (GEO-224): the
    answer comes from the sets themselves, so the caller needn't list their
    features first, and it is several times faster for a large selection.
    Sets the caller can't see are left out. featureIds is still needed for
    part of a set (features clicked on the map).
    Accepts a POST body instead of query params to avoid URL length limits for large selections.
    """

    # Authentication is left at the project default (SessionAuthentication) so
    # catalog grants can be resolved; AllowAny keeps anonymous POSTs working.
    # Note DRF enforces CSRF on this endpoint for logged-in users only, so the
    # frontend must call it through apiFetch.
    permission_classes = [AllowAny]

    def post(self, request):
        fc_ids = request.data.get("fcIds")
        if fc_ids is not None and (
            not isinstance(fc_ids, list) or not all(type(i) is int for i in fc_ids)
        ):
            return Response({"error": "fcIds must be a list of integers"}, status=400)
        if "featureIds" not in request.data and fc_ids is not None:
            return self._by_set(request, fc_ids)
        feature_ids = request.data.get("featureIds", [])
        if not isinstance(feature_ids, list) or not all(isinstance(i, int) for i in feature_ids):
            return Response({"error": "featureIds must be a list of integers"}, status=400)

        qs = _replica_datasets(request.user)

        if feature_ids:
            covered_ids = (
                valid_coverage("replica")
                .filter(geom_id__in=feature_ids)
                .values_list("dataset_id", flat=True)
                .distinct()
            )
            qs = qs.filter(Q(is_global=True) | Q(id__in=covered_ids))

        qs = qs.order_by("type", "-date_updated")
        data = DatasetSummarySerializer(qs, many=True).data
        if fc_ids is not None:
            covered = _covered_boundary_sets(feature_ids, fc_ids)
            global_ids = set(qs.filter(is_global=True).values_list("id", flat=True))
            for item in data:
                item["covered_boundary_sets"] = (
                    list(fc_ids) if item["id"] in global_ids else covered.get(item["id"], [])
                )
        return Response(data)


    def _by_set(self, request, fc_ids):
        """Coverage for whole boundary sets, in one pass over their features."""
        visible = set(
            visible_feature_collections(
                request.user, FeatureCollection.objects.using("replica")
            )
            .filter(id__in=fc_ids)
            .values_list("id", flat=True)
        )
        fc_ids = [f for f in fc_ids if f in visible]
        covered = _covered_whole_sets(fc_ids)
        qs = (
            _replica_datasets(request.user)
            .filter(Q(is_global=True) | Q(id__in=list(covered)))
            .order_by("type", "-date_updated")
        )
        data = DatasetSummarySerializer(qs, many=True).data
        global_ids = set(qs.filter(is_global=True).values_list("id", flat=True))
        for item in data:
            item["covered_boundary_sets"] = (
                list(fc_ids) if item["id"] in global_ids else covered.get(item["id"], [])
            )
        return Response(data)


def _covered_whole_sets(fc_ids):
    """{dataset_id: [fc_id, ...]}: the boundary sets each non-global dataset
    covers, meaning valid coverage for at least one of the set's features.
    Sets are listed in fc_ids order."""
    if not fc_ids:
        return {}
    rows = (
        valid_coverage("replica")
        .filter(geom__featmap__fc_id__in=fc_ids)
        .values_list("dataset_id", "geom__featmap__fc_id")
        .distinct()
    )
    found = {}
    for dataset_id, fc_id in rows:
        found.setdefault(dataset_id, set()).add(fc_id)
    return {d: [f for f in fc_ids if f in sets] for d, sets in found.items()}


def _covered_boundary_sets(feature_ids, fc_ids):
    """{dataset_id: [fc_id, ...]}: the selected boundary sets each dataset
    covers, meaning valid coverage for at least one of the set's selected
    features. Sets are listed in fc_ids order."""
    if not feature_ids or not fc_ids:
        return {}
    rows = (
        valid_coverage("replica")
        .filter(geom_id__in=feature_ids, geom__featmap__fc_id__in=fc_ids)
        .values_list("dataset_id", "geom__featmap__fc_id")
        .distinct()
    )
    found = {}
    for dataset_id, fc_id in rows:
        found.setdefault(dataset_id, set()).add(fc_id)
    return {d: [f for f in fc_ids if f in sets] for d, sets in found.items()}


class DatasetDetailView(generics.RetrieveAPIView):
    """Retrieve full detail for a single dataset by name.

    URL parameter:
    - name: Dataset name (slug)

    Query parameters:
    - boundary: FeatureCollection name (currently unused, reserved for
      future boundary-specific field filtering)
    """

    serializer_class = DatasetDetailSerializer
    lookup_field = "name"

    def get_queryset(self):
        # A dataset the caller may not see 404s rather than 403s, so the detail
        # endpoint cannot be used to enumerate private dataset names.
        return _replica_datasets(self.request.user).prefetch_related(
            "resources", "mappings", "processing_options"
        )


def _blank_to_none(value):
    """Treat empty and whitespace-only strings as missing, so they don't count as a difference."""
    return (value.strip() or None) if isinstance(value, str) else value


class DatasetGroupView(APIView):
    """One dataset group (GEO-52): its members' shared options.

    Members are ordinary datasets carrying other.group. Only members visible
    to the caller count; the measures and periods offered are those every one
    of them has, so a selection can never ask a member for something it
    lacks. Periods are matched by label, since resource names include the
    dataset name.
    """

    # Detail fields that belong to one dataset, not the group
    _MEMBER_ONLY = ("id", "name", "title", "description", "resources",
                    "extract_types", "filters", "outcomes")
    # Metadata a member may have its own value for. When members differ, the
    # group shows its stand-in (citation, source_url) or nothing, lists the
    # field in `varies`, and each member entry carries its own value.
    _MAY_VARY = ("variable_description", "details", "resolution", "citation", "source_url")
    _GROUP_OVERRIDES = ("citation", "source_url")

    def get(self, request, name):
        members = list(
            _replica_datasets(request.user)
            .filter(other__group__name=name)
            .prefetch_related("resources", "processing_options")
            .order_by("name")
        )
        if not members:
            raise Http404

        details = [
            DatasetDetailSerializer(m, context={"request": request}).data for m in members
        ]

        def period(resource):
            return resource["label"] or "none"

        shared_types = set.intersection(
            *({t["short_name"] for t in d["extract_types"]} for d in details)
        )
        shared_periods = set.intersection(
            *({period(r) for r in d["resources"]} for d in details)
        )

        # Members word a measure for their own variable; when they differ the
        # group shows a generic label, and units come from the dimension values
        descriptions = {
            short_name: {t["description"] for d in details for t in d["extract_types"]
                         if t["short_name"] == short_name}
            for short_name in shared_types
        }

        base = details[0]
        # Group metadata comes from the first member that declares an order
        groups = [group_of(m) for m in members]
        group = next((g for g in groups if g.get("order")), groups[0])
        member_dims = [g.get("dimensions") or {} for g in groups]
        # Only values a visible member carries, in the group's value order;
        # a carried value the order lacks goes at the end so it stays reachable
        order = {}
        for dim, values in (group.get("order") or {}).items():
            order[dim] = [v for v in values if any(d.get(dim) == v for d in member_dims)]
        for dims in member_dims:
            for dim, value in dims.items():
                if dim in order and value not in order[dim]:
                    order[dim].append(value)
        resources = [
            {k: v for k, v in r.items() if k != "id"} | {"name": period(r)}
            for r in base["resources"]
            if period(r) in shared_periods
        ]
        times = [r["temporal"] for r in resources if r.get("temporal")]
        data = {k: v for k, v in base.items() if k not in self._MEMBER_ONLY}
        data.update(
            name=group["name"],
            title=group.get("title"),
            description=group.get("description"),
            order=order,
            extract_types=[
                t if len(descriptions[t["short_name"]]) == 1
                else {**t, "description": group_measure_description(t["short_name"])}
                for t in base["extract_types"] if t["short_name"] in shared_types
            ],
            resources=resources,
            temporal_start=min(times) if times else None,
            temporal_end=max(times) if times else None,
            members=[
                {
                    "name": d["name"],
                    "title": d["title"],
                    "dimensions": dims,
                    "resource_names": {period(r): r["name"] for r in d["resources"]},
                }
                for dims, d in zip(member_dims, details)
            ],
        )
        varies = [f for f in self._MAY_VARY if len({_blank_to_none(d.get(f)) for d in details}) > 1]
        for field in varies:
            data[field] = group.get(field) if field in self._GROUP_OVERRIDES else None
        data["varies"] = varies
        for entry, d in zip(data["members"], details):
            entry.update({field: d.get(field) for field in varies})
        return Response(data)


class DatasetCategoryView(generics.ListAPIView):
    """The dataset category menu: settings.DATASET_CATEGORIES, in order.

    Each category is {tag, display, tags}: a stable key, its display name, and
    the dataset tags that put a dataset in it (any one is enough). Categories
    with no dataset visible to the caller are left out.
    """

    def list(self, request, *args, **kwargs):
        tags_in_use = set()
        for tag_list in (
            _replica_datasets(request.user)
            .exclude(tags__isnull=True)
            .values_list("tags", flat=True)
        ):
            tags_in_use.update(t.lower() for t in tag_list)

        categories = []
        for display, tags in settings.DATASET_CATEGORIES.items():
            wanted = [t.lower() for t in tags]
            if tags_in_use.intersection(wanted):
                categories.append({"tag": slugify(display).replace("-", "_"), "display": display, "tags": wanted})
        return Response(categories)
