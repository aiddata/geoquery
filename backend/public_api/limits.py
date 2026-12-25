"""How much one call may read: little when signed out, more with an account."""

from dataclasses import dataclass

from django.conf import settings
from rest_framework.exceptions import ValidationError


def is_known(caller) -> bool:
    """Whether the caller identified themselves, by signing in or with an API key."""
    return bool(getattr(caller, "is_authenticated", False))


@dataclass(frozen=True)
class Limits:
    values: int
    geometries: int
    boundaries: int


def _signed_in() -> Limits:
    return Limits(
        settings.PUBLIC_API_DATA_MAX_CELLS,
        settings.PUBLIC_API_MAX_GEOMETRIES,
        settings.PUBLIC_API_MAX_BOUNDARIES,
    )


def limits_for(caller) -> Limits:
    if is_known(caller):
        return _signed_in()
    return Limits(
        settings.PUBLIC_API_ANON_DATA_MAX_CELLS,
        settings.PUBLIC_API_ANON_MAX_GEOMETRIES,
        settings.PUBLIC_API_ANON_MAX_BOUNDARIES,
    )


_NOUNS = {
    "values": ("value", "values"),
    "geometries": ("feature with geometry", "features with geometry"),
    "boundaries": ("boundary set", "boundary sets"),
}


def check(caller, kind: str, count: int, remedy: str) -> None:
    """Refuse a call over the caller's limit, saying what would allow it."""
    allowed = getattr(limits_for(caller), kind)
    if count <= allowed:
        return
    one, many = _NOUNS[kind]
    message = f"One call reads at most {allowed:,} {one if allowed == 1 else many}; this needs {count:,}. "
    raised = getattr(_signed_in(), kind)
    if not is_known(caller) and count <= raised:
        message += f"Sign in or use an API key to read up to {raised:,}."
    else:
        message += remedy
    raise ValidationError(message)
