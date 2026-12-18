# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Additive only: a new choice for the property type and one nullable column. No backfill.

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("db", "0165_page_quiz"),
    ]

    operations = [
        migrations.AlterField(
            model_name="issueproperty",
            name="property_type",
            field=models.CharField(
                choices=[
                    ("TEXT", "Text"),
                    ("DECIMAL", "Decimal"),
                    ("OPTION", "Option"),
                    ("DATETIME", "Datetime"),
                    ("BOOLEAN", "Boolean"),
                    ("RELATION", "Relation"),
                    ("TABLE", "Table"),
                ],
                default="TEXT",
                max_length=30,
            ),
        ),
        migrations.AddField(
            model_name="issuepropertyvalue",
            name="value_json",
            field=models.JSONField(blank=True, null=True),
        ),
    ]
