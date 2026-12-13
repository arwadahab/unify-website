# Generated for the Lecture class type field.

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("planner", "0009_userprofile"),
    ]

    operations = [
        migrations.AddField(
            model_name="lecture",
            name="kind",
            field=models.CharField(
                choices=[("lecture", "Lecture"), ("section", "Section"), ("lab", "Lab")],
                default="lecture",
                max_length=10,
            ),
        ),
    ]
