# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Document control fields of a page: who owns it and how it is classified.

Stored in Page.metadata (and copied into every PageVersion.metadata):

    {
        "owner": {"kind": "member", "id": "<user id>"}
               | {"kind": "page", "id": "<page id>"}      # e.g. a role page
               | {"kind": "text", "text": "Security officer"}
               | null,
        "classification": "public" | "internal" | "confidential" | "strictly_confidential" | null,
        "legacy": {...},   # read-only, see below
    }

Owner and classification are part of the page's content: a version records
them, and changing either shows as an unapproved change, exactly like an edit
of the body (ISO 27001 / 9001 7.5.3, classification is controlled content).

The status, approval date, approver and next review are never stored here:
they come from the page's approval record (plane.utils.page_approval).

"legacy" is written only by the conversion of Confluence "Document status"
tables, for pages that were not baselined yet: the approval the table recorded,
as written, so a later baseline still carries it over. Nobody can set it
through the API and it is not compared as content.
"""

import uuid
from datetime import date

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

OWNER = "owner"
CLASSIFICATION = "classification"
LEGACY = "legacy"

OWNER_MEMBER = "member"
OWNER_PAGE = "page"
OWNER_TEXT = "text"
OWNER_KINDS = (OWNER_MEMBER, OWNER_PAGE, OWNER_TEXT)
OWNER_KIND_CHOICES = ((OWNER_MEMBER, "Member"), (OWNER_PAGE, "Page"), (OWNER_TEXT, "Text"))

PUBLIC = "public"
INTERNAL = "internal"
CONFIDENTIAL = "confidential"
STRICTLY_CONFIDENTIAL = "strictly_confidential"
CLASSIFICATION_CHOICES = (
    (PUBLIC, "Public"),
    (INTERNAL, "Internal"),
    (CONFIDENTIAL, "Confidential"),
    (STRICTLY_CONFIDENTIAL, "Strictly confidential"),
)
CLASSIFICATION_LABELS = dict(CLASSIFICATION_CHOICES)

MAX_OWNER_TEXT = 255

# How the levels are written in pages, English and German, lower case.
CLASSIFICATION_WORDS = {
    "public": PUBLIC,
    "öffentlich": PUBLIC,
    "oeffentlich": PUBLIC,
    "internal": INTERNAL,
    "intern": INTERNAL,
    "internal use only": INTERNAL,
    "confidential": CONFIDENTIAL,
    "vertraulich": CONFIDENTIAL,
    "strictly confidential": STRICTLY_CONFIDENTIAL,
    "streng vertraulich": STRICTLY_CONFIDENTIAL,
    "secret": STRICTLY_CONFIDENTIAL,
    "geheim": STRICTLY_CONFIDENTIAL,
}


def classification_from_text(text):
    """The classification a cell or page title names, or None."""
    if not text:
        return None
    words = " ".join(text.replace("\xa0", " ").split()).strip().strip(".:").lower()
    return CLASSIFICATION_WORDS.get(words)


def _uuid(value):
    try:
        return str(uuid.UUID(str(value)))
    except (TypeError, ValueError, AttributeError):
        return None


def normalise_owner(owner):
    """The owner in its stored form, or None. Never raises."""
    if not isinstance(owner, dict):
        return None
    kind = owner.get("kind")
    if kind in (OWNER_MEMBER, OWNER_PAGE):
        owner_id = _uuid(owner.get("id"))
        return {"kind": kind, "id": owner_id} if owner_id else None
    if kind == OWNER_TEXT:
        text = " ".join(str(owner.get("text") or "").split())[:MAX_OWNER_TEXT]
        return {"kind": OWNER_TEXT, "text": text} if text else None
    return None


def normalise_classification(value):
    return value if value in CLASSIFICATION_LABELS else None


def content_of(metadata):
    """The part of the metadata that is content: owner and classification, normalised."""
    metadata = metadata if isinstance(metadata, dict) else {}
    return {
        OWNER: normalise_owner(metadata.get(OWNER)),
        CLASSIFICATION: normalise_classification(metadata.get(CLASSIFICATION)),
    }


def metadata_equal(a, b):
    """Whether two metadata dicts say the same owner and classification."""
    return content_of(a) == content_of(b)


def is_empty(metadata):
    content = content_of(metadata)
    return content[OWNER] is None and content[CLASSIFICATION] is None


def with_content(metadata, owner, classification):
    """metadata with owner and classification replaced; other keys (legacy) kept."""
    result = dict(metadata) if isinstance(metadata, dict) else {}
    result[OWNER] = normalise_owner(owner)
    result[CLASSIFICATION] = normalise_classification(classification)
    return result


def legacy_of(metadata):
    """The legacy approval stored by the conversion, as a LegacyApproval, or None."""
    from plane.importers.confluence.document_status import LegacyApproval

    legacy = (metadata or {}).get(LEGACY) if isinstance(metadata, dict) else None
    if not isinstance(legacy, dict):
        return None
    approved_at = None
    if legacy.get("approved_at"):
        try:
            approved_at = date.fromisoformat(str(legacy["approved_at"]))
        except ValueError:
            approved_at = None
    result = LegacyApproval(
        status=str(legacy.get("status") or ""),
        approved_by=str(legacy.get("approved_by") or ""),
        approved_at=approved_at,
        approved_at_raw=str(legacy.get("approved_at_raw") or ""),
    )
    return None if result.is_empty else result


def legacy_dict(legacy):
    """A LegacyApproval as stored in metadata["legacy"]."""
    return {
        "status": legacy.status,
        "approved_by": legacy.approved_by,
        "approved_at": legacy.approved_at.isoformat() if legacy.approved_at else None,
        "approved_at_raw": legacy.approved_at_raw,
    }


def _owner_from_document_status(status, workspace_id):
    """The table's owner, if the member or page it names exists in the workspace; else its text."""
    from plane.db.models import Page, WorkspaceMember

    owner = normalise_owner(status.owner)
    if owner is None:
        return None
    exists = True
    if owner["kind"] == OWNER_MEMBER:
        exists = WorkspaceMember.objects.filter(workspace_id=workspace_id, member_id=owner["id"]).exists()
    elif owner["kind"] == OWNER_PAGE:
        exists = Page.objects.filter(workspace_id=workspace_id, pk=owner["id"]).exists()
    if exists:
        return owner
    return normalise_owner({"kind": OWNER_TEXT, "text": status.owner_text})


def from_document_status(current, status, workspace_id, *, keep_legacy):
    """`current` metadata filled in from a DocumentStatus (see extract_document_status).

    Values already set win over the table. With keep_legacy, the approval the
    table recorded goes into metadata["legacy"], for a page not baselined yet.
    """
    content = content_of(current)
    owner = content[OWNER] or _owner_from_document_status(status, workspace_id)
    classification = content[CLASSIFICATION] or status.classification
    result = with_content(current, owner, classification)
    if keep_legacy and status.legacy is not None and LEGACY not in result:
        result[LEGACY] = legacy_dict(status.legacy)
    return result


# --- API ---------------------------------------------------------------------


class PageOwnerSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=OWNER_KIND_CHOICES)
    id = serializers.UUIDField(required=False, allow_null=True, help_text="User id (member) or page id (page)")
    text = serializers.CharField(
        required=False, allow_blank=True, max_length=MAX_OWNER_TEXT, help_text="The owner in words (text)"
    )

    def validate(self, attrs):
        kind = attrs["kind"]
        if kind in (OWNER_MEMBER, OWNER_PAGE) and not attrs.get("id"):
            raise serializers.ValidationError({"id": f"An owner of kind {kind} needs an id"})
        if kind == OWNER_TEXT and not (attrs.get("text") or "").strip():
            raise serializers.ValidationError({"text": "An owner of kind text needs a text"})
        return attrs


class PageMetadataUpdateSerializer(serializers.Serializer):
    """Owner and classification; a field left out keeps its value, null clears it."""

    owner = PageOwnerSerializer(required=False, allow_null=True)
    classification = serializers.ChoiceField(choices=CLASSIFICATION_CHOICES, required=False, allow_null=True)


class PageOwnerDisplaySerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=OWNER_KIND_CHOICES)
    id = serializers.UUIDField(allow_null=True)
    text = serializers.CharField(allow_blank=True)
    name = serializers.CharField(help_text="The owner in words: member display name, page name or the text")
    is_resolved = serializers.BooleanField(help_text="False when the member or page no longer exists or is hidden")


class PageClassificationDisplaySerializer(serializers.Serializer):
    code = serializers.ChoiceField(choices=CLASSIFICATION_CHOICES)
    label = serializers.CharField()


class PageStoredOwnerSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=OWNER_KIND_CHOICES)
    id = serializers.UUIDField(required=False, help_text="member and page owners")
    text = serializers.CharField(required=False, help_text="text owners")


class PageLegacyStatusSerializer(serializers.Serializer):
    status = serializers.CharField(allow_blank=True)
    approved_by = serializers.CharField(allow_blank=True)
    approved_at = serializers.DateField(allow_null=True)
    approved_at_raw = serializers.CharField(allow_blank=True)


class PageStoredMetadataSerializer(serializers.Serializer):
    """Page.metadata / PageVersion.metadata as stored. Every key is optional."""

    owner = PageStoredOwnerSerializer(required=False, allow_null=True)
    classification = serializers.ChoiceField(choices=CLASSIFICATION_CHOICES, required=False, allow_null=True)
    legacy = PageLegacyStatusSerializer(
        required=False,
        help_text="Document status a Confluence page recorded before it was baselined, as written. Read-only",
    )


class PageMetadataSerializer(serializers.Serializer):
    """A page's owner and classification, resolved for display."""

    owner = PageOwnerDisplaySerializer(allow_null=True)
    classification = PageClassificationDisplaySerializer(allow_null=True)


def representation(metadata):
    """Stored metadata as the API returns it: owner and classification always present, legacy when stored."""
    result = content_of(metadata)
    legacy = metadata.get(LEGACY) if isinstance(metadata, dict) else None
    if isinstance(legacy, dict):
        result[LEGACY] = legacy
    return result


class PageMetadataField(serializers.JSONField):
    """A read-only metadata column, normalised by representation()."""

    def __init__(self, **kwargs):
        kwargs.setdefault("read_only", True)
        super().__init__(**kwargs)

    def to_representation(self, value):
        return representation(value)


PageMetadataField = extend_schema_field(PageStoredMetadataSerializer)(PageMetadataField)


def validate_update(data, current):
    """The new metadata after applying an update payload to `current`. Raises ValidationError."""
    serializer = PageMetadataUpdateSerializer(data=data)
    serializer.is_valid(raise_exception=True)
    values = serializer.validated_data
    content = content_of(current)
    owner = content[OWNER]
    classification = content[CLASSIFICATION]
    if OWNER in values:
        owner = values[OWNER]
        if owner is not None:
            owner = {key: (str(value) if key == "id" and value else value) for key, value in owner.items()}
    if CLASSIFICATION in values:
        classification = values[CLASSIFICATION]
    return with_content(current, owner, classification)


def display(metadata, *, workspace_id, user=None):
    """Owner and classification resolved to names, as PageMetadataSerializer describes."""
    from django.db.models import Q

    from plane.db.models import Page, WorkspaceMember

    content = content_of(metadata)
    owner = content[OWNER]
    owner_display = None
    if owner is not None:
        kind = owner["kind"]
        if kind == OWNER_TEXT:
            owner_display = {
                "kind": kind,
                "id": None,
                "text": owner["text"],
                "name": owner["text"],
                "is_resolved": True,
            }
        elif kind == OWNER_MEMBER:
            member = (
                WorkspaceMember.objects.filter(workspace_id=workspace_id, member_id=owner["id"])
                .select_related("member")
                .first()
            )
            name = (member.member.display_name or member.member.email) if member else "Former member"
            owner_display = {
                "kind": kind,
                "id": owner["id"],
                "text": "",
                "name": name,
                "is_resolved": member is not None and member.is_active,
            }
        else:
            pages = Page.objects.filter(pk=owner["id"], workspace_id=workspace_id)
            if user is not None:
                pages = pages.filter(Q(access=Page.PUBLIC_ACCESS) | Q(owned_by=user))
            page = pages.only("name").first()
            owner_display = {
                "kind": kind,
                "id": owner["id"],
                "text": "",
                "name": page.name if page else "Restricted or deleted page",
                "is_resolved": page is not None,
            }
    classification = content[CLASSIFICATION]
    return {
        OWNER: owner_display,
        CLASSIFICATION: (
            {"code": classification, "label": CLASSIFICATION_LABELS[classification]} if classification else None
        ),
    }


def owner_names(metadatas, *, workspace_id, user=None):
    """{(kind, id or text): name} for the owners of many metadata dicts, in two queries."""
    from django.db.models import Q

    from plane.db.models import Page, WorkspaceMember

    owners = [content_of(metadata)[OWNER] for metadata in metadatas]
    member_ids = {owner["id"] for owner in owners if owner and owner["kind"] == OWNER_MEMBER}
    page_ids = {owner["id"] for owner in owners if owner and owner["kind"] == OWNER_PAGE}
    members = {
        str(member_id): display_name or email
        for member_id, display_name, email in WorkspaceMember.objects.filter(
            workspace_id=workspace_id, member_id__in=member_ids
        ).values_list("member_id", "member__display_name", "member__email")
    }
    pages = Page.objects.filter(workspace_id=workspace_id, pk__in=page_ids)
    if user is not None:
        pages = pages.filter(Q(access=Page.PUBLIC_ACCESS) | Q(owned_by=user))
    page_names = {str(page_id): name for page_id, name in pages.values_list("id", "name")}
    names = {}
    for owner in owners:
        if owner is None:
            continue
        if owner["kind"] == OWNER_TEXT:
            names[(OWNER_TEXT, owner["text"])] = owner["text"]
        elif owner["kind"] == OWNER_MEMBER:
            names[(OWNER_MEMBER, owner["id"])] = members.get(owner["id"], "Former member")
        else:
            names[(OWNER_PAGE, owner["id"])] = page_names.get(owner["id"], "Restricted or deleted page")
    return names


def owner_key(owner):
    if owner is None:
        return None
    return (owner["kind"], owner["text"] if owner["kind"] == OWNER_TEXT else owner["id"])


def as_text(metadata, *, workspace_id):
    """Owner and classification as plain strings, for tables and exports."""
    shown = display(metadata, workspace_id=workspace_id)
    return {
        OWNER: shown[OWNER]["name"] if shown[OWNER] else "",
        CLASSIFICATION: shown[CLASSIFICATION]["label"] if shown[CLASSIFICATION] else "",
    }
