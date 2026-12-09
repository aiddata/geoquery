from django.db import migrations, models


class Migration(migrations.Migration):
    """A second cursor per pair over first-pass features only (GEO-199).

    Existing pairs start it at 0; its effective value is
    GREATEST(first_pass_cursor_fm_id, cursor_fm_id), so a pair that has
    already walked its full cursor has nothing left to do in the first pass.
    """

    dependencies = [
        ("analytics", "0036_request_uploads"),
    ]

    operations = [
        migrations.AddField(
            model_name="extracttaskbuildprogress",
            name="first_pass_cursor_fm_id",
            field=models.IntegerField(db_default=0, default=0),
        ),
    ]
