# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("db", "0162_page_metadata"),
    ]

    operations = [
        migrations.AddField(
            model_name="page",
            name="description_generation",
            field=models.PositiveIntegerField(default=0),
        ),
    ]
