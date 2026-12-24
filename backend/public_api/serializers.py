from catalog.access import filter_processing_options
from datasets.measures import measure_label, split_measure
from datasets.models import Dataset, DatasetResource
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema_field
from features.models import FeatMap, FeatureCollection
from rest_framework import serializers


class PublicDatasetSerializer(serializers.ModelSerializer):
    bbox = serializers.SerializerMethodField()

    def get_bbox(self, obj):
        if obj.spatial_extent is None:
            return None
        xmin, ymin, xmax, ymax = obj.spatial_extent.extent
        return [xmin, ymin, xmax, ymax]

    class Meta:
        model = Dataset
        fields = [
            "name",
            "title",
            "description",
            "type",
            "tags",
            "source_name",
            "source_url",
            "license",
            "license_url",
            "citation",
            "temporal_name",
            "temporal_type",
            "temporal_start",
            "temporal_end",
            "date_updated",
            "bbox",
        ]


class PublicDatasetCategorySerializer(serializers.Serializer):
    tag = serializers.CharField()
    display = serializers.CharField()


class PublicDatasetCoverageRequestSerializer(serializers.Serializer):
    """Documentation-only: describes the request body for @extend_schema.

    Not used for runtime validation — PublicDatasetCoverageView does its own
    manual isinstance check. featureIds is optional here to match that
    view's real behavior: a missing/empty list returns all active, public
    datasets rather than a 400.
    """

    featureIds = serializers.ListField(
        child=serializers.IntegerField(), required=False, default=list
    )


class PublicBoundarySerializer(serializers.ModelSerializer):
    bbox = serializers.SerializerMethodField()
    tags = serializers.SerializerMethodField()

    def get_bbox(self, obj):
        if obj.spatial_extent is None:
            return None
        xmin, ymin, xmax, ymax = obj.spatial_extent.extent
        return [xmin, ymin, xmax, ymax]

    def get_tags(self, obj):
        # Normalize null to [] to match features.views.FeatureCollectionAutocompleteView.
        return obj.tags or []

    class Meta:
        model = FeatureCollection
        fields = [
            "name",
            "title",
            "short_name",
            "description",
            "bbox",
            "group_name",
            "group_title",
            "group_class",
            "group_level",
            "source_name",
            "source_url",
            "license",
            "license_url",
            "citation",
            "tags",
        ]


class PublicBoundaryDetailSerializer(PublicBoundarySerializer):
    """Same shape as PublicBoundarySerializer plus the boundary's member Feature IDs.

    feature_ids resolves via FeatMap against `obj` — the model instance
    RetrieveAPIView.get_object() already resolved from an active+public
    filtered queryset, so no need to repeat those filters here (see
    PublicBoundaryDetailView.get_queryset()).
    """

    feature_ids = serializers.SerializerMethodField()

    def get_feature_ids(self, obj):
        # No .distinct() needed: FeatMap has a DB-level UniqueConstraint on
        # (fc, geom), so filtering to a single fc already guarantees unique
        # geom_id values. Read from a standby: tens of thousands of rows for
        # an ADM2 set, and membership changes only on ingest.
        return list(
            FeatMap.objects.using("replica")
            .filter(fc=obj)
            .values_list("geom_id", flat=True)
        )

    class Meta(PublicBoundarySerializer.Meta):
        fields = PublicBoundarySerializer.Meta.fields + ["feature_ids"]


class PublicBoundaryPresetSerializer(serializers.Serializer):
    name = serializers.CharField()
    description = serializers.CharField(allow_null=True, required=False)
    source_name = serializers.CharField(allow_null=True, required=False)
    group_class = serializers.CharField(allow_null=True, required=False)
    group_level = serializers.IntegerField(allow_null=True, required=False)
    tags = serializers.ListField(child=serializers.CharField(), required=False)
    any_tags = serializers.ListField(child=serializers.CharField(), required=False)
    exclude_tags = serializers.ListField(child=serializers.CharField(), required=False)
    # Other names the boundary search matches
    aliases = serializers.ListField(child=serializers.CharField(), required=False)
    # List presets: exact boundary set names; null for rule presets
    members = serializers.ListField(child=serializers.CharField(), allow_null=True, required=False)
    sort_order = serializers.IntegerField(required=False)


# ── Stats (GEO-98) ───────────────────────────────────────────────────────────
# A stable public shape over the 30-minute snapshot the /stats page reads
# (stats.builder). The snapshot's own layout can change with the page; these
# don't, so sites showing GeoQuery's figures keep working.


class PublicStatsRequestsSerializer(serializers.Serializer):
    total = serializers.IntegerField(help_text="Requests submitted to the current GeoQuery, in any state.")
    completed = serializers.IntegerField()
    pending = serializers.IntegerField(help_text="Submitted and waiting to start.")
    materializing = serializers.IntegerField(
        help_text="Submitted, and the request's extracts are still being set up."
    )
    processing = serializers.IntegerField()
    error = serializers.IntegerField()
    other = serializers.IntegerField(
        help_text="In any other state, such as a custom boundary still being ingested. "
        "With the counts above, adds up to total."
    )
    earlier_versions = serializers.IntegerField(
        allow_null=True,
        help_text="Requests made with earlier versions of GeoQuery. Not included in the counts above.",
    )


class PublicStatsExtractsSerializer(serializers.Serializer):
    total = serializers.IntegerField(help_text="Results extracted or queued: one dataset over one boundary.")
    completed = serializers.IntegerField()
    pending = serializers.IntegerField()
    claimed = serializers.IntegerField(help_text="Picked up by a worker, not yet started.")
    processing = serializers.IntegerField()
    error = serializers.IntegerField()


class PublicStatsCatalogSerializer(serializers.Serializer):
    datasets = serializers.IntegerField(allow_null=True, help_text="Public datasets available.")
    boundary_sets = serializers.IntegerField(allow_null=True, help_text="Public boundary sets available.")
    boundary_features = serializers.IntegerField(
        allow_null=True,
        help_text="Features (areas) across those boundary sets; one in two sets counts twice.",
    )


class PublicStatsPeopleSerializer(serializers.Serializer):
    users = serializers.IntegerField(
        allow_null=True, help_text="Distinct requesters by email, across all versions of GeoQuery."
    )
    organizations = serializers.IntegerField(
        allow_null=True,
        help_text="Distinct email domains among them; a provider such as gmail.com counts once.",
    )


class PublicStatsTurnaroundSerializer(serializers.Serializer):
    days = serializers.IntegerField(help_text="Measured over requests completed in this many recent days.")
    count = serializers.IntegerField(help_text="Requests measured.")
    median_seconds = serializers.FloatField(allow_null=True, help_text="Median time from submission to completion.")
    p90_seconds = serializers.FloatField(allow_null=True, help_text="90th percentile time from submission to completion.")


class PublicStatsTopDatasetSerializer(serializers.Serializer):
    name = serializers.CharField(help_text="As in /datasets/{name}/.")
    title = serializers.CharField()
    requests = serializers.IntegerField()


class PublicStatsTopBoundarySetSerializer(serializers.Serializer):
    name = serializers.CharField(allow_null=True, help_text="As in /boundaries/{name}/.")
    title = serializers.CharField()
    requests = serializers.IntegerField()


class PublicStatsSerializer(serializers.Serializer):
    generated_at = serializers.DateTimeField(
        allow_null=True, help_text="When these figures were computed. They're refreshed every 30 minutes."
    )
    requests = PublicStatsRequestsSerializer()
    extracts = PublicStatsExtractsSerializer()
    catalog = PublicStatsCatalogSerializer()
    people = PublicStatsPeopleSerializer()
    turnaround = PublicStatsTurnaroundSerializer(allow_null=True)
    top_datasets = PublicStatsTopDatasetSerializer(
        many=True, help_text="Public datasets in the most requests (current GeoQuery), most first."
    )
    top_boundary_sets = PublicStatsTopBoundarySetSerializer(
        many=True, help_text="Public boundary sets in the most requests (current GeoQuery), most first."
    )
    cutover = serializers.DateField(
        allow_null=True, help_text="Day of the current GeoQuery's first request; earlier versions before it."
    )


class PublicStatsPointSerializer(serializers.Serializer):
    date = serializers.CharField(help_text="YYYY-MM-DD, YYYY-MM or YYYY, by period.")
    count = serializers.IntegerField()


class PublicStatsTimeseriesSerializer(serializers.Serializer):
    generated_at = serializers.DateTimeField(allow_null=True)
    period = serializers.ChoiceField(choices=["day", "month", "year"])
    cutover = serializers.DateField(allow_null=True)
    requests_submitted = PublicStatsPointSerializer(many=True)
    requests_completed = PublicStatsPointSerializer(many=True)
    earlier_versions_submitted = PublicStatsPointSerializer(
        many=True, help_text="Requests made with earlier versions of GeoQuery, by submission date."
    )
    earlier_versions_completed = PublicStatsPointSerializer(many=True)
    extracts_completed = PublicStatsPointSerializer(many=True)


class PublicStatsStatusSerializer(serializers.Serializer):
    state = serializers.ChoiceField(
        choices=["healthy", "backlogged", "delayed"],
        help_text=(
            "backlogged: the oldest unfinished request has waited longer than backlog_after_seconds. "
            "delayed: the 30-minute figures have stopped refreshing. If this endpoint can't be reached, "
            "treat GeoQuery as offline."
        ),
    )
    unfinished_requests = serializers.IntegerField(help_text="Requests submitted and not yet finished.")
    oldest_wait_seconds = serializers.IntegerField(help_text="How long the oldest unfinished request has waited.")
    backlog_after_seconds = serializers.IntegerField()
    snapshot_age_seconds = serializers.IntegerField(allow_null=True, help_text="Age of the 30-minute figures.")
    checked_at = serializers.DateTimeField()


# ── Datasets in detail ───────────────────────────────────────────────────────


class PublicExtractTypeSerializer(serializers.Serializer):
    name = serializers.CharField(help_text="What data/ and requests/ take as an extract type.")
    label = serializers.CharField(help_text='What it measures, such as "Average light intensity".')
    description = serializers.CharField(allow_blank=True)


class PublicDatasetDetailSerializer(PublicDatasetSerializer):
    """A dataset plus what you need to know to extract from it."""

    extract_types = serializers.SerializerMethodField()
    resource_count = serializers.SerializerMethodField()
    filters = serializers.SerializerMethodField(
        help_text="Options a request may set for datasets of events or features, or null."
    )

    @extend_schema_field(PublicExtractTypeSerializer(many=True))
    def get_extract_types(self, obj):
        options = filter_processing_options(self.context["request"].user, obj.processing_options.all())
        return [
            {
                "name": po.short_name,
                "label": measure_label(po.short_name, po.description),
                "description": split_measure(po.description)[1],
            }
            for po in sorted(options, key=lambda po: po.short_name)
        ]

    def get_resource_count(self, obj) -> int:
        return obj.resources.count()

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_filters(self, obj):
        other = obj.other if isinstance(obj.other, dict) else {}
        return other.get("filters")

    class Meta(PublicDatasetSerializer.Meta):
        fields = PublicDatasetSerializer.Meta.fields + [
            "variable_description",
            "details",
            "extract_types",
            "resource_count",
            "filters",
        ]


class PublicResourceSerializer(serializers.ModelSerializer):
    year = serializers.SerializerMethodField()

    def get_year(self, obj) -> int | None:
        return obj.temporal.year if obj.temporal else None

    class Meta:
        model = DatasetResource
        fields = ["name", "label", "temporal", "year"]


# ── Values ───────────────────────────────────────────────────────────────────


class CommaListField(serializers.ListField):
    """A list in a query string: `a,b`, a repeated key, or both."""

    def get_value(self, dictionary):
        if not hasattr(dictionary, "getlist"):
            return super().get_value(dictionary)
        values = [v.strip() for raw in dictionary.getlist(self.field_name) for v in raw.split(",")]
        return [v for v in values if v] or serializers.empty


def _names(help_text):
    return CommaListField(
        child=serializers.CharField(), required=False, default=list, max_length=500, help_text=help_text
    )


class DataQuerySerializer(serializers.Serializer):
    boundaries = _names("Boundary set names, comma-separated.")
    dataset = serializers.CharField(required=False, help_text="Dataset name.")
    extract_type = serializers.CharField(required=False, help_text="Default: all of them.")
    years = CommaListField(child=serializers.IntegerField(), required=False, default=list)
    resources = _names("Particular files of the dataset, by name; see datasets/{name}/resources/.")
    request_id = serializers.UUIDField(
        required=False, help_text="Read a finished request instead of boundaries and a dataset."
    )
    formula = serializers.CharField(required=False, help_text="Adds a column computed from others.")
    shape = serializers.ChoiceField(
        ["wide", "long"], default="wide",
        help_text="wide: a column per year and measure. long: a row per value, with its year.",
    )
    output = serializers.ChoiceField(["json", "csv", "geojson"], default="json")


class PageQuerySerializer(serializers.Serializer):
    limit = serializers.IntegerField(min_value=1, required=False)
    offset = serializers.IntegerField(min_value=0, default=0)


class AvailableQuerySerializer(serializers.Serializer):
    boundaries = CommaListField(child=serializers.CharField(), max_length=500)


class CitationsQuerySerializer(serializers.Serializer):
    datasets = _names("Dataset names.")
    boundaries = _names("Boundary set names.")
    request_id = serializers.UUIDField(required=False)
    style = serializers.ChoiceField(["apa", "plain"], default="apa")


class AvailableExtractTypeSerializer(serializers.Serializer):
    name = serializers.CharField()
    label = serializers.CharField()


class AvailableDatasetSerializer(serializers.Serializer):
    name = serializers.CharField()
    title = serializers.CharField()
    extract_types = AvailableExtractTypeSerializer(many=True)
    resource_count = serializers.IntegerField()
    coverage_fraction = serializers.FloatField(
        help_text="Share of the features with a finished extract for at least one resource."
    )


class AvailableSerializer(serializers.Serializer):
    boundaries = serializers.ListField(child=serializers.CharField())
    feature_count = serializers.IntegerField()
    datasets = AvailableDatasetSerializer(many=True)


class CitationsSerializer(serializers.Serializer):
    references = serializers.CharField(help_text="The reference list, ready to paste.")
    attribution = serializers.DictField()
    missing_citation = serializers.ListField(child=serializers.CharField())
    missing_license = serializers.ListField(child=serializers.CharField())


# ── Account and requests ─────────────────────────────────────────────────────


class MeSerializer(serializers.Serializer):
    username = serializers.CharField()
    name = serializers.CharField(allow_blank=True)
    email = serializers.EmailField(allow_blank=True)
    scopes = serializers.ListField(child=serializers.CharField())


class RequestDatasetSerializer(serializers.Serializer):
    name = serializers.CharField()
    extract_types = serializers.ListField(
        child=serializers.CharField(), required=False, default=list, help_text="Default: all."
    )
    years = serializers.ListField(
        child=serializers.IntegerField(), required=False, default=list, help_text="Default: all."
    )
    resources = serializers.ListField(
        child=serializers.CharField(), required=False, default=list, help_text="Default: all."
    )
    options = serializers.DictField(
        required=False, default=dict, help_text="Filters, for datasets that have them."
    )
    column_name = serializers.CharField(
        required=False, default="", help_text="Output column prefix when options are given."
    )


class RequestSelectionSerializer(serializers.Serializer):
    boundaries = serializers.ListField(child=serializers.CharField(), allow_empty=False, max_length=1000)
    datasets = RequestDatasetSerializer(many=True, allow_empty=False)
    feature_ids = serializers.ListField(
        child=serializers.IntegerField(), required=False, default=list,
        help_text="Only these features of the boundaries.",
    )


class RequestSubmitSerializer(RequestSelectionSerializer):
    name = serializers.CharField(max_length=100)


class PreviewDatasetSerializer(serializers.Serializer):
    name = serializers.CharField()
    title = serializers.CharField()
    extract_types = serializers.ListField(child=serializers.CharField())
    resource_count = serializers.IntegerField()
    task_count = serializers.IntegerField()


class RequestPreviewSerializer(serializers.Serializer):
    boundaries = serializers.ListField(child=serializers.CharField())
    feature_count = serializers.IntegerField()
    task_count = serializers.IntegerField(help_text="Extractions the request needs.")
    tasks_done = serializers.IntegerField(help_text="Of those, how many are already finished.")
    datasets = PreviewDatasetSerializer(many=True)
    warnings = serializers.ListField(
        child=serializers.CharField(), help_text="Anything that can't be extracted. Submitting refuses it."
    )
    max_tasks = serializers.IntegerField()
    can_submit = serializers.BooleanField()


class RequestSummarySerializer(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField(allow_null=True)
    status = serializers.CharField(
        help_text="materializing, queued, processing, preparing, completed or error."
    )
    finished = serializers.BooleanField(help_text="Completed or failed: no longer worth polling.")
    submitted = serializers.DateTimeField(allow_null=True)
    completed = serializers.DateTimeField(allow_null=True)
    download_url = serializers.URLField(allow_null=True, help_text="The results zip, once completed.")
    documentation_url = serializers.URLField(allow_null=True)
    features_url = serializers.URLField(allow_null=True, help_text="The boundaries as a GeoPackage.")
    page_url = serializers.URLField()


class RequestStatusSerializer(RequestSummarySerializer):
    tasks_done = serializers.IntegerField()
    task_count = serializers.IntegerField()


class RequestListSerializer(serializers.Serializer):
    total = serializers.IntegerField()
    requests = RequestSummarySerializer(many=True)
