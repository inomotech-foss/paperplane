# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Keep a page's property index in step with its body.

The page-properties query block reads `PageIndexEntry` rows of kind property.
The Confluence importer writes them from the storage format, before the page
is converted (plane.importers.confluence.page_index). This module reads the
same facts back out of the editor HTML, so an edit in Paperplane shows in the
reports too. It runs after every save of the body (see page_transaction).

The importer's `details` macro becomes a plain table on conversion, so the
editor HTML no longer says which table held the properties. A row of any
table is read the way Confluence read a properties table: the first cell is
the name, the next cell the value. Only a value cell that is not a header
cell counts, so the header row of an ordinary table is never taken for a
property. A report only shows the names it asks for and takes the first row
of each name in page order, so the other tables of a page do not change what
it shows unless they name the same property first.

Tasks and decisions stay as the importer wrote them: once converted, both are
checkbox items, and a re-index could not tell a decision from a ticked task.
"""

import copy
import uuid

from bs4 import BeautifulSoup, NavigableString
from django.db import transaction

from plane.db.models import Page, PageIndexEntry, User
from plane.importers.confluence.page_index import IndexEntry

# PageIndexEntry.key and .color
KEY_MAX_LENGTH = 255
COLOUR_MAX_LENGTH = 16

USER_MENTION = "user_mention"


def _text(node):
    return node.get_text(" ", strip=True) if node is not None else ""


def _user_ids(soup):
    ids = set()
    for node in soup.find_all("mention-component", attrs={"entity_name": USER_MENTION}):
        try:
            ids.add(uuid.UUID(str(node.get("entity_identifier"))))
        except ValueError:
            continue
    return ids


def _display_names(soup):
    ids = _user_ids(soup)
    if not ids:
        return {}
    return {str(pk): name for pk, name in User.objects.filter(pk__in=ids).values_list("pk", "display_name")}


def _lozenge_colour(cell):
    """The palette colour of a value that is nothing but one highlighted span.

    The same rule as the importer's status lozenge: a value that mixes the
    lozenge with other content has no one colour.
    """
    spans = cell.find_all(attrs={"data-background-color": True})
    if len(spans) != 1 or _text(cell) != _text(spans[0]):
        return ""
    colour = spans[0].get("data-background-color") or ""
    return colour if len(colour) <= COLOUR_MAX_LENGTH else ""


def _value_text(cell, names):
    """What the value reads as. A mention has no text of its own in the HTML,
    so it reads as the name of the user, as the importer indexes it."""
    cell = copy.copy(cell)
    for node in cell.find_all("mention-component"):
        name = names.get(str(node.get("entity_identifier"))) if node.get("entity_name") == USER_MENTION else None
        node.replace_with(NavigableString(name or ""))
    return _text(cell)


def property_entries(html):
    """The property rows of the page body, in page order."""
    soup = BeautifulSoup(html or "", "html.parser")
    names = _display_names(soup)
    entries = []
    for row in soup.find_all("tr"):
        cells = row.find_all(["td", "th"], recursive=False)
        if len(cells) < 2 or cells[1].name != "td":
            continue
        key = _text(cells[0])
        if not key:
            continue
        entries.append(
            IndexEntry(
                kind=PageIndexEntry.PROPERTY,
                key=key[:KEY_MAX_LENGTH],
                value=_value_text(cells[1], names),
                colour=_lozenge_colour(cells[1]),
                order=len(entries),
            )
        )
    return entries


def reindex_page_properties(page_id):
    """Replace the page's property rows with the ones its body holds now.

    Reads the body from the database rather than taking it from the caller, so
    a task that runs late indexes the latest body and not the one it was
    queued for. Returns whether the rows changed; unchanged rows are left
    alone, as the live server saves every few seconds while someone types.
    """
    page = Page.all_objects.filter(pk=page_id).only("id", "workspace_id", "description_html").first()
    if page is None:
        return False

    wanted = property_entries(page.description_html)
    stored = PageIndexEntry.objects.filter(page_id=page.id, kind=PageIndexEntry.PROPERTY).order_by("sort_order")
    if [(entry.key, entry.value, entry.colour) for entry in wanted] == list(
        stored.values_list("key", "value", "color")
    ):
        return False

    with transaction.atomic():
        # Removed for good: the importer's soft delete would leave a row behind on every save
        PageIndexEntry.all_objects.filter(page_id=page.id, kind=PageIndexEntry.PROPERTY).delete()
        PageIndexEntry.objects.bulk_create(
            [
                PageIndexEntry(
                    workspace_id=page.workspace_id,
                    page_id=page.id,
                    kind=PageIndexEntry.PROPERTY,
                    key=entry.key,
                    value=entry.value,
                    color=entry.colour,
                    sort_order=entry.order,
                )
                for entry in wanted
            ],
            batch_size=500,
        )
    return True
