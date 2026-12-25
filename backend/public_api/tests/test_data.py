import csv
import io
from unittest.mock import patch
from urllib.parse import urlencode

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.utils import timezone

from accounts.api_keys import create_api_key
from analytics.models import ProcessingOption, Request
from datasets.models import Mapping
from geoquery.testing import ReplicaReadsTestMixin
from mcp_server.tests.factories import World, make_dataset, make_fc

API = "/api/public/v1"
FC = "gB_v6_TST_ADM1"
PRIVATE_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
    serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
).decode()


class ApiCase(ReplicaReadsTestMixin, TestCase):
    def setUp(self):
        cache.clear()  # throttle counts
        self.world = World().fill().simplify()

    def get(self, path, status=200, **kwargs):
        params = kwargs.pop("params", {})
        response = self.client.get(f"{API}/{path}", params, **kwargs)
        self.assertEqual(response.status_code, status, response.content)
        return response


class ReadingTests(ApiCase):
    def data(self, status=200, **params):
        params = {"boundaries": FC, "dataset": "esa_landcover", **params}
        return self.get("data/", status, params=params)

    def test_wide_json_reports_values_units_and_gaps(self):
        body = self.data(extract_type="mean").json()
        self.assertEqual([r["name"] for r in body["rows"]], ["Northshire", "Southshire"])
        self.assertEqual(body["rows"][1]["esa_lc_2015.mean"], 20.0)
        columns = {c["name"]: c for c in body["columns"]}
        self.assertEqual(columns["esa_lc_2020.mean"]["year"], 2020)
        self.assertEqual(columns["esa_lc_2020.mean"]["unprocessed_features"], 1)
        self.assertEqual(body["attribution"]["datasets"][0]["license"], "ESA CCI Data Policy")

    def test_years_narrow_the_columns(self):
        body = self.data(years="2015").json()
        self.assertEqual([c["year"] for c in body["columns"]], [2015])

    def test_csv_long(self):
        response = self.data(output="csv", shape="long")
        self.assertTrue(response["Content-Type"].startswith("text/csv"))
        rows = list(csv.DictReader(io.StringIO(response.content.decode())))
        self.assertEqual(len(rows), 4)
        self.assertEqual({r["year"] for r in rows}, {"2015", "2020"})
        self.assertEqual(rows[0]["boundary"], FC)

    def test_geojson_has_geometry_and_values(self):
        response = self.data(output="geojson")
        self.assertEqual(response["Content-Type"], "application/geo+json")
        feature = response.json()["features"][0]
        self.assertIn(feature["geometry"]["type"], ("Polygon", "MultiPolygon"))
        self.assertEqual(feature["properties"]["esa_lc_2015.mean"], 10.0)

    def test_finished_request(self):
        request = self.world.make_request()
        body = self.get("data/", params={"request_id": str(request.id)}).json()
        self.assertEqual(len(body["rows"]), 2)

    def test_errors_name_endpoints_not_mcp_tools(self):
        message = str(self.data(400, dataset="nope").json()["error"]["message"])
        self.assertIn("datasets/", message)
        self.assertNotIn("search_datasets", message)

    @override_settings(PUBLIC_API_ANON_DATA_MAX_CELLS=3)
    def test_too_large_a_selection_is_refused_before_it_is_read(self):
        with patch("public_api.data.load_payload") as load:
            self.data(400)
        load.assert_not_called()

    def test_every_class_of_a_categorical_extract_counts_as_a_value(self):
        for value, name in enumerate(("forest", "urban", "water")):
            Mapping.objects.create(dataset=self.world.dataset, map_val=value, map_name=name)
        option = ProcessingOption.objects.create(
            dataset=self.world.dataset, short_name="categorical", function="rasterstats_default_categorical",
            active=True, public=True,
        )
        self.world.tasks.clear()
        for fm in self.world.fms:
            self.world.extract(fm, option, self.world.resources[2015], 5.0, name="categorical_forest")
        request = self.world.make_request()

        # 2 features x 1 year x 3 classes
        explore = {"boundaries": FC, "dataset": "esa_landcover", "extract_type": "categorical", "years": "2015"}
        for params in (explore, {"request_id": str(request.id)}):
            with self.subTest(params):
                with override_settings(PUBLIC_API_ANON_DATA_MAX_CELLS=5):
                    body = self.get("data/", 400, params=params).json()
                    self.assertIn("this needs 6", body["error"]["message"])
                with override_settings(PUBLIC_API_ANON_DATA_MAX_CELLS=6):
                    self.get("data/", params=params)

        # The other extract types still count once each.
        with override_settings(PUBLIC_API_ANON_DATA_MAX_CELLS=2):
            self.get("data/", params={**explore, "extract_type": "mean"})

    def test_private_data_is_neither_readable_nor_listed(self):
        self.world.dataset.public = False
        self.world.dataset.save()
        self.data(400)
        self.get("datasets/esa_landcover/", 404)
        self.get("datasets/esa_landcover/resources/", 404)
        self.assertEqual(self.get("available/", params={"boundaries": FC}).json()["datasets"], [])

    def test_signed_out_callers_read_one_boundary_set_at_a_time(self):
        make_fc("second")
        for path in ("data/", "available/"):
            body = self.get(path, 400, params={"boundaries": f"{FC},second", "dataset": "esa_landcover"}).json()
            self.assertIn("Sign in or use an API key to read up to 500", body["error"]["message"])

    @override_settings(PUBLIC_API_ANON_MAX_GEOMETRIES=1)
    def test_signed_out_callers_get_fewer_geometries(self):
        self.data(400, output="geojson")
        self.data(output="csv")

    def test_signed_out_reads_are_limited_apart_from_searches(self):
        for throttle in ("AnonDataThrottle", "AnonDataDayThrottle"):
            cache.clear()
            with self.subTest(throttle), patch(f"public_api.throttling.{throttle}.rate", "1/day", create=True):
                self.data()
                response = self.data(429)
                self.assertIn("Sign in", response.json()["error"]["message"])
                self.assertIn("Retry-After", response)
                self.get("datasets/")

    def test_other_sites_can_read_it_from_the_browser(self):
        path = f"{API}/boundaries/{FC}/"
        for response in (
            self.client.get(path, HTTP_ORIGIN="https://browser.test"),
            self.client.options(
                path, HTTP_ORIGIN="https://browser.test", HTTP_ACCESS_CONTROL_REQUEST_METHOD="GET"
            ),
        ):
            self.assertEqual(response["Access-Control-Allow-Origin"], "*")
            self.assertNotIn("Access-Control-Allow-Credentials", response)

    def test_dataset_detail_and_resources(self):
        detail = self.get("datasets/esa_landcover/").json()
        self.assertEqual([e["name"] for e in detail["extract_types"]], ["count", "mean"])
        self.assertEqual(detail["resource_count"], 2)
        self.assertEqual([r["year"] for r in self.get("datasets/esa_landcover/resources/").json()], [2015, 2020])

    def test_available(self):
        [entry] = self.get("available/", params={"boundaries": FC}).json()["datasets"]
        self.assertEqual((entry["name"], entry["coverage_fraction"]), ("esa_landcover", 1.0))
        self.assertEqual([e["name"] for e in entry["extract_types"]], ["mean"])

    def test_citations(self):
        body = self.get("citations/", params={"datasets": "esa_landcover", "boundaries": FC}).json()
        self.assertIn("Defourny", body["references"])
        self.assertIn("Runfola", body["references"])
        self.get("citations/", 400)
        self.get("citations/", 400, params={"datasets": "nope"})


class ApiKeyTests(ApiCase):
    def setUp(self):
        super().setUp()
        self.user = get_user_model().objects.create_user("ana", "ana@example.com", "x")
        self.record, self.key = create_api_key(self.user, name="Reader")

    def auth(self, key=None):
        return {"HTTP_AUTHORIZATION": f"Api-Key {key or self.key}"}

    def submit(self, status, key):
        body = {
            "name": "From a key", "boundaries": [FC],
            "datasets": [{"name": "esa_landcover", "extract_types": ["mean"]}],
        }
        response = self.client.post(
            f"{API}/requests/", body, content_type="application/json", **self.auth(key)
        )
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def test_a_key_acts_as_its_owner(self):
        me = self.get("me/", **self.auth()).json()
        self.assertEqual((me["email"], me["scopes"]), ("ana@example.com", ["geoquery.read"]))
        self.assertIn("geoqueryApiKey", self.get("schema/").content.decode())

    def test_a_key_that_is_wrong_revoked_expired_or_an_inactive_accounts_is_refused(self):
        self.get("datasets/", 401, **self.auth("gqk_wrong"))
        self.get("datasets/", 401, HTTP_AUTHORIZATION="Api-Key ")
        type(self.record).objects.update(expires_at=timezone.now())
        self.get("datasets/", 401, **self.auth())
        type(self.record).objects.update(expires_at=None)
        self.get("datasets/", **self.auth())
        self.user.is_active = False
        self.user.save()
        self.get("datasets/", 401, **self.auth())
        self.user.is_active = True
        self.user.save()
        self.record.delete()
        self.get("datasets/", 401, **self.auth())

    def test_use_is_noted_but_not_on_every_call(self):
        self.get("datasets/", **self.auth())
        self.record.refresh_from_db()
        first = self.record.last_used_at
        self.assertIsNotNone(first)
        self.get("datasets/", **self.auth())
        self.record.refresh_from_db()
        self.assertEqual(self.record.last_used_at, first)

    @override_settings(PUBLIC_API_ANON_DATA_MAX_CELLS=0)
    def test_a_key_lifts_the_signed_out_limits(self):
        params = {"boundaries": FC, "dataset": "esa_landcover"}
        self.get("data/", 400, params=params)
        with patch("public_api.throttling.AnonDataThrottle.rate", "1/day", create=True):
            for _ in range(3):
                self.get("data/", params=params, **self.auth())

    def test_an_accounts_keys_share_one_allowance(self):
        _, second = create_api_key(self.user, name="Second")
        rates = {"public_api_user": "1/hour", "public_api_anon": "100/hour"}
        with patch("public_api.throttling.PublicApiThrottle.THROTTLE_RATES", rates):
            self.get("datasets/", **self.auth())
            self.get("datasets/", 429, **self.auth(second))

    def test_only_a_key_made_for_it_can_submit(self):
        self.submit(403, self.key)
        self.assertFalse(Request.objects.exists())
        _, submitter = create_api_key(self.user, name="Submitter", can_submit=True)
        created = self.submit(201, submitter)
        self.assertEqual(Request.objects.get(id=created["id"]).user, self.user)

    def test_a_key_is_no_use_outside_the_public_api(self):
        response = self.client.get("/api/auth/api-keys/", **self.auth())
        self.assertEqual(response.status_code, 403)


@override_settings(IDP_OIDC_PRIVATE_KEY=PRIVATE_KEY)
class SignedInTests(ApiCase):
    """With tokens from the real device flow, not a stand-in for one."""

    def setUp(self):
        super().setUp()
        call_command("ensure_api_oidc_client", verbosity=0, stdout=io.StringIO())
        self.user = get_user_model().objects.create_user("ana", "ana@example.com", "x")
        self.token = self.sign_in()["access_token"]
        self.body = {
            "boundaries": [FC], "datasets": [{"name": "esa_landcover", "extract_types": ["mean"]}],
        }

    @staticmethod
    def form_post(client, url, fields):
        return client.post(url, urlencode(fields), content_type="application/x-www-form-urlencoded")

    def sign_in(self, scope="openid geoquery.read geoquery.submit", action="confirm"):
        oauth = "/api/idp/identity/o/api"
        start = {"client_id": "geoquery-python", "scope": scope}
        device = self.form_post(self.client, f"{oauth}/device/code", start).json()
        browser = Client()
        browser.force_login(self.user)
        browser.post(f"/api/idp/identity/o/device?code={device['user_code']}", {"action": action})
        return self.form_post(
            self.client,
            f"{oauth}/token",
            {
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                "client_id": "geoquery-python",
                "device_code": device["device_code"],
            },
        ).json()

    def auth(self, token=None):
        return {"HTTP_AUTHORIZATION": f"Bearer {token or self.token}"}

    def post(self, path, body, status, **auth):
        response = self.client.post(f"{API}/{path}", body, content_type="application/json", **auth)
        self.assertEqual(response.status_code, status, response.content)
        return response.json()

    def test_me(self):
        self.assertEqual(self.get("me/", **self.auth()).json()["email"], "ana@example.com")
        self.get("me/", 401)

    def test_registering_the_client_again_changes_nothing(self):
        call_command("ensure_api_oidc_client", verbosity=0, stdout=io.StringIO())
        self.get("me/", **self.auth())

    def test_a_denied_sign_in_gives_no_token(self):
        self.assertNotIn("access_token", self.sign_in(action="deny"))

    def test_refresh(self):
        tokens = self.sign_in()
        renewed = self.form_post(
            self.client,
            "/api/idp/identity/o/api/token",
            {"grant_type": "refresh_token", "client_id": "geoquery-python",
             "refresh_token": tokens["refresh_token"]},
        ).json()
        self.get("me/", **self.auth(renewed["access_token"]))

    def test_a_bad_token_is_an_error_not_an_anonymous_caller(self):
        self.get("datasets/", 401, **self.auth("nonsense"))

    def test_a_token_in_the_query_string_is_ignored(self):
        self.get("me/", 401, params={"access_token": self.token})

    def test_a_token_without_our_scope_is_refused(self):
        self.get("datasets/", 401, **self.auth(self.sign_in(scope="openid")["access_token"]))

    def test_an_inactive_account_is_refused(self):
        self.user.is_active = False
        self.user.save()
        self.get("me/", 401, **self.auth())

    @override_settings(PUBLIC_API_ANON_DATA_MAX_CELLS=0, PUBLIC_API_ANON_MAX_GEOMETRIES=0)
    def test_an_account_lifts_the_signed_out_limits(self):
        make_fc("second")
        params = {"boundaries": f"{FC},second", "dataset": "esa_landcover", "output": "geojson"}
        self.get("data/", 400, params=params)
        with patch("public_api.throttling.AnonDataThrottle.rate", "1/day", create=True):
            for _ in range(3):
                self.get("data/", params=params, **self.auth())

    @override_settings(PUBLIC_API_DATA_MAX_CELLS=3)
    def test_accounts_have_a_limit_too(self):
        body = self.get(
            "data/", 400, params={"boundaries": FC, "dataset": "esa_landcover"}, **self.auth()
        ).json()
        self.assertIn("submit a request", body["error"]["message"])

    def test_preview_counts_finished_work_and_creates_nothing(self):
        self.post("requests/preview/", self.body, 401)
        body = self.post("requests/preview/", self.body, 200, **self.auth())
        self.assertEqual((body["task_count"], body["tasks_done"], body["can_submit"]), (4, 3, True))
        self.assertFalse(Request.objects.exists())

    def test_submit_then_follow(self):
        created = self.post("requests/", {**self.body, "name": "From a script"}, 201, **self.auth())
        request = Request.objects.get(id=created["id"])
        self.assertEqual((request.source, request.user, request.contact), ("api", self.user, "ana@example.com"))
        self.assertFalse(created["finished"])
        self.assertEqual(self.get(f"requests/{request.id}/").json()["name"], "From a script")
        mine = self.get("requests/", **self.auth()).json()
        self.assertEqual((mine["total"], mine["requests"][0]["id"]), (1, created["id"]))

    def test_years_become_resources(self):
        self.body["datasets"][0]["years"] = [2015]
        self.assertEqual(self.post("requests/preview/", self.body, 200, **self.auth())["task_count"], 2)
        self.body["datasets"][0]["years"] = [1900]
        self.post("requests/preview/", self.body, 400, **self.auth())

    def test_submitting_needs_sign_in_and_the_submit_scope(self):
        body = {**self.body, "name": "x"}
        self.post("requests/", body, 401)
        reader = self.sign_in(scope="geoquery.read")["access_token"]
        self.post("requests/", body, 403, **self.auth(reader))
        self.assertFalse(Request.objects.exists())

    def test_submit_refuses_what_it_could_only_partly_do(self):
        body = {**self.body, "name": "x"}
        body["datasets"] = [*body["datasets"], {"name": "nope"}]
        self.post("requests/", body, 400, **self.auth())
        self.post("requests/", {**self.body, "name": "x", "feature_ids": [999999]}, 400, **self.auth())
        self.assertFalse(Request.objects.exists())

    @override_settings(PUBLIC_API_SUBMIT_MAX_TASKS=1)
    def test_submit_over_the_limit(self):
        self.assertFalse(self.post("requests/preview/", self.body, 200, **self.auth())["can_submit"])
        self.post("requests/", {**self.body, "name": "x"}, 400, **self.auth())

    def test_submissions_are_limited_per_account(self):
        body = {**self.body, "name": "x"}
        with patch("public_api.throttling.SubmitThrottle.rate", "1/hour", create=True):
            self.post("requests/", body, 201, **self.auth())
            self.post("requests/", body, 429, **self.auth())

    def test_catalog_access_follows_the_account(self):
        from catalog.models import Catalog
        from guardian.shortcuts import assign_perm

        hidden = make_dataset("hidden", public=False)
        catalog = Catalog.objects.create(name="Private")
        catalog.datasets.add(hidden)
        assign_perm("access_catalog", self.user, catalog)
        self.get("datasets/hidden/", 404)
        self.get("datasets/hidden/", **self.auth())
