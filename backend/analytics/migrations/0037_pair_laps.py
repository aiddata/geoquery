from django.db import migrations, models


class Migration(migrations.Migration):
    """Pairs walk first-pass features, then everything (GEO-199).

    New pairs start on lap 1. An existing pair whose cursor has already
    reached the end walked everything in one go, which is what lap 2
    promises, so it starts there; any other keeps its cursor on lap 1, where
    the cursor promises less than it did (first-pass features only), never
    more.
    """

    dependencies = [
        ("analytics", "0036_request_uploads"),
    ]

    operations = [
        migrations.AddField(
            model_name="extracttaskbuildprogress",
            name="lap",
            field=models.SmallIntegerField(db_default=1, default=1),
        ),
        migrations.RunSQL(
            "UPDATE extract_task_build_progress SET lap = 2 "
            "WHERE cursor_fm_id >= extract_eligible_max_fm_id()",
            migrations.RunSQL.noop,
        ),
    ]
