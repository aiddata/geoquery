from datetime import datetime, timedelta, timezone as dt_timezone
from unittest import mock

from allauth.account.models import EmailAddress
from allauth.account.signals import email_confirmed, user_signed_up
from allauth.socialaccount.adapter import get_adapter as get_social_adapter
from allauth.socialaccount.models import SocialAccount, SocialLogin
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser, Group, Permission
from django.contrib.sessions.middleware import SessionMiddleware
from django.test import Client, RequestFactory, TestCase, override_settings
from django.urls import reverse

from accounts.adapter import SocialAccountAdapter
from accounts.claims import claim_requests_for_email, claim_requests_for_user
from accounts.deletion import is_placeholder_email, placeholder_contact
from accounts.features import BETA_FEATURES, CUSTOM_BOUNDARIES, has_feature
from accounts.models import ApiKey, DeletedAccount
from analytics.models import LegacyRequest, Request

User = get_user_model()


def make_user(username, email):
    user = User.objects.create_user(username=username, email=email)
    return user


class ClaimHelperTests(TestCase):
    def setUp(self):
        self.user = make_user("alice", "alice@example.com")

    def test_claims_matching_requests_case_insensitively(self):
        r1 = Request.objects.create(contact="Alice@Example.com", status=1)
        r2 = Request.objects.create(contact="alice@example.com", status=1)
        other = Request.objects.create(contact="bob@example.com", status=1)

        claimed = claim_requests_for_email(self.user, "alice@example.com")

        self.assertEqual(claimed, 2)
        r1.refresh_from_db()
        r2.refresh_from_db()
        other.refresh_from_db()
        self.assertEqual(r1.user, self.user)
        self.assertEqual(r2.user, self.user)
        self.assertIsNone(other.user)

    def test_does_not_reclaim_owned_requests(self):
        other_user = make_user("bob", "bob@example.com")
        r = Request.objects.create(
            contact="alice@example.com", status=1, user=other_user
        )

        claimed = claim_requests_for_email(self.user, "alice@example.com")

        self.assertEqual(claimed, 0)
        r.refresh_from_db()
        self.assertEqual(r.user, other_user)

    def test_blank_email_claims_nothing(self):
        Request.objects.create(contact="alice@example.com", status=1)
        self.assertEqual(claim_requests_for_email(self.user, ""), 0)
        self.assertEqual(claim_requests_for_email(self.user, None), 0)

    def test_claim_for_user_sweeps_only_verified_emails(self):
        EmailAddress.objects.create(
            user=self.user, email="alice@example.com", verified=True, primary=True
        )
        EmailAddress.objects.create(
            user=self.user, email="old@example.com", verified=False
        )
        verified_req = Request.objects.create(contact="alice@example.com", status=1)
        unverified_req = Request.objects.create(contact="old@example.com", status=1)

        claimed = claim_requests_for_user(self.user)

        self.assertEqual(claimed, 1)
        verified_req.refresh_from_db()
        unverified_req.refresh_from_db()
        self.assertEqual(verified_req.user, self.user)
        self.assertIsNone(unverified_req.user)


class ClaimSignalTests(TestCase):
    def setUp(self):
        self.user = make_user("alice", "alice@example.com")

    def test_email_confirmed_triggers_claim(self):
        email_address = EmailAddress.objects.create(
            user=self.user, email="old@example.com", verified=True
        )
        req = Request.objects.create(contact="Old@Example.com", status=1)

        email_confirmed.send(
            sender=EmailAddress, request=None, email_address=email_address
        )

        req.refresh_from_db()
        self.assertEqual(req.user, self.user)

    def test_user_signed_up_claims_provider_verified_emails(self):
        EmailAddress.objects.create(
            user=self.user, email="alice@example.com", verified=True, primary=True
        )
        req = Request.objects.create(contact="alice@example.com", status=1)

        user_signed_up.send(sender=User, request=None, user=self.user)

        req.refresh_from_db()
        self.assertEqual(req.user, self.user)


class MyRequestsViewTests(TestCase):
    def setUp(self):
        self.user = make_user("alice", "alice@example.com")
        EmailAddress.objects.create(
            user=self.user, email="alice@example.com", verified=True, primary=True
        )
        self.url = reverse("my-requests")

    def test_requires_authentication(self):
        response = self.client.get(self.url)
        self.assertIn(response.status_code, (401, 403))

    def test_returns_union_of_claimed_and_email_matched(self):
        claimed = Request.objects.create(
            contact="typo@example.com", status=1, user=self.user
        )
        matched = Request.objects.create(contact="ALICE@example.com", status=1)
        Request.objects.create(contact="bob@example.com", status=1)

        self.client.force_login(self.user)
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        ids = {row["id"] for row in response.json()}
        self.assertEqual(ids, {str(claimed.id), str(matched.id)})

    def test_unverified_email_does_not_match(self):
        EmailAddress.objects.create(
            user=self.user, email="unverified@example.com", verified=False
        )
        Request.objects.create(contact="unverified@example.com", status=1)

        self.client.force_login(self.user)
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [])



class GitHubSignupEmailTests(TestCase):
    """GitHub signup stores only the addresses the user chose."""

    signup_url = "/api/_allauth/browser/v1/auth/provider/signup"

    def sociallogin(self, *addresses, profile_email=""):
        """A GitHub login carrying ``(email, verified, primary)`` addresses."""
        return SocialLogin(
            user=User(email=profile_email),
            account=SocialAccount(provider="github", uid="12345", extra_data={}),
            email_addresses=[
                EmailAddress(email=email, verified=verified, primary=primary)
                for email, verified, primary in addresses
            ],
            provider=get_social_adapter().get_provider(None, "github"),
        )

    def request(self):
        request = RequestFactory().get("/")
        SessionMiddleware(lambda request: None).process_request(request)
        return request

    def start_pending_signup(self, sociallogin):
        session = self.client.session
        session["socialaccount_sociallogin"] = sociallogin.serialize()
        session.save()

    def stored_emails(self):
        user = User.objects.get()
        return {
            address.email: (address.verified, address.primary)
            for address in EmailAddress.objects.filter(user=user)
        }

    def test_drops_noreply_and_unverified_addresses(self):
        sociallogin = self.sociallogin(
            ("alice@example.com", True, True),
            ("12345+alice@users.noreply.github.com", True, False),
            ("unconfirmed@example.com", False, False),
        )

        SocialAccountAdapter().pre_social_login(self.request(), sociallogin)

        self.assertEqual(
            [address.email for address in sociallogin.email_addresses],
            ["alice@example.com"],
        )

    def test_auto_signup_only_with_a_single_address(self):
        adapter = SocialAccountAdapter()
        one = self.sociallogin(("alice@example.com", True, True))
        two = self.sociallogin(
            ("alice@example.com", True, True), ("work@example.org", True, False)
        )

        self.assertTrue(adapter.is_auto_signup_allowed(self.request(), one))
        self.assertFalse(adapter.is_auto_signup_allowed(self.request(), two))

    def test_pending_signup_offers_filtered_addresses(self):
        sociallogin = self.sociallogin(
            ("alice@example.com", True, True),
            ("work@example.org", True, False),
            ("12345+alice@users.noreply.github.com", True, False),
        )
        SocialAccountAdapter().pre_social_login(self.request(), sociallogin)
        self.start_pending_signup(sociallogin)

        response = self.client.get(self.signup_url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [item["email"] for item in response.json()["data"]["email"]],
            ["alice@example.com", "work@example.org"],
        )

    def test_signup_stores_only_selected_addresses(self):
        kept = Request.objects.create(contact="work@example.org", status=1)
        skipped = Request.objects.create(contact="private@example.net", status=1)
        self.start_pending_signup(
            self.sociallogin(
                ("alice@example.com", True, True),
                ("work@example.org", True, False),
                ("private@example.net", True, False),
            )
        )

        response = self.client.post(
            self.signup_url,
            {"email": "work@example.org", "emails": ["alice@example.com"]},
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(
            self.stored_emails(),
            {"work@example.org": (True, True), "alice@example.com": (True, False)},
        )
        self.assertEqual(User.objects.get().email, "work@example.org")
        kept.refresh_from_db()
        skipped.refresh_from_db()
        self.assertEqual(kept.user, User.objects.get())
        self.assertIsNone(skipped.user)

    def test_signup_rejects_addresses_github_did_not_offer(self):
        self.start_pending_signup(
            self.sociallogin(
                ("alice@example.com", True, True), ("work@example.org", True, False)
            )
        )

        response = self.client.post(
            self.signup_url,
            {"email": "alice@example.com", "emails": ["someone@example.net"]},
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertFalse(User.objects.exists())

    def test_typed_address_needs_verification(self):
        self.start_pending_signup(
            self.sociallogin(
                ("alice@example.com", True, True), ("work@example.org", True, False)
            )
        )

        self.client.post(
            self.signup_url,
            {"email": "other@example.net"},
            content_type="application/json",
        )

        self.assertEqual(self.stored_emails(), {"other@example.net": (False, True)})

    def test_auto_signup_ignores_filtered_profile_email(self):
        sociallogin = self.sociallogin(
            ("alice@example.com", True, True),
            profile_email="12345+alice@users.noreply.github.com",
        )
        request = self.request()
        adapter = SocialAccountAdapter()
        adapter.pre_social_login(request, sociallogin)

        user = adapter.save_user(request, sociallogin)

        self.assertEqual(user.email, "alice@example.com")
        self.assertEqual(self.stored_emails(), {"alice@example.com": (True, True)})


class BetaTesterFlagTests(TestCase):
    url = "/api/_allauth/browser/v1/auth/session"

    def flag(self, user):
        self.client.force_login(user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        return response.json()["data"]["user"]["is_beta_tester"]

    def test_false_without_permission(self):
        self.assertIs(self.flag(make_user("alice", "alice@example.com")), False)

    def test_true_with_permission(self):
        user = make_user("bob", "bob@example.com")
        user.user_permissions.add(Permission.objects.get(codename="beta_tester"))

        self.assertIs(self.flag(user), True)

    def test_true_via_group(self):
        user = make_user("carol", "carol@example.com")
        group = Group.objects.create(name="Beta testers")
        group.permissions.add(Permission.objects.get(codename="beta_tester"))
        user.groups.add(group)

        self.assertIs(self.flag(user), True)

    def test_true_for_superuser(self):
        user = User.objects.create_superuser(
            username="root", email="root@example.com", password="x"
        )

        self.assertIs(self.flag(user), True)


class LargeRequestsTests(TestCase):
    """accounts.large_requests lifts the request size limit (accounts.limits)."""

    url = "/api/_allauth/browser/v1/auth/session"

    def flag(self, user):
        self.client.force_login(user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        return response.json()["data"]["user"]["can_submit_large_requests"]

    def test_flag_false_without_permission(self):
        self.assertIs(self.flag(make_user("alice", "alice@example.com")), False)

    def test_flag_true_with_permission(self):
        user = make_user("bob", "bob@example.com")
        user.user_permissions.add(Permission.objects.get(codename="large_requests"))

        self.assertIs(self.flag(user), True)

    def test_flag_true_via_group(self):
        user = make_user("carol", "carol@example.com")
        group = Group.objects.create(name="Large requests")
        group.permissions.add(Permission.objects.get(codename="large_requests"))
        user.groups.add(group)

        self.assertIs(self.flag(user), True)

    def test_limit_is_the_setting_unless_the_permission_lifts_it(self):
        from django.conf import settings

        from accounts.limits import request_feature_limit

        user = make_user("dan", "dan@example.com")
        self.assertEqual(request_feature_limit(None), settings.REQUEST_MAX_FEATURES)
        self.assertEqual(request_feature_limit(AnonymousUser()), settings.REQUEST_MAX_FEATURES)
        self.assertEqual(request_feature_limit(user), settings.REQUEST_MAX_FEATURES)

        user.user_permissions.add(Permission.objects.get(codename="large_requests"))
        user = User.objects.get(pk=user.pk)  # drop the cached permission set
        self.assertIsNone(request_feature_limit(user))

        root = User.objects.create_superuser(username="root", email="root@example.com", password="x")
        self.assertIsNone(request_feature_limit(root))

    def test_config_gives_the_limit(self):
        from django.conf import settings

        response = self.client.get("/api/config/")

        self.assertEqual(response.json()["request_max_features"], settings.REQUEST_MAX_FEATURES)


class HasFeatureTests(TestCase):
    def test_beta_feature_requires_beta_tester(self):
        user = make_user("alice", "alice@example.com")
        self.assertFalse(has_feature(None, CUSTOM_BOUNDARIES))
        self.assertFalse(has_feature(AnonymousUser(), CUSTOM_BOUNDARIES))
        self.assertFalse(has_feature(user, CUSTOM_BOUNDARIES))

        user.user_permissions.add(Permission.objects.get(codename="beta_tester"))
        user = User.objects.get(pk=user.pk)  # drop the cached permission set
        self.assertTrue(has_feature(user, CUSTOM_BOUNDARIES))

    def test_released_feature_is_open_to_everyone(self):
        with mock.patch("accounts.features.BETA_FEATURES", frozenset()):
            self.assertTrue(has_feature(None, CUSTOM_BOUNDARIES))
            self.assertTrue(has_feature(AnonymousUser(), CUSTOM_BOUNDARIES))

    def test_config_lists_beta_features(self):
        response = self.client.get("/api/config/")

        self.assertEqual(response.json()["beta_features"], sorted(BETA_FEATURES))


def make_legacy_request(oid, contact, **overrides):
    fields = {
        "id": oid,
        "contact": contact,
        "custom_name": "Legacy request",
        "submit_time": datetime(2018, 5, 1, tzinfo=dt_timezone.utc),
        "complete_time": datetime(2018, 5, 1, 1, tzinfo=dt_timezone.utc),
        "boundary_title": "Kenya ADM1",
        "boundary_name": "ken_adm1_gadm28",
        "boundary_group": "ken_gadm28",
        "dataset_titles": ["Population"],
        "dataset_count": 1,
        "data": {},
    }
    fields.update(overrides)
    return LegacyRequest.objects.create(**fields)


class LegacyClaimTests(TestCase):
    def setUp(self):
        self.user = make_user("alice", "alice@example.com")

    def test_claims_legacy_requests_case_insensitively(self):
        legacy = make_legacy_request("a" * 24, "Alice@Example.com")
        other = make_legacy_request("b" * 24, "bob@example.com")

        claimed = claim_requests_for_email(self.user, "alice@example.com")

        self.assertEqual(claimed, 1)
        legacy.refresh_from_db()
        other.refresh_from_db()
        self.assertEqual(legacy.user, self.user)
        self.assertIsNone(other.user)

    def test_does_not_reclaim_owned_legacy_requests(self):
        bob = make_user("bob", "bob@example.com")
        make_legacy_request("c" * 24, "alice@example.com", user=bob)

        self.assertEqual(claim_requests_for_email(self.user, "alice@example.com"), 0)

    def test_count_sums_current_and_legacy(self):
        Request.objects.create(contact="alice@example.com", status=1)
        make_legacy_request("d" * 24, "alice@example.com")

        self.assertEqual(claim_requests_for_email(self.user, "alice@example.com"), 2)


class ThemePreferenceTests(TestCase):
    session_url = "/api/_allauth/browser/v1/auth/session"
    url = "/api/auth/preferences/"

    def setUp(self):
        self.user = make_user("dana", "dana@example.com")

    def session_theme(self):
        response = self.client.get(self.session_url)
        self.assertEqual(response.status_code, 200)
        # allauth leaves None fields out, so "never chosen" is a missing key
        return response.json()["data"]["user"].get("theme")

    def test_null_until_chosen(self):
        self.client.force_login(self.user)
        self.assertIsNone(self.session_theme())

    def test_saved_and_returned_in_the_session(self):
        self.client.force_login(self.user)
        response = self.client.patch(self.url, {"theme": "dark"}, content_type="application/json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"theme": "dark"})
        self.user.refresh_from_db()
        self.assertEqual(self.user.theme, "dark")
        self.assertEqual(self.session_theme(), "dark")

    def test_system_is_a_choice(self):
        self.client.force_login(self.user)
        self.client.patch(self.url, {"theme": "system"}, content_type="application/json")
        self.assertEqual(self.session_theme(), "system")

    def test_rejects_an_unknown_theme(self):
        self.client.force_login(self.user)
        response = self.client.patch(self.url, {"theme": "sepia"}, content_type="application/json")
        self.assertEqual(response.status_code, 400)
        self.user.refresh_from_db()
        self.assertIsNone(self.user.theme)

    def test_signed_out_is_refused(self):
        response = self.client.patch(self.url, {"theme": "dark"}, content_type="application/json")
        self.assertIn(response.status_code, (401, 403))

    def test_needs_the_csrf_token(self):
        from django.test import Client

        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        response = client.patch(self.url, {"theme": "dark"}, content_type="application/json")
        self.assertEqual(response.status_code, 403)


class AccountDeletionTests(TestCase):
    """GEO-92: deleting an account keeps its requests, anonymized."""

    url = "/api/auth/account/"

    def setUp(self):
        self.user = make_user("alice", "alice@example.org")
        EmailAddress.objects.create(
            user=self.user, email="alice@example.org", verified=True, primary=True
        )
        EmailAddress.objects.create(user=self.user, email="alice@uni.edu", verified=True)
        EmailAddress.objects.create(user=self.user, email="maybe@other.org", verified=False)
        SocialAccount.objects.create(user=self.user, provider="github", uid="123")

    def delete(self, confirm="alice@example.org", client=None):
        client = client or self.client
        return client.delete(self.url, {"confirm": confirm}, content_type="application/json")

    def test_deletes_the_account_and_keeps_its_requests_anonymized(self):
        owned = Request.objects.create(contact="Alice@Example.org", user=self.user, status=1)
        # Unclaimed, under a verified address of hers: hers too
        unclaimed = Request.objects.create(contact="alice@uni.edu", status=1)
        # Under an address she never verified: not provably hers
        unverified = Request.objects.create(contact="maybe@other.org", status=1)
        other = Request.objects.create(contact="bob@example.org", status=1)
        self.client.force_login(self.user)

        response = self.delete()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"requests_anonymized": 2})
        self.assertFalse(User.objects.filter(pk=self.user.pk).exists())
        self.assertFalse(EmailAddress.objects.filter(user_id=self.user.pk).exists())
        self.assertFalse(SocialAccount.objects.filter(user_id=self.user.pk).exists())

        record = DeletedAccount.objects.get()
        self.assertEqual(record.requests_anonymized, 2)
        for request, contact in [
            (owned, f"DELETEDUSER{record.pk}@Example.org"),
            (unclaimed, f"DELETEDUSER{record.pk}@uni.edu"),
            (unverified, "maybe@other.org"),
            (other, "bob@example.org"),
        ]:
            request.refresh_from_db()
            self.assertEqual(request.contact, contact)
            self.assertIsNone(request.user)

    def test_signs_out_every_session(self):
        from django.contrib.sessions.models import Session
        from django.test import Client

        elsewhere = Client()
        elsewhere.force_login(self.user)
        bystander = make_user("bob", "bob@example.org")
        theirs = Client()
        theirs.force_login(bystander)
        self.client.force_login(self.user)
        self.assertEqual(Session.objects.count(), 3)

        self.delete()

        self.assertEqual(Session.objects.count(), 1)
        self.assertEqual(
            self.client.patch("/api/auth/preferences/", {"theme": "dark"}, content_type="application/json").status_code,
            403,
        )
        self.assertEqual(
            theirs.patch("/api/auth/preferences/", {"theme": "dark"}, content_type="application/json").status_code,
            200,
        )

    def test_each_deleted_account_gets_its_own_number(self):
        bob = make_user("bob", "bob@example.org")
        Request.objects.create(contact="alice@example.org", user=self.user, status=1)
        Request.objects.create(contact="alice@example.org", user=self.user, status=1)
        Request.objects.create(contact="bob@example.org", user=bob, status=1)

        self.user.delete()
        bob.delete()

        alice_record, bob_record = DeletedAccount.objects.order_by("pk")
        self.assertNotEqual(alice_record.pk, bob_record.pk)
        self.assertEqual(
            sorted(Request.objects.values_list("contact", flat=True)),
            sorted(
                [f"DELETEDUSER{alice_record.pk}@example.org"] * 2
                + [f"DELETEDUSER{bob_record.pk}@example.org"]
            ),
        )

    def test_deleting_in_the_admin_anonymizes_too(self):
        request = Request.objects.create(contact="alice@example.org", user=self.user, status=1)
        User.objects.filter(pk=self.user.pk).delete()
        request.refresh_from_db()
        self.assertTrue(request.contact.startswith("DELETEDUSER"))

    def test_request_without_a_contact_is_left_alone(self):
        request = Request.objects.create(contact=None, user=self.user, status=1)
        self.user.delete()
        request.refresh_from_db()
        self.assertIsNone(request.contact)
        self.assertEqual(DeletedAccount.objects.get().requests_anonymized, 0)

    def test_legacy_requests_lose_their_owner_but_keep_their_contact(self):
        legacy = LegacyRequest.objects.create(
            id="a" * 24,
            contact="alice@example.org",
            custom_name="old",
            submit_time=datetime(2019, 1, 1, tzinfo=dt_timezone.utc),
            complete_time=datetime(2019, 1, 2, tzinfo=dt_timezone.utc),
            boundary_title="t",
            boundary_name="n",
            boundary_group="g",
            data={},
            user=self.user,
        )
        self.user.delete()
        legacy.refresh_from_db()
        self.assertEqual(legacy.contact, "alice@example.org")
        self.assertIsNone(legacy.user)

    def test_deletes_history_links_for_her_addresses(self):
        from datetime import timedelta

        from django.utils import timezone

        from analytics.models import RequestToken

        later = timezone.now() + timedelta(days=30)
        RequestToken.create_for_email("Alice@example.org", later)
        RequestToken.create_for_email("alice@uni.edu", later)
        RequestToken.create_for_email("bob@example.org", later)

        self.user.delete()

        self.assertEqual(list(RequestToken.objects.values_list("email", flat=True)), ["bob@example.org"])

    def test_confirmation_must_be_the_accounts_email(self):
        self.client.force_login(self.user)
        for confirm in ["", "alice", "alice@uni.edu"]:
            self.assertEqual(self.delete(confirm).status_code, 400)
        self.assertTrue(User.objects.filter(pk=self.user.pk).exists())
        self.assertEqual(self.delete(" ALICE@example.org ").status_code, 200)

    def test_needs_a_signed_in_user(self):
        self.assertEqual(self.delete().status_code, 403)

    def test_staff_cannot_delete_themselves_here(self):
        self.user.is_staff = True
        self.user.save()
        self.client.force_login(self.user)
        self.assertEqual(self.delete().status_code, 403)
        self.assertTrue(User.objects.filter(pk=self.user.pk).exists())


class PlaceholderEmailTests(TestCase):
    """A deleted account's placeholder can't be used to reach its requests."""

    def test_recognizes_placeholders(self):
        for email in ["DELETEDUSER1@example.org", "deleteduser42@x.edu", " DeletedUser7 ", "DELETEDUSER3"]:
            self.assertTrue(is_placeholder_email(email), email)
        for email in ["deleteduser@example.org", "deleteduserX1@example.org", "mydeleteduser1@x.org", "", None]:
            self.assertFalse(is_placeholder_email(email), email)

    def test_placeholder_contact_keeps_the_domain(self):
        self.assertEqual(placeholder_contact(5, "a.b@sub.example.org"), "DELETEDUSER5@sub.example.org")
        self.assertEqual(placeholder_contact(5, "no-at-sign"), "DELETEDUSER5")

    def test_database_pattern_matches_placeholders_only(self):
        from accounts.deletion import PLACEHOLDER_PATTERN

        for contact in ["DELETEDUSER1@example.org", "deleteduser22@x.edu", "alice@example.org", "deleteduser@x.org"]:
            Request.objects.create(contact=contact, status=1)
        self.assertEqual(
            sorted(Request.objects.filter(contact__iregex=PLACEHOLDER_PATTERN).values_list("contact", flat=True)),
            ["DELETEDUSER1@example.org", "deleteduser22@x.edu"],
        )

    def test_cannot_be_claimed(self):
        user = make_user("eve", "eve@example.org")
        request = Request.objects.create(contact="DELETEDUSER1@example.org", status=1)
        self.assertEqual(claim_requests_for_email(user, "deleteduser1@example.org"), 0)
        request.refresh_from_db()
        self.assertIsNone(request.user)

    def test_cannot_get_a_history_link(self):
        from django.core.cache import cache

        cache.clear()
        with mock.patch("analytics.views.GeoEmail") as email:
            response = self.client.post(
                "/api/analytics/request-token/",
                {"email": "deleteduser1@example.org"},
                content_type="application/json",
            )
        self.assertEqual(response.status_code, 400)
        email.assert_not_called()

    def test_cannot_be_added_to_an_account(self):
        from django.core.exceptions import ValidationError

        from accounts.adapter import AccountAdapter

        with self.assertRaises(ValidationError):
            AccountAdapter().clean_email("DELETEDUSER1@example.org")
        self.assertEqual(AccountAdapter().clean_email("eve@example.org"), "eve@example.org")


class ApiKeyViewTests(TestCase):
    URL = "/api/auth/api-keys/"

    def setUp(self):
        self.user = User.objects.create_user("ana", "ana@example.com", "x")
        self.client.force_login(self.user)

    def make(self, status=201, **body):
        response = self.client.post(
            self.URL, {"name": "Laptop", **body}, content_type="application/json"
        )
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def test_the_key_is_shown_once_and_stored_only_as_a_hash(self):
        made = self.make()
        self.assertTrue(made["key"].startswith(made["start"]))
        [listed] = self.client.get(self.URL).json()
        self.assertNotIn("key", listed)
        self.assertNotIn("key_hash", listed)
        self.assertEqual((listed["name"], listed["can_submit"], listed["expires_at"]), ("Laptop", False, None))
        self.assertNotIn(made["key"], str(ApiKey.objects.values().get()))

    def test_expiry_and_submitting_are_chosen_when_it_is_made(self):
        made = self.make(can_submit=True, expires_in_days=30)
        record = ApiKey.objects.get(id=made["id"])
        self.assertTrue(record.can_submit)
        self.assertAlmostEqual(
            record.expires_at, record.created_at + timedelta(days=30), delta=timedelta(minutes=1)
        )
        self.make(400, expires_in_days=0)
        self.make(400, name="")

    @override_settings(API_KEYS_MAX_PER_USER=1)
    def test_keys_are_capped_per_account(self):
        self.make()
        self.assertIn("up to 1", self.make(400)["error"])

    def test_revoking_is_limited_to_your_own(self):
        made = self.make()
        other = Client()
        other.force_login(User.objects.create_user("bo", "bo@example.com", "x"))
        self.assertEqual(other.get(self.URL).json(), [])
        self.assertEqual(other.delete(f"{self.URL}{made['id']}/").status_code, 404)
        self.assertEqual(self.client.delete(f"{self.URL}{made['id']}/").status_code, 204)
        self.assertFalse(ApiKey.objects.exists())

    def test_making_one_needs_the_session_and_its_csrf_token(self):
        self.assertEqual(Client().post(self.URL, {"name": "x"}).status_code, 403)
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(self.user)
        self.assertEqual(strict.post(self.URL, {"name": "x"}).status_code, 403)
        self.assertFalse(ApiKey.objects.exists())

    def test_deleting_the_account_deletes_its_keys(self):
        self.make()
        self.user.delete()
        self.assertFalse(ApiKey.objects.exists())
