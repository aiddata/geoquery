"""Dataset groups (GEO-52): group ingest JSON, summary field, group endpoint."""

import json
import tempfile
from pathlib import Path
from unittest import mock

from datetime import datetime, timezone

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import connection
from django.test import SimpleTestCase, TestCase
from django.test.utils import CaptureQueriesContext
from guardian.shortcuts import assign_perm

from analytics.models import ProcessingOption
from catalog.models import Catalog
from datasets.ingest import DatasetGroupError, expand_dataset_group, ingest_dataset_group
from datasets.measures import group_measure_description
from datasets.models import Dataset, DatasetResource
from datasets.serializers import DatasetSummarySerializer
from geoquery.testing import ReplicaReadsTestMixin


def group_json(**overrides):
    data = {
        "type": "dataset_group",
        "group": {
            "name": "wp_test",
            "title": "WorldPop test",
            "description": "Population by age and sex",
            "order": {"Sex": ["Female", "Male"], "Age band": ["0–1", "1–4"]},
        },
        "defaults": {
            "type": "raster",
            "file_extension": ".tif",
            "license": "CC BY 4.0",
            "other": {"resolution": "0.0083", "version": "R2025A"},
        },
        "members": [
            {"name": f"wp_test_{s}_{a}", "path": f"/data/wp_test/{s}_{a}",
             "file_mask": "YYYY.tif", "dimensions": {"Sex": sex, "Age band": band}}
            for s, sex in (("f", "Female"), ("m", "Male"))
            for a, band in (("0", "0–1"), ("1", "1–4"))
        ],
    }
    data.update(overrides)
    return data


class GroupExpansionTests(SimpleTestCase):
    def test_defaults_are_merged_and_member_fields_win(self):
        data = group_json()
        data["defaults"]["variable_description"] = "people"
        data["members"][0]["variable_description"] = "people per km²"
        members = expand_dataset_group(data)
        self.assertEqual(len(members), 4)
        self.assertEqual(members[0]["variable_description"], "people per km²")
        self.assertEqual(members[1]["variable_description"], "people")
        self.assertEqual(members[1]["license"], "CC BY 4.0")
        self.assertEqual(members[1]["type"], "raster")
        self.assertNotIn("dimensions", members[0])

    def test_titles_and_short_names_are_generated_in_order(self):
        member = expand_dataset_group(group_json())[1]
        self.assertEqual(member["title"], "WorldPop test: Female, 1–4")
        self.assertEqual(member["short_name"], "Female, 1–4")

    def test_a_members_own_title_is_kept(self):
        data = group_json()
        data["members"][0]["title"] = "Girls under one"
        self.assertEqual(expand_dataset_group(data)[0]["title"], "Girls under one")

    def test_other_is_merged_and_carries_the_group(self):
        data = group_json()
        data["members"][2]["other"] = {"version": "R2025A-fix"}
        member = expand_dataset_group(data)[2]
        self.assertEqual(member["other"]["resolution"], "0.0083")
        self.assertEqual(member["other"]["version"], "R2025A-fix")
        self.assertEqual(
            member["other"]["group"],
            {
                "name": "wp_test",
                "title": "WorldPop test",
                "description": "Population by age and sex",
                "order": {"Sex": ["Female", "Male"], "Age band": ["0–1", "1–4"]},
                "dimensions": {"Sex": "Male", "Age band": "0–1"},
            },
        )

    def assertInvalid(self, data, *fragments):
        with self.assertRaises(DatasetGroupError) as ctx:
            expand_dataset_group(data)
        for fragment in fragments:
            self.assertIn(fragment, str(ctx.exception))

    def test_group_needs_a_name_an_order_and_members(self):
        self.assertInvalid({**group_json(), "group": {"order": {"Sex": ["Female"]}}}, "group.name")
        data = group_json()
        del data["group"]["order"]
        self.assertInvalid(data, "group.order")
        self.assertInvalid(group_json(members=[]), "no members")

    def test_member_name_problems(self):
        data = group_json()
        data["members"][1]["name"] = data["members"][0]["name"]
        del data["members"][2]["name"]
        self.assertInvalid(data, "wp_test_f_0: name used by another member", "member 2: no name")

    def test_dimension_problems_are_all_reported(self):
        data = group_json()
        data["members"][0]["dimensions"] = {"Sex": "Female"}
        data["members"][1]["dimensions"] = {"Sex": "Other", "Age band": "1–4"}
        data["members"][3]["dimensions"] = {"Sex": "Male", "Age band": "0–1"}
        self.assertInvalid(
            data,
            "wp_test_f_0: dimensions ['Sex'] do not match group.order ['Age band', 'Sex']",
            "wp_test_f_1: values not in group.order: Sex='Other'",
            "wp_test_m_1: same dimensions as wp_test_m_0",
        )


class GroupValidationTests(SimpleTestCase):
    def assertInvalid(self, data, *fragments):
        with self.assertRaises(DatasetGroupError) as ctx:
            expand_dataset_group(data)
        for fragment in fragments:
            self.assertIn(fragment, str(ctx.exception))

    def test_shared_fields_must_match(self):
        data = group_json()
        data["members"][0]["license"] = "CC BY-NC 4.0"
        data["members"][1]["source_name"] = "Other"
        self.assertInvalid(
            data,
            "license differs between members: 'CC BY 4.0', 'CC BY-NC 4.0'",
            "source_name differs between members: 'Other', None",
        )

    def test_blank_citations_do_not_count_as_different(self):
        data = group_json()
        data["defaults"].pop("citation", None)
        for i, member in enumerate(data["members"]):
            member.pop("citation", None)
            if i < 2:
                member["citation"] = ["", "  "][i]
        expand_dataset_group(data)

    def test_differing_citations_need_a_group_citation(self):
        data = group_json()
        data["members"][0]["citation"] = "A (2025)"
        self.assertInvalid(data, "members have different citations; set group.citation")
        data["group"]["citation"] = "A and B (2025)"
        members = expand_dataset_group(data)
        self.assertEqual(members[0]["citation"], "A (2025)")
        self.assertEqual(members[0]["other"]["group"]["citation"], "A and B (2025)")
        self.assertNotIn("source_url", members[0]["other"]["group"])

    def test_group_overrides_must_be_strings(self):
        data = group_json()
        data["group"]["source_url"] = ["https://a"]
        self.assertInvalid(data, "group.source_url must be a string")

    def test_units_notes_and_source_url_may_differ(self):
        data = group_json()
        data["members"][0]["variable_description"] = "mm"
        data["members"][0]["details"] = "Notes"
        data["members"][0]["source_url"] = "https://a"
        member = expand_dataset_group(data)[0]
        self.assertEqual(member["variable_description"], "mm")
        self.assertEqual(member["source_url"], "https://a")

    def test_non_dict_order_is_rejected(self):
        data = group_json()
        data["group"]["order"] = ["Sex"]
        self.assertInvalid(data, "group.order must map each dimension")
        data["group"]["order"] = {"Sex": "Female"}
        self.assertInvalid(data, "group.order must map each dimension")

    def test_non_dict_dimensions_are_rejected(self):
        data = group_json()
        data["members"][0]["dimensions"] = ["Female"]
        self.assertInvalid(data, "wp_test_f_0: dimensions must be an object")

    def test_non_string_member_value_is_reported(self):
        data = group_json()
        data["members"][0]["dimensions"] = {"Sex": 1, "Age band": "0–1"}
        self.assertInvalid(data, "wp_test_f_0: values not in group.order: Sex=1")

    def test_title_and_short_name_in_defaults_are_ignored(self):
        data = group_json()
        data["defaults"]["title"] = "Same"
        data["defaults"]["short_name"] = "Same"
        members = expand_dataset_group(data)
        self.assertEqual(members[0]["title"], "WorldPop test: Female, 0–1")
        self.assertEqual(members[0]["short_name"], "Female, 0–1")

    def test_empty_member_title_is_generated(self):
        data = group_json()
        data["members"][0]["title"] = ""
        data["members"][0]["short_name"] = None
        member = expand_dataset_group(data)[0]
        self.assertEqual(member["title"], "WorldPop test: Female, 0–1")
        self.assertEqual(member["short_name"], "Female, 0–1")

    def test_other_is_just_the_group_without_defaults_other(self):
        data = group_json()
        del data["defaults"]["other"]
        self.assertEqual(list(expand_dataset_group(data)[0]["other"]), ["group"])

    def test_over_long_title_is_reported(self):
        data = group_json()
        data["members"][1]["title"] = "x" * 201
        self.assertInvalid(data, "wp_test_f_1: title must be a string of at most 200")

    def test_numeric_title_is_reported(self):
        data = group_json()
        data["members"][0]["title"] = 5
        self.assertInvalid(data, "wp_test_f_0: title must be a string")


class GroupIngestTests(TestCase):
    def test_update_flag_passes_through(self):
        with mock.patch("datasets.ingest.ingest_dataset") as ingest:
            ingest_dataset_group(group_json(), update=True)
        self.assertEqual(ingest.call_count, 4)
        for c in ingest.call_args_list:
            self.assertEqual(c.kwargs, {"update": True, "update_or_insert": False})

    def test_failure_rolls_back_all_members(self):
        calls = []

        def fake(member, **kwargs):
            calls.append(member)
            Dataset.objects.create(name=member["name"], path=member["path"])
            if len(calls) == 3:
                raise RuntimeError("boom")

        with mock.patch("datasets.ingest.ingest_dataset", side_effect=fake):
            with self.assertRaises(RuntimeError):
                ingest_dataset_group(group_json())
        self.assertEqual(Dataset.objects.filter(name__startswith="wp_test").count(), 0)

    def test_each_member_is_ingested_with_the_flags(self):
        with mock.patch("datasets.ingest.ingest_dataset") as ingest:
            ingest_dataset_group(group_json(), update_or_insert=True)
        self.assertEqual(ingest.call_count, 4)
        names = [c.args[0]["name"] for c in ingest.call_args_list]
        self.assertEqual(names, ["wp_test_f_0", "wp_test_f_1", "wp_test_m_0", "wp_test_m_1"])
        for c in ingest.call_args_list:
            self.assertEqual(c.kwargs, {"update": False, "update_or_insert": True})

    def test_metadata_only_updates_each_member(self):
        with mock.patch("datasets.ingest.update_dataset_metadata") as update, \
                mock.patch("datasets.ingest.ingest_dataset") as ingest:
            ingest_dataset_group(group_json(), metadata_only=True)
        self.assertEqual(update.call_count, 4)
        ingest.assert_not_called()
        self.assertEqual(update.call_args_list[0].args[0]["other"]["group"]["name"], "wp_test")

    def test_invalid_group_writes_nothing(self):
        data = group_json()
        data["members"][1]["dimensions"] = {"Sex": "Female", "Age band": "0–1"}
        with mock.patch("datasets.ingest.ingest_dataset") as ingest:
            with self.assertRaises(DatasetGroupError):
                ingest_dataset_group(data)
        ingest.assert_not_called()

    def test_members_missing_from_the_file_are_warned_about_not_deleted(self):
        Dataset.objects.create(name="wp_test_x_9", path="/d/x9", other={"group": {"name": "wp_test"}})
        Dataset.objects.create(name="unrelated", path="/d/u", other={"group": {"name": "other"}})
        with mock.patch("datasets.ingest.ingest_dataset"), \
                mock.patch("datasets.ingest.logger") as logger:
            ingest_dataset_group(group_json())
        warnings = " ".join(str(c.args[0]) for c in logger.warning.call_args_list)
        self.assertIn("wp_test_x_9", warnings)
        self.assertNotIn("unrelated", warnings)
        self.assertTrue(Dataset.objects.filter(name="wp_test_x_9").exists())


class GroupCommandTests(SimpleTestCase):
    def write(self, tmp, data):
        path = Path(tmp) / "ingest.json"
        path.write_text(json.dumps(data))
        return str(path)

    def test_group_json_goes_to_the_group_ingest(self):
        cmd = "datasets.management.commands.ingest_dataset"
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch(f"{cmd}.ingest_dataset_group") as group, \
                mock.patch(f"{cmd}.ingest_dataset") as single, \
                mock.patch("analytics.changes.wake_sync"):
            call_command("ingest_dataset", self.write(tmp, group_json()), metadata_only=True, skip_checks=True)
        group.assert_called_once()
        self.assertEqual(group.call_args.kwargs["metadata_only"], True)
        single.assert_not_called()

    def test_plain_json_still_goes_to_the_dataset_ingest(self):
        cmd = "datasets.management.commands.ingest_dataset"
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch(f"{cmd}.ingest_dataset_group") as group, \
                mock.patch(f"{cmd}.ingest_dataset") as single, \
                mock.patch("analytics.changes.wake_sync"):
            call_command("ingest_dataset", self.write(tmp, {"name": "ds", "path": "/d/ds"}), skip_checks=True)
        single.assert_called_once()
        group.assert_not_called()


GROUP = {
    "name": "wp_test",
    "title": "WorldPop test",
    "description": "Population by age and sex",
    "order": {"Sex": ["Female", "Male"]},
    "dimensions": {"Sex": "Female"},
}


class SummaryGroupFieldTests(ReplicaReadsTestMixin, TestCase):
    def test_group_comes_from_other(self):
        ds = Dataset.objects.create(name="a", path="/d/a", other={"group": GROUP, "version": "x"})
        self.assertEqual(
            DatasetSummarySerializer(ds).data["group"],
            {"name": "wp_test", "title": "WorldPop test",
             "rank": [0], "dimensions": {"Sex": "Female"}},
        )

    def test_rank_hides_other_values(self):
        group = {**GROUP, "order": {"Sex": ["Female", "Male"], "Age": ["0", "1"]},
                 "dimensions": {"Sex": "Male", "Age": "0"}}
        ds = Dataset.objects.create(name="b", path="/d/b", other={"group": group})
        data = DatasetSummarySerializer(ds).data["group"]
        self.assertEqual(data["rank"], [1, 0])
        self.assertNotIn("order", data)

    def test_no_group_is_null(self):
        for i, other in enumerate([None, {}, {"group": {"title": "no name"}}, {"group": "bad"}]):
            ds = Dataset.objects.create(name=f"n{i}", path=f"/d/n{i}", other=other)
            self.assertIsNone(DatasetSummarySerializer(ds).data["group"], other)

    def test_list_endpoint_includes_it(self):
        Dataset.objects.create(name="a", path="/d/a", active=True, public=True, other={"group": GROUP})
        rows = self.client.get("/api/datasets/").json()
        self.assertEqual(rows[0]["group"]["name"], "wp_test")


class GroupEndpointTests(ReplicaReadsTestMixin, TestCase):
    def test_nothing_varies_for_a_uniform_group(self):
        self.member("wp_f", "Female", [2015], ["sum"])
        self.member("wp_m", "Male", [2015], ["sum"])
        data = self.get()
        self.assertEqual(data["varies"], [])
        self.assertEqual(data["citation"], "WorldPop (2025)")
        self.assertNotIn("variable_description", data["members"][0])

    def test_differing_metadata_is_listed_per_member(self):
        self.member("wp_f", "Female", [2015], ["sum"], variable_description="mm",
                    details="From A", other={"resolution": "0.5"}, citation="A (2025)",
                    source_url="https://a", group={"citation": "A and B (2025)"})
        self.member("wp_m", "Male", [2015], ["sum"], variable_description="°C",
                    details="From B", citation="B (2025)", source_url="https://b")
        data = self.get()
        self.assertEqual(
            data["varies"],
            ["variable_description", "details", "resolution", "citation", "source_url"],
        )
        self.assertEqual(data["citation"], "A and B (2025)")
        for field in ("variable_description", "details", "resolution", "source_url"):
            self.assertIsNone(data[field], field)
        by = {m["name"]: m for m in data["members"]}
        self.assertEqual(by["wp_f"]["variable_description"], "mm")
        self.assertEqual(by["wp_m"]["variable_description"], "°C")
        self.assertEqual(by["wp_f"]["resolution"], 0.5)
        self.assertEqual(by["wp_m"]["resolution"], 0.0083)
        self.assertEqual(by["wp_f"]["citation"], "A (2025)")
        self.assertEqual(by["wp_m"]["source_url"], "https://b")

    def test_blank_and_missing_values_do_not_vary(self):
        self.member("wp_f", "Female", [2015], ["sum"], details="")
        self.member("wp_m", "Male", [2015], ["sum"], details="  ")
        self.member("wp_x", "Both", [2015], ["sum"])
        self.assertEqual(self.get()["varies"], [])

    def test_measures_worded_per_member_get_a_generic_label(self):
        self.member("wp_f", "Female", [2015], ["mean", "count"], measure_descriptions={
            "mean": "Average CH4 {{{The average CH4, in ppbv.}}}", "count": "cells"})
        self.member("wp_m", "Male", [2015], ["mean", "count"], measure_descriptions={
            "mean": "Average NO2 {{{The average NO2, in µmol/m².}}}", "count": "cells"})
        types = {t["short_name"]: t["description"] for t in self.get()["extract_types"]}
        self.assertEqual(types["mean"], group_measure_description("mean"))
        self.assertTrue(types["mean"].startswith("Average {{{"))
        self.assertEqual(types["count"], "cells")

    def test_matching_fields_stay_shared_when_others_vary(self):
        self.member("wp_f", "Female", [2015], ["sum"], variable_description="people")
        self.member("wp_m", "Male", [2015], ["sum"], variable_description="people",
                    details="Adjusted")
        data = self.get()
        self.assertEqual(data["varies"], ["details"])
        self.assertEqual(data["variable_description"], "people")
        by = {m["name"]: m for m in data["members"]}
        self.assertEqual(by["wp_m"]["details"], "Adjusted")
        self.assertNotIn("variable_description", by["wp_m"])

    def member(self, name, sex, years, measures, public=True, order=None,
               other=None, group=None, measure_descriptions=None, **fields):
        ds = Dataset.objects.create(
            name=name, path=f"/d/{name}", active=True, public=public, type="raster",
            title=f"WorldPop test: {sex}", temporal_type="year",
            **{"citation": "WorldPop (2025)", **fields},
            other={
                "group": {**GROUP, "dimensions": {"Sex": sex},
                          **({} if order is None else {"order": order}),
                          **(group or {})},
                "resolution": "0.0083",
                **(other or {}),
            },
        )
        for y in years:
            if y is None:
                DatasetResource.objects.create(
                    dataset=ds, name=f"{name}_none", label=None, path=f"/d/{name}/none.tif"
                )
                continue
            DatasetResource.objects.create(
                dataset=ds, name=f"{name}_{y}", label=str(y), path=f"/d/{name}/{y}.tif",
                temporal=datetime(y, 1, 1, tzinfo=timezone.utc),
            )
        for m in measures:
            ProcessingOption.objects.create(
                dataset=ds, short_name=m, function="zonal_stats", active=True, public=True,
                description=(measure_descriptions or {}).get(m, ""),
            )
        return ds

    def get(self, name="wp_test", status=200):
        response = self.client.get(f"/api/datasets/groups/{name}/")
        self.assertEqual(response.status_code, status)
        return response.json()

    def test_shared_measures_and_periods_only(self):
        self.member("wp_f", "Female", [2015, 2020, 2025], ["sum", "mean"])
        self.member("wp_m", "Male", [2015, 2020], ["sum"])
        data = self.get()
        self.assertEqual(data["name"], "wp_test")
        self.assertEqual(data["title"], "WorldPop test")
        self.assertEqual(data["order"], {"Sex": ["Female", "Male"]})
        self.assertEqual([t["short_name"] for t in data["extract_types"]], ["sum"])
        self.assertEqual([r["name"] for r in data["resources"]], ["2015", "2020"])
        self.assertEqual(data["citation"], "WorldPop (2025)")
        self.assertEqual(data["resolution"], 0.0083)
        for key in ("id", "filters", "outcomes"):
            self.assertNotIn(key, data)

    def test_members_carry_dimensions_and_resource_names(self):
        self.member("wp_f", "Female", [2015], ["sum"])
        self.member("wp_m", "Male", [2015], ["sum"])
        self.assertEqual(
            self.get()["members"],
            [
                {"name": "wp_f", "title": "WorldPop test: Female", "dimensions": {"Sex": "Female"},
                 "resource_names": {"2015": "wp_f_2015"}},
                {"name": "wp_m", "title": "WorldPop test: Male", "dimensions": {"Sex": "Male"},
                 "resource_names": {"2015": "wp_m_2015"}},
            ],
        )

    def test_hidden_members_are_left_out(self):
        self.member("wp_f", "Female", [2015, 2020], ["sum", "mean"])
        self.member("wp_m", "Male", [2015, 2020], ["sum", "mean"])
        # Hidden member has fewer periods and measures; it must not narrow the rest
        self.member("wp_x", "Other", [2015], ["sum"], public=False)
        data = self.get()
        self.assertEqual([m["name"] for m in data["members"]], ["wp_f", "wp_m"])
        self.assertEqual([r["name"] for r in data["resources"]], ["2015", "2020"])
        self.assertEqual([t["short_name"] for t in data["extract_types"]], ["mean", "sum"])

    def test_order_gains_values_missing_from_it(self):
        self.member("wp_f", "Female", [2015], ["sum"])
        self.member("wp_x", "Other", [2015], ["sum"])
        self.assertEqual(self.get()["order"], {"Sex": ["Female", "Other"]})

    def test_metadata_from_first_member_with_an_order(self):
        self.member("wp_a", "Female", [2015], ["sum"], order={})
        self.member("wp_b", "Male", [2015], ["sum"])
        data = self.get()
        self.assertEqual(data["order"], {"Sex": ["Female", "Male"]})
        self.assertEqual(data["title"], "WorldPop test")

    def test_dataset_named_groups_is_still_reachable(self):
        Dataset.objects.create(name="groups", path="/d/groups", active=True, public=True)
        response = self.client.get("/api/datasets/groups/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["name"], "groups")

    def test_unlabelled_resource_is_none(self):
        self.member("wp_f", "Female", [None], ["sum"])
        self.member("wp_m", "Male", [None], ["sum"])
        data = self.get()
        self.assertEqual([r["name"] for r in data["resources"]], ["none"])
        self.assertEqual(data["members"][0]["resource_names"], {"none": "wp_f_none"})
        self.assertNotIn("id", data["resources"][0])

    def test_temporal_bounds_follow_shared_periods(self):
        self.member("wp_f", "Female", [2010, 2015, 2020], ["sum"])
        self.member("wp_m", "Male", [2015, 2020, 2025], ["sum"])
        data = self.get()
        self.assertTrue(data["temporal_start"].startswith("2015-01-01"))
        self.assertTrue(data["temporal_end"].startswith("2020-01-01"))

    def test_temporal_bounds_null_without_periods(self):
        self.member("wp_f", "Female", [], ["sum"])
        data = self.get()
        self.assertIsNone(data["temporal_start"])
        self.assertIsNone(data["temporal_end"])

    def test_extract_types_follow_user_access(self):
        ds = self.member("wp_f", "Female", [2015], ["sum"])
        granted = ProcessingOption.objects.create(
            dataset=ds, short_name="max", function="max", active=True, public=False
        )
        inactive = ProcessingOption.objects.create(
            dataset=ds, short_name="min", function="min", active=False, public=False
        )
        catalog = Catalog.objects.create(name="Extra options")
        catalog.processing_options.add(granted, inactive)
        user = get_user_model().objects.create_user(username="u", email="u@example.com", password="x")
        assign_perm("catalog.access_catalog", user, catalog)

        names = lambda: [t["short_name"] for t in self.get()["extract_types"]]
        self.assertEqual(names(), ["sum"])
        self.client.force_login(user)
        self.assertEqual(names(), ["max", "sum"])

    def test_query_count_does_not_grow_with_members(self):
        self.member("wp_a", "Female", [2015, 2020], ["sum", "mean"])
        with CaptureQueriesContext(connection) as one:
            self.get()
        self.member("wp_b", "Male", [2015, 2020], ["sum", "mean"])
        self.member("wp_c", "Other", [2015, 2020], ["sum", "mean"])
        with CaptureQueriesContext(connection) as three:
            self.get()
        self.assertGreater(len(one), 0)
        self.assertEqual(len(three), len(one))

    def test_order_is_narrowed_to_visible_members(self):
        self.member("wp_f", "Female", [2015], ["sum"])
        self.member("wp_m", "Male", [2015], ["sum"], public=False)
        self.assertEqual(self.get()["order"], {"Sex": ["Female"]})

    def test_404_when_no_member_is_visible(self):
        self.member("wp_m", "Male", [2015], ["sum"], public=False)
        self.get(status=404)
        self.get("nope", status=404)
