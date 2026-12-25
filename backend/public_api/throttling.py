from rest_framework.throttling import SimpleRateThrottle

from .limits import is_known


class PublicApiThrottle(SimpleRateThrottle):
    """Throttles /api/public/v1/ requests.

    Callers with a token or an API key are counted by account under
    `public_api_user`, so people sharing an office address don't share one
    allowance, and making more keys doesn't add to it. Everyone else is
    counted by address under `public_api_anon`.
    """

    scope = "public_api_anon"

    def __init__(self):
        # The rate depends on the caller, so it's set in allow_request rather
        # than here, as in DRF's own ScopedRateThrottle.
        pass

    def allow_request(self, request, view):
        self.scope = "public_api_user" if is_known(request.user) else "public_api_anon"
        self.rate = self.get_rate()
        self.num_requests, self.duration = self.parse_rate(self.rate)
        return super().allow_request(request, view)

    def get_cache_key(self, request, view):
        ident = f"user:{request.user.pk}" if is_known(request.user) else self.get_ident(request)
        return self.cache_format % {"scope": self.scope, "ident": ident}


class SubmitThrottle(SimpleRateThrottle):
    """Requests submitted per account.

    The site's own RequestSubmitThrottle counts only signed-out callers, and
    here every submitter is signed in.
    """

    scope = "public_api_submit"

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": request.user.pk}


class AnonDataThrottle(SimpleRateThrottle):
    """Signed-out callers reading values, by the hour.

    A stricter allowance inside `public_api_anon`: these calls cost far more
    than a catalog search. Callers who identify themselves aren't counted.
    """

    scope = "public_api_anon_data"

    def get_cache_key(self, request, view):
        if is_known(request.user):
            return None
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


class AnonDataDayThrottle(AnonDataThrottle):
    """The same by the day, so the hourly allowance can't be used around the clock."""

    scope = "public_api_anon_data_day"
