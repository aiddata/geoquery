"""GeoQuery from Python: find datasets and boundaries, read values, make requests, draw maps."""

from ._client import GeoQuery
from ._requests import Preview, Request
from .errors import (
    ApiError,
    GeoQueryError,
    LoginError,
    LoginRequired,
    NotFound,
    RateLimited,
    RequestFailed,
    Unsupported,
)

__version__ = "0.1.0.dev0"

__all__ = [
    "ApiError",
    "GeoQuery",
    "GeoQueryError",
    "LoginError",
    "LoginRequired",
    "NotFound",
    "Preview",
    "RateLimited",
    "Request",
    "RequestFailed",
    "Unsupported",
]
