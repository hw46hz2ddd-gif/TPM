from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("workorders", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="workorder",
            name="state_version",
            field=models.PositiveBigIntegerField(default=0),
        ),
    ]
