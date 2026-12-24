from accounts.api_keys import find_api_key
from accounts.models import ApiKey
from allauth.idp.oidc.contrib.rest_framework.authentication import TokenAuthentication
from drf_spectacular.extensions import OpenApiAuthenticationExtension
from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import AuthenticationFailed

# What a signed-in client may ask for. Shown on the approval page (see
# accounts.oidc). A token without READ is refused here, so one issued to
# another client of the same provider -- the MCP server's, which asks only for
# `openid` -- can't be replayed against this API.
READ_SCOPE = "geoquery.read"
SUBMIT_SCOPE = "geoquery.submit"


class GeoQueryTokenAuthentication(TokenAuthentication):
    """`Authorization: Bearer <access token>` from GeoQuery's own sign-in.

    A bad token is an error rather than "anonymous": tokens last an hour, and a client whose token has expired
    must learn that it should refresh, not silently lose its catalog access.
    """

    def authenticate(self, request):
        # The header only. The OAuth library underneath would also take a
        # token from the query string, where it ends up in access logs.
        if not request.headers.get("Authorization", "").lower().startswith("bearer "):
            return None
        result = super().authenticate(request)
        if result is None:
            raise AuthenticationFailed("Invalid or expired access token.")
        user, token = result
        if user is None or not user.is_active:
            raise AuthenticationFailed("This account is not active.")
        if READ_SCOPE not in token.get_scopes():
            raise AuthenticationFailed(f"This token lacks the {READ_SCOPE} scope.")
        return user, token

    def authenticate_header(self, request):
        return "Bearer"


class ApiKeyAuthentication(BaseAuthentication):
    """`Authorization: Api-Key <key>`, with a key from the account page.

    The caller is the key's owner, so what they may see and how much they may
    read are the account's. As with a token, a bad key is an error rather than
    "anonymous", so a revoked one doesn't look like a sudden lack of data.
    """

    keyword = "api-key"

    def authenticate(self, request):
        scheme, _, key = request.headers.get("Authorization", "").partition(" ")
        if scheme.lower() != self.keyword:
            return None
        record = find_api_key(key.strip())
        if record is None:
            raise AuthenticationFailed("Invalid, expired or revoked API key.")
        if not record.user.is_active:
            raise AuthenticationFailed("This account is not active.")
        return record.user, record


def scopes_of(auth) -> list[str]:
    """What a caller's credential, a token or an API key, lets them do."""
    if isinstance(auth, ApiKey):
        return [READ_SCOPE, SUBMIT_SCOPE] if auth.can_submit else [READ_SCOPE]
    return list(auth.get_scopes()) if auth else []


class GeoQueryTokenScheme(OpenApiAuthenticationExtension):
    target_class = GeoQueryTokenAuthentication
    name = "geoqueryToken"

    def get_security_definition(self, auto_schema):
        return {
            "type": "openIdConnect",
            "openIdConnectUrl": "/api/idp/.well-known/openid-configuration",
        }


class ApiKeyScheme(OpenApiAuthenticationExtension):
    target_class = ApiKeyAuthentication
    name = "geoqueryApiKey"

    def get_security_definition(self, auto_schema):
        return {
            "type": "apiKey",
            "in": "header",
            "name": "Authorization",
            "description": "`Api-Key <key>`, with a key from your account page.",
        }
