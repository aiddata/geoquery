"""Register the client that scripts and the Python package sign in as.

Idempotent, like ``ensure_mcp_oidc_client``, and meant to run beside it on
every install and upgrade.

It is a *public* client: a package on someone's laptop can't keep a secret, so
none is issued. Sign-in is the device flow (RFC 8628): the package shows a
code, and the person approves it in their browser while signed in to GeoQuery.
That works in a notebook or over SSH, where nothing could receive a redirect.
"""

from allauth.idp.oidc.models import Client
from django.conf import settings
from django.core.management.base import BaseCommand

from public_api.authentication import READ_SCOPE, SUBMIT_SCOPE

CLIENT_NAME = "GeoQuery Python package"
SCOPES = ["openid", READ_SCOPE, SUBMIT_SCOPE]
GRANT_TYPES = [Client.GrantType.DEVICE_CODE.value, Client.GrantType.REFRESH_TOKEN.value]


class Command(BaseCommand):
    help = "Create or update the public API's OIDC client registration."

    def handle(self, *args, **options) -> None:
        client_id = settings.API_OIDC_CLIENT_ID
        if not client_id:
            self.stdout.write("API_OIDC_CLIENT_ID is empty; skipping API client registration.")
            return
        client = Client.objects.filter(pk=client_id).first()
        created = client is None
        if created:
            client = Client(id=client_id)
        client.name = CLIENT_NAME
        client.type = Client.Type.PUBLIC
        client.set_redirect_uris([])
        client.set_grant_types(GRANT_TYPES)
        client.set_response_types([])
        client.set_scopes(SCOPES)
        client.set_default_scopes(SCOPES)
        client.skip_consent = False
        client.save()
        self.stdout.write(
            self.style.SUCCESS(f"{'Created' if created else 'Updated'} OIDC client {client_id!r}")
        )
