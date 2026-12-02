# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("db", "0161_data_upgrade_state"),
    ]

    operations = [
        migrations.AddField(
            model_name="page",
            name="metadata",
            field=models.JSONField(blank=True, default=dict),
        ),
        migrations.AddField(
            model_name="pageversion",
            name="metadata",
            field=models.JSONField(blank=True, default=dict),
        ),
        migrations.AlterField(
            model_name="pageapprovalevent",
            name="action",
            field=models.CharField(
                choices=[
                    ("submitted", "Submitted"),
                    ("approved", "Approved"),
                    ("rejected", "Rejected"),
                    ("review_date_set", "Review date set"),
                    ("baselined", "Baselined (migrated, not reviewed in Paperplane)"),
                    ("converted", "Converted (document status table moved into page metadata)"),
                ],
                max_length=30,
            ),
        ),
    ]
