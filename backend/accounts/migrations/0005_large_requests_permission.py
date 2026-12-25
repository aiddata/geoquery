from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0004_deleted_account"),
    ]

    operations = [
        migrations.AlterModelOptions(
            name="user",
            options={
                "permissions": [
                    ("beta_tester", "Can use features in beta"),
                    ("large_requests", "Can submit requests of any size"),
                ],
                "verbose_name": "user",
                "verbose_name_plural": "users",
            },
        ),
    ]
