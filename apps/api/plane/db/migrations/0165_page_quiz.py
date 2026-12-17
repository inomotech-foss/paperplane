# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

# Additive only: two new tables and one column with a default. No backfill.

import django.db.models.deletion
import uuid
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("db", "0164_page_description_generation"),
    ]

    operations = [
        migrations.AddField(
            model_name="pageapprovalevent",
            name="editorial",
            field=models.BooleanField(default=False),
        ),
        migrations.CreateModel(
            name="PageQuizKey",
            fields=[
                ("created_at", models.DateTimeField(auto_now_add=True, verbose_name="Created At")),
                ("updated_at", models.DateTimeField(auto_now=True, verbose_name="Last Modified At")),
                ("deleted_at", models.DateTimeField(blank=True, null=True, verbose_name="Deleted At")),
                (
                    "id",
                    models.UUIDField(
                        db_index=True,
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                        unique=True,
                    ),
                ),
                ("block_id", models.CharField(max_length=64)),
                ("revision", models.PositiveIntegerField()),
                ("answers", models.JSONField(blank=True, default=dict)),
                ("expected_users", models.JSONField(blank=True, default=list)),
                (
                    "created_by",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(class)s_created_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created By",
                    ),
                ),
                (
                    "page",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE, related_name="quiz_keys", to="db.page"
                    ),
                ),
                (
                    "project",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE, related_name="page_quiz_keys", to="db.project"
                    ),
                ),
                (
                    "updated_by",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(class)s_updated_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last Modified By",
                    ),
                ),
                (
                    "workspace",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE, related_name="page_quiz_keys", to="db.workspace"
                    ),
                ),
            ],
            options={
                "verbose_name": "Page Quiz Key",
                "verbose_name_plural": "Page Quiz Keys",
                "db_table": "page_quiz_keys",
                "ordering": ("-revision",),
            },
        ),
        migrations.CreateModel(
            name="PageQuizAttempt",
            fields=[
                ("created_at", models.DateTimeField(auto_now_add=True, verbose_name="Created At")),
                ("updated_at", models.DateTimeField(auto_now=True, verbose_name="Last Modified At")),
                ("deleted_at", models.DateTimeField(blank=True, null=True, verbose_name="Deleted At")),
                (
                    "id",
                    models.UUIDField(
                        db_index=True,
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                        unique=True,
                    ),
                ),
                ("block_id", models.CharField(max_length=64)),
                (
                    "kind",
                    models.CharField(choices=[("acknowledgement", "Acknowledgement"), ("quiz", "Quiz")], max_length=16),
                ),
                ("user_display", models.CharField(max_length=255)),
                ("in_force_kind", models.CharField(blank=True, default="", max_length=16)),
                ("revision", models.PositiveIntegerField(blank=True, null=True)),
                ("answers", models.JSONField(blank=True, default=dict)),
                ("wrong", models.JSONField(blank=True, default=list)),
                ("score", models.PositiveSmallIntegerField(blank=True, null=True)),
                ("total", models.PositiveSmallIntegerField(blank=True, null=True)),
                ("pass_mark", models.PositiveSmallIntegerField(blank=True, null=True)),
                ("passed", models.BooleanField()),
                (
                    "created_by",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(class)s_created_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Created By",
                    ),
                ),
                (
                    "page",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE, related_name="quiz_attempts", to="db.page"
                    ),
                ),
                (
                    "project",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE, related_name="page_quiz_attempts", to="db.project"
                    ),
                ),
                (
                    "updated_by",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(class)s_updated_by",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="Last Modified By",
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="page_quiz_attempts",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "version",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.RESTRICT, related_name="quiz_attempts", to="db.pageversion"
                    ),
                ),
                (
                    "workspace",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="page_quiz_attempts",
                        to="db.workspace",
                    ),
                ),
                (
                    "key",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.RESTRICT,
                        related_name="attempts",
                        to="db.pagequizkey",
                    ),
                ),
            ],
            options={
                "verbose_name": "Page Quiz Attempt",
                "verbose_name_plural": "Page Quiz Attempts",
                "db_table": "page_quiz_attempts",
                "ordering": ("-created_at",),
            },
        ),
        migrations.AddConstraint(
            model_name="pagequizkey",
            constraint=models.UniqueConstraint(
                fields=("page", "block_id", "revision"), name="page_quiz_key_unique_revision"
            ),
        ),
        migrations.AddIndex(
            model_name="pagequizattempt",
            index=models.Index(fields=["page", "block_id", "user", "-created_at"], name="page_quiz_attempt_user_idx"),
        ),
        migrations.AddIndex(
            model_name="pagequizattempt",
            index=models.Index(fields=["project", "-created_at"], name="page_quiz_attempt_project_idx"),
        ),
    ]
