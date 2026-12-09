# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import string

from django.http import StreamingHttpResponse
from rest_framework import status
from rest_framework.response import Response

TOKEN_CHARS = frozenset(string.ascii_letters + string.digits + "._+-")


def stored_file_response(storage, asset, max_size):
    """Stream an uploaded asset through the app, or return an error response."""
    if (asset.size or 0) > max_size:
        return _too_large()

    stored = storage.get_object(asset.asset.name)
    if stored is None:
        return Response({"error": "Attachment not found."}, status=status.HTTP_404_NOT_FOUND)

    length = stored.get("ContentLength") or 0
    if length > max_size:
        stored["Body"].close()
        return _too_large()

    content_type = _media_type(asset.attributes.get("type"))

    response = StreamingHttpResponse(_chunks(stored["Body"]), content_type=content_type)
    if length:
        response["Content-Length"] = str(length)
    # Served from the app's own origin, so an uploaded SVG or HTML file must never render as a document.
    response["Content-Disposition"] = "attachment"
    response["X-Content-Type-Options"] = "nosniff"
    return response


def _media_type(value):
    """The bare type/subtype of a client-supplied content type, or octet-stream."""
    media_type = value.split(";")[0].strip() if isinstance(value, str) else ""
    kind, slash, subtype = media_type.partition("/")
    if slash and kind and subtype and set(kind) <= TOKEN_CHARS and set(subtype) <= TOKEN_CHARS:
        return media_type
    return "application/octet-stream"


def _chunks(body):
    """Yield the body and release its connection even when the client disconnects early."""
    try:
        yield from body.iter_chunks()
    finally:
        body.close()


def _too_large():
    return Response(
        {"error": "The asset is too large to read inline.", "status": False},
        status=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
    )
