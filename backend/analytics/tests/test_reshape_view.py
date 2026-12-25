"""GET /api/analytics/requests/{id}/reshape/: the results CSV reshaped as it streams."""

import csv
import io
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from django.test import AsyncClient, TestCase, override_settings

from analytics.models import Request
from datasets.models import Dataset, DatasetResource

WIDE = (
    "feature_collection,geom_id,boundary.name,esa_2015.mean,esa_2020.mean\n"
    "gb,1,Kabul,0.4,0.5\n"
    "gb,2,Herat,0.3,\n"
)


class ReshapeViewTests(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.requests_dir = Path(tmp.name)
        settings_override = override_settings(REQUESTS_DIR=self.requests_dir)
        settings_override.enable()
        self.addCleanup(settings_override.disable)

        dataset = Dataset.objects.create(name="esa", path="/data/esa", active=True, is_global=True,
                                         type="raster", temporal_type="year")
        for year in (2015, 2020):
            DatasetResource.objects.create(dataset=dataset, name=f"esa_{year}", path=f"esa_{year}.tif",
                                           temporal=datetime(year, 1, 1, tzinfo=UTC))
        self.req = Request.objects.create(
            contact="a@b.c", source="web", status=1,
            data={"datasets": [{"dataset_id": dataset.id, "kwargs": None, "name": None}]},
        )
        self.write_results(self.req, WIDE)

    def write_results(self, req, text):
        d = self.requests_dir / str(req.id)
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{req.id}_results.csv").write_text(text)

    async def fetch(self, req_id, shape):
        response = await AsyncClient().get(f"/api/analytics/requests/{req_id}/reshape/", {"shape": shape})
        body = b""
        if response.streaming:
            body = b"".join([chunk async for chunk in response.streaming_content])
        return response, body.decode()

    async def test_long(self):
        response, body = await self.fetch(self.req.id, "long")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Disposition"],
                         f'attachment; filename="{self.req.id}_results_long.csv"')
        self.assertEqual(list(csv.reader(io.StringIO(body))), [
            ["feature_collection", "geom_id", "boundary.name", "dataset", "date", "measure", "value"],
            ["gb", "1", "Kabul", "esa", "2015", "mean", "0.4"],
            ["gb", "1", "Kabul", "esa", "2020", "mean", "0.5"],
            ["gb", "2", "Herat", "esa", "2015", "mean", "0.3"],
        ])

    async def test_panel(self):
        response, body = await self.fetch(self.req.id, "panel")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(csv.reader(io.StringIO(body))), [
            ["feature_collection", "geom_id", "boundary.name", "date", "esa.mean"],
            ["gb", "1", "Kabul", "2015", "0.4"],
            ["gb", "1", "Kabul", "2020", "0.5"],
            ["gb", "2", "Herat", "2015", "0.3"],
            ["gb", "2", "Herat", "2020", ""],
        ])

    async def test_bad_shape(self):
        response, _ = await self.fetch(self.req.id, "wide")
        self.assertEqual(response.status_code, 400)

    async def test_not_found(self):
        incomplete = await Request.objects.acreate(contact="a@b.c", source="web", status=2, data={})
        self.write_results(incomplete, WIDE)
        no_csv = await Request.objects.acreate(contact="a@b.c", source="web", status=1, data={})
        for req_id in (incomplete.id, no_csv.id, "00000000-0000-0000-0000-000000000000"):
            with self.subTest(req_id=req_id):
                response, _ = await self.fetch(req_id, "long")
                self.assertEqual(response.status_code, 404)
