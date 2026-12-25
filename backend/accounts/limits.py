"""Limits on what one account may ask for at once.

A request may hold at most ``REQUEST_MAX_FEATURES`` features, unless they all
come from one boundary set: a whole set, however large (India ADM5 is 649,710
features), is always allowed. Holding ``accounts.large_requests``, granted per
user or through a group in the Django admin, lifts the limit; superusers hold
it implicitly. Anyone not signed in gets the default.

The limit keeps a request practical, not possible: since GEO-190 a request's
memory no longer grows with its size, but its extraction time, task rows and
output still do (GEO-192).
"""

from django.conf import settings

LARGE_REQUESTS_PERMISSION = "accounts.large_requests"


def can_submit_large_requests(user) -> bool:
    return bool(user and user.has_perm(LARGE_REQUESTS_PERMISSION))


def request_feature_limit(user) -> int | None:
    """The most features ``user`` (which may be anonymous or None) may request
    from more than one boundary set, or None for no limit."""
    return None if can_submit_large_requests(user) else settings.REQUEST_MAX_FEATURES
