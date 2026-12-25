from django.conf import settings
from django.contrib.auth import logout
from django.http import HttpResponse
from django.views.decorators.csrf import ensure_csrf_cookie
from rest_framework import serializers, status
from rest_framework.authentication import SessionAuthentication
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .api_keys import TooManyKeys, create_api_key
from .deletion import delete_account
from .models import ApiKey, User


@ensure_csrf_cookie
def csrf_view(request):
    """Set the ``csrftoken`` cookie so the SPA can read it and send X-CSRFToken.

    Session-authenticated unsafe requests (a logged-in user submitting a
    request, allauth headless POSTs) require the CSRF token. The SPA calls this
    once to bootstrap the cookie when it isn't already present.
    """
    return HttpResponse(status=204)


class PreferencesView(APIView):
    """PATCH /api/auth/preferences/ {"theme": "system" | "light" | "dark"}

    Saves the signed-in user's site preferences, so they follow the user
    between devices. The SPA reads them back from allauth's session payload
    (``accounts.adapter.HeadlessAdapter``), so there's no GET.
    """

    authentication_classes = [SessionAuthentication]
    permission_classes = [IsAuthenticated]

    def patch(self, request):
        theme = request.data.get("theme")
        if theme not in User.Theme.values:
            return Response(
                {"error": f"theme must be one of: {', '.join(User.Theme.values)}"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        request.user.theme = theme
        request.user.save(update_fields=["theme"])
        return Response({"theme": theme})


class AccountView(APIView):
    """DELETE /api/auth/account/ {"confirm": "<the account's email>"}

    Deletes the signed-in user's account and signs them out (GEO-92). Their
    requests are kept, anonymized (see ``accounts.deletion``). Typing the
    account's email address is the final warning; there is no grace period.
    """

    authentication_classes = [SessionAuthentication]
    permission_classes = [IsAuthenticated]

    def delete(self, request):
        user = request.user
        confirm = (request.data.get("confirm") or "").strip()
        if not confirm or confirm.lower() != (user.email or "").lower():
            return Response(
                {"error": "Type your account's email address to confirm."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        # Staff run the site; losing one by accident locks people out of the
        # admin. They can delete an account there, their own included.
        if user.is_staff or user.is_superuser:
            return Response(
                {"error": "Staff accounts can only be deleted in the Django admin."},
                status=status.HTTP_403_FORBIDDEN,
            )

        record = delete_account(user)
        logout(request)
        return Response({"requests_anonymized": record.requests_anonymized})


class ApiKeySerializer(serializers.ModelSerializer):
    class Meta:
        model = ApiKey
        fields = [
            "id", "name", "start", "can_submit", "created_at", "last_used_at", "expires_at", "expired",
        ]


class NewApiKeySerializer(serializers.Serializer):
    name = serializers.CharField(max_length=100)
    can_submit = serializers.BooleanField(default=False)
    expires_in_days = serializers.IntegerField(
        min_value=1, max_value=3650, allow_null=True, default=None
    )


class ApiKeysView(APIView):
    """GET, POST /api/auth/api-keys/ -- the signed-in user's keys to the public API.

    POST {"name", "can_submit", "expires_in_days"} makes one and is the only
    time the key itself is returned. Both need the website's session: a key or
    token can't be used to make another key, so revoking one ends its access.
    """

    authentication_classes = [SessionAuthentication]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(ApiKeySerializer(request.user.api_keys.all(), many=True).data)

    def post(self, request):
        fields = NewApiKeySerializer(data=request.data)
        if not fields.is_valid():
            name, messages = next(iter(fields.errors.items()))
            return Response({"error": f"{name}: {messages[0]}"}, status=status.HTTP_400_BAD_REQUEST)
        try:
            record, key = create_api_key(request.user, **fields.validated_data)
        except TooManyKeys:
            message = (
                f"You can have up to {settings.API_KEYS_MAX_PER_USER} API keys. "
                "Revoke one you no longer use first."
            )
            return Response({"error": message}, status=status.HTTP_400_BAD_REQUEST)
        response = Response(
            {**ApiKeySerializer(record).data, "key": key}, status=status.HTTP_201_CREATED
        )
        response["Cache-Control"] = "no-store"
        return response


class ApiKeyView(APIView):
    """DELETE /api/auth/api-keys/{id}/ -- revoke a key, at once."""

    authentication_classes = [SessionAuthentication]
    permission_classes = [IsAuthenticated]

    def delete(self, request, pk):
        deleted, _ = request.user.api_keys.filter(pk=pk).delete()
        return Response(status=status.HTTP_204_NO_CONTENT if deleted else status.HTTP_404_NOT_FOUND)
