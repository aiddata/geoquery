"""Deleting an account (GEO-92).

Deleting a ``User`` removes the account: allauth's ``EmailAddress`` and
``SocialAccount`` rows, API keys, the OIDC provider's tokens and the admin log
all cascade from it. Requests are kept for usage tracking, but anonymized:

- ``Request.user`` is ``SET_NULL``, so the rows survive the delete.
- Their ``contact`` email is replaced by a numbered placeholder that keeps the
  domain, so ``alice@example.org`` becomes ``DELETEDUSER7@example.org``.
  Organizations and request counts stay trackable, but the person isn't
  identifiable. Every deleted account gets its own number, a
  ``DeletedAccount`` row's id, so one person's requests still group together.

Legacy requests (``LegacyRequest``) only lose their owner: the archive from
the previous version of GeoQuery stays as it was imported.

The anonymizing runs in a ``pre_delete`` handler on the user model
(``accounts.signals``), so an account deleted in the Django admin or a shell is
anonymized the same way as one deleted from the account page.

A placeholder must never be taken for a real address: claims, history links
and new email addresses all match ``contact`` case-insensitively, and a match
would hand the anonymized requests to whoever typed it. ``is_placeholder_email``
is checked in each of those places.
"""

import re

from django.contrib.sessions.models import Session
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

PLACEHOLDER_PREFIX = "DELETEDUSER"
# For the database too (``contact__iregex``): a placeholder, in any case
PLACEHOLDER_PATTERN = rf"^{PLACEHOLDER_PREFIX}[0-9]+(@|$)"
_PLACEHOLDER = re.compile(PLACEHOLDER_PATTERN, re.IGNORECASE)


def is_placeholder_email(email: str | None) -> bool:
    """True for an address of the form a deleted account's requests carry."""
    return bool(_PLACEHOLDER.match((email or "").strip()))


def placeholder_contact(number: int, contact: str) -> str:
    """``contact`` with its local part replaced by deleted account ``number``."""
    domain = contact.rpartition("@")[2].strip() if "@" in contact else ""
    return f"{PLACEHOLDER_PREFIX}{number}@{domain}" if domain else f"{PLACEHOLDER_PREFIX}{number}"


def _verified_emails(user) -> list[str]:
    from allauth.account.models import EmailAddress

    return list(
        EmailAddress.objects.filter(user=user, verified=True).values_list("email", flat=True)
    )


def _matching(emails: list[str], field: str) -> Q:
    q = Q(pk__in=[])
    for email in emails:
        q |= Q(**{f"{field}__iexact": email})
    return q


def anonymize_user_requests(user):
    """Replace the contact on every request of ``user``'s with a placeholder.

    Their requests are the ones ``analytics.services.requests_for_user`` lists:
    owned rows, and rows under one of their verified addresses that a claim
    sweep hasn't reached yet. Also deletes the history links (magic-link
    tokens) issued to those addresses, the only other place they're stored.

    Returns the ``DeletedAccount`` recording it.
    """
    from analytics.models import Request, RequestToken

    from .models import DeletedAccount

    emails = _verified_emails(user)
    record = DeletedAccount.objects.create()

    requests = list(
        Request.objects.filter(Q(user=user) | _matching(emails, "contact")).exclude(
            contact__isnull=True
        )
    )
    for request in requests:
        request.contact = placeholder_contact(record.pk, request.contact)
    Request.objects.bulk_update(requests, ["contact"], batch_size=1000)

    record.requests_anonymized = len(requests)
    record.save(update_fields=["requests_anonymized"])

    RequestToken.objects.filter(_matching(emails, "email")).delete()
    return record


def _delete_sessions(user):
    """Delete every unexpired session signed in as ``user``.

    Sessions keep the user id only inside their encoded data, so each is
    decoded. Once the user is gone they would no longer authenticate anyway,
    but the account's sessions are part of what deletion promises to remove.
    """
    user_id = str(user.pk)
    stale = [
        session.pk
        for session in Session.objects.filter(expire_date__gt=timezone.now()).iterator()
        if session.get_decoded().get("_auth_user_id") == user_id
    ]
    Session.objects.filter(pk__in=stale).delete()


@transaction.atomic
def delete_account(user):
    """Delete ``user``'s account and its sessions, anonymizing their requests.

    Returns the ``DeletedAccount`` the ``pre_delete`` handler recorded.
    """
    _delete_sessions(user)
    user.delete()
    return user._deleted_account
