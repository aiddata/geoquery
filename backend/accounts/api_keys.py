"""API keys: how a script identifies itself to the public API without a browser.

A key acts as the account that made it, with that account's limits and access
(``public_api.authentication``). It is shown once, when it is made; only its
hash is stored. A plain SHA-256 is enough because keys are 256 random bits,
not passwords somebody chose, so there is nothing to guess from the hash.
"""

import hashlib
import secrets
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import ApiKey, User

# Recognizable, so that secret scanners and people can tell what a leaked one is
KEY_PREFIX = "gqk_"
# Enough of the key to tell yours apart, far too little to use
SHOWN = len(KEY_PREFIX) + 6
# How stale last_used_at may get, so that a busy script isn't a write per call
LAST_USED_PRECISION = timedelta(minutes=10)


class TooManyKeys(Exception):
    pass


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def create_api_key(user, *, name, can_submit=False, expires_in_days=None) -> tuple[ApiKey, str]:
    """Make a key for ``user``. Returns its record, and the key itself for this one time."""
    key = KEY_PREFIX + secrets.token_urlsafe(32)
    with transaction.atomic():
        # Locked, so that simultaneous calls can't pass the cap together
        User.objects.select_for_update().get(pk=user.pk)
        if user.api_keys.count() >= settings.API_KEYS_MAX_PER_USER:
            raise TooManyKeys(
                f"You can have up to {settings.API_KEYS_MAX_PER_USER} API keys. "
                "Revoke one you no longer use first."
            )
        record = ApiKey.objects.create(
            user=user,
            name=name,
            start=key[:SHOWN],
            key_hash=_hash(key),
            can_submit=can_submit,
            expires_at=timezone.now() + timedelta(days=expires_in_days) if expires_in_days else None,
        )
    return record, key


def find_api_key(key: str) -> ApiKey | None:
    """The record of a key that exists and hasn't expired, noting that it was used."""
    record = ApiKey.objects.select_related("user").filter(key_hash=_hash(key)).first()
    if record is None or record.expired:
        return None
    now = timezone.now()
    if record.last_used_at is None or now - record.last_used_at > LAST_USED_PRECISION:
        ApiKey.objects.filter(pk=record.pk).update(last_used_at=now)
    return record
