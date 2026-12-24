"""Everything this package raises on purpose derives from GeoQueryError."""


class GeoQueryError(Exception):
    pass


class ApiError(GeoQueryError):
    """GeoQuery refused a call. The message is GeoQuery's own."""

    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


class NotFound(ApiError):
    pass


class RateLimited(ApiError):
    def __init__(self, message, retry_after=None):
        super().__init__(message, 429)
        self.retry_after = retry_after


class Unsupported(GeoQueryError):
    """This GeoQuery server doesn't have the endpoint: it's older than this package."""


class LoginRequired(GeoQueryError):
    pass


class LoginError(GeoQueryError):
    pass


class RequestFailed(GeoQueryError):
    """A request ended in an error on GeoQuery's side."""
