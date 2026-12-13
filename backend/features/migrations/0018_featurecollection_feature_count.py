"""Store each collection's feature count (GEO-222).

The browser measures a selection against the request size limit by adding up
its collections' counts, rather than listing every feature id first. From
here on, whatever writes a collection's feat_map rows keeps the count
(FeatureCollection.refresh_feature_count); this fills it in for the
collections that already exist, in one pass over feat_map.

Only the new column is written, and the extract capture trigger on
feature_collections acts only on changes to active or is_user_upload, so
nothing is invalidated. Safe to run again.
"""

from django.db import migrations, models

BACKFILL_SQL = """
UPDATE feature_collections fc
SET feature_count = coalesce(counts.n, 0)
FROM feature_collections c
LEFT JOIN (SELECT fc_id, count(*) AS n FROM feat_map GROUP BY fc_id) counts
       ON counts.fc_id = c.id
WHERE fc.id = c.id
  AND fc.feature_count IS DISTINCT FROM coalesce(counts.n, 0)
"""


class Migration(migrations.Migration):
    dependencies = [
        ("features", "0017_geoboundaries_level_name_titles"),
    ]

    operations = [
        migrations.AddField(
            model_name="featurecollection",
            name="feature_count",
            field=models.IntegerField(blank=True, null=True),
        ),
        migrations.RunSQL(BACKFILL_SQL, reverse_sql=migrations.RunSQL.noop),
    ]
