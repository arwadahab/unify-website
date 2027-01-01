from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("planner", "0011_exam"),
    ]

    operations = [
        migrations.AddField(
            model_name="task",
            name="remind_before_minutes",
            field=models.PositiveSmallIntegerField(
                blank=True,
                choices=[
                    (None, "No reminder"),
                    (10, "10 minutes before"),
                    (15, "15 minutes before"),
                    (30, "30 minutes before"),
                    (60, "1 hour before"),
                    (120, "2 hours before"),
                    (1440, "1 day before"),
                ],
                null=True,
            ),
        ),
    ]
