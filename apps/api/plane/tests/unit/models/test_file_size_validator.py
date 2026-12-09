# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from types import SimpleNamespace

import pytest
from django.core.exceptions import ValidationError

from plane.db.models.asset import file_size as asset_file_size
from plane.db.models.issue import file_size as attachment_file_size


@pytest.mark.unit
@pytest.mark.parametrize("validator", [asset_file_size, attachment_file_size])
class TestFileSizeValidator:
    def test_message_uses_configured_limit(self, validator, settings):
        settings.FILE_SIZE_LIMIT = 10 * 1024 * 1024
        with pytest.raises(ValidationError, match="should not exceed 10 MB"):
            validator(SimpleNamespace(size=settings.FILE_SIZE_LIMIT + 1))

    def test_accepts_file_at_limit(self, validator, settings):
        settings.FILE_SIZE_LIMIT = 7 * 1024 * 1024
        validator(SimpleNamespace(size=settings.FILE_SIZE_LIMIT))
