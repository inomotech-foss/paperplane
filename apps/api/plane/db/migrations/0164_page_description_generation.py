# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("db", "0163_page_managed_by_frozen_at"),
    ]

    operations = [
        migrations.AddField(
            model_name="page",
            name="description_generation",
            field=models.PositiveIntegerField(default=0),
        ),
    ]
