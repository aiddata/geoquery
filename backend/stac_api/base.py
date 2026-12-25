from rest_framework.permissions import AllowAny
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import exception_handler as drf_exception_handler


def stac_exception_handler(exc, context):
    """Errors in the OGC API shape STAC clients read: {"code", "description"}."""
    response = drf_exception_handler(exc, context)
    if response is None:
        return None
    detail = response.data
    if isinstance(detail, dict) and set(detail) == {"detail"}:
        description = str(detail["detail"])
    elif isinstance(detail, dict):
        description = "; ".join(
            f"{name}: {' '.join(map(str, v)) if isinstance(v, list) else v}" for name, v in detail.items()
        )
    else:
        description = " ".join(map(str, detail))
    code = getattr(exc, "default_code", None) or str(response.status_code)
    response.data = {"code": code, "description": description}
    return response


class StacApiBaseMixin:
    """Shared DRF configuration for every stac_api view.

    Fully open and unconditionally CORS-enabled — unlike public_api, it
    takes no API key or token: STAC catalogs are conventionally public, and
    this layer never serves protected data, only metadata. The wildcard CORS header is what lets
    browser-based STAC clients (e.g. STAC Browser, hosted on its own
    origin) read this catalog at all; see the design spec's CORS section
    for why this can't just reuse the app-wide corsheaders config used by
    the cookie-authenticated internal frontend.
    """

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "stac_api_anon"

    def get_exception_handler(self):
        return stac_exception_handler

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Access-Control-Allow-Origin"] = "*"
        response["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
        response["Access-Control-Allow-Headers"] = "Content-Type"
        return response
