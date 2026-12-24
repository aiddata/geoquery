from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.test import TestCase
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.request import Request
from rest_framework.test import APIRequestFactory
from rest_framework.views import APIView

from public_api.exceptions import public_api_exception_handler
from public_api.throttling import PublicApiThrottle


class PublicApiThrottleTests(TestCase):
    def count(self, user):
        """(scope, cache key) one call by ``user`` is counted under."""
        request = Request(APIRequestFactory().get("/", REMOTE_ADDR="203.0.113.5"))
        request.user = user
        throttle = PublicApiThrottle()
        throttle.allow_request(request, APIView())
        return throttle.scope, throttle.key

    def test_signed_out_callers_are_counted_by_address(self):
        scope, key = self.count(AnonymousUser())
        self.assertEqual(scope, "public_api_anon")
        self.assertIn("203.0.113.5", key)

    def test_accounts_are_counted_by_account(self):
        user = get_user_model().objects.create_user("ana", "ana@example.com", "x")
        scope, key = self.count(user)
        self.assertEqual(scope, "public_api_user")
        self.assertIn(f"user:{user.pk}", key)


class PublicApiExceptionHandlerTests(TestCase):
    def test_wraps_drf_error_in_public_envelope(self):
        response = public_api_exception_handler(NotFound("no such dataset"), context={})

        self.assertEqual(response.status_code, 404)
        self.assertEqual(
            response.data,
            {"error": {"code": 404, "message": "no such dataset"}},
        )

    def test_wraps_multifield_validation_error_without_unwrapping_detail(self):
        response = public_api_exception_handler(
            ValidationError({"email": ["This field is required."]}), context={}
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data["error"]["code"], 400)
        self.assertEqual(
            response.data["error"]["message"],
            {"email": ["This field is required."]},
        )
