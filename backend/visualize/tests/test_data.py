from django.contrib.gis.geos import Point
from django.test import TestCase

from analytics.models import (
    ExtractData, ExtractTask, ExtractTaskBuildProgress, ProcessingOption, Request, RequestMap,
)
from analytics.tests.extract_helpers import reset_feature_shape
from datasets.models import Dataset, DatasetResource
from features.models import FeatMap, Feature, FeatureCollection
from geoquery.testing import ReplicaReadsTestMixin
from django.contrib.auth import get_user_model

from visualize.data import (
    build_explore_available,
    build_explore_data,
    build_explore_values,
    build_request_data,
    build_selection_data,
)


class VisualizeDataTestCase(ReplicaReadsTestMixin, TestCase):
    """build_request_data / build_explore_data / build_explore_available against
    the resource_ids/*_values array schema (see analytics.models.ExtractTask/
    ExtractData docstrings for the position-alignment invariant these queries
    reconstruct one-row-per-resource from via unnest(...) WITH ORDINALITY).
    """

    @classmethod
    def setUpTestData(cls):
        cls.dataset = Dataset.objects.create(
            name="ds1", path="/data/ds1", active=True, short_name="DS1", title="Dataset One",
        )
        cls.po = ProcessingOption.objects.create(
            dataset=cls.dataset,
            short_name="mean",
            description="units: mm",
            function="rasterstats_default_mean",
            active=True,
        )
        cls.fc = FeatureCollection.objects.create(name="fc1", path="/data/fc1", active=True)
        cls.feature = Feature.objects.create(shape=Point(0, 0))
        cls.fm = FeatMap.objects.create(
            fc=cls.fc, geom=cls.feature, name="Feature A", attr={"iso": "ABC"}
        )

    def _make_request(self, *tasks):
        req = Request.objects.create(contact="a@example.com", source="web_custom", status=1, data={})
        RequestMap.objects.bulk_create(
            RequestMap(request=req, task_id=t.id, dataset_id=self.dataset.id) for t in tasks
        )
        return req

    # --- standard (1-element resource_ids) task -----------------------------

    def test_build_request_data_standard_task(self):
        resource = DatasetResource.objects.create(
            dataset=self.dataset, name="ds1-r1", label="Jan 2020", path="r1.tif"
        )
        task = ExtractTask.objects.create(
            resource_ids=[resource.id], dataset_id=self.dataset.id, fm=self.fm, po=self.po, status=1,
        )
        ExtractData.objects.create(
            extract_task=task, dataset_id=self.dataset.id, name="mean",
            float_values=[12.5],
        )
        ExtractData.objects.create(
            extract_task=task, dataset_id=self.dataset.id, name="count",
            int_values=[5],
        )
        req = self._make_request(task)

        result = build_request_data(req)

        self.assertEqual(result["columns"], ["ds1-r1.count", "ds1-r1.mean"])
        self.assertEqual(result["col_groups"], {"ds1-r1": ["ds1-r1.count", "ds1-r1.mean"]})
        self.assertEqual(result["col_temporal"], {"ds1-r1.mean": "Jan 2020", "ds1-r1.count": "Jan 2020"})
        self.assertEqual(
            result["col_dataset_titles"],
            {"ds1-r1.mean": "DS1", "ds1-r1.count": "DS1"},
        )
        self.assertEqual(result["col_descriptions"], {"ds1-r1.mean": "units: mm", "ds1-r1.count": "units: mm"})

        feature_record = result["features"][str(self.feature.id)]
        self.assertEqual(feature_record["name"], "Feature A")
        self.assertEqual(feature_record["boundary.iso"], "ABC")
        self.assertEqual(feature_record["ds1-r1.mean"], 12.5)
        self.assertIsInstance(feature_record["ds1-r1.mean"], float)
        self.assertEqual(feature_record["ds1-r1.count"], 5)
        self.assertIsInstance(feature_record["ds1-r1.count"], int)

        self.assertEqual(result["request_id"], str(req.id))
        self.assertEqual(result["bbox"], [0.0, 0.0, 0.0, 0.0])

    # --- grouped multi-resource task: N values -> N attributed entries ------

    def test_build_request_data_grouped_task_attributes_each_resource(self):
        resources = [
            DatasetResource.objects.create(
                dataset=self.dataset, name=f"ds1-grp-{i}", label=f"2020-{i:02d}", path=f"g{i}.tif"
            )
            for i in (1, 2, 3)
        ]
        task = ExtractTask.objects.create(
            resource_ids=[r.id for r in resources],
            dataset_id=self.dataset.id, fm=self.fm, po=self.po, status=1,
        )
        ExtractData.objects.create(
            extract_task=task, dataset_id=self.dataset.id, name="mean",
            float_values=[10.0, 20.0, 30.0],
        )
        req = self._make_request(task)

        result = build_request_data(req)

        # Each of the 3 resource_ids positions must land as its own column,
        # attributed to its own DatasetResource's name -- not merged/overwritten.
        self.assertEqual(
            result["columns"],
            ["ds1-grp-1.mean", "ds1-grp-2.mean", "ds1-grp-3.mean"],
        )
        feature_record = result["features"][str(self.feature.id)]
        self.assertEqual(feature_record["ds1-grp-1.mean"], 10.0)
        self.assertEqual(feature_record["ds1-grp-2.mean"], 20.0)
        self.assertEqual(feature_record["ds1-grp-3.mean"], 30.0)
        self.assertEqual(
            result["col_temporal"],
            {"ds1-grp-1.mean": "2020-01", "ds1-grp-2.mean": "2020-02", "ds1-grp-3.mean": "2020-03"},
        )

    def test_build_request_data_keeps_only_the_requested_positions(self):
        # A request for two months links the bucket's task, which holds all
        # three; the visualization shows only the months asked for.
        resources = [
            DatasetResource.objects.create(
                dataset=self.dataset, name=f"ds1-req-{i}", path=f"q{i}.tif"
            )
            for i in (1, 2, 3)
        ]
        task = ExtractTask.objects.create(
            resource_ids=[r.id for r in resources],
            dataset_id=self.dataset.id, fm=self.fm, po=self.po, status=1,
        )
        ExtractData.objects.create(
            extract_task=task, dataset_id=self.dataset.id, name="mean",
            float_values=[10.0, 20.0, 30.0],
        )
        req = self._make_request(task)
        req.data = {"datasets": [{"dataset_name": "ds1", "resource_ids": [resources[0].id, resources[2].id]}]}
        req.save(update_fields=["data"])

        result = build_request_data(req)

        self.assertEqual(result["columns"], ["ds1-req-1.mean", "ds1-req-3.mean"])

    def test_build_request_data_grouped_task_with_null_position(self):
        # A NULL position in a completed task is nodata, and must come back
        # as None, not be dropped or mistakenly attributed to a neighboring
        # resource.
        resources = [
            DatasetResource.objects.create(
                dataset=self.dataset, name=f"ds1-null-{i}", path=f"n{i}.tif"
            )
            for i in (1, 2)
        ]
        task = ExtractTask.objects.create(
            resource_ids=[r.id for r in resources],
            dataset_id=self.dataset.id, fm=self.fm, po=self.po, status=1,
        )
        ExtractData.objects.create(
            extract_task=task, dataset_id=self.dataset.id, name="mean",
            float_values=[None, 7.5],
        )
        req = self._make_request(task)

        result = build_request_data(req)

        feature_record = result["features"][str(self.feature.id)]
        self.assertIsNone(feature_record["ds1-null-1.mean"])
        self.assertEqual(feature_record["ds1-null-2.mean"], 7.5)

    def test_build_request_data_str_value_and_kwargs_filter_desc(self):
        resource = DatasetResource.objects.create(
            dataset=self.dataset, name="ds1-str", path="s.tif"
        )
        task = ExtractTask.objects.create(
            resource_ids=[resource.id], dataset_id=self.dataset.id, fm=self.fm, po=self.po,
            status=1, kwargs={"threshold": {"type": "range", "start": 1, "end": 5}},
        )
        ExtractData.objects.create(
            extract_task=task, dataset_id=self.dataset.id, name="majority",
            str_values=["forest"],
        )
        req = self._make_request(task)

        result = build_request_data(req)

        feature_record = result["features"][str(self.feature.id)]
        self.assertEqual(feature_record["ds1-str.majority"], "forest")
        self.assertEqual(result["col_filter_desc"], {"ds1-str.majority": "threshold: 1–5"})

    # --- scalar rows -------------------------------------------------------

    def test_build_request_data_scalar_row_is_not_dropped_by_unnest(self):
        # Scalar rows have NULL arrays, and multi-arg unnest pads shorter
        # arrays with NULL to match resource_ids' length -- so without the
        # COALESCE wrapping, the row still comes out but its value column
        # is NULL, silently reading as nodata rather than failing loudly.
        resource = DatasetResource.objects.create(
            dataset=self.dataset, name="ds1-r1", label="Jan 2020", path="r1.tif"
        )
        task = ExtractTask.objects.create(
            resource_ids=[resource.id], dataset_id=self.dataset.id,
            fm=self.fm, po=self.po, status=1,
        )
        ExtractData.objects.create(
            extract_task=task, dataset_id=self.dataset.id, name="mean",
            float_value=3.25,
        )
        ExtractData.objects.create(
            extract_task=task, dataset_id=self.dataset.id, name="count",
            int_value=7,
        )
        req = self._make_request(task)

        result = build_request_data(req)

        record = result["features"][str(self.feature.id)]
        self.assertEqual(record["ds1-r1.mean"], 3.25)
        self.assertIsInstance(record["ds1-r1.mean"], float)
        self.assertEqual(record["ds1-r1.count"], 7)
        self.assertIsInstance(record["ds1-r1.count"], int)

    def test_build_request_data_all_null_row_yields_none(self):
        resource = DatasetResource.objects.create(
            dataset=self.dataset, name="ds1-r1", label="Jan 2020", path="r1.tif"
        )
        task = ExtractTask.objects.create(
            resource_ids=[resource.id], dataset_id=self.dataset.id,
            fm=self.fm, po=self.po, status=1,
        )
        ExtractData.objects.create(
            extract_task=task, dataset_id=self.dataset.id, name="mean",
        )
        req = self._make_request(task)

        result = build_request_data(req)

        self.assertIsNone(result["features"][str(self.feature.id)]["ds1-r1.mean"])

    # --- explore data (same flattening, filtered by fc/po instead of request)

    def test_failed_and_unfinished_tasks_are_not_served(self):
        # Only completed results are live: a failed task's surviving
        # positions, or a task still pending a rerun, must not reach a viewer.
        resource = DatasetResource.objects.create(dataset=self.dataset, name="ds1-nl", path="nl.tif")
        for status, value in ((-1, 1.0), (0, 2.0)):
            task = ExtractTask.objects.create(
                resource_ids=[resource.id], dataset_id=self.dataset.id, fm=self.fm,
                po=self.po, status=status, kwargs={"status": status},
            )
            ExtractData.objects.create(
                extract_task=task, dataset_id=self.dataset.id, name=f"mean_{status}",
                float_value=value,
            )
            req = self._make_request(task)
            self.assertEqual(build_request_data(req)["columns"], [])
        self.assertEqual(build_explore_data([self.fc.id], [self.po.id])["columns"], [])

    def test_a_pending_reset_hides_exactly_the_results_it_names(self):
        resource = DatasetResource.objects.create(dataset=self.dataset, name="ds1-hide", path="h.tif")
        other_fm = FeatMap.objects.create(fc=self.fc, geom=Feature.objects.create(shape=Point(1, 1)), name="B")
        tasks = []
        for fm in (self.fm, other_fm):
            task = ExtractTask.objects.create(
                resource_ids=[resource.id], dataset_id=self.dataset.id, fm=fm, po=self.po, status=1)
            ExtractData.objects.create(extract_task=task, dataset_id=self.dataset.id, name="mean", float_value=1.0)
            tasks.append(task)
        req = self._make_request(*tasks)
        # Feature A is reshaped: its results wait for sync, B's stay served.
        reset_feature_shape(self.feature.id, Point(5, 5))
        for payload in (build_request_data(req), build_explore_data([self.fc.id], [self.po.id])):
            self.assertNotIn("ds1-hide.mean", payload["features"][str(self.feature.id)])
            self.assertEqual(payload["features"][str(other_fm.geom_id)]["ds1-hide.mean"], 1.0)

    def test_grouped_results_of_a_retired_pair_are_not_explored(self):
        resources = [
            DatasetResource.objects.create(dataset=self.dataset, name=f"ds1-old-{i}", path=f"o{i}.tif")
            for i in (1, 2)
        ]
        retired = ExtractTaskBuildProgress.objects.create(
            resource_ids=[r.id for r in resources], po=self.po, dataset_id=self.dataset.id,
            current=False,
        )
        task = ExtractTask.objects.create(
            resource_ids=[r.id for r in resources], dataset_id=self.dataset.id, fm=self.fm,
            po=self.po, status=1, pair_id=retired.id,
        )
        ExtractData.objects.create(
            extract_task=task, dataset_id=self.dataset.id, name="mean", float_values=[1.0, 2.0],
        )
        self.assertEqual(build_explore_data([self.fc.id], [self.po.id])["columns"], [])
        self.assertEqual(build_explore_available([self.fc.id], [self.po.id]), [])
        # A request built from that set still shows it.
        self.assertEqual(
            build_request_data(self._make_request(task))["columns"],
            ["ds1-old-1.mean", "ds1-old-2.mean"],
        )

    def test_a_current_pairs_grouped_value_wins_over_a_singleton_request_task(self):
        resources = [
            DatasetResource.objects.create(dataset=self.dataset, name=f"ds1-pref-{i}", path=f"p{i}.tif")
            for i in (1, 2)
        ]
        pair = ExtractTaskBuildProgress.objects.create(
            resource_ids=[r.id for r in resources], po=self.po, dataset_id=self.dataset.id,
            current=True,
        )
        grouped = ExtractTask.objects.create(
            resource_ids=[r.id for r in resources], dataset_id=self.dataset.id, fm=self.fm,
            po=self.po, status=1, pair_id=pair.id,
        )
        ExtractData.objects.create(
            extract_task=grouped, dataset_id=self.dataset.id, name="mean", float_values=[10.0, 20.0],
        )
        singleton = ExtractTask.objects.create(
            resource_ids=[resources[0].id], dataset_id=self.dataset.id, fm=self.fm,
            po=self.po, status=1,
        )
        ExtractData.objects.create(
            extract_task=singleton, dataset_id=self.dataset.id, name="mean", float_value=99.0,
        )
        record = build_explore_data([self.fc.id], [self.po.id])["features"][str(self.feature.id)]
        self.assertEqual(record["ds1-pref-1.mean"], 10.0)
        self.assertEqual(record["ds1-pref-2.mean"], 20.0)

    def test_build_explore_data_grouped_task_attributes_each_resource(self):
        resources = [
            DatasetResource.objects.create(
                dataset=self.dataset, name=f"ds1-exp-{i}", path=f"e{i}.tif"
            )
            for i in (1, 2)
        ]
        pair = ExtractTaskBuildProgress.objects.create(
            resource_ids=[r.id for r in resources], po=self.po, dataset_id=self.dataset.id,
            current=True,
        )
        task = ExtractTask.objects.create(
            resource_ids=[r.id for r in resources],
            dataset_id=self.dataset.id, fm=self.fm, po=self.po, status=1, pair_id=pair.id,
        )
        ExtractData.objects.create(
            extract_task=task, dataset_id=self.dataset.id, name="mean",
            float_values=[100.0, 200.0],
        )
        # Not linked via RequestMap at all -- build_explore_data must not
        # require one.
        result = build_explore_data([self.fc.id], [self.po.id])

        self.assertEqual(result["columns"], ["ds1-exp-1.mean", "ds1-exp-2.mean"])
        feature_record = result["features"][str(self.feature.id)]
        self.assertEqual(feature_record["ds1-exp-1.mean"], 100.0)
        self.assertEqual(feature_record["ds1-exp-2.mean"], 200.0)
        self.assertNotIn("request_id", result)

    def test_build_explore_data_filters_by_fc_and_po(self):
        other_po = ProcessingOption.objects.create(
            dataset=self.dataset, short_name="other", function="rasterstats_default_mean", active=True,
        )
        resource = DatasetResource.objects.create(dataset=self.dataset, name="ds1-filt", path="f.tif")
        matching_task = ExtractTask.objects.create(
            resource_ids=[resource.id], dataset_id=self.dataset.id, fm=self.fm, po=self.po, status=1,
        )
        ExtractData.objects.create(
            extract_task=matching_task, dataset_id=self.dataset.id, name="mean",
            float_values=[1.0],
        )
        other_task = ExtractTask.objects.create(
            resource_ids=[resource.id], dataset_id=self.dataset.id, fm=self.fm, po=other_po, status=1,
        )
        ExtractData.objects.create(
            extract_task=other_task, dataset_id=self.dataset.id, name="other",
            float_values=[2.0],
        )

        result = build_explore_data([self.fc.id], [self.po.id])

        self.assertEqual(result["columns"], ["ds1-filt.mean"])

    # --- visualize step: a selection and cart, before submitting ------------

    def _task(self, fm, resource, value, po=None, kwargs=None):
        task = ExtractTask.objects.create(
            resource_ids=[resource.id], dataset_id=self.dataset.id, fm=fm, po=po or self.po,
            status=1, kwargs=kwargs,
        )
        ExtractData.objects.create(
            extract_task=task, dataset_id=self.dataset.id, name="mean", float_values=[value],
        )
        return task

    def test_build_explore_data_narrows_to_the_selected_features(self):
        resource = DatasetResource.objects.create(dataset=self.dataset, name="ds1-sel", path="s.tif")
        other = Feature.objects.create(shape=Point(1, 1))
        other_fm = FeatMap.objects.create(fc=self.fc, geom=other, name="Feature B")
        self._task(self.fm, resource, 1.0)
        self._task(other_fm, resource, 2.0)

        result = build_explore_data(
            [self.fc.id], [self.po.id], geom_ids=[self.feature.id]
        )

        self.assertEqual(set(result["features"]), {str(self.feature.id)})
        self.assertEqual(result["features"][str(self.feature.id)]["ds1-sel.mean"], 1.0)

    def test_build_explore_data_can_leave_out_custom_option_results(self):
        resource = DatasetResource.objects.create(dataset=self.dataset, name="ds1-kw", path="k.tif")
        self._task(self.fm, resource, 9.0, kwargs={"filter": "x"})

        default_only = build_explore_data([self.fc.id], [self.po.id], default_kwargs_only=True)
        everything = build_explore_data([self.fc.id], [self.po.id])

        self.assertEqual(default_only["columns"], [])
        self.assertEqual(everything["columns"], ["ds1-kw.mean"])

    def test_build_explore_values_sends_only_the_values_of_the_columns_asked_for(self):
        wanted = DatasetResource.objects.create(dataset=self.dataset, name="ds1-v1", path="a.tif")
        other = DatasetResource.objects.create(dataset=self.dataset, name="ds1-v2", path="b.tif")
        self._task(self.fm, wanted, 1.0)
        self._task(self.fm, other, 2.0)

        values = build_explore_values([self.fc.id], [self.po.id], ["ds1-v1.mean"])

        self.assertEqual(values, {str(self.feature.id): {"ds1-v1.mean": 1.0}})
        self.assertEqual(build_explore_values([self.fc.id], [self.po.id], []), {})

    def test_build_explore_values_reads_a_column_from_a_grouped_task(self):
        # A grouped task covering the column's resource and another one
        wanted = DatasetResource.objects.create(dataset=self.dataset, name="ds1-g1", path="a.tif")
        other = DatasetResource.objects.create(dataset=self.dataset, name="ds1-g2", path="b.tif")
        pair = ExtractTaskBuildProgress.objects.create(
            resource_ids=[wanted.id, other.id], po=self.po, dataset_id=self.dataset.id, current=True,
        )
        task = ExtractTask.objects.create(
            resource_ids=[wanted.id, other.id], dataset_id=self.dataset.id, fm=self.fm, po=self.po,
            status=1, pair_id=pair.id,
        )
        ExtractData.objects.create(
            dataset_id=self.dataset.id, extract_task=task, name="mean", float_values=[1.5, 2.5]
        )

        values = build_explore_values([self.fc.id], [self.po.id], ["ds1-g1.mean"])

        self.assertEqual(values, {str(self.feature.id): {"ds1-g1.mean": 1.5}})

    def _make_public(self):
        """resolve_request_plan only resolves what the caller may see."""
        Dataset.objects.filter(pk=self.dataset.pk).update(public=True)
        FeatureCollection.objects.filter(pk=self.fc.pk).update(public=True)
        ProcessingOption.objects.filter(dataset=self.dataset).update(public=True)

    def test_build_selection_data_resolves_the_cart_like_a_submission(self):
        self._make_public()
        wanted = DatasetResource.objects.create(dataset=self.dataset, name="ds1-2020", path="a.tif")
        other_year = DatasetResource.objects.create(dataset=self.dataset, name="ds1-2021", path="b.tif")
        other_po = ProcessingOption.objects.create(
            dataset=self.dataset, short_name="max", function="rasterstats_default_max", active=True,
        )
        self._task(self.fm, wanted, 1.0)
        self._task(self.fm, other_year, 2.0)
        self._task(self.fm, wanted, 3.0, po=other_po)
        user = get_user_model().objects.create_user(username="viz", email="viz@example.com")

        result = build_selection_data(
            user,
            [self.fc.id],
            [self.feature.id],
            [{"datasetName": "ds1", "extractTypes": ["mean"], "resources": ["ds1-2020"]}],
        )

        self.assertEqual(result["warnings"], [])
        self.assertEqual(result["columns"], ["ds1-2020.mean"])
        self.assertEqual(result["unavailable"], [])
        self.assertEqual(result["warnings"], [])

    def test_build_selection_data_lists_custom_option_datasets_as_unavailable(self):
        self._make_public()
        user = get_user_model().objects.create_user(username="viz2", email="viz2@example.com")
        DatasetResource.objects.create(dataset=self.dataset, name="ds1-r", path="r.tif")
        self.dataset.other = {"filters": {"filter": {"type": "categorical", "categories": ["x"]}}}
        self.dataset.save(update_fields=["other"])
        x_only = {"filter": {"type": "categorical", "selected": ["x"]}}

        result = build_selection_data(
            user,
            [self.fc.id],
            [self.feature.id],
            [{"datasetName": "ds1", "kwargs": x_only, "name": "my_version"}],
        )

        self.assertEqual(result["unavailable"], ["my_version"])
        self.assertEqual(result["columns"], [])

    def test_build_selection_data_counts_progress(self):
        self._make_public()
        done = DatasetResource.objects.create(dataset=self.dataset, name="ds1-p1", path="a.tif")
        failed = DatasetResource.objects.create(dataset=self.dataset, name="ds1-p2", path="b.tif")
        DatasetResource.objects.create(dataset=self.dataset, name="ds1-p3", path="c.tif")
        self._task(self.fm, done, 1.0)
        ExtractTask.objects.create(
            resource_ids=[failed.id], dataset_id=self.dataset.id, fm=self.fm, po=self.po, status=-1,
        )
        user = get_user_model().objects.create_user(username="viz4", email="viz4@example.com")

        result = build_selection_data(
            user, [self.fc.id], [self.feature.id], [{"datasetName": "ds1", "extractTypes": ["mean"]}]
        )

        self.assertEqual(result["progress"], {"total": 3, "done": 1, "failed": 1, "pending": 1})

    def test_build_selection_data_counts_only_tasks_matching_the_plan_exactly(self):
        # A task counts toward a plan only if its feature, resources and option
        # are exactly ones the plan needs, with no custom options.
        self._make_public()
        r1 = DatasetResource.objects.create(dataset=self.dataset, name="ds1-x1", path="a.tif")
        r2 = DatasetResource.objects.create(dataset=self.dataset, name="ds1-x2", path="b.tif")
        r3 = DatasetResource.objects.create(dataset=self.dataset, name="ds1-x3", path="c.tif")
        other_po = ProcessingOption.objects.create(
            dataset=self.dataset, short_name="max", function="rasterstats_default_max", active=True,
        )
        other_fm = FeatMap.objects.create(fc=self.fc, geom=Feature.objects.create(shape=Point(2, 2)), name="Other")

        def task(fm, resource_ids, status, po=None, kwargs=None):
            ExtractTask.objects.create(
                resource_ids=resource_ids, dataset_id=self.dataset.id, fm=fm, po=po or self.po,
                status=status, kwargs=kwargs,
            )

        task(self.fm, [r1.id], 1)  # the one exact match: done
        task(self.fm, [r2.id], 1, kwargs={"filter": "x"})  # custom options
        task(self.fm, [r2.id, r3.id], 1)  # overlaps r2 and r3, matches neither
        task(self.fm, [r3.id], 1, po=other_po)  # an option not in the cart
        task(other_fm, [r2.id], -1)  # a feature not in the selection
        task(self.fm, [r3.id], 0)  # exact, but not run yet
        user = get_user_model().objects.create_user(username="viz5", email="viz5@example.com")

        result = build_selection_data(
            user, [self.fc.id], [self.feature.id], [{"datasetName": "ds1", "extractTypes": ["mean"]}]
        )

        self.assertEqual(result["progress"], {"total": 3, "done": 1, "failed": 0, "pending": 2})

    def test_build_selection_data_groups_columns_by_dataset_measure_and_period(self):
        import datetime

        self._make_public()
        later = DatasetResource.objects.create(
            dataset=self.dataset, name="ds1-a", label="2021", path="a.tif",
            temporal=datetime.datetime(2021, 1, 1, tzinfo=datetime.timezone.utc),
        )
        earlier = DatasetResource.objects.create(
            dataset=self.dataset, name="ds1-b", label="2020", path="b.tif",
            temporal=datetime.datetime(2020, 1, 1, tzinfo=datetime.timezone.utc),
        )
        ProcessingOption.objects.create(
            dataset=self.dataset, short_name="max", function="rasterstats_default_max",
            active=True, public=True,
        )
        self._task(self.fm, earlier, 1.0)
        user = get_user_model().objects.create_user(username="viz6", email="viz6@example.com")

        result = build_selection_data(
            user, [self.fc.id], [self.feature.id],
            [{"datasetName": "ds1", "name": "Rain", "extractTypes": ["mean", "max"]}],
        )

        [layer] = result["layers"]
        self.assertEqual(layer["title"], "Rain")
        # Named by what it is, for a saved view (GEO-215)
        self.assertEqual((layer["dataset"], layer["version"]), ("ds1", "Rain"))
        self.assertEqual([m["key"] for m in layer["measures"]], ["mean", "max"])
        # Time order, not name order
        self.assertEqual([p["label"] for p in layer["periods"]], ["2020", "2021"])
        # Every planned column, computed or not; col_progress says which are
        self.assertEqual(
            layer["cells"],
            {
                "mean": {"ds1-a": "ds1-a.mean", "ds1-b": "ds1-b.mean"},
                "max": {"ds1-a": "ds1-a.max", "ds1-b": "ds1-b.max"},
            },
        )
        self.assertEqual(result["col_progress"]["ds1-b.mean"], {"total": 1, "done": 1, "failed": 0})
        self.assertEqual(result["col_progress"]["ds1-a.mean"], {"total": 1, "done": 0, "failed": 0})
        self.assertEqual(result["col_temporal"]["ds1-a.max"], "2021")

    def test_build_selection_data_sends_values_only_for_the_columns_asked_for(self):
        self._make_public()
        shown = DatasetResource.objects.create(dataset=self.dataset, name="ds1-s1", path="a.tif")
        hidden = DatasetResource.objects.create(dataset=self.dataset, name="ds1-s2", path="b.tif")
        self._task(self.fm, shown, 1.0)
        self._task(self.fm, hidden, 2.0)
        user = get_user_model().objects.create_user(username="viz7", email="viz7@example.com")

        result = build_selection_data(
            user, [self.fc.id], [self.feature.id], [{"datasetName": "ds1", "extractTypes": ["mean"]}],
            columns=["ds1-s1.mean"],
        )

        self.assertEqual(result["columns"], ["ds1-s1.mean", "ds1-s2.mean"])
        [layer] = result["layers"]
        self.assertEqual(layer["cells"], {"mean": {"ds1-s1": "ds1-s1.mean", "ds1-s2": "ds1-s2.mean"}})
        self.assertNotIn("features", result)
        self.assertEqual(result["feature_fcs"], {"fc1": [self.feature.id]})
        self.assertEqual(result["values"], {str(self.feature.id): {"ds1-s1.mean": 1.0}})

        values = build_selection_data(
            user, [self.fc.id], [self.feature.id], [{"datasetName": "ds1", "extractTypes": ["mean"]}],
            columns=["ds1-s2.mean"], values_only=True,
        )
        self.assertEqual(values, {"features": {str(self.feature.id): {"ds1-s2.mean": 2.0}}})

    def test_build_selection_data_progress_only_counts_tasks_without_features(self):
        self._make_public()
        done = DatasetResource.objects.create(dataset=self.dataset, name="ds1-q1", path="a.tif")
        DatasetResource.objects.create(dataset=self.dataset, name="ds1-q2", path="b.tif")
        self._task(self.fm, done, 1.0)
        user = get_user_model().objects.create_user(username="viz9", email="viz9@example.com")

        result = build_selection_data(
            user, [self.fc.id], [self.feature.id], [{"datasetName": "ds1", "extractTypes": ["mean"]}],
            progress_only=True,
        )

        self.assertEqual(result, {
            "progress": {"total": 2, "done": 1, "failed": 0, "pending": 1},
            "unavailable": [],
        })

    def test_build_selection_data_lists_each_sets_features_and_names_them_on_request(self):
        self._make_public()
        DatasetResource.objects.create(dataset=self.dataset, name="ds1-n1", path="a.tif")
        other_fc = FeatureCollection.objects.create(name="fc0", path="/data/fc0", active=True)
        unnamed = FeatMap.objects.create(fc=other_fc, geom=Feature.objects.create(shape=Point(3, 3)))
        left_out = FeatMap.objects.create(fc=self.fc, geom=Feature.objects.create(shape=Point(4, 4)), name="Out")
        user = get_user_model().objects.create_user(username="viz10", email="viz10@example.com")
        fc_ids = [self.fc.id, other_fc.id]
        feature_ids = [self.feature.id, unnamed.geom_id]
        datasets = [{"datasetName": "ds1", "extractTypes": ["mean"]}]

        result = build_selection_data(user, fc_ids, feature_ids, datasets)

        self.assertEqual(result["fc_names"], ["fc0", "fc1"])
        self.assertEqual(result["feature_fcs"], {"fc0": [unnamed.geom_id], "fc1": [self.feature.id]})
        self.assertIsNotNone(result["bbox"])

        names = build_selection_data(user, fc_ids, feature_ids, datasets, names_only=True)

        self.assertEqual(names, {"names": {
            str(self.feature.id): "Feature A",
            str(unnamed.geom_id): f"Feature {unnamed.geom_id}",
        }})
        self.assertNotIn(str(left_out.geom_id), names["names"])

    def test_build_selection_data_lists_planned_columns_before_any_are_computed(self):
        self._make_public()
        DatasetResource.objects.create(dataset=self.dataset, name="ds1-p1", label="2020", path="a.tif")
        user = get_user_model().objects.create_user(username="viz8", email="viz8@example.com")

        result = build_selection_data(
            user, [self.fc.id], [self.feature.id], [{"datasetName": "ds1", "extractTypes": ["mean"]}]
        )

        self.assertEqual(result["columns"], ["ds1-p1.mean"])
        self.assertEqual(result["col_progress"], {"ds1-p1.mean": {"total": 1, "done": 0, "failed": 0}})
        self.assertEqual(result["col_dataset_titles"]["ds1-p1.mean"], self.dataset.short_name or self.dataset.title or self.dataset.name)
        self.assertEqual(result["values"], {})
        self.assertEqual(result["feature_fcs"], {"fc1": [self.feature.id]})

    def test_build_selection_data_names_categorical_columns_from_the_mappings(self):
        from datasets.models import Mapping

        self._make_public()
        Dataset.objects.filter(pk=self.dataset.pk).update(mapped=True)
        Mapping.objects.create(dataset=self.dataset, map_val=2, map_name="water")
        Mapping.objects.create(dataset=self.dataset, map_val=1, map_name="forest")
        ProcessingOption.objects.create(
            dataset=self.dataset, short_name="categorical", function="rasterstats_default_categorical",
            active=True, public=True,
        )
        DatasetResource.objects.create(dataset=self.dataset, name="ds1-lc", path="a.tif")
        user = get_user_model().objects.create_user(username="viz9", email="viz9@example.com")

        result = build_selection_data(
            user, [self.fc.id], [self.feature.id], [{"datasetName": "ds1", "extractTypes": ["categorical"]}]
        )

        self.assertEqual(result["columns"], ["ds1-lc.categorical_forest", "ds1-lc.categorical_water"])

    def test_build_selection_data_counts_progress_per_column(self):
        self._make_public()
        done = DatasetResource.objects.create(dataset=self.dataset, name="ds1-c1", path="a.tif")
        failed = DatasetResource.objects.create(dataset=self.dataset, name="ds1-c2", path="b.tif")
        self._task(self.fm, done, 1.0)
        ExtractTask.objects.create(
            resource_ids=[failed.id], dataset_id=self.dataset.id, fm=self.fm, po=self.po, status=-1,
        )
        user = get_user_model().objects.create_user(username="viz10", email="viz10@example.com")

        result = build_selection_data(
            user, [self.fc.id], [self.feature.id], [{"datasetName": "ds1", "extractTypes": ["mean"]}]
        )

        self.assertEqual(result["col_progress"]["ds1-c1.mean"], {"total": 1, "done": 1, "failed": 0})
        self.assertEqual(result["col_progress"]["ds1-c2.mean"], {"total": 1, "done": 0, "failed": 1})

    def test_compute_selection_queues_the_missing_tasks_without_a_request(self):
        from visualize.tasks import compute_selection

        self._make_public()
        done = DatasetResource.objects.create(dataset=self.dataset, name="ds1-q1", path="a.tif")
        todo = DatasetResource.objects.create(dataset=self.dataset, name="ds1-q2", path="b.tif")
        self._task(self.fm, done, 1.0)
        user = get_user_model().objects.create_user(username="viz5", email="viz5@example.com")

        compute_selection(user.pk, [self.feature.id], [{"datasetName": "ds1", "extractTypes": ["mean"]}])

        queued = ExtractTask.objects.get(dataset_id=self.dataset.id, resource_ids=[todo.id])
        self.assertEqual((queued.status, queued.priority), (0, 1))
        self.assertEqual(ExtractTask.objects.filter(dataset_id=self.dataset.id).count(), 2)
        self.assertFalse(Request.objects.exists())

    # --- explore available: dataset/po grouping ------------------------------

    def test_build_explore_available_groups_by_dataset_and_po(self):
        ds_b = Dataset.objects.create(
            name="ds_b", path="/data/ds_b", active=True, short_name=None, title="Dataset B",
        )
        po_b = ProcessingOption.objects.create(
            dataset=ds_b, short_name="sum", description="", function="rasterstats_default_sum", active=True,
        )
        resource_a = DatasetResource.objects.create(dataset=self.dataset, name="ds1-avail", path="a.tif")
        resource_b = DatasetResource.objects.create(dataset=ds_b, name="dsb-avail", path="b.tif")

        ExtractTask.objects.create(
            resource_ids=[resource_a.id], dataset_id=self.dataset.id, fm=self.fm, po=self.po, status=1,
        )
        ExtractTask.objects.create(
            resource_ids=[resource_b.id], dataset_id=ds_b.id, fm=self.fm, po=po_b, status=1,
        )
        # A pending (not yet completed) task must not show up as "available".
        pending_po = ProcessingOption.objects.create(
            dataset=self.dataset, short_name="pending", function="rasterstats_default_mean", active=True,
        )
        ExtractTask.objects.create(
            resource_ids=[resource_a.id], dataset_id=self.dataset.id, fm=self.fm, po=pending_po, status=0,
        )

        result = build_explore_available([self.fc.id], [self.po.id, po_b.id, pending_po.id])

        self.assertEqual(len(result), 2)
        by_id = {row["dataset_id"]: row for row in result}

        self.assertEqual(by_id[self.dataset.id]["dataset_title"], "Dataset One")
        self.assertEqual(
            by_id[self.dataset.id]["options"],
            [{"po_id": self.po.id, "short_name": "mean", "description": "units: mm"}],
        )

        self.assertEqual(by_id[ds_b.id]["dataset_title"], "Dataset B")
        self.assertEqual(
            by_id[ds_b.id]["options"],
            [{"po_id": po_b.id, "short_name": "sum", "description": ""}],
        )

        # Ordered by dataset title ("Dataset B" < "Dataset One").
        self.assertEqual([row["dataset_id"] for row in result], [ds_b.id, self.dataset.id])

    def test_build_explore_available_falls_back_to_name_without_title(self):
        ds_no_title = Dataset.objects.create(
            name="ds_no_title", path="/data/ds_no_title", active=True, title=None,
        )
        po2 = ProcessingOption.objects.create(
            dataset=ds_no_title, short_name="mean", function="rasterstats_default_mean", active=True,
        )
        resource = DatasetResource.objects.create(dataset=ds_no_title, name="ntr", path="nt.tif")
        ExtractTask.objects.create(
            resource_ids=[resource.id], dataset_id=ds_no_title.id, fm=self.fm, po=po2, status=1,
        )

        result = build_explore_available([self.fc.id], [po2.id])

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["dataset_title"], "ds_no_title")
