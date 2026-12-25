import uuid
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase, override_settings
from django.urls import reverse

from analytics.models import Request
from geoquery.testing import ReplicaReadsTestMixin


class BetaGateTests(ReplicaReadsTestMixin, TestCase):
    """/viz's data endpoints and the notebook exports are beta features."""

    def setUp(self):
        self.req = Request.objects.create(contact="a@example.com", status=1)
        self.urls = {
            "request-data": reverse("visualize:request-data", args=[self.req.id]),
            "explore-available": reverse("visualize:explore-available") + "?fc=1",
            "explore-data": reverse("visualize:explore-data") + "?fc=1&po=1",
            "request-export": reverse("visualize:request-export", args=[self.req.id])
            + "?format=colab",
        }

    def sign_in_beta_tester(self):
        user = get_user_model().objects.create_user(
            username="tester", email="tester@example.com"
        )
        user.user_permissions.add(Permission.objects.get(codename="beta_tester"))
        self.client.force_login(user)

    def test_rejected_without_beta_access(self):
        plain = get_user_model().objects.create_user(
            username="plain", email="plain@example.com"
        )
        for signed_in in (False, True):
            if signed_in:
                self.client.force_login(plain)
            for name, url in self.urls.items():
                with self.subTest(name=name, signed_in=signed_in):
                    self.assertEqual(self.client.get(url).status_code, 403)

    @mock.patch("visualize.views.build_request_data", return_value={})
    @mock.patch("visualize.views.build_explore_available", return_value=[])
    @mock.patch("visualize.views.build_explore_data", return_value={})
    def test_viz_endpoints_open_to_beta_testers(self, *_):
        self.sign_in_beta_tester()

        for name in ("request-data", "explore-available", "explore-data"):
            with self.subTest(name=name):
                self.assertEqual(self.client.get(self.urls[name]).status_code, 200)

    @override_settings(DOWNLOAD_BASE_URL="http://dl.test")
    @mock.patch("visualize.views.GistExporter")
    def test_notebook_export_open_to_beta_testers(self, exporter):
        exporter.return_value.export.return_value = "https://colab.test/x"
        self.sign_in_beta_tester()

        response = self.client.get(self.urls["request-export"])

        self.assertEqual(response.status_code, 302)

    @mock.patch("visualize.views.build_selection_data", return_value={"progress": {"pending": 0}})
    def test_selection_data_is_a_beta_feature(self, _):
        url = reverse("visualize:selection-data")
        body = {"fcIds": [1], "featureIds": [1], "datasets": [{"datasetName": "x"}]}

        self.assertEqual(self.client.post(url, body, content_type="application/json").status_code, 403)
        self.sign_in_beta_tester()
        self.assertEqual(self.client.post(url, body, content_type="application/json").status_code, 200)

    @mock.patch("visualize.views.build_selection_data", return_value={})
    def test_selection_data_needs_a_selection_and_a_cart(self, build):
        self.sign_in_beta_tester()
        url = reverse("visualize:selection-data")

        for body in (
            {"fcIds": [1], "featureIds": [1], "datasets": []},
            {"fcIds": [], "featureIds": [1], "datasets": [{"datasetName": "x"}]},
            {"fcIds": ["a"], "featureIds": [1], "datasets": [{"datasetName": "x"}]},
            {"fcIds": [1], "featureIds": [1], "datasets": ["x"]},
            {"fcIds": [1], "featureIds": [1], "datasets": [{"datasetName": "x"}], "columns": "a.mean"},
            {"fcIds": [1], "featureIds": [1], "datasets": [{"datasetName": "x"}], "columns": [1]},
            {"fcIds": [1], "featureIds": [1], "datasets": [{"datasetName": "x"}], "valuesOnly": True},
            # Whole sets with no features (here, a set that doesn't exist)
            {"fcIds": [1], "datasets": [{"datasetName": "x"}]},
        ):
            with self.subTest(body=body):
                response = self.client.post(url, body, content_type="application/json")
                self.assertEqual(response.status_code, 400)
        build.assert_not_called()

    @mock.patch("visualize.views.build_selection_data", return_value={"columns": []})
    def test_selection_data_only_passes_visible_boundary_sets(self, build):
        from features.models import FeatureCollection

        visible = FeatureCollection.objects.create(name="shown", path="/x", active=True, public=True)
        self.sign_in_beta_tester()

        response = self.client.post(
            reverse("visualize:selection-data"),
            {"fcIds": [visible.id, 999999], "featureIds": [5], "datasets": [{"datasetName": "x"}]},
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        _, fc_ids, feature_ids, datasets = build.call_args.args
        self.assertEqual(fc_ids, [visible.id])
        self.assertEqual(feature_ids, [5])
        self.assertEqual(datasets, [{"datasetName": "x"}])
        self.assertIsNone(build.call_args.kwargs["columns"])

    @mock.patch("visualize.views.build_selection_data", return_value={"columns": []})
    def test_selection_data_passes_the_columns_asked_for(self, build):
        from features.models import FeatureCollection

        fc = FeatureCollection.objects.create(name="shown3", path="/x", active=True, public=True)
        self.sign_in_beta_tester()

        self.client.post(
            reverse("visualize:selection-data"),
            {"fcIds": [fc.id], "featureIds": [5], "datasets": [{"datasetName": "x"}], "columns": ["r.mean"]},
            content_type="application/json",
        )

        self.assertEqual(build.call_args.kwargs["columns"], ["r.mean"])
        self.assertFalse(build.call_args.kwargs["values_only"])

    @mock.patch("visualize.views.compute_selection")
    @mock.patch("visualize.views.build_selection_data", return_value={"features": {}})
    def test_selection_values_only_returns_just_the_values(self, build, compute):
        from features.models import FeatureCollection

        fc = FeatureCollection.objects.create(name="shown4", path="/x", active=True, public=True)
        self.sign_in_beta_tester()

        response = self.client.post(
            reverse("visualize:selection-data"),
            {"fcIds": [fc.id], "featureIds": [5], "datasets": [{"datasetName": "x"}], "columns": ["r.mean"],
             "valuesOnly": True, "compute": True},
            content_type="application/json",
        )

        self.assertEqual(response.json(), {"features": {}})
        self.assertTrue(build.call_args.kwargs["values_only"])
        compute.delay.assert_not_called()

    @mock.patch("visualize.views.build_selection_data", return_value={"columns": []})
    def test_whole_sets_are_sent_as_set_ids_alone(self, build):
        from features.models import FeatMap, Feature, FeatureCollection

        shown = FeatureCollection.objects.create(name="whole", path="/x-whole", active=True, public=True)
        hidden = FeatureCollection.objects.create(name="hidden-whole", path="/x-hidden-whole", active=True, public=False)
        first = Feature.objects.create(shape="POINT(0 0)")
        second = Feature.objects.create(shape="POINT(1 1)")
        FeatMap.objects.create(fc=shown, geom=second)
        FeatMap.objects.create(fc=shown, geom=first)
        FeatMap.objects.create(fc=hidden, geom=Feature.objects.create(shape="POINT(2 2)"))
        self.sign_in_beta_tester()

        response = self.client.post(
            reverse("visualize:selection-data"),
            {"fcIds": [shown.id, hidden.id], "datasets": [{"datasetName": "x"}]},
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        _, fc_ids, feature_ids, _ = build.call_args.args
        self.assertEqual(fc_ids, [shown.id])
        self.assertEqual(feature_ids, sorted([first.id, second.id]))

    @mock.patch("visualize.views.build_selection_data", return_value={"names": {"5": "Five"}})
    def test_names_only_returns_just_the_names(self, build):
        from features.models import FeatureCollection

        fc = FeatureCollection.objects.create(name="shown6", path="/x", active=True, public=True)
        self.sign_in_beta_tester()

        response = self.client.post(
            reverse("visualize:selection-data"),
            {"fcIds": [fc.id], "featureIds": [5], "datasets": [{"datasetName": "x"}], "namesOnly": True},
            content_type="application/json",
        )

        self.assertEqual(response.json(), {"names": {"5": "Five"}})
        self.assertTrue(build.call_args.kwargs["names_only"])

    @mock.patch("visualize.views.compute_selection")
    @mock.patch(
        "visualize.views.build_selection_data",
        return_value={"progress": {"total": 4, "done": 1, "failed": 0, "pending": 3}, "unavailable": []},
    )
    def test_selection_progress_only_counts_without_queueing(self, build, compute):
        from features.models import FeatureCollection

        fc = FeatureCollection.objects.create(name="shown5", path="/x", active=True, public=True)
        self.sign_in_beta_tester()

        response = self.client.post(
            reverse("visualize:selection-data"),
            {"fcIds": [fc.id], "featureIds": [5], "datasets": [{"datasetName": "x"}],
             "progressOnly": True, "compute": True},
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["progress"]["done"], 1)
        self.assertNotIn("computing", response.json())
        self.assertTrue(build.call_args.kwargs["progress_only"])
        compute.delay.assert_not_called()

    @mock.patch("visualize.views.compute_selection")
    @mock.patch("visualize.views.build_selection_data")
    def test_selection_data_queues_pending_work_only_when_asked(self, build, compute):
        from features.models import FeatureCollection

        fc = FeatureCollection.objects.create(name="shown2", path="/x", active=True, public=True)
        self.sign_in_beta_tester()
        url = reverse("visualize:selection-data")
        datasets = [{"datasetName": "x"}, {"datasetName": "y", "kwargs": {"f": 1}}]

        cases = [(True, 3, True), (False, 3, False), (True, 0, False)]
        for ask, pending, queued in cases:
            with self.subTest(compute=ask, pending=pending):
                compute.reset_mock()
                build.return_value = {"progress": {"pending": pending}}
                body = {"fcIds": [fc.id], "featureIds": [5], "datasets": datasets, "compute": ask}
                response = self.client.post(url, body, content_type="application/json")
                self.assertEqual(response.json()["computing"], queued)
                self.assertEqual(compute.delay.called, queued)
        # Datasets with custom options aren't computed before submitting
        compute.reset_mock()
        build.return_value = {"progress": {"pending": 1}}
        self.client.post(
            url, {"fcIds": [fc.id], "featureIds": [5], "datasets": datasets, "compute": True},
            content_type="application/json",
        )
        self.assertEqual(compute.delay.call_args.args[2], [{"datasetName": "x"}])

    def test_missing_request_is_still_gated_first(self):
        url = reverse("visualize:request-data", args=[uuid.uuid4()])

        self.assertEqual(self.client.get(url).status_code, 403)
