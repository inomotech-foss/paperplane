# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from django.apps import AppConfig


class DbConfig(AppConfig):
    name = "plane.db"

    def ready(self):
        from plane.db.signals import connect_live_access_signals
        from plane.utils.issue_lock import connect_issue_lock_signals

        connect_live_access_signals()
        connect_issue_lock_signals()
