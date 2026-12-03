# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Page bodies written outside the collaborative editor.

The editor keeps a page as a Yjs document: on the live server, in every open tab and
in each browser's IndexedDB. Yjs merges by history, so a body written as HTML cannot be
merged into a document that still holds the old body: the old content comes back next
to the new one, and the next save stores it. A replacement therefore starts a new
generation of the document instead:

- the binary is dropped, and the live server rebuilds it from the HTML on its next load;
- ``Page.description_generation`` goes up, so the live server and the browsers discard
  what they hold of an older generation, and the API refuses a save of one;
- after commit the live servers are told, so a page open right now is reloaded at once.
"""

import json
import logging
from functools import cache

from django.db import transaction
from django.db.models import F

from plane.db.models import Page
from plane.settings.redis import redis_instance

logger = logging.getLogger("plane.api")

# Must match CONTENT_CHANNEL in apps/live/src/lib/content-events.ts
LIVE_CONTENT_CHANNEL = "paperplane:live-content"

# Response header with the generation of the binary it carries. Must match apps/live and apps/web.
GENERATION_HEADER = "X-Description-Generation"


def replaced_description() -> dict:
    """Field values to write together with a body replaced outside the editor.

    Use them in the same UPDATE (or save) as the new HTML, so a save from the live
    server cannot land between the two.
    """
    return {
        "description_binary": None,
        "description_json": {},
        "description_generation": F("description_generation") + 1,
    }


def notify_live_content_replaced(*, page) -> None:
    """Tell the live servers that a page body was replaced, once the write commits.

    A live server holding the page drops its copy, tells the open editors to discard
    theirs, and loads the page again. Without this the open document still holds the
    old body. Its next save would be refused, so nothing is lost, but the people
    editing would not see the new body until then.
    """
    generation = Page.all_objects.filter(pk=page).values_list("description_generation", flat=True).first()
    if generation is None:
        return
    event = {"page": str(page), "generation": generation}
    transaction.on_commit(lambda: _publish(event))


@cache
def _redis():
    # A hung Redis must not hold up the response that published the event.
    return redis_instance(socket_timeout=2, socket_connect_timeout=2)


def _publish(event):
    try:
        _redis().publish(LIVE_CONTENT_CHANNEL, json.dumps(event))
    except Exception:
        logger.exception("Could not hand a page body to the live servers")
