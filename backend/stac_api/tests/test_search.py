from django.contrib.gis.geos import Polygon
from django.test import TestCase
from django.urls import reverse

from datasets.models import Dataset, DatasetResource
from geoquery.testing import ReplicaReadsTestMixin


def make_dataset(**overrides):
    defaults = dict(
        active=True, public=True, name="test-dataset", path="test-dataset",
        type="raster", title="Test Dataset",
    )
    defaults.update(overrides)
    return Dataset.objects.create(**defaults)


class StacSearchViewTests(ReplicaReadsTestMixin, TestCase):
    def test_no_params_returns_all_items(self):
        dataset = make_dataset(name="ds-one", path="ds-one")
        DatasetResource.objects.create(dataset=dataset, name="ds-one-a", path="/x/a.tif")
        DatasetResource.objects.create(dataset=dataset, name="ds-one-b", path="/x/b.tif")

        response = self.client.get(reverse("stac_api:search"))

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["type"], "FeatureCollection")
        self.assertEqual(len(data["features"]), 2)

    def test_bbox_filters_to_overlapping_items(self):
        dataset = make_dataset(name="ds-one", path="ds-one")
        DatasetResource.objects.create(
            dataset=dataset, name="ds-one-in", path="/x/in.tif",
            spatial_extent=Polygon.from_bbox((0, 0, 10, 10)),
        )
        DatasetResource.objects.create(
            dataset=dataset, name="ds-one-out", path="/x/out.tif",
            spatial_extent=Polygon.from_bbox((50, 50, 60, 60)),
        )

        response = self.client.get(reverse("stac_api:search"), {"bbox": "0,0,10,10"})

        ids = {f["id"] for f in response.json()["features"]}
        self.assertEqual(ids, {"ds-one-in"})

    def test_datetime_interval_filters(self):
        dataset = make_dataset(name="ds-one", path="ds-one")
        DatasetResource.objects.create(
            dataset=dataset, name="ds-one-2020", path="/x/2020.tif", temporal="2020-06-01T00:00:00Z"
        )
        DatasetResource.objects.create(
            dataset=dataset, name="ds-one-2021", path="/x/2021.tif", temporal="2021-06-01T00:00:00Z"
        )

        response = self.client.get(
            reverse("stac_api:search"),
            {"datetime": "2020-01-01T00:00:00Z/2020-12-31T00:00:00Z"},
        )

        ids = {f["id"] for f in response.json()["features"]}
        self.assertEqual(ids, {"ds-one-2020"})

    def test_open_ended_datetime_interval(self):
        dataset = make_dataset(name="ds-one", path="ds-one")
        DatasetResource.objects.create(
            dataset=dataset, name="ds-one-2020", path="/x/2020.tif", temporal="2020-06-01T00:00:00Z"
        )
        DatasetResource.objects.create(
            dataset=dataset, name="ds-one-2021", path="/x/2021.tif", temporal="2021-06-01T00:00:00Z"
        )

        response = self.client.get(
            reverse("stac_api:search"), {"datetime": "2021-01-01T00:00:00Z/.."}
        )

        ids = {f["id"] for f in response.json()["features"]}
        self.assertEqual(ids, {"ds-one-2021"})

    def test_collections_param_restricts_scope(self):
        ds_one = make_dataset(name="ds-one", path="ds-one")
        ds_two = make_dataset(name="ds-two", path="ds-two")
        DatasetResource.objects.create(dataset=ds_one, name="ds-one-a", path="/x/a.tif")
        DatasetResource.objects.create(dataset=ds_two, name="ds-two-a", path="/x/b.tif")

        response = self.client.get(reverse("stac_api:search"), {"collections": "ds-one"})

        ids = {f["id"] for f in response.json()["features"]}
        self.assertEqual(ids, {"ds-one-a"})

    def test_post_accepts_json_body_with_same_filters(self):
        dataset = make_dataset(name="ds-one", path="ds-one")
        DatasetResource.objects.create(dataset=dataset, name="ds-one-a", path="/x/a.tif")

        response = self.client.post(
            reverse("stac_api:search"),
            data={"collections": ["ds-one"]},
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        ids = {f["id"] for f in response.json()["features"]}
        self.assertEqual(ids, {"ds-one-a"})

    def test_bbox_search_finds_item_via_dataset_fallback_geometry(self):
        dataset = make_dataset(
            name="ds-one", path="ds-one",
            spatial_extent=Polygon.from_bbox((0, 0, 10, 10)),
        )
        DatasetResource.objects.create(dataset=dataset, name="ds-one-a", path="/x/a.tif")

        response = self.client.get(reverse("stac_api:search"), {"bbox": "0,0,10,10"})

        ids = {f["id"] for f in response.json()["features"]}
        self.assertEqual(ids, {"ds-one-a"})

    def test_number_matched_exceeds_number_returned_when_limited(self):
        dataset = make_dataset(name="ds-one", path="ds-one")
        for i in range(5):
            DatasetResource.objects.create(dataset=dataset, name=f"ds-one-{i}", path=f"/x/{i}.tif")

        response = self.client.get(reverse("stac_api:search"), {"limit": 2})

        data = response.json()
        self.assertEqual(data["numberMatched"], 5)
        self.assertEqual(data["numberReturned"], 2)

    def test_post_accepts_bbox_as_json_array(self):
        dataset = make_dataset(name="ds-one", path="ds-one")
        DatasetResource.objects.create(
            dataset=dataset, name="ds-one-in", path="/x/in.tif",
            spatial_extent=Polygon.from_bbox((0, 0, 10, 10)),
        )

        response = self.client.post(
            reverse("stac_api:search"),
            data={"bbox": [0, 0, 10, 10]},
            content_type="application/json",
        )

        self.assertEqual(response.status_code, 200)
        ids = {f["id"] for f in response.json()["features"]}
        self.assertEqual(ids, {"ds-one-in"})

    def test_unknown_collection_name_returns_empty_not_error(self):
        make_dataset(name="ds-one", path="ds-one")

        response = self.client.get(reverse("stac_api:search"), {"collections": "does-not-exist"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["features"], [])

    def test_combined_bbox_and_datetime_filters(self):
        dataset = make_dataset(name="ds-one", path="ds-one")
        DatasetResource.objects.create(
            dataset=dataset, name="ds-one-match", path="/x/match.tif",
            spatial_extent=Polygon.from_bbox((0, 0, 10, 10)), temporal="2020-06-01T00:00:00Z",
        )
        DatasetResource.objects.create(
            dataset=dataset, name="ds-one-wrong-place", path="/x/wp.tif",
            spatial_extent=Polygon.from_bbox((50, 50, 60, 60)), temporal="2020-06-01T00:00:00Z",
        )
        DatasetResource.objects.create(
            dataset=dataset, name="ds-one-wrong-time", path="/x/wt.tif",
            spatial_extent=Polygon.from_bbox((0, 0, 10, 10)), temporal="2021-06-01T00:00:00Z",
        )

        response = self.client.get(
            reverse("stac_api:search"),
            {"bbox": "0,0,10,10", "datetime": "2020-01-01T00:00:00Z/2020-12-31T00:00:00Z"},
        )

        ids = {f["id"] for f in response.json()["features"]}
        self.assertEqual(ids, {"ds-one-match"})

    def test_malformed_bbox_returns_400(self):
        response = self.client.get(reverse("stac_api:search"), {"bbox": "not,a,bbox"})
        self.assertEqual(response.status_code, 400)

    def test_malformed_datetime_returns_400(self):
        response = self.client.get(reverse("stac_api:search"), {"datetime": "not-a-date"})
        self.assertEqual(response.status_code, 400)

    def test_malformed_limit_returns_400(self):
        response = self.client.get(reverse("stac_api:search"), {"limit": "lots"})
        self.assertEqual(response.status_code, 400)


class StacSearchParameterTests(ReplicaReadsTestMixin, TestCase):
    """What pystac-client, QGIS and STAC Browser send, and rely on coming back."""

    def setUp(self):
        self.url = reverse("stac_api:search")
        self.one = make_dataset(name="ds-one", path="ds-one", temporal_type="year")
        self.two = make_dataset(name="ds-two", path="ds-two")
        for year in (2019, 2020, 2021):
            DatasetResource.objects.create(
                dataset=self.one, name=f"one-{year}", path=f"/x/{year}.tif", label=str(year),
                temporal=f"{year}-01-01T00:00:00Z", spatial_extent=Polygon.from_bbox((0, 0, 10, 10)),
            )
        DatasetResource.objects.create(
            dataset=self.two, name="two-a", path="/x/a.tif", temporal="2020-06-01T00:00:00Z",
            spatial_extent=Polygon.from_bbox((170, 0, 180, 10)),
        )

    def get(self, params):
        response = self.client.get(self.url, params)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def post(self, body):
        response = self.client.post(self.url, data=body, content_type="application/json")
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def ids(self, data):
        return [f["id"] for f in data["features"]]

    def link(self, data, rel):
        return next((item for item in data["links"] if item["rel"] == rel), None)

    def test_get_paging_reaches_every_item_and_keeps_the_filters(self):
        data = self.get({"collections": "ds-one", "limit": 2})
        self.assertEqual((self.ids(data), data["numberMatched"]), (["one-2019", "one-2020"], 3))
        data = self.client.get(self.link(data, "next")["href"]).json()
        self.assertEqual(self.ids(data), ["one-2021"])
        self.assertIsNone(self.link(data, "next"))

    def test_post_paging_merges_the_offset_into_the_body(self):
        body = {"collections": ["ds-one"], "limit": 2}
        following = self.link(self.post(body), "next")
        self.assertEqual((following["method"], following["merge"]), ("POST", True))
        self.assertEqual(self.ids(self.post({**body, **following["body"]})), ["one-2021"])

    def test_ids(self):
        self.assertEqual(self.ids(self.get({"ids": "one-2020,two-a"})), ["one-2020", "two-a"])
        self.assertEqual(self.ids(self.post({"ids": ["two-a"]})), ["two-a"])

    def test_repeated_collections_key(self):
        data = self.client.get(f"{self.url}?collections=ds-one&collections=ds-two").json()
        self.assertEqual(data["numberMatched"], 4)

    def test_intersects(self):
        point = {"type": "Point", "coordinates": [175, 5]}
        self.assertEqual(self.ids(self.post({"intersects": point})), ["two-a"])
        response = self.client.post(
            self.url, data={"intersects": point, "bbox": [0, 0, 1, 1]}, content_type="application/json"
        )
        self.assertEqual(response.status_code, 400)

    def test_bbox_with_elevation_and_across_the_antimeridian(self):
        self.assertEqual(self.ids(self.get({"bbox": "170,0,-5,175,5,5"})), ["two-a"])
        self.assertEqual(self.ids(self.get({"bbox": "175,0,-175,10"})), ["two-a"])

    def test_a_year_is_found_by_any_day_in_it(self):
        self.assertEqual(self.ids(self.get({"datetime": "2019-07-01T00:00:00Z"})), ["one-2019"])
        properties = self.get({"ids": "one-2019"})["features"][0]["properties"]
        self.assertEqual(properties["start_datetime"], "2019-01-01T00:00:00Z")
        self.assertEqual(properties["end_datetime"], "2019-12-31T23:59:59Z")

    def test_limit_above_the_maximum_is_lowered(self):
        self.assertEqual(self.get({"limit": 100000})["numberReturned"], 4)

    def test_sortby(self):
        data = self.get({"sortby": "-datetime", "collections": "ds-one"})
        self.assertEqual(self.ids(data), ["one-2021", "one-2020", "one-2019"])
        data = self.post({"sortby": [{"field": "properties.datetime", "direction": "asc"}]})
        self.assertEqual(self.ids(data)[0], "one-2019")

    def test_query_extension(self):
        self.assertEqual(self.ids(self.post({"query": {"title": {"in": ["2019", "2021"]}}})),
                         ["one-2019", "one-2021"])
        self.assertEqual(self.ids(self.get({"query": '{"title": {"eq": "2020"}}'})), ["one-2020"])

    def test_fields_extension(self):
        [feature] = self.post(
            {"ids": ["one-2020"], "fields": {"include": ["properties.title"], "exclude": []}}
        )["features"]
        self.assertEqual(feature["properties"], {"title": "2020"})
        self.assertEqual((feature["id"], feature["collection"]), ("one-2020", "ds-one"))
        self.assertNotIn("geometry", feature)
        [feature] = self.get({"ids": "one-2020", "fields": "-geometry"})["features"]
        self.assertNotIn("geometry", feature)
        self.assertIn("links", feature)

    def test_bad_parameters_are_refused_in_the_ogc_error_shape(self):
        for body in (
            {"filter": "x = 1"}, {"query": {"title": {"like": "x"}}}, {"query": [1]},
            {"intersects": {"type": "Nope"}}, {"bbox": [0, 10, 1, 0]}, {"bbox": [1, 2]}, {"limit": 0},
            {"offset": -1}, {"ids": [1]}, {"datetime": "2021-01-01T00:00:00Z/2020-01-01T00:00:00Z"},
            {"datetime": 2020}, {"sortby": [{"direction": "asc"}]}, {"fields": {"include": [1]}},
        ):
            with self.subTest(body=body):
                response = self.client.post(self.url, data=body, content_type="application/json")
                self.assertEqual(response.status_code, 400, response.content)
                self.assertEqual(set(response.json()), {"code", "description"})
