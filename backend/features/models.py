from django.contrib.gis.db import models
from django.contrib.postgres.fields import ArrayField
from django.contrib.postgres.indexes import GinIndex, OpClass
from django.db.models import CharField, Func
from django.db.models.functions import Lower
from django.db.models.signals import pre_delete
from django.dispatch import receiver


class FeatureCollection(models.Model):
    """Feature collections table for managing geospatial feature datasets."""

    id = models.AutoField(primary_key=True)
    active = models.BooleanField(default=False)
    public = models.BooleanField(default=False)
    name = models.CharField(max_length=200, unique=True)
    path = models.CharField(max_length=200, unique=True)
    file_extension = models.CharField(max_length=10, blank=True, null=True)
    file_mask = models.CharField(max_length=100, blank=True, null=True)
    title = models.CharField(max_length=200, blank=True, null=True)
    short_name = models.CharField(max_length=100, blank=True, null=True)
    description = models.CharField(max_length=1000, blank=True, null=True)
    details = models.CharField(max_length=1000, blank=True, null=True)
    tags = ArrayField(models.CharField(max_length=100), blank=True, null=True)
    citation = models.CharField(max_length=500, blank=True, null=True)
    source_name = models.CharField(max_length=100, blank=True, null=True)
    source_url = models.CharField(max_length=200, blank=True, null=True)
    # Same contract as Dataset.license/license_url -- see datasets.models.
    license = models.CharField(max_length=100, blank=True, null=True)
    license_url = models.URLField(blank=True, null=True)
    other = models.JSONField(blank=True, null=True)
    temporal_start = models.DateTimeField(blank=True, null=True)
    temporal_end = models.DateTimeField(blank=True, null=True)
    temporal_name = models.CharField(max_length=100, blank=True, null=True)
    temporal_type = models.CharField(max_length=100, blank=True, null=True)
    is_global = models.BooleanField(default=False)
    spatial_extent = models.GeometryField(blank=True, null=True)
    date_added = models.DateTimeField(auto_now_add=True)
    date_updated = models.DateTimeField(auto_now=True)
    ingest_src = models.CharField(max_length=200, blank=True, null=True)
    group_name = models.CharField(max_length=100, blank=True, null=True)
    group_title = models.CharField(max_length=100, blank=True, null=True)
    group_class = models.CharField(max_length=100, blank=True, null=True)
    group_level = models.IntegerField(blank=True, null=True)
    is_user_upload = models.BooleanField(default=False)
    upload_metadata = models.JSONField(blank=True, null=True)
    # How many features the collection holds, so a selection can be measured
    # against the request size limit without listing its features (GEO-222).
    # Set by whatever writes the collection's feat_map rows, through
    # refresh_feature_count; None only for a collection never counted.
    feature_count = models.IntegerField(blank=True, null=True)

    class Meta:
        db_table = "feature_collections"

    def __str__(self):
        return self.name

    def refresh_feature_count(self) -> int:
        """Count the collection's features and store the count.

        Saved with update() rather than save(), so it doesn't touch
        date_updated or any other field.
        """
        count = FeatMap.objects.filter(fc_id=self.pk).count()
        FeatureCollection.objects.filter(pk=self.pk).update(feature_count=count)
        self.feature_count = count
        return count

    @classmethod
    def search_active_public(cls, query=""):
        """Active, public feature collections optionally filtered by a name/title/description search.

        Shared by the internal autocomplete endpoint
        (features.views.FeatureCollectionAutocompleteView) and the public
        boundaries/autocomplete/ endpoint (public_api.views), so the
        active+public+search filter rule lives in exactly one place.
        """
        queryset = cls.objects.filter(active=True, public=True)
        if query:
            queryset = queryset.filter(
                models.Q(name__icontains=query)
                | models.Q(title__icontains=query)
                | models.Q(description__icontains=query)
            )
        return queryset.order_by("name")


class Feature(models.Model):
    """Features table for storing individual geospatial features."""

    id = models.AutoField(primary_key=True)
    shape = models.GeometryField(srid=4326)

    class Meta:
        db_table = "features"

    def __str__(self):
        return f"Feature {self.id}"


class NormalizedName(Func):
    """A name lower-cased and stripped of accents, for search.

    ``geoquery_unaccent`` is an IMMUTABLE wrapper around ``unaccent()``
    (migration 0010): ``unaccent()`` itself is only STABLE, so Postgres will
    not index it. Queries must use this exact expression for the planner to
    match them to ``idx_feat_map_name_trgm``.
    """

    function = "geoquery_unaccent"
    output_field = CharField()

    def __init__(self, expression, **extra):
        super().__init__(Lower(expression), **extra)


class FeatMap(models.Model):
    """Feature map table linking feature collections to individual features."""

    id = models.AutoField(primary_key=True)
    fc = models.ForeignKey(
        FeatureCollection, on_delete=models.CASCADE, db_column="fc_id"
    )
    geom = models.ForeignKey(Feature, on_delete=models.CASCADE, db_column="geom_id")
    name = models.CharField(max_length=200, blank=True, null=True)
    attr = models.JSONField(blank=True, null=True)
    parent = models.ForeignKey(
        "self", on_delete=models.CASCADE, blank=True, null=True, db_column="parent"
    )

    class Meta:
        db_table = "feat_map"
        constraints = [
            models.UniqueConstraint(
                fields=["fc", "geom"], name="feat_map_fc_geom_unique"
            )
        ]
        indexes = [
            # Serves place-name search (features.search). Trigram, so it
            # answers both substring (LIKE) and fuzzy (%>) matches.
            GinIndex(
                OpClass(NormalizedName("name"), name="gin_trgm_ops"),
                name="idx_feat_map_name_trgm",
            ),
        ]

    def __str__(self):
        return f"FeatMap {self.id}: {self.name or 'unnamed'}"


@receiver(pre_delete, sender=FeatureCollection)
def delete_features_on_fc_delete(sender, instance, **kwargs):
    """Delete Feature rows belonging to this collection before FeatMap CASCADE removes them."""
    geom_ids = list(FeatMap.objects.filter(fc=instance).values_list("geom_id", flat=True))
    Feature.objects.filter(id__in=geom_ids).delete()
