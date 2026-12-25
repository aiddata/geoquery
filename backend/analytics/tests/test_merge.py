from unittest import mock

import pandas as pd
from django.contrib.gis.geos import GeometryCollection, LineString, Point, Polygon
from django.test import TestCase

from analytics.models import ExtractData, ExtractTask, ProcessingOption
from analytics.tasks.merge import merge_task_results
from datasets.models import Dataset, DatasetResource
from features.models import FeatMap, Feature, FeatureCollection


class MergeTaskResultsTestCase(TestCase):
    """merge_task_results against the resource_ids/*_values array schema (see
    analytics.models.ExtractTask/ExtractData docstrings for the
    position-alignment invariant this function reconstructs per-resource
    columns from).
    """

    @classmethod
    def setUpTestData(cls):
        cls.dataset = Dataset.objects.create(name="ds1", path="/data/ds1", active=True)
        cls.po = ProcessingOption.objects.create(
            dataset=cls.dataset,
            short_name="mean",
            function="rasterstats_default_mean",
            active=True,
        )
        cls.fc = FeatureCollection.objects.create(name="fc1", path="/data/fc1", active=True)
        cls.feature = Feature.objects.create(shape=Point(0, 0))
        cls.fm = FeatMap.objects.create(
            fc=cls.fc, geom=cls.feature, name="Feature A", attr={"iso": "ABC"}
        )

    def make_task(self, resources, *, status=1, **kwargs):
        return ExtractTask.objects.create(
            resource_ids=[r.id for r in resources],
            dataset_id=self.dataset.id,
            fm=self.fm,
            po=self.po,
            status=status,
            **kwargs,
        )

    def key(self):
        return ("fc1", self.feature.id)

    # --- standard 1-element task ---------------------------------------

    def test_standard_task_single_resource(self):
        resource = DatasetResource.objects.create(
            dataset=self.dataset, name="my_resource", path="r1.tif"
        )
        task = self.make_task([resource])
        ExtractData.objects.create(
            extract_task=task, dataset_id=self.dataset.id, name="mean",
            float_values=[12.5],
        )

        status, df = merge_task_results({task.id: self.dataset.id})

        self.assertEqual(status, "Success")
        row = df.iloc[0]
        self.assertEqual(row["feature_collection"], "fc1")
        self.assertEqual(row["geom_id"], self.feature.id)
        self.assertEqual(row["boundary.iso"], "ABC")
        self.assertEqual(row["my_resource.mean"], 12.5)

    # --- grouped multi-resource task, N-way expansion --------------------

    def test_grouped_task_expands_each_resource_into_its_own_column(self):
        # resources created in ascending DB id order (r0, r1, r2) but
        # resource_ids below deliberately uses a different order -- this
        # proves position alignment follows task.resource_ids, not the
        # id__in query's (arbitrary) DB order. A regression that drops the
        # by_id reindex would attribute values to the wrong resource.
        r0, r1, r2 = [
            DatasetResource.objects.create(
                dataset=self.dataset, name=f"grp-{i}", path=f"g{i}.tif"
            )
            for i in range(3)
        ]
        task = self.make_task([r2, r0, r1])
        ExtractData.objects.create(
            extract_task=task, dataset_id=self.dataset.id, name="mean",
            float_values=[20.0, 0.0, 10.0],
        )

        status, df = merge_task_results({task.id: self.dataset.id})

        self.assertEqual(status, "Success")
        row = df.iloc[0]
        self.assertEqual(row["grp-2.mean"], 20.0)
        self.assertEqual(row["grp-0.mean"], 0.0)
        self.assertEqual(row["grp-1.mean"], 10.0)

    # --- None at a position is skipped, not errored or placeholder'd -----

    def test_resource_filter_keeps_only_the_requested_positions(self):
        # A request for two months of a grouped dataset links the bucket's
        # task, which holds every month; the output shows only those asked for.
        r0, r1, r2 = [
            DatasetResource.objects.create(dataset=self.dataset, name=f"m-{i}", path=f"m{i}.tif")
            for i in range(3)
        ]
        task = self.make_task([r0, r1, r2])
        ExtractData.objects.create(
            extract_task=task, dataset_id=self.dataset.id, name="mean",
            float_values=[1.0, 2.0, 3.0],
        )

        status, df = merge_task_results({task.id: self.dataset.id}, resource_ids={r0.id, r2.id})

        self.assertEqual(status, "Success")
        row = df.iloc[0]
        self.assertEqual(row["m-0.mean"], 1.0)
        self.assertEqual(row["m-2.mean"], 3.0)
        self.assertNotIn("m-1.mean", df.columns)

    def test_null_position_is_skipped_not_placeholder(self):
        r0, r1 = [
            DatasetResource.objects.create(
                dataset=self.dataset, name=f"null-{i}", path=f"n{i}.tif"
            )
            for i in range(2)
        ]
        task = self.make_task([r0, r1], status=-1)
        ExtractData.objects.create(
            extract_task=task, dataset_id=self.dataset.id, name="mean",
            float_values=[None, 7.5],
        )

        status, df = merge_task_results({task.id: self.dataset.id})

        self.assertEqual(status, "Success")
        row = df.iloc[0]
        # Column for the None position must not exist at all (not NaN via an
        # explicit write, just genuinely absent from that row's dict) --
        # pandas fills it in as NaN only because the column exists for
        # other rows; here there's only one row so the column shouldn't
        # even appear.
        self.assertNotIn("null-0.mean", df.columns)
        self.assertEqual(row["null-1.mean"], 7.5)

    # --- None-at-position mixed into a multi-row DataFrame becomes a
    # genuine NaN, not a dropped column or fabricated placeholder ----------

    def test_null_position_becomes_nan_when_other_row_has_a_value(self):
        r0, r1 = [
            DatasetResource.objects.create(
                dataset=self.dataset, name=f"null2-{i}", path=f"m{i}.tif"
            )
            for i in range(2)
        ]
        task_a = self.make_task([r0, r1], status=-1)
        ExtractData.objects.create(
            extract_task=task_a, dataset_id=self.dataset.id, name="mean",
            float_values=[None, 7.5],
        )

        # A second feature/task where null2-0 DOES have a value, so the
        # column genuinely exists in the merged DataFrame -- this is what
        # lets us confirm pandas fills task_a's missing cell with NaN
        # rather than dropping the column or otherwise mishandling the
        # ragged dict-to-DataFrame construction.
        feature_b = Feature.objects.create(shape=Point(1, 1))
        fm_b = FeatMap.objects.create(
            fc=self.fc, geom=feature_b, name="Feature B", attr={"iso": "XYZ"}
        )
        task_b = ExtractTask.objects.create(
            resource_ids=[r0.id, r1.id],
            dataset_id=self.dataset.id,
            fm=fm_b,
            po=self.po,
            status=1,
        )
        ExtractData.objects.create(
            extract_task=task_b, dataset_id=self.dataset.id, name="mean",
            float_values=[3.5, 9.0],
        )

        status, df = merge_task_results({task_a.id: self.dataset.id, task_b.id: self.dataset.id})

        self.assertEqual(status, "Success")
        self.assertIn("null2-0.mean", df.columns)

        row_a = df[df["geom_id"] == self.feature.id].iloc[0]
        row_b = df[df["geom_id"] == feature_b.id].iloc[0]

        # task_a's skipped position becomes a genuine NaN cell...
        self.assertTrue(pd.isna(row_a["null2-0.mean"]))
        self.assertEqual(row_a["null2-1.mean"], 7.5)
        # ...while task_b's real value for that same column is untouched.
        self.assertEqual(row_b["null2-0.mean"], 3.5)
        self.assertEqual(row_b["null2-1.mean"], 9.0)

    # --- "_none" outcome substitution, applied per-resource ---------------

    def test_none_suffix_outcome_substitution_applies_per_resource(self):
        r_sub, r_plain = [
            DatasetResource.objects.create(
                dataset=self.dataset, name="acled_none", path="a.tif"
            ),
            DatasetResource.objects.create(
                dataset=self.dataset, name="other_resource", path="b.tif"
            ),
        ]
        task = self.make_task([r_sub, r_plain], kwargs={"outcome": "event_count"})
        ExtractData.objects.create(
            extract_task=task, dataset_id=self.dataset.id, name="mean",
            float_values=[1.0, 2.0],
        )

        status, df = merge_task_results({task.id: self.dataset.id})

        self.assertEqual(status, "Success")
        row = df.iloc[0]
        self.assertEqual(row["acled_event_count.mean"], 1.0)
        self.assertEqual(row["other_resource.mean"], 2.0)
        self.assertNotIn("acled_none.mean", df.columns)

    def test_named_feature_versions_get_separate_columns(self):
        from analytics.services import canonical_kwargs

        resource = DatasetResource.objects.create(dataset=self.dataset, name="acled_none", path="a.gpkg")
        v1 = {"outcome": "fatalities", "year": {"type": "categorical", "selected": ["2020"], "aggregate": False}}
        v2 = {"outcome": "fatalities", "year": {"type": "categorical", "selected": ["2021"], "aggregate": False}}
        from analytics.tasks.processing import kwargs_hash

        t1, t2 = self.make_task([resource], kwargs=v1), self.make_task([resource], kwargs=v2)
        for task, kw, value in ((t1, v1, 1.0), (t2, v2, 2.0)):
            # Stored names keep the kwargs hash, as the processor writes them
            ExtractData.objects.create(
                extract_task=task, dataset_id=self.dataset.id,
                name=f"acled_filter_agg_{kwargs_hash(kw)}_2020", float_values=[value],
            )
        names = {
            # key order differs from the task's, as JSONB may return it
            (self.dataset.id, canonical_kwargs(dict(reversed(list(v1.items()))))): "battles_2020",
            (self.dataset.id, canonical_kwargs(v2)): "my_version",
        }

        status, df = merge_task_results({t1.id: self.dataset.id, t2.id: self.dataset.id}, column_names=names)

        self.assertEqual(status, "Success")
        row = df.iloc[0]
        # The output drops the hash; the stored names keep it
        self.assertEqual(row["battles_2020.acled_filter_agg_2020"], 1.0)
        self.assertEqual(row["my_version.acled_filter_agg_2020"], 2.0)
        self.assertEqual(sorted(c for c in df.columns if "." in c and not c.startswith("boundary.")),
                         ["battles_2020.acled_filter_agg_2020", "my_version.acled_filter_agg_2020"])
        self.assertTrue(all(len(n.split("_")[3]) == 8 for n in ExtractData.objects.values_list("name", flat=True)))

    # --- int/str typed columns coerce correctly ---------------------------

    def test_int_and_str_typed_columns(self):
        resource = DatasetResource.objects.create(
            dataset=self.dataset, name="typed_resource", path="t.tif"
        )
        task = self.make_task([resource])
        ExtractData.objects.create(
            extract_task=task, dataset_id=self.dataset.id, name="count",
            int_values=[5],
        )
        ExtractData.objects.create(
            extract_task=task, dataset_id=self.dataset.id, name="majority",
            str_values=["forest"],
        )

        status, df = merge_task_results({task.id: self.dataset.id})

        self.assertEqual(status, "Success")
        row = df.iloc[0]
        self.assertEqual(row["typed_resource.count"], 5)
        self.assertEqual(row["typed_resource.majority"], "forest")

    # --- scalar rows and nodata -------------------------------------------

    def test_scalar_value_row_is_read(self):
        resource = DatasetResource.objects.create(
            dataset=self.dataset, name="my_resource", path="r1.tif"
        )
        task = self.make_task([resource])
        ExtractData.objects.create(
            extract_task=task, dataset_id=self.dataset.id, name="mean",
            float_value=12.5,
        )

        status, df = merge_task_results({task.id: self.dataset.id})

        self.assertEqual(status, "Success")
        self.assertEqual(df.iloc[0]["my_resource.mean"], 12.5)

    def test_all_null_row_produces_no_column_not_the_string_none(self):
        resource = DatasetResource.objects.create(
            dataset=self.dataset, name="my_resource", path="r1.tif"
        )
        task = self.make_task([resource])
        ExtractData.objects.create(
            extract_task=task, dataset_id=self.dataset.id, name="mean",
        )

        status, df = merge_task_results({task.id: self.dataset.id})

        self.assertEqual(status, "Success")
        # The nodata row contributes no cell, so no such column is assembled --
        # and critically the literal text "None" appears nowhere.
        self.assertNotIn("my_resource.mean", df.columns)

    def test_nodata_row_beside_a_populated_one_becomes_nan_not_the_string_none(self):
        # The production shape: two features, same resource, one with a value
        # and one nodata. The column exists because the populated row creates
        # it, so the nodata cell is a real NaN rather than an absent column --
        # this is what a user actually sees in a downloaded CSV, and it is the
        # case the 210.3M 'None' strings were corrupting.
        resource = DatasetResource.objects.create(
            dataset=self.dataset, name="my_resource", path="r1.tif"
        )
        other_feature = Feature.objects.create(shape=Point(1, 1))
        other_fm = FeatMap.objects.create(
            fc=self.fc, geom=other_feature, name="Feature B", attr={"iso": "DEF"}
        )

        populated = self.make_task([resource])
        ExtractData.objects.create(
            extract_task=populated, dataset_id=self.dataset.id, name="mean",
            float_value=12.5,
        )

        nodata = ExtractTask.objects.create(
            resource_ids=[resource.id],
            dataset_id=self.dataset.id,
            fm=other_fm,
            po=self.po,
            status=1,
        )
        ExtractData.objects.create(
            extract_task=nodata, dataset_id=self.dataset.id, name="mean",
        )

        status, df = merge_task_results(
            {populated.id: self.dataset.id, nodata.id: self.dataset.id}
        )

        self.assertEqual(status, "Success")
        self.assertIn("my_resource.mean", df.columns)

        by_geom = df.set_index("geom_id")["my_resource.mean"]
        self.assertEqual(by_geom[self.feature.id], 12.5)
        # A genuine NaN -- not the string "None", not 0, not absent.
        self.assertTrue(pd.isna(by_geom[other_feature.id]))
        self.assertNotIn("None", df["my_resource.mean"].astype(str).tolist())

    # --- missing task still raises ------------------------------------------

    def test_missing_task_raises(self):
        with self.assertRaises(Exception) as cm:
            merge_task_results({999999: self.dataset.id})
        self.assertIn("not found", str(cm.exception))

    # --- empty task list returns Empty --------------------------------------

    def test_empty_task_list_returns_empty(self):
        status, df = merge_task_results({})
        self.assertEqual(status, "Empty")
        self.assertIsNone(df)


class MergeQueryCountTestCase(TestCase):
    """The merge must not issue queries proportional to the task count.

    It used to run five per task -- ExtractTask, ExtractData, FeatMap,
    FeatureCollection, DatasetResource. Each is ~0.1ms, so the cost was never
    the queries themselves but the round trips: measured in production, a
    1040-task request spent 3h38m in this function, ~2.5s per round trip,
    because every one of them had to wait for a pooler server slot that the
    extract-task claim storm was holding.
    """

    @classmethod
    def setUpTestData(cls):
        cls.dataset = Dataset.objects.create(name="ds1", path="/data/ds1", active=True)
        cls.other = Dataset.objects.create(name="ds2", path="/data/ds2", active=True)
        cls.po = ProcessingOption.objects.create(
            dataset=cls.dataset, short_name="mean",
            function="rasterstats_default_mean", active=True,
        )
        cls.fc = FeatureCollection.objects.create(
            name="fc1", path="/data/fc1", active=True
        )

    def build(self, dataset, n, *, start=0):
        """n tasks on `dataset`, each its own feature, one ExtractData row each."""
        resource = DatasetResource.objects.create(
            dataset=dataset, name=f"res_{dataset.id}_{start}", path=f"r_{dataset.id}_{start}.tif"
        )
        task_map = {}
        for i in range(n):
            feature = Feature.objects.create(shape=Point(start + i, 0))
            fm = FeatMap.objects.create(
                fc=self.fc, geom=feature, name=f"F{start + i}"
            )
            task = ExtractTask.objects.create(
                resource_ids=[resource.id], dataset_id=dataset.id,
                fm=fm, po=self.po, status=1, kwargs={"n": start + i},
            )
            ExtractData.objects.create(
                extract_task=task, dataset_id=dataset.id, name="mean",
                float_values=[float(start + i)],
            )
            task_map[task.id] = dataset.id
        return task_map

    def test_query_count_does_not_grow_with_task_count(self):
        small = self.build(self.dataset, 2)
        # Each task's feature (one per dataset), then tasks, data, featmaps,
        # collections and resources.
        with self.assertNumQueries(6) as ctx:
            status, df = merge_task_results(small)
        self.assertEqual(status, "Success")
        self.assertEqual(len(df), 2)
        baseline = len(ctx.captured_queries)

        big = self.build(self.dataset, 20, start=100)
        with self.assertNumQueries(baseline):
            status, df = merge_task_results(big)
        self.assertEqual(status, "Success")
        self.assertEqual(len(df), 20)

    def test_each_dataset_stays_pruned(self):
        task_map = {**self.build(self.dataset, 3), **self.build(self.other, 3, start=50)}

        # Each task's feature and the tasks and data, per dataset; featmaps,
        # collections and resources once.
        with self.assertNumQueries(9) as ctx:
            status, df = merge_task_results(task_map)

        self.assertEqual(status, "Success")
        self.assertEqual(len(df), 6)
        # Every extract_tasks/extract_data query must carry dataset_id, or it
        # scans all 56 partitions instead of seeking one.
        partitioned = [
            q["sql"] for q in ctx.captured_queries
            if "extract_task" in q["sql"] or "extract_data" in q["sql"]
        ]
        self.assertTrue(partitioned)
        for sql in partitioned:
            self.assertIn("dataset_id", sql, f"unpruned query: {sql[:200]}")


    def test_chunking_reuses_cached_collections_and_resources(self):
        # Chunking is what bounds memory for the 61k-task requests that exist
        # in production. Feature collections and dataset resources are cached
        # for the whole merge, so a second chunk must not re-fetch them: only
        # the per-task queries repeat.
        from analytics.tasks import merge as merge_module

        task_map = self.build(self.dataset, 6, start=500)

        with mock.patch.object(merge_module, "MERGE_CHUNK_SIZE", 2):
            # Each task's feature once, then 3 chunks x (tasks + data +
            # featmaps), plus collections and resources fetched exactly once
            # for the whole merge.
            with self.assertNumQueries(1 + 3 * 3 + 1 + 1) as ctx:
                status, df = merge_task_results(task_map)

        self.assertEqual(status, "Success")
        self.assertEqual(len(df), 6)

        sql = [q["sql"] for q in ctx.captured_queries]
        self.assertEqual(
            sum(1 for q in sql if "feature_collections" in q), 1,
            "feature collections were re-fetched per chunk",
        )
        self.assertEqual(
            sum(1 for q in sql if "dataset_resources" in q), 1,
            "dataset resources were re-fetched per chunk",
        )


class WriteTaskResultsTestCase(TestCase):
    """write_task_results writes merge_task_results' table straight to a CSV,
    a batch of features at a time, instead of building it in memory."""

    @classmethod
    def setUpTestData(cls):
        cls.fc = FeatureCollection.objects.create(name="fc1", path="/data/fc1", active=True)
        cls.rasters = Dataset.objects.create(name="ds1", path="/data/ds1", active=True)
        cls.counts = Dataset.objects.create(name="ds2", path="/data/ds2", active=True)
        cls.mean = ProcessingOption.objects.create(
            dataset=cls.rasters, short_name="mean", function="rasterstats_default_mean", active=True,
        )
        cls.count = ProcessingOption.objects.create(
            dataset=cls.counts, short_name="count", function="rasterstats_default_count", active=True,
        )
        cls.r2020 = DatasetResource.objects.create(dataset=cls.rasters, name="ds1_2020", path="a.tif")
        cls.r2021 = DatasetResource.objects.create(dataset=cls.rasters, name="ds1_2021", path="b.tif")
        cls.events = DatasetResource.objects.create(dataset=cls.counts, name="ds2_events", path="c.tif")

    def setUp(self):
        import tempfile
        from pathlib import Path

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def feature(self, i, attr=None):
        return FeatMap.objects.create(
            fc=self.fc, geom=Feature.objects.create(shape=Point(i, 0)), name=f"F{i}",
            attr=attr if attr is not None else {"shapeName": f"Place {i}", "shapeISO": ""},
        )

    def task(self, fm, dataset, po, resource, **value):
        task = ExtractTask.objects.create(
            resource_ids=[resource.id], dataset_id=dataset.id, fm=fm, po=po, status=1,
        )
        ExtractData.objects.create(
            extract_task=task, dataset_id=dataset.id, name=po.short_name, **value
        )
        return task

    def build(self):
        """Three features. Their tasks come dataset by dataset, as a request's
        do, so each feature's results are spread across task_map; one feature
        has no count, so the count column has a gap; one has no attributes."""
        a, b, c = self.feature(1), self.feature(2), self.feature(3, attr={})
        tasks = [
            self.task(a, self.rasters, self.mean, self.r2020, float_value=1.5),
            self.task(b, self.rasters, self.mean, self.r2020, float_value=2.5),
            self.task(c, self.rasters, self.mean, self.r2020, float_value=3.5),
            self.task(a, self.rasters, self.mean, self.r2021, float_value=10.25),
            self.task(c, self.counts, self.count, self.events, int_value=12),
            self.task(b, self.counts, self.count, self.events, int_value=7),
        ]
        # a's 2021 mean exists; b has a count; a has no count: a gap
        ExtractTask.objects.filter(id=tasks[5].id).update(fm=b)
        return {t.id: t.dataset_id for t in tasks}, (a, b, c)

    def write(self, task_map, name="results.csv"):
        from analytics.tasks.merge import write_task_results

        path = self.dir / name
        return write_task_results(task_map, path), path

    def test_the_csv_reads_back_as_the_table_would(self):
        task_map, _ = self.build()
        status, path = self.write(task_map)
        self.assertEqual(status, "Success")

        _, df = merge_task_results(task_map)
        old = self.dir / "old.csv"
        df.to_csv(old, index=False)
        pd.testing.assert_frame_equal(pd.read_csv(path), pd.read_csv(old))

    def test_each_feature_is_one_row_in_order_of_its_first_task(self):
        from analytics.tasks import merge as merge_module

        task_map, (a, b, c) = self.build()
        # Chunks of one task: a feature's tasks still land in one row.
        with mock.patch.object(merge_module, "MERGE_CHUNK_SIZE", 1):
            _, path = self.write(task_map)

        df = pd.read_csv(path)
        self.assertEqual(df["geom_id"].tolist(), [a.geom_id, b.geom_id, c.geom_id])
        self.assertEqual(
            list(df.columns),
            [
                # jsonb keeps attribute keys shortest first
                "feature_collection", "geom_id", "boundary.shapeISO", "boundary.shapeName",
                "ds1_2020.mean", "ds1_2021.mean", "ds2_events.count",
            ],
        )
        self.assertEqual(df.loc[0, "ds1_2021.mean"], 10.25)
        self.assertTrue(pd.isna(df.loc[0, "ds2_events.count"]))

    def test_an_integer_column_with_gaps_stays_integers(self):
        # pandas wrote these as floats ("12.0") once a gap made the column float.
        task_map, _ = self.build()
        _, path = self.write(task_map)

        lines = path.read_text().splitlines()
        self.assertTrue(lines[2].endswith(",7"), lines[2])
        self.assertTrue(lines[3].endswith(",12"), lines[3])
        self.assertTrue(lines[1].endswith(","), "a's missing count is an empty cell")

    def test_a_nan_result_is_an_empty_cell(self):
        # Postgres double precision holds NaN; pandas wrote it as an empty
        # cell, and so must this.
        fm = self.feature(9)
        task = self.task(fm, self.rasters, self.mean, self.r2020, float_value=float("nan"))
        other = self.task(self.feature(10), self.rasters, self.mean, self.r2020, float_value=4.0)
        _, path = self.write({task.id: self.rasters.id, other.id: self.rasters.id})

        lines = path.read_text().splitlines()
        self.assertNotIn("nan", path.read_text().lower().replace("shapename", ""))
        self.assertTrue(lines[1].endswith(","), lines[1])

    def test_non_ascii_is_written_as_utf8(self):
        fm = self.feature(11, attr={"shapeName": "Côte d'Ivoire"})
        task = self.task(fm, self.rasters, self.mean, self.r2020, float_value=1.0)
        _, path = self.write({task.id: self.rasters.id})
        self.assertIn("Côte d'Ivoire", path.read_bytes().decode("utf-8"))

    def test_nothing_to_write_is_empty_and_leaves_no_files(self):
        status, path = self.write({})
        self.assertEqual(status, "Empty")
        self.assertEqual(list(self.dir.iterdir()), [])


class WriteTaskFeaturesTestCase(TestCase):
    """write_task_features writes request_features.gpkg in batches by stored
    geometry size, appending each, instead of building it in memory first."""

    @classmethod
    def setUpTestData(cls):
        cls.dataset = Dataset.objects.create(name="ds1", path="/data/ds1", active=True)
        cls.po = ProcessingOption.objects.create(
            dataset=cls.dataset, short_name="mean",
            function="rasterstats_default_mean", active=True,
        )
        cls.fc = FeatureCollection.objects.create(
            name="fc1", path="/data/fc1", active=True
        )
        cls.resource = DatasetResource.objects.create(
            dataset=cls.dataset, name="res", path="r.tif"
        )

    def setUp(self):
        import tempfile
        from pathlib import Path

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "request_features.gpkg"

    def build(self, shapes):
        task_map = {}
        for i, shape in enumerate(shapes):
            fm = FeatMap.objects.create(
                fc=self.fc, geom=Feature.objects.create(shape=shape), name=f"F{i}"
            )
            task = ExtractTask.objects.create(
                resource_ids=[self.resource.id], dataset_id=self.dataset.id,
                fm=fm, po=self.po, status=1, kwargs={"n": i},
            )
            task_map[task.id] = self.dataset.id
        return task_map

    @staticmethod
    def square(x, size=1):
        return Polygon(((x, 0), (x + size, 0), (x + size, size), (x, size), (x, 0)))

    def read(self):
        import pyogrio

        return pyogrio.read_info(self.path), pyogrio.read_dataframe(self.path)

    def test_writes_every_feature_once_in_feature_order(self):
        from analytics.tasks.merge import write_task_features

        task_map = self.build([self.square(i) for i in range(5)])
        # The same feature linked through a second task is written once.
        first_fm = ExtractTask.objects.get(id=min(task_map)).fm
        extra = ExtractTask.objects.create(
            resource_ids=[self.resource.id], dataset_id=self.dataset.id,
            fm=first_fm, po=self.po, status=1, kwargs={"n": "extra"},
        )
        task_map[extra.id] = self.dataset.id

        self.assertEqual(write_task_features(task_map, self.path), "Success")

        info, gdf = self.read()
        self.assertEqual(pyogrio_layers(self.path), ["request_features"])
        self.assertEqual(info["geometry_type"], "MultiPolygon")
        self.assertEqual(info["crs"], "EPSG:4326")
        self.assertEqual(list(info["fields"]), ["feature_collection", "geom_id"])
        expected = list(
            FeatMap.objects.filter(fc=self.fc).order_by("id").values_list("geom_id", flat=True)
        )
        self.assertEqual(gdf["geom_id"].tolist(), expected)
        self.assertEqual(set(gdf["feature_collection"]), {"fc1"})
        self.assertTrue(all(g.geom_type == "MultiPolygon" for g in gdf.geometry))

    def test_batches_append_to_the_same_layer(self):
        from analytics.tasks import merge as merge_module

        task_map = self.build([self.square(i) for i in range(4)])
        # A budget of one byte: every feature is a batch of its own.
        with (
            mock.patch.object(merge_module, "FEATURE_BATCH_BYTES", 1),
            mock.patch.object(
                merge_module.pyogrio, "write_dataframe",
                wraps=merge_module.pyogrio.write_dataframe,
            ) as write,
        ):
            self.assertEqual(merge_module.write_task_features(task_map, self.path), "Success")

        self.assertEqual(write.call_count, 4)
        self.assertEqual([c.kwargs["append"] for c in write.call_args_list], [False, True, True, True])
        info, gdf = self.read()
        self.assertEqual(info["features"], 4)
        self.assertEqual(
            [round(g.bounds[0]) for g in gdf.geometry], [0, 1, 2, 3],
        )

    def test_one_geometry_family_is_its_multi_type(self):
        from analytics.tasks.merge import write_task_features

        write_task_features(self.build([Point(0, 0), Point(1, 1)]), self.path)
        info, gdf = self.read()
        self.assertEqual(info["geometry_type"], "MultiPoint")
        self.assertTrue(all(g.geom_type == "MultiPoint" for g in gdf.geometry))

    def test_mixed_geometry_types_make_a_generic_layer(self):
        from analytics.tasks.merge import write_task_features

        shapes = [
            self.square(0),
            Point(5, 5),
            LineString((0, 0), (1, 1)),
            GeometryCollection(Point(2, 2), self.square(3)),
        ]
        self.assertEqual(write_task_features(self.build(shapes), self.path), "Success")

        info, gdf = self.read()
        self.assertEqual(info["geometry_type"], "Unknown")
        self.assertEqual(
            gdf.geometry.geom_type.tolist(),
            ["MultiPolygon", "MultiPoint", "MultiLineString", "GeometryCollection"],
        )

    def test_query_count_does_not_grow_with_feature_count(self):
        from analytics.tasks.merge import write_task_features

        small = self.build([Point(i, 0) for i in range(2)])
        # Task fm ids (one per dataset), sizes and types, one batch of geometry.
        with self.assertNumQueries(3):
            write_task_features(small, self.path)

        big = self.build([Point(i, 1) for i in range(20)])
        with self.assertNumQueries(3):
            write_task_features(big, self.path.with_name("big.gpkg"))

    def test_a_batch_whose_features_are_gone_is_skipped(self):
        # Features deleted after they were sized: their batch has nothing to
        # write, and the rest are still written.
        from analytics.tasks import merge as merge_module

        task_map = self.build([self.square(i) for i in range(3)])
        gone = ExtractTask.objects.get(id=min(task_map)).fm_id
        real = merge_module._feature_batches

        def size_then_delete(fm_ids):
            batches = real(fm_ids)
            FeatMap.objects.filter(id=gone).delete()
            return batches

        with (
            mock.patch.object(merge_module, "FEATURE_BATCH_BYTES", 1),
            mock.patch.object(merge_module, "_feature_batches", side_effect=size_then_delete),
        ):
            self.assertEqual(merge_module.write_task_features(task_map, self.path), "Success")

        info, _ = self.read()
        self.assertEqual(info["features"], 2)

    def test_nothing_to_write_is_empty_and_writes_no_file(self):
        from analytics.tasks.merge import write_task_features

        self.assertEqual(write_task_features({}, self.path), "Empty")
        self.assertFalse(self.path.exists())


def pyogrio_layers(path):
    import pyogrio

    return [name for name, _ in pyogrio.list_layers(path)]
