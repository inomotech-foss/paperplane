# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from datetime import date

import pytest
from rest_framework.exceptions import ValidationError

from plane.importers.confluence.document_status import LegacyApproval
from plane.utils import page_metadata

pytestmark = pytest.mark.unit

ID = "3f0c1e9a-1111-4222-8333-944455556666"


@pytest.mark.parametrize(
    ("text", "level"),
    [
        ("Internal", "internal"),
        ("intern", "internal"),
        ("  Vertraulich ", "confidential"),
        ("Strictly\xa0confidential", "strictly_confidential"),
        ("Öffentlich", "public"),
        ("Restricted", None),
        ("", None),
    ],
)
def test_classification_from_text(text, level):
    assert page_metadata.classification_from_text(text) == level


def test_owners_are_normalised():
    assert page_metadata.normalise_owner({"kind": "page", "id": ID.upper()}) == {"kind": "page", "id": ID}
    assert page_metadata.normalise_owner({"kind": "text", "text": "  Security   officer "}) == {
        "kind": "text",
        "text": "Security officer",
    }
    assert page_metadata.normalise_owner({"kind": "member", "id": "nope"}) is None
    assert page_metadata.normalise_owner({"kind": "role", "text": "x"}) is None
    assert page_metadata.normalise_owner("CISO") is None


def test_empty_and_missing_metadata_are_equal():
    assert page_metadata.metadata_equal({}, {"owner": None, "classification": None})
    assert page_metadata.metadata_equal(None, {})


def test_legacy_is_not_content():
    assert page_metadata.metadata_equal({"classification": "internal"}, {"classification": "internal", "legacy": {}})
    assert not page_metadata.metadata_equal({"classification": "internal"}, {"classification": "public"})


def test_an_update_keeps_what_it_does_not_name():
    current = {"owner": {"kind": "text", "text": "CISO"}, "classification": "public", "legacy": {"status": "AUTO"}}

    result = page_metadata.validate_update({"classification": "internal"}, current)

    assert result == {
        "owner": {"kind": "text", "text": "CISO"},
        "classification": "internal",
        "legacy": {"status": "AUTO"},
    }


def test_an_update_refuses_bad_values():
    with pytest.raises(ValidationError):
        page_metadata.validate_update({"owner": {"kind": "member"}}, {})
    with pytest.raises(ValidationError):
        page_metadata.validate_update({"classification": "top secret"}, {})


def test_legacy_round_trip():
    legacy = LegacyApproval(
        status="approved", approved_by="Roger", approved_at=date(2025, 11, 3), approved_at_raw="03.11.2025"
    )

    assert page_metadata.legacy_of({"legacy": page_metadata.legacy_dict(legacy)}) == legacy
    assert page_metadata.legacy_of({}) is None
    assert page_metadata.legacy_of({"legacy": {"status": "", "approved_by": ""}}) is None
