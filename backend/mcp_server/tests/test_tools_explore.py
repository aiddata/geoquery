"""The explore tools: catalog search, discovery, and get_data.

Tool bodies are plain functions taking a user, so they are called directly
here; only test_server.py stands a real server up.
"""

import json

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from guardian.shortcuts import assign_perm

from catalog.models import Catalog
from datasets.models import Dataset
from features.models import FeatMap, Feature, FeatureCollection
from geoquery.testing import ReplicaReadsTestMixin
from mcp_server.data.selection import SelectionError
from mcp_server.tools.catalog import (
    _get_boundary,
    _get_citations,
    _get_dataset,
    _list_available_data,
    _search_boundaries,
    _search_boundaries_lines,
    _search_datasets,
    _search_datasets_lines,
)
from mcp_server.tools.explore import (
    _data_block,
    _fit_model_payload,
    _get_data,
    _json_size,
    _or_open,
    gap_lines,
    viz_url,
)
from mcp_server.data.selection import resolve_selection

from .factories import World, make_beta_tester, make_dataset, make_fc, square

User = get_user_model()


class SearchBoundariesTests(TestCase):
    def setUp(self):
        self.world = World()
        make_fc(name="gB_v6_GHA_ADM2", title="Ghana ADM2", group_level=2)
        make_fc(name="gB_v6_GHA_ADM0", title="Ghana", group_level=0)

    def test_matches_on_title(self):
        payload = _search_boundaries(None, query="Ghana")

        self.assertEqual(
            {b["name"] for b in payload["boundaries"]},
            {"gB_v6_GHA_ADM2", "gB_v6_GHA_ADM0"},
        )

    def test_iso3_matches_the_delimited_code_not_a_bare_substring(self):
        make_fc(name="gB_GHANAISH_XXX_ADM1", title="Decoy")

        payload = _search_boundaries(None, iso3="gha")

        self.assertEqual(
            {b["name"] for b in payload["boundaries"]},
            {"gB_v6_GHA_ADM2", "gB_v6_GHA_ADM0"},
        )

    def test_level_narrows_to_one_administrative_level(self):
        payload = _search_boundaries(None, iso3="GHA", level=0)

        self.assertEqual([b["name"] for b in payload["boundaries"]], ["gB_v6_GHA_ADM0"])

    def test_limit_truncates_and_says_so(self):
        payload = _search_boundaries(None, limit=1)

        self.assertEqual(len(payload["boundaries"]), 1)
        self.assertTrue(payload["truncated"])
        self.assertEqual(payload["total_matching"], 3)

    def test_results_carry_source_and_license(self):
        payload = _search_boundaries(None, query="Testland")

        self.assertEqual(payload["boundaries"][0]["source_name"], "geoBoundaries")
        self.assertEqual(payload["boundaries"][0]["license"], "CC BY 4.0")

    def test_private_boundary_is_hidden_from_anonymous_callers(self):
        FeatureCollection.objects.filter(name="gB_v6_GHA_ADM0").update(public=False)

        names = {b["name"] for b in _search_boundaries(None)["boundaries"]}

        self.assertNotIn("gB_v6_GHA_ADM0", names)

    def test_catalog_grant_reveals_it(self):
        FeatureCollection.objects.filter(name="gB_v6_GHA_ADM0").update(public=False)
        user = User.objects.create_user(username="u", email="u@x.test", password="x")
        catalog = Catalog.objects.create(name="c")
        catalog.feature_collections.add(
            FeatureCollection.objects.get(name="gB_v6_GHA_ADM0")
        )
        assign_perm("catalog.access_catalog", user, catalog)

        names = {b["name"] for b in _search_boundaries(user)["boundaries"]}

        self.assertIn("gB_v6_GHA_ADM0", names)

    def test_user_uploads_never_appear(self):
        make_fc(name="user_upload_abc123", is_user_upload=True, public=True)

        names = {b["name"] for b in _search_boundaries(None)["boundaries"]}

        self.assertNotIn("user_upload_abc123", names)


def add_place(fc, name):
    feature = Feature.objects.create(shape=square(0.0, 0.0))
    return FeatMap.objects.create(fc=fc, geom=feature, name=name)


class SearchBoundariesPlacesTests(TestCase):
    """Place names match the features inside boundary sets, not just the sets."""

    def setUp(self):
        self.world = World()
        self.gha2 = make_fc(name="gB_v6_GHA_ADM2", title="Ghana ADM2", group_level=2)
        self.kumasi = add_place(self.gha2, "Kumasi Metropolitan")
        add_place(self.gha2, "Kumasgam")
        self.stp = make_fc(name="gB_v6_STP_ADM1", title="Sao Tome ADM1")
        add_place(self.stp, "Água Grande")

    def test_a_district_name_finds_its_boundary_set_and_feature(self):
        payload = _search_boundaries(None, query="Kumasi")

        self.assertEqual(payload["boundaries"], [])
        self.assertEqual(
            payload["places"],
            [
                {
                    "name": "Kumasi Metropolitan",
                    "feature_id": self.kumasi.geom_id,
                    "boundary": "gB_v6_GHA_ADM2",
                    "boundary_title": "Ghana ADM2",
                    "level": 2,
                }
            ],
        )
        self.assertFalse(payload["places_approximate"])

    def test_substring_matches_leave_out_fuzzy_near_misses(self):
        names = {p["name"] for p in _search_boundaries(None, query="kumasi")["places"]}

        self.assertNotIn("Kumasgam", names)

    def test_a_misspelling_falls_back_to_the_closest_spellings(self):
        payload = _search_boundaries(None, query="Kumassi")

        self.assertTrue(payload["places_approximate"])
        self.assertIn(
            "Kumasi Metropolitan", {p["name"] for p in payload["places"]}
        )

    def test_accents_are_ignored(self):
        names = {p["name"] for p in _search_boundaries(None, query="agua grande")["places"]}

        self.assertEqual(names, {"Água Grande"})

    def test_exact_names_rank_before_partial_ones_at_any_level(self):
        country = make_fc(name="gB_v6_TST_ADM0", title="Testland", group_level=0)
        add_place(country, "Greater Northshire")

        places = _search_boundaries(None, query="northshire")["places"]

        self.assertEqual(
            [p["name"] for p in places], ["Northshire", "Greater Northshire"]
        )

    def test_iso3_and_level_narrow_places_too(self):
        add_place(make_fc(name="gB_v6_GHA_ADM1", title="Ghana ADM1"), "Kumasi Old")

        by_iso3 = _search_boundaries(None, query="Kumasi", iso3="STP")["places"]
        by_level = _search_boundaries(None, query="Kumasi", level=1)["places"]

        self.assertEqual(by_iso3, [])
        self.assertEqual([p["name"] for p in by_level], ["Kumasi Old"])

    def test_limit_truncates_places_and_says_so(self):
        add_place(self.gha2, "Kumasi North")

        payload = _search_boundaries(None, query="Kumasi", limit=1)

        self.assertEqual(len(payload["places"]), 1)
        self.assertTrue(payload["places_truncated"])

    def test_places_in_private_boundaries_are_hidden_until_granted(self):
        self.gha2.public = False
        self.gha2.save()
        user = User.objects.create_user(username="u", email="u@x.test", password="x")

        self.assertEqual(_search_boundaries(user, query="Kumasi")["places"], [])

        catalog = Catalog.objects.create(name="c")
        catalog.feature_collections.add(self.gha2)
        assign_perm("catalog.access_catalog", user, catalog)
        user = User.objects.get(pk=user.pk)  # access is memoized on the instance

        self.assertEqual(len(_search_boundaries(user, query="Kumasi")["places"]), 1)

    def test_places_in_user_uploads_never_appear(self):
        upload = make_fc(name="user_upload_abc123", is_user_upload=True, public=True)
        add_place(upload, "Kumasi Upload")

        names = {p["name"] for p in _search_boundaries(None, query="Kumasi")["places"]}

        self.assertNotIn("Kumasi Upload", names)

    def test_a_place_hit_attributes_its_boundary_set(self):
        self.gha2.source_name = "Ghana Statistical Service"
        self.gha2.save()

        payload = _search_boundaries(None, query="Kumasi")

        self.assertIn("Ghana Statistical Service", payload["attribution"]["text"])

    def test_search_results_carry_no_full_citations(self):
        """Full references arrive with the data; a listing points at them."""
        payload = _search_boundaries(None, query="Kumasi")

        self.assertEqual(set(payload["attribution"]), {"text", "citations"})
        self.assertIn("get_citations", payload["attribution"]["citations"])

    def test_short_queries_skip_place_search(self):
        self.assertEqual(_search_boundaries(None, query="Ku")["places"], [])

    def test_text_names_the_boundary_set_and_how_to_read_the_place(self):
        payload = _search_boundaries(None, query="Kumasi")

        text = "\n".join(_search_boundaries_lines("Kumasi", payload))

        self.assertIn(
            f"Kumasi Metropolitan [feature {self.kumasi.geom_id}] in gB_v6_GHA_ADM2",
            text,
        )
        self.assertIn("get_data(search=", text)

    def test_no_match_explains_what_is_searchable(self):
        payload = _search_boundaries(None, query="Xyzzyville")

        text = "\n".join(_search_boundaries_lines("Xyzzyville", payload))

        self.assertIn("Nothing matched 'Xyzzyville'", text)
        self.assertIn("iso3=", text)


class GetBoundaryTests(TestCase):
    def setUp(self):
        self.world = World()

    def test_counts_features_and_previews_them(self):
        payload = _get_boundary(None, self.world.fc.name)

        self.assertEqual(payload["feature_count"], 2)
        self.assertEqual(
            [f["name"] for f in payload["features_preview"]],
            ["Northshire", "Southshire"],
        )
        self.assertEqual(
            payload["features_preview"][0]["feature_id"], self.world.features[0].id
        )

    def test_carries_full_attribution(self):
        payload = _get_boundary(None, self.world.fc.name)

        self.assertEqual(payload["license"], "CC BY 4.0")
        self.assertIn("geoBoundaries", payload["attribution"]["text"])

    def test_unknown_name_is_an_actionable_error(self):
        with self.assertRaises(SelectionError) as ctx:
            _get_boundary(None, "nope")

        self.assertIn("search_boundaries", str(ctx.exception))


class DatasetToolTests(TestCase):
    def setUp(self):
        self.world = World()

    def test_search_returns_license_and_temporal_range(self):
        payload = _search_datasets(None, query="land")

        (ds,) = payload["datasets"]
        self.assertEqual(ds["name"], "esa_landcover")
        self.assertEqual(ds["license"], "ESA CCI Data Policy")
        self.assertEqual(ds["temporal_range"], "2015–2020")

    def test_tag_filter(self):
        make_dataset(name="rain", title="Rainfall", tags=["climate"])

        payload = _search_datasets(None, tag="climate")

        self.assertEqual([d["name"] for d in payload["datasets"]], ["rain"])

    def _precipitation(self):
        make_dataset(
            name="cru_ts_407_pre_yearly_mean",
            title="Yearly Mean Precipitation - CRU TS (v4.07)",
            description="Yearly mean precipitation from Climate Research Unit.",
            tags=["cru", "precipitation", "environment"],
        )
        make_dataset(
            name="gpm_precipitation_v07b_monthly",
            title="Monthly IMERG (GPM) precipitation (v07B)",
            description="Monthly IMERG GPM precipitation - research version",
            tags=["nasa", "precipitation", "gpm"],
        )

    def test_any_query_word_can_match(self):
        self._precipitation()

        payload = _search_datasets(None, query="rainfall precipitation")

        self.assertEqual(
            {d["name"] for d in payload["datasets"]},
            {"cru_ts_407_pre_yearly_mean", "gpm_precipitation_v07b_monthly"},
        )
        self.assertEqual(payload["query_terms"], ["rainfall", "precipitation"])
        for ds in payload["datasets"]:
            self.assertEqual(ds["matched_terms"], ["precipitation"])

    def test_more_matched_words_rank_first(self):
        self._precipitation()

        payload = _search_datasets(None, query="precipitation imerg")

        self.assertEqual(
            [d["name"] for d in payload["datasets"]],
            ["gpm_precipitation_v07b_monthly", "cru_ts_407_pre_yearly_mean"],
        )

    def test_title_and_tag_hits_outrank_description_hits(self):
        make_dataset(
            name="aaa_mentions", title="Aaa Other", description="Covers drought."
        )
        make_dataset(name="zzz_titled", title="Zzz Drought Index")
        make_dataset(name="zzz_tagged", title="Zzz Other", tags=["drought"])

        payload = _search_datasets(None, query="drought")

        names = [d["name"] for d in payload["datasets"]]
        self.assertEqual(names[-1], "aaa_mentions")
        self.assertEqual(set(names[:2]), {"zzz_titled", "zzz_tagged"})

    def test_whole_words_then_word_starts_then_substrings(self):
        # Titles sort against the expected order, so only match quality can
        # produce it -- and the exact match is only in the (lighter)
        # description, so quality must outrank field weight.
        make_dataset(name="substring", title="Aaa Constrained Population")
        make_dataset(name="word_start", title="Bbb Rainfed Cropland")
        make_dataset(
            name="exact", title="Ccc Climate", description="Monthly rain totals."
        )

        payload = _search_datasets(None, query="rain")

        self.assertEqual(
            [d["name"] for d in payload["datasets"]],
            ["exact", "word_start", "substring"],
        )

    def test_underscores_separate_words_in_names(self):
        make_dataset(name="aaa_pressure", title="Aaa One")
        make_dataset(name="cru_ts_407_pre_yearly_mean", title="Zzz Two")

        payload = _search_datasets(None, query="pre")

        self.assertEqual(
            [d["name"] for d in payload["datasets"]][:2],
            ["cru_ts_407_pre_yearly_mean", "aaa_pressure"],
        )

    def test_case_and_punctuation_split_words(self):
        self._precipitation()

        payload = _search_datasets(None, query="CRU-TS")

        self.assertEqual(payload["query_terms"], ["cru", "ts"])
        self.assertEqual(
            payload["datasets"][0]["name"], "cru_ts_407_pre_yearly_mean"
        )

    def test_stopword_only_query_does_not_match_everything(self):
        payload = _search_datasets(None, query="the")

        self.assertEqual(payload["query_terms"], ["the"])
        self.assertEqual(payload["datasets"], [])

    def test_no_match_offers_the_catalog_tags(self):
        self._precipitation()

        payload = _search_datasets(None, query="rain")

        self.assertEqual(payload["datasets"], [])
        self.assertIn("precipitation", payload["available_tags"])
        text = "\n".join(_search_datasets_lines("rain", payload))
        self.assertIn("Nothing matched 'rain'", text)
        self.assertIn("precipitation", text)

    def test_empty_query_lists_without_matched_terms(self):
        payload = _search_datasets(None)

        (ds,) = payload["datasets"]
        self.assertNotIn("matched_terms", ds)
        self.assertNotIn("available_tags", payload)

    def test_detail_lists_extract_types_as_get_data_accepts_them(self):
        payload = _get_dataset(None, "esa_landcover")

        self.assertEqual(
            sorted(e["short_name"] for e in payload["extract_types"]),
            ["count", "mean"],
        )
        self.assertEqual(payload["resource_count"], 2)
        self.assertNotIn("resources", payload)

    def test_resources_only_when_asked(self):
        payload = _get_dataset(None, "esa_landcover", include_resources=True)

        self.assertEqual(
            [r["year"] for r in payload["resources"]], [2015, 2020]
        )
        self.assertFalse(payload["resources_truncated"])

    def test_private_dataset_is_hidden(self):
        Dataset.objects.filter(pk=self.world.dataset.pk).update(public=False)

        with self.assertRaises(SelectionError):
            _get_dataset(None, "esa_landcover")


class ListAvailableDataTests(ReplicaReadsTestMixin, TestCase):
    def setUp(self):
        self.world = World().fill()

    def test_ready_lists_datasets_with_completed_extracts(self):
        payload = _list_available_data(None, [self.world.fc.name])

        (entry,) = payload["ready"]
        self.assertEqual(entry["dataset"], "esa_landcover")
        self.assertEqual(entry["extract_types"], ["mean"])
        self.assertEqual(entry["resource_count"], 2)
        self.assertEqual(entry["license"], "ESA CCI Data Policy")

    def test_coverage_fraction_reflects_partial_processing(self):
        payload = _list_available_data(None, [self.world.fc.name])

        # Both districts have 2015 values, so every feature is covered.
        self.assertEqual(payload["ready"][0]["coverage_fraction"], 1.0)

    def test_coverage_fraction_below_one_when_features_are_unprocessed(self):
        from features.models import Feature, FeatMap

        from .factories import square

        FeatMap.objects.create(
            fc=self.world.fc,
            geom=Feature.objects.create(shape=square(10.0, 0.0)),
            name="Eastshire",
        )

        payload = _list_available_data(None, [self.world.fc.name])

        self.assertAlmostEqual(payload["ready"][0]["coverage_fraction"], 2 / 3, places=3)

    def test_coverage_fraction_ignores_extract_types_the_caller_cannot_see(self):
        from analytics.models import ProcessingOption
        from features.models import Feature, FeatMap

        from .factories import square

        east = FeatMap.objects.create(
            fc=self.world.fc,
            geom=Feature.objects.create(shape=square(10.0, 0.0)),
            name="Eastshire",
        )
        private = ProcessingOption.objects.create(
            dataset=self.world.dataset, short_name="max", function="f_max",
            active=True, public=False,
        )
        self.world.extract(east, private, self.world.resources[2015], 5.0)

        payload = _list_available_data(None, [self.world.fc.name])

        self.assertAlmostEqual(payload["ready"][0]["coverage_fraction"], 2 / 3, places=3)

    def test_requestable_holds_datasets_with_coverage_but_no_extracts(self):
        make_dataset(name="rain", title="Rainfall", is_global=True)

        payload = _list_available_data(None, [self.world.fc.name])

        self.assertEqual([d["name"] for d in payload["requestable"]], ["rain"])

    def test_a_ready_dataset_is_never_also_requestable(self):
        payload = _list_available_data(None, [self.world.fc.name])

        ready = {e["dataset"] for e in payload["ready"]}
        requestable = {d["name"] for d in payload["requestable"]}
        self.assertEqual(ready & requestable, set())

    def test_non_global_dataset_with_no_coverage_row_is_excluded(self):
        """Without this, every dataset in the catalog would be offered for
        every place, and an export of one would produce nothing."""
        make_dataset(name="elsewhere", title="Elsewhere", is_global=False)

        payload = _list_available_data(None, [self.world.fc.name])

        self.assertNotIn("elsewhere", {d["name"] for d in payload["requestable"]})

    def test_attribution_covers_boundaries_and_ready_datasets(self):
        payload = _list_available_data(None, [self.world.fc.name])

        self.assertIn("ESA Land Cover", payload["attribution"]["text"])
        self.assertIn("geoBoundaries", payload["attribution"]["text"])


class GetCitationsTests(TestCase):
    def setUp(self):
        self.world = World().fill()

    def test_lists_references_for_named_datasets_and_boundaries(self):
        payload = _get_citations(
            None, datasets=["esa_landcover"], boundaries=[self.world.fc.name]
        )

        self.assertIn("Defourny", payload["references"])
        self.assertIn("Runfola", payload["references"])
        self.assertIn("Goodman", payload["references"])

    def test_reports_what_has_no_citation_or_license(self):
        make_dataset(name="bare", title="Bare", citation=None, license=None)

        payload = _get_citations(None, datasets=["bare"])

        self.assertEqual(payload["missing_citation"], ["Bare"])
        self.assertEqual(payload["missing_license"], ["Bare"])

    def test_request_id_cites_everything_the_export_used(self):
        request = self.world.make_request()

        payload = _get_citations(None, request_id=str(request.id))

        self.assertIn("Defourny", payload["references"])
        self.assertIn("Runfola", payload["references"])

    def test_nothing_to_cite_is_an_actionable_error(self):
        with self.assertRaises(SelectionError) as ctx:
            _get_citations(None)

        self.assertIn("request_id", str(ctx.exception))


class GetDataLongShapeTests(ReplicaReadsTestMixin, TestCase):
    """shape="long": the tidy shape a time series is actually asked in."""

    def setUp(self):
        self.world = World().fill()

    def get(self, **kwargs):
        kwargs.setdefault("boundaries", [self.world.fc.name])
        kwargs.setdefault("dataset", "esa_landcover")
        kwargs.setdefault("extract_type", "mean")
        kwargs.setdefault("shape", "long")
        return _get_data(None, **kwargs)

    def test_one_row_per_feature_per_column_with_the_year_split_out(self):
        payload = self.get()

        self.assertEqual(payload["shape"], "long")
        self.assertEqual(payload["total_features"], 2)
        self.assertEqual(payload["total_rows"], 4)
        north_2015 = next(
            r
            for r in payload["rows"]
            if r["name"] == "Northshire" and r["year"] == 2015
        )
        self.assertEqual(north_2015["value"], 10.0)
        self.assertEqual(north_2015["series"], "ESA Land Cover mean")
        self.assertEqual(north_2015["feature_id"], self.world.features[0].id)

    def test_series_change_reports_first_to_last(self):
        (change,) = self.get()["series_change"]

        self.assertEqual(change["name"], "Northshire")
        self.assertEqual((change["first_year"], change["first_value"]), (2015, 10.0))
        self.assertEqual((change["last_year"], change["last_value"]), (2020, 14.0))
        self.assertEqual(change["absolute_change"], 4.0)
        self.assertEqual(change["percent_change"], 40.0)

    def test_a_feature_with_one_point_gets_no_change_row(self):
        # Southshire has 2015 only, so its "change" would be a guess.
        names = {c["name"] for c in self.get()["series_change"]}

        self.assertEqual(names, {"Northshire"})

    def test_limit_counts_features_not_rows(self):
        payload = self.get(limit=1)

        self.assertEqual(payload["page_features"], 1)
        self.assertEqual(len(payload["rows"]), 2)
        self.assertEqual(payload["total_features"], 2)
        self.assertTrue(payload["truncated"])

    def test_undated_columns_are_reported_and_left_out_of_change(self):
        self.world.resources[2020].temporal = None
        self.world.resources[2020].label = "latest"
        self.world.resources[2020].name = "esa_lc_latest"
        self.world.resources[2020].save()

        payload = self.get()

        self.assertEqual(payload["undated_columns"], ["esa_lc_latest.mean"])
        self.assertEqual(payload["series_change"], [])
        undated = next(r for r in payload["rows"] if r["column"] == "esa_lc_latest.mean")
        self.assertIsNone(undated["year"])

    def test_year_falls_back_to_the_resource_name_when_undated(self):
        self.world.resources[2020].temporal = None
        self.world.resources[2020].save()

        payload = self.get()

        self.assertEqual(payload["undated_columns"], [])
        row = next(r for r in payload["rows"] if r["column"] == "esa_lc_2020.mean")
        self.assertEqual(row["year"], 2020)

    def test_geojson_ignores_shape(self):
        payload = self.get(format="geojson")

        self.assertNotIn("shape", payload)
        self.assertIn("geojson", payload)


class TextBlockTests(ReplicaReadsTestMixin, TestCase):
    """What actually reaches the model: values, in the text content block."""

    def setUp(self):
        self.world = World().fill()

    def block(self, **kwargs):
        kwargs.setdefault("boundaries", [self.world.fc.name])
        kwargs.setdefault("dataset", "esa_landcover")
        kwargs.setdefault("extract_type", "mean")
        payload = _get_data(None, **kwargs)
        return _data_block(payload, kwargs.get("shape", "wide"))

    def test_wide_table_is_csv_with_a_column_per_selected_column(self):
        block = self.block()

        self.assertIn("feature_id,name,fc,esa_lc_2015.mean,esa_lc_2020.mean", block)
        self.assertIn("Northshire,gB_v6_TST_ADM1,10.0,14.0", block)
        # A feature with no value gets an empty cell, not a dropped row.
        self.assertIn("Southshire,gB_v6_TST_ADM1,20.0,\n", block)

    def test_values_keep_full_precision(self):
        self.world.extract(
            self.world.fms[1],
            self.world.pos["mean"],
            self.world.resources[2020],
            18054321.0,
        )

        self.assertIn("18054321.0", self.block())

    def test_long_block_carries_the_change_table_too(self):
        block = self.block(shape="long")

        self.assertIn("feature_id,name,fc,series,year,value", block)
        self.assertIn("ESA Land Cover mean,2015,10.0", block)
        self.assertIn("absolute_change,percent_change", block)

    def test_geojson_block_has_properties_and_no_coordinates(self):
        self.world.simplify()

        block = self.block(format="geojson")

        self.assertIn("feature_id,name,fc,esa_lc_2015.mean", block)
        self.assertNotIn("coordinates", block)


class GetDataTableTests(ReplicaReadsTestMixin, TestCase):
    def setUp(self):
        self.world = World().fill()

    def get(self, user=None, **kwargs):
        kwargs.setdefault("boundaries", [self.world.fc.name])
        kwargs.setdefault("dataset", "esa_landcover")
        kwargs.setdefault("extract_type", "mean")
        return _get_data(user, **kwargs)

    def test_returns_one_row_per_feature_with_the_selected_columns(self):
        payload = self.get()

        self.assertEqual(payload["source"], "explore")
        self.assertEqual(payload["total_rows"], 2)
        self.assertEqual(
            [c["name"] for c in payload["columns"]],
            ["esa_lc_2015.mean", "esa_lc_2020.mean"],
        )
        north = next(r for r in payload["rows"] if r["name"] == "Northshire")
        self.assertEqual(north["values"]["esa_lc_2015.mean"], 10.0)
        self.assertEqual(north["feature_id"], self.world.features[0].id)

    def test_partial_columns_are_flagged(self):
        payload = self.get()

        flags = {c["name"]: c["partial"] for c in payload["columns"]}
        self.assertFalse(flags["esa_lc_2015.mean"])
        self.assertTrue(flags["esa_lc_2020.mean"])

    def test_nodata_is_reported_apart_from_partial_processing(self):
        self.world.extract(
            self.world.fms[1], self.world.pos["mean"], self.world.resources[2020], None
        )

        columns = {c["name"]: c for c in self.get()["columns"]}
        lines = gap_lines(list(columns.values()))

        self.assertFalse(columns["esa_lc_2020.mean"]["partial"])
        self.assertEqual(columns["esa_lc_2020.mean"]["no_value_features"], 1)
        self.assertEqual(len(lines), 1)
        self.assertIn("no value in the source", lines[0])
        self.assertIn("esa_lc_2020.mean (1)", lines[0])

    def test_partly_processed_columns_point_to_an_export(self):
        lines = gap_lines(self.get()["columns"])

        self.assertEqual(len(lines), 1)
        self.assertIn("Partly processed", lines[0])
        self.assertIn("esa_lc_2020.mean (1)", lines[0])
        self.assertIn("preview_request", lines[0])

    def test_column_stats_ignore_missing_values(self):
        payload = self.get()

        self.assertEqual(
            payload["column_stats"]["esa_lc_2015.mean"],
            {"min": 10.0, "max": 20.0, "mean": 15.0, "n": 2},
        )
        self.assertEqual(payload["column_stats"]["esa_lc_2020.mean"]["n"], 1)

    def test_years_narrow_the_columns(self):
        payload = self.get(years=[2015])

        self.assertEqual([c["name"] for c in payload["columns"]], ["esa_lc_2015.mean"])

    def test_explicit_columns_are_honoured_exactly(self):
        payload = self.get(columns=["esa_lc_2020.mean"])

        self.assertEqual([c["name"] for c in payload["columns"]], ["esa_lc_2020.mean"])

    def test_unknown_column_lists_the_real_ones(self):
        with self.assertRaises(SelectionError) as ctx:
            self.get(columns=["nope"])

        self.assertIn("esa_lc_2015.mean", str(ctx.exception))

    def test_sorting_puts_nulls_last_in_both_directions(self):
        for descending in (False, True):
            with self.subTest(descending=descending):
                payload = self.get(sort_by="esa_lc_2020.mean", descending=descending)

                self.assertEqual(
                    [r["values"]["esa_lc_2020.mean"] for r in payload["rows"]],
                    [14.0, None],
                )

    def test_sorting_by_an_unreturned_column_is_rejected(self):
        with self.assertRaises(SelectionError):
            self.get(columns=["esa_lc_2015.mean"], sort_by="esa_lc_2020.mean")

    def test_search_filters_by_feature_name(self):
        payload = self.get(search="south")

        self.assertEqual([r["name"] for r in payload["rows"]], ["Southshire"])

    def test_paging_reports_the_full_total(self):
        payload = self.get(limit=1)

        self.assertEqual(len(payload["rows"]), 1)
        self.assertEqual(payload["total_rows"], 2)
        self.assertTrue(payload["truncated"])

        second = self.get(limit=1, offset=1)
        self.assertFalse(second["truncated"])

    @override_settings(MCP_RESULTS_MAX_ROWS=1)
    def test_limit_is_clamped_to_the_configured_maximum(self):
        payload = self.get(limit=500)

        self.assertEqual(payload["limit"], 1)
        self.assertEqual(len(payload["rows"]), 1)

    @override_settings(MCP_RESULTS_MAX_COLUMNS=1)
    def test_column_cap_reports_what_it_dropped(self):
        payload = self.get()

        self.assertEqual(len(payload["columns"]), 1)
        self.assertEqual(payload["columns_omitted"], 1)

    def test_formula_adds_a_column_and_survives_the_column_cap(self):
        with override_settings(MCP_RESULTS_MAX_COLUMNS=1):
            payload = self.get(formula="[esa_lc_2020.mean] - [esa_lc_2015.mean]")

        self.assertEqual(len(payload["columns"]), 1)
        self.assertTrue(payload["columns"][0]["name"].startswith("~"))
        values = [r["values"][payload["columns"][0]["name"]] for r in payload["rows"]]
        self.assertCountEqual(values, [4.0, None])

    def test_viz_url_carries_the_selection(self):
        payload = self.get(make_beta_tester())

        recipe = _recipe_of(payload["viz_url"])
        self.assertEqual(recipe["boundaries"]["fcIds"], [self.world.fc.id])
        self.assertEqual(recipe["view"]["choices"][0]["period"], "esa_lc_2015")

    def test_every_payload_carries_attribution(self):
        payload = self.get()

        self.assertIn("ESA Land Cover", payload["attribution"]["text"])
        self.assertIn("geoBoundaries", payload["attribution"]["text"])

    def test_finished_request_is_readable_by_id(self):
        request = self.world.make_request()

        payload = _get_data(None, request_id=str(request.id))

        self.assertEqual(payload["source"], "request")
        self.assertEqual(payload["total_rows"], 2)
        self.assertIn("ESA Land Cover", payload["attribution"]["text"])

    @override_settings(MCP_MODEL_CONTENT_MAX_BYTES=500)
    def test_model_response_cap_is_explicit_and_retains_a_fitting_row_slice(self):
        payload = {
            "format": "table",
            "rows": [{"name": str(index), "value": "x" * 180} for index in range(8)],
            "truncated": False,
        }

        fitted = _fit_model_payload(payload)

        self.assertLessEqual(_json_size(fitted), 500)
        self.assertTrue(fitted["content_truncated"])
        self.assertEqual(fitted["returned_rows"], len(fitted["rows"]))
        self.assertLess(fitted["returned_rows"], 8)


class GetDataGeoJsonTests(ReplicaReadsTestMixin, TestCase):
    def setUp(self):
        self.world = World().fill().simplify()

    def get(self, user=None, **kwargs):
        kwargs.setdefault("boundaries", [self.world.fc.name])
        kwargs.setdefault("dataset", "esa_landcover")
        kwargs.setdefault("extract_type", "mean")
        kwargs["format"] = "geojson"
        return _get_data(user, **kwargs)

    def test_is_a_valid_feature_collection_with_real_geometry(self):
        collection = self.get()["geojson"]

        self.assertEqual(collection["type"], "FeatureCollection")
        self.assertEqual(len(collection["features"]), 2)
        for feature in collection["features"]:
            self.assertEqual(feature["type"], "Feature")
            self.assertIn("name", feature["properties"])
            self.assertEqual(feature["geometry"]["type"], "Polygon")
            self.assertTrue(feature["geometry"]["coordinates"][0])

    def test_geometry_is_lon_lat_within_the_fixture_extent(self):
        """The simplified tables store EPSG:3857; anything that forgets to
        transform back produces coordinates in the millions."""
        collection = self.get()["geojson"]

        for feature in collection["features"]:
            for lon, lat in feature["geometry"]["coordinates"][0]:
                self.assertGreaterEqual(lon, -1)
                self.assertLessEqual(lon, 4)
                self.assertGreaterEqual(lat, -1)
                self.assertLessEqual(lat, 2)

    def test_values_ride_along_in_properties(self):
        collection = self.get()["geojson"]

        north = next(
            f for f in collection["features"] if f["properties"]["name"] == "Northshire"
        )
        self.assertEqual(north["properties"]["esa_lc_2015.mean"], 10.0)

    def test_carries_a_top_level_attribution_member(self):
        collection = self.get()["geojson"]

        self.assertIn("attribution", collection)
        self.assertIn("ESA Land Cover", collection["attribution"]["text"])

    def test_is_json_serialisable(self):
        json.dumps(self.get()["geojson"])

    @override_settings(MCP_MAP_MAX_FEATURES=1)
    def test_over_the_cap_drops_geometry_but_keeps_every_feature(self):
        payload = self.get(make_beta_tester())

        self.assertTrue(payload["truncated"])
        self.assertTrue(payload["geometry_omitted"])
        self.assertEqual(len(payload["geojson"]["features"]), 2)
        for feature in payload["geojson"]["features"]:
            self.assertIsNone(feature["geometry"])
        self.assertIsNotNone(payload["viz_url"])

    @override_settings(MCP_MODEL_CONTENT_MAX_BYTES=700)
    def test_response_size_cap_drops_geometry_before_values(self):
        features = [
            {
                "type": "Feature",
                "id": index,
                "geometry": {"type": "Polygon", "coordinates": [[[0, 0]] * 40]},
                "properties": {"value": index},
            }
            for index in range(3)
        ]
        payload = {
            "format": "geojson",
            "geojson": {"type": "FeatureCollection", "features": features},
            "geometry_omitted": False,
            "truncated": False,
        }

        fitted = _fit_model_payload(payload)

        self.assertLessEqual(_json_size(fitted), 700)
        self.assertTrue(fitted["geometry_omitted"])
        self.assertEqual(fitted["returned_features"], 3)
        self.assertEqual(
            [feature["properties"]["value"] for feature in fitted["geojson"]["features"]],
            [0, 1, 2],
        )


def _recipe_of(url):
    """The recipe stored behind a share link."""
    from analytics.models import SharedRecipe

    return SharedRecipe.objects.get(id=url.rsplit("/", 1)[1]).recipe


class VizUrlTests(ReplicaReadsTestMixin, TestCase):
    """viz_url is a share link (/app/<id>), the web app's own (GEO-126)."""

    def setUp(self):
        self.world = World().fill()
        self.beta = make_beta_tester()

    def explore(self, beta=True):
        return resolve_selection(
            self.beta if beta else None,
            boundaries=[self.world.fc.name],
            dataset="esa_landcover",
            extract_type="mean",
        )

    def test_explore_link_opens_the_selection_on_the_map(self):
        url = viz_url(self.explore(), col="esa_lc_2015.mean", palette="Blues", scheme="equal")

        self.assertRegex(url, r"^http://[^/]+/app/[0-9A-Za-z]{10}$")
        recipe = _recipe_of(url)
        self.assertEqual(recipe["boundaries"], {"fcIds": [self.world.fc.id], "featureIds": []})
        (item,) = recipe["datasets"]
        self.assertEqual(item["datasetName"], "esa_landcover")
        self.assertEqual(item["extractTypes"], ["mean"])
        layer = {"dataset": "esa_landcover", "version": None, "n": 0}
        view = recipe["view"]
        self.assertEqual(view["tab"], "map")
        self.assertEqual(view["mapped"], layer)
        self.assertEqual(
            view["choices"], [{"layer": layer, "measure": "mean", "period": "esa_lc_2015"}]
        )
        self.assertEqual((view["palette"], view["method"]), ("Blues", "equal"))

    def test_the_same_selection_reuses_its_link(self):
        from analytics.models import SharedRecipe

        first = viz_url(self.explore(), col="esa_lc_2015.mean")
        second = viz_url(self.explore(), col="esa_lc_2015.mean")

        self.assertEqual(first, second)
        self.assertEqual(SharedRecipe.objects.count(), 1)

    def test_periods_are_the_ones_the_payload_has(self):
        """Opening Map & Visualize queues processing for every pending
        column, so the link names only the periods the chat showed."""
        url = viz_url(self.explore(), {"columns": ["esa_lc_2015.mean"]})

        self.assertEqual(_recipe_of(url)["datasets"][0]["resources"], ["esa_lc_2015"])

    def test_measures_are_the_ones_the_payload_has(self):
        """With no extract type every option is allowed, but only the ones
        with columns were shown; the link shouldn't queue the rest."""
        selection = resolve_selection(
            self.beta, boundaries=[self.world.fc.name], dataset="esa_landcover"
        )
        self.assertEqual(len(selection.po_ids), 2)  # mean and count

        url = viz_url(selection, {"columns": ["esa_lc_2015.mean"]})

        self.assertEqual(_recipe_of(url)["datasets"][0]["extractTypes"], ["mean"])

    def test_a_formula_column_keeps_the_styling_but_maps_no_layer(self):
        url = viz_url(self.explore(), col="~[esa_lc_2015.mean] * 2", palette="Blues")

        view = _recipe_of(url)["view"]
        self.assertIsNone(view["mapped"])
        self.assertEqual(view["palette"], "Blues")

    def test_without_the_visualize_feature_the_link_has_no_map_view(self):
        """It opens the selection's Explore step instead, which needs no beta."""
        url = viz_url(self.explore(beta=False), col="esa_lc_2015.mean")

        self.assertNotIn("view", _recipe_of(url))

    def test_request_link_is_the_requests_recipe(self):
        request = self.world.make_request()
        selection = resolve_selection(self.beta, request_id=str(request.id))

        recipe = _recipe_of(viz_url(selection, col="esa_lc_2015.mean"))

        # The datasets are request_recipe's to check (analytics tests); here,
        # that the link is built from the request and opens on the column.
        self.assertEqual(recipe["boundaries"]["fcIds"], [self.world.fc.id])
        self.assertEqual(recipe["view"]["choices"][0]["period"], "esa_lc_2015")

    def test_a_custom_upload_request_has_no_link(self):
        request = self.world.make_request()
        request.data["is_custom_boundary"] = True
        request.save()
        selection = resolve_selection(self.beta, request_id=str(request.id))

        self.assertIsNone(viz_url(selection, col="x"))

    @override_settings(FRONTEND_BASE_URL="")
    def test_no_link_without_a_frontend(self):
        self.assertIsNone(viz_url(self.explore(), col="esa_lc_2015.mean"))

    def test_result_text_only_offers_the_link_when_there_is_one(self):
        self.assertEqual(_or_open({"viz_url": None}), "")
        self.assertEqual(
            _or_open({"viz_url": "http://x/viz/1"}, " for more"),
            ", or open http://x/viz/1 for more",
        )
