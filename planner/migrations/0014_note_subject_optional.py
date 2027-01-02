import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("planner", "0013_semesterconfig"),
    ]

    operations = [
        migrations.AlterField(
            model_name="note",
            name="subject",
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.CASCADE,
                related_name="notes", to="planner.subject",
            ),
        ),
    ]
