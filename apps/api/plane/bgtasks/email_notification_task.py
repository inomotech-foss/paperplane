# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

import logging
import re
from datetime import datetime, timedelta

from bs4 import BeautifulSoup

# Third party imports
from celery import shared_task
from django.template.loader import render_to_string

# Django imports
from django.utils import timezone

# Module imports
from plane.db.models import EmailNotificationLog, Issue, Page, User
from plane.settings.redis import redis_instance
from plane.utils.email import generate_plain_text_from_html
from plane.utils.email.transport import send_email
from plane.utils.exception_logger import log_exception
from plane.utils.host import absolute_app_url, app_base_url

MAX_EMAIL_AGE = timedelta(days=1)


def remove_unwanted_characters(input_text):
    # Remove only control characters and potentially problematic characters for email subjects
    processed_text = re.sub(r"[\x00-\x1F\x7F-\x9F]", "", input_text)
    return processed_text


# acquire and delete redis lock
def acquire_lock(lock_id, expire_time=300):
    redis_client = redis_instance()
    """Attempt to acquire a lock with a specified expiration time."""
    return redis_client.set(lock_id, "true", nx=True, ex=expire_time)


def release_lock(lock_id):
    """Release a lock."""
    redis_client = redis_instance()
    redis_client.delete(lock_id)


@shared_task
def stack_email_notification():
    now = timezone.now()
    # Changes this old are no longer worth an email, so drop them instead of sending a backlog.
    EmailNotificationLog.objects.filter(processed_at__isnull=True, created_at__lt=now - MAX_EMAIL_AGE).update(
        processed_at=now
    )

    email_notifications = (
        EmailNotificationLog.objects.filter(processed_at__isnull=True).order_by("receiver", "created_at").values()
    )

    # {receiver_id: {(entity_name, entity_id): {"ids": [...], "data": {actor_id: [data, ...]}}}}
    grouped = {}
    for notification in email_notifications:
        entity = grouped.setdefault(str(notification.get("receiver_id")), {}).setdefault(
            (notification.get("entity_name"), notification.get("entity_identifier")), {"ids": [], "data": {}}
        )
        entity["ids"].append(notification.get("id"))
        entity["data"].setdefault(str(notification.get("triggered_by_id")), []).append(notification.get("data"))

    for receiver_id, entities in grouped.items():
        for (entity_name, entity_identifier), entity in entities.items():
            if entity_name in ("page", "page_review"):
                send_page_mention_email.delay(
                    page_id=entity_identifier,
                    notification_data=entity["data"],
                    receiver_id=receiver_id,
                    email_notification_ids=entity["ids"],
                )
            else:
                send_email_notification.delay(
                    issue_id=entity_identifier,
                    notification_data=entity["data"],
                    receiver_id=receiver_id,
                    email_notification_ids=entity["ids"],
                )

    EmailNotificationLog.objects.filter(pk__in=[notification.get("id") for notification in email_notifications]).update(
        processed_at=now
    )


def create_payload(notification_data):
    # return format {"actor_id":  { "key": { "old_value": [], "new_value": [] } }}
    data = {}
    for actor_id, changes in notification_data.items():
        for change in changes:
            issue_activity = change.get("issue_activity")
            if issue_activity:  # Ensure issue_activity is not None
                field = issue_activity.get("field")
                old_value = str(issue_activity.get("old_value"))
                new_value = str(issue_activity.get("new_value"))

                # Append old_value if it's not empty and not already in the list
                if old_value:
                    (
                        data.setdefault(actor_id, {})
                        .setdefault(field, {})
                        .setdefault("old_value", [])
                        .append(old_value)
                        if old_value not in data.setdefault(actor_id, {}).setdefault(field, {}).get("old_value", [])
                        else None
                    )

                # Append new_value if it's not empty and not already in the list
                if new_value:
                    (
                        data.setdefault(actor_id, {})
                        .setdefault(field, {})
                        .setdefault("new_value", [])
                        .append(new_value)
                        if new_value not in data.setdefault(actor_id, {}).setdefault(field, {}).get("new_value", [])
                        else None
                    )

                if "activity_time" not in data.setdefault(actor_id, {}):
                    data[actor_id]["activity_time"] = str(
                        datetime.fromisoformat(issue_activity.get("activity_time").rstrip("Z")).strftime(
                            "%Y-%m-%d %H:%M:%S"
                        )
                    )

    return data


def process_mention(mention_component):
    soup = BeautifulSoup(mention_component, "html.parser")
    mentions = soup.find_all("mention-component")
    for mention in mentions:
        user_id = mention["entity_identifier"]
        user = User.objects.get(pk=user_id)
        user_name = user.display_name
        highlighted_name = f"@{user_name}"
        mention.replace_with(highlighted_name)
    return str(soup)


def process_html_content(content):
    if content is None:
        return None
    processed_content_list = []
    for html_content in content:
        processed_content = process_mention(html_content)
        processed_content_list.append(processed_content)
    return processed_content_list


@shared_task
def send_email_notification(issue_id, notification_data, receiver_id, email_notification_ids):
    # Convert UUIDs to a sorted, concatenated string
    sorted_ids = sorted(email_notification_ids)
    ids_str = "_".join(str(id) for id in sorted_ids)
    lock_id = f"send_email_notif_{issue_id}_{receiver_id}_{ids_str}"

    # acquire the lock for sending emails
    try:
        if acquire_lock(lock_id=lock_id):
            base_api = app_base_url()
            data = create_payload(notification_data=notification_data)

            receiver = User.objects.get(pk=receiver_id)
            issue = Issue.objects.get(pk=issue_id)
            template_data = []
            total_changes = 0
            comments = []
            actors_involved = []
            for actor_id, changes in data.items():
                actor = User.objects.get(pk=actor_id)
                avatar_url = absolute_app_url(actor.avatar_url)
                total_changes = total_changes + len(changes)
                comment = changes.pop("comment", False)
                mention = changes.pop("mention", False)
                actors_involved.append(actor_id)
                if comment:
                    comments.append(
                        {
                            "actor_comments": comment,
                            "actor_detail": {
                                "avatar_url": avatar_url,
                                "first_name": actor.first_name,
                                "last_name": actor.last_name,
                            },
                        }
                    )
                if mention:
                    mention["new_value"] = process_html_content(mention.get("new_value"))
                    mention["old_value"] = process_html_content(mention.get("old_value"))
                    comments.append(
                        {
                            "actor_comments": mention,
                            "actor_detail": {
                                "avatar_url": avatar_url,
                                "first_name": actor.first_name,
                                "last_name": actor.last_name,
                            },
                        }
                    )
                activity_time = changes.pop("activity_time")
                # Parse the input string into a datetime object
                formatted_time = datetime.strptime(activity_time, "%Y-%m-%d %H:%M:%S").strftime("%H:%M %p")

                if changes:
                    template_data.append(
                        {
                            "actor_detail": {
                                "avatar_url": avatar_url,
                                "first_name": actor.first_name,
                                "last_name": actor.last_name,
                            },
                            "changes": changes,
                            "issue_details": {
                                "name": issue.name,
                                "identifier": f"{issue.project.identifier}-{issue.sequence_id}",
                            },
                            "activity_time": str(formatted_time),
                        }
                    )

            summary = "Updates were made to the issue by"

            # Send the mail
            subject = f"{issue.project.identifier}-{issue.sequence_id} {remove_unwanted_characters(issue.name)}"
            context = {
                "data": template_data,
                "summary": summary,
                "actors_involved": len(set(actors_involved)),
                "issue": {
                    "issue_identifier": f"{str(issue.project.identifier)}-{str(issue.sequence_id)}",
                    "name": issue.name,
                    "issue_url": f"{base_api}/{str(issue.project.workspace.slug)}/projects/{str(issue.project.id)}/issues/{str(issue.id)}",  # noqa: E501
                },
                "receiver": {"email": receiver.email},
                "issue_url": f"{base_api}/{str(issue.project.workspace.slug)}/projects/{str(issue.project.id)}/issues/{str(issue.id)}",  # noqa: E501
                "project_url": f"{base_api}/{str(issue.project.workspace.slug)}/projects/{str(issue.project.id)}/issues/",  # noqa: E501
                "workspace": str(issue.project.workspace.slug),
                "project": str(issue.project.name),
                "user_preference": f"{base_api}/{str(issue.project.workspace.slug)}/settings/account/notifications/",
                "comments": comments,
                "entity_type": "issue",
            }
            html_content = render_to_string("emails/notifications/issue-updates.html", context)
            text_content = generate_plain_text_from_html(html_content)

            try:
                if send_email(
                    subject=subject,
                    to=[receiver.email],
                    text_content=text_content,
                    html_content=html_content,
                ):
                    logging.getLogger("plane.worker").info("Email Sent Successfully")
                    EmailNotificationLog.objects.filter(pk__in=email_notification_ids).update(sent_at=timezone.now())

                # release the lock
                release_lock(lock_id=lock_id)
                return
            except Exception as e:
                log_exception(e)
                # release the lock
                release_lock(lock_id=lock_id)
                return
        else:
            logging.getLogger("plane.worker").info("Duplicate email received skipping")
            return
    except (Issue.DoesNotExist, User.DoesNotExist):
        release_lock(lock_id=lock_id)
        return
    except Exception as e:
        log_exception(e)
        release_lock(lock_id=lock_id)
        return


@shared_task
def send_page_mention_email(page_id, notification_data, receiver_id, email_notification_ids):
    """Email a user who was mentioned on a page or in one of its comments, or asked to review it.

    ``notification_data`` is ``{actor_id: [log_data, ...]}`` where each
    ``log_data`` carries the page details and a ``comment``, a ``mention`` or a
    ``review`` with a snippet, captured when the EmailNotificationLog row was
    created. Review requests are never mixed with mentions in one call.
    """
    sorted_ids = sorted(email_notification_ids)
    ids_str = "_".join(str(notification_id) for notification_id in sorted_ids)
    lock_id = f"send_page_mention_email_{page_id}_{receiver_id}_{ids_str}"

    try:
        if not acquire_lock(lock_id=lock_id):
            logging.getLogger("plane.worker").info("Duplicate email received skipping")
            return

        receiver = User.objects.get(pk=receiver_id)
        page = Page.objects.get(pk=page_id)

        base_url = app_base_url()
        mentions = []
        page_name = page.name
        page_url = None
        in_comment = True
        is_review = False
        for actor_id, changes in notification_data.items():
            actor = User.objects.get(pk=actor_id)
            for change in changes:
                page_payload = change.get("page", {})
                in_comment = in_comment and "comment" in change
                is_review = is_review or "review" in change
                mention_payload = change.get("comment") or change.get("mention") or change.get("review") or {}
                page_name = page_payload.get("name") or page_name
                if page_payload.get("project_id"):
                    page_url = f"{base_url}/{page.workspace.slug}/projects/{page_payload['project_id']}/pages/{page.id}"
                else:
                    page_url = page_payload.get("url") or page_url
                mentions.append(
                    {
                        "actor_detail": {
                            "first_name": actor.first_name,
                            "last_name": actor.last_name,
                            "display_name": actor.display_name,
                        },
                        "snippet": mention_payload.get("snippet", ""),
                    }
                )

        if is_review:
            heading, action = "Your review was requested", "requested your review"
            subject = f"Review requested: {remove_unwanted_characters(page_name)}"
        else:
            heading, action = f"You were mentioned{' in a comment' if in_comment else ''}", "mentioned you"
            subject = f"{heading} on {remove_unwanted_characters(page_name)}"
        context = {
            "subject": subject,
            "heading": heading,
            "action": action,
            "receiver": {"email": receiver.email},
            "page": {"name": page_name, "url": page_url},
            "mentions": mentions,
            "user_preference": f"{base_url}/{page.workspace.slug}/settings/account/notifications/",
        }
        html_content = render_to_string("emails/notifications/page-mention.html", context)
        text_content = generate_plain_text_from_html(html_content)

        try:
            if send_email(
                subject=subject,
                to=[receiver.email],
                text_content=text_content,
                html_content=html_content,
            ):
                logging.getLogger("plane.worker").info("Email Sent Successfully")
                EmailNotificationLog.objects.filter(pk__in=email_notification_ids).update(sent_at=timezone.now())
            release_lock(lock_id=lock_id)
            return
        except Exception as e:
            log_exception(e)
            release_lock(lock_id=lock_id)
            return
    except (Page.DoesNotExist, User.DoesNotExist):
        release_lock(lock_id=lock_id)
        return
    except Exception as e:
        log_exception(e)
        release_lock(lock_id=lock_id)
        return
