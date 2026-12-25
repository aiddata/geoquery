from rest_framework.exceptions import Throttled
from rest_framework.permissions import AllowAny

from .authentication import ApiKeyAuthentication, GeoQueryTokenAuthentication
from .exceptions import public_api_exception_handler
from .limits import is_known
from .throttling import PublicApiThrottle


class PublicApiBaseMixin:
    """Shared DRF configuration for every public_api view.

    Bundles authentication by token or API key, the per-account or
    per-address throttle, AllowAny permission (callers needn't identify
    themselves, but get less if they don't: public_api.limits), and the
    public error envelope, so each view only needs to declare this mixin
    plus its own serializer/queryset.
    """

    # Tokens first: DRF answers 401 rather than 403 only when the first class
    # names a scheme for WWW-Authenticate
    authentication_classes = [GeoQueryTokenAuthentication, ApiKeyAuthentication]
    permission_classes = [AllowAny]
    throttle_classes = [PublicApiThrottle]

    def get_exception_handler(self):
        return public_api_exception_handler

    def throttled(self, request, wait):
        detail = None if is_known(request.user) else "Too many calls. Sign in or use an API key for a higher limit."
        raise Throttled(wait, detail)

    def finalize_response(self, request, response, *args, **kwargs):
        # Readable from any site, so that dashboards and in-browser notebooks
        # can use it. Safe because nothing here reads a
        # cookie, so another site can only ask what anyone could. Preflights
        # reach this because CORS_URLS_REGEX leaves these paths to us.
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Access-Control-Allow-Origin"] = "*"
        response["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
        response["Access-Control-Allow-Headers"] = "Authorization, Content-Type"
        return response
