"""DocBuilder: the results-zip documentation page.

The licence rows and the boundaries block are what a reader of a downloaded
zip has to work from months later, offline, with no access to the app -- so
they are asserted on the rendered HTML rather than on the builder's internals.
"""

import tempfile
from pathlib import Path

from django.test import TestCase

from analytics.models import ExtractTask, ProcessingOption, Request, RequestMap
from analytics.tasks.documentation import DocBuilder
from datasets.models import Dataset, DatasetResource
from features.models import Feature, FeatMap, FeatureCollection


class DocBuilderAttributionTests(TestCase):
    def setUp(self):
        self.dataset = Dataset.objects.create(
            name="ds",
            path="/data/rasters/ds",
            type="raster",
            title="A Dataset",
            source_name="Some Agency",
            source_url="https://agency.test",
            license="CC BY 4.0",
            license_url="https://creativecommons.org/licenses/by/4.0/",
            citation="Author, A. (2020). A Dataset.",
        )
        self.resource = DatasetResource.objects.create(
            dataset=self.dataset, name="ds-r1", path="r1.tif"
        )
        self.po = ProcessingOption.objects.create(
            dataset=self.dataset,
            short_name="mean",
            function="f",
            active=True,
            public=True,
        )
        self.fc = FeatureCollection.objects.create(
            name="gB_v6_GHA_ADM2",
            path="/data/boundaries/gha2.gpkg",
            title="Ghana ADM2",
            source_name="geoBoundaries",
            source_url="https://www.geoboundaries.org/",
            license="CC BY 4.0",
            license_url="https://creativecommons.org/licenses/by/4.0/",
            citation="Runfola, D. et al. (2020). geoBoundaries.",
        )
        self.fm = FeatMap.objects.create(
            fc=self.fc, geom=Feature.objects.create(shape="POINT(0 0)")
        )
        self.request = Request.objects.create(
            contact="a@example.com",
            custom_name="My export",
            status=1,
            data={"datasets": [{"dataset_name": "ds", "dataset_type": "raster"}]},
        )
        task = ExtractTask.objects.create(
            dataset_id=self.dataset.id,
            resource_ids=[self.resource.id],
            fm=self.fm,
            po=self.po,
        )
        RequestMap.objects.create(
            request=self.request, task=task, dataset_id=self.dataset.id
        )

    def render(self) -> str:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "doc.html"
            DocBuilder(self.request, out, "http://localhost:8000").build_doc()
            return out.read_text(encoding="utf-8")

    def test_completed_time_is_shown_once_stamped(self):
        from analytics.management.commands.manage_user_requests import stamp_completion

        self.assertIsNone(self.request.complete_time)
        stamped = stamp_completion(self.request)

        html = self.render()
        self.assertIn(stamped.strftime("%Y"), html.split("<th>Completed</th>", 1)[1][:120])
        self.assertNotIn("<th>Completed</th><td>—</td>", html.replace("\n", "").replace(" ", ""))
        # An existing completion time is kept, not replaced
        self.assertEqual(stamp_completion(self.request), stamped)

    def test_requester_email_is_not_in_the_page(self):
        html = self.render()

        self.assertNotIn("a@example.com", html)
        self.assertNotIn("<th>Email</th>", html)

    def test_request_details_json_leaves_out_email_and_account(self):
        from analytics.management.commands.manage_user_requests import public_request_details

        details = public_request_details(self.request)

        self.assertNotIn("contact", details)
        self.assertNotIn("user_id", details)
        self.assertNotIn("a@example.com", str(details))
        self.assertEqual(details["custom_name"], "My export")

    def test_time_periods_are_summarized_with_the_full_list_kept(self):
        labels = [f"{y}{m:02d}" for y in (2020, 2021) for m in range(1, 13)]
        self.request.data["datasets"][0]["resource_labels"] = labels
        self.request.save()

        html = self.render()

        self.assertIn("January 2020 – December 2021 (24 months)", html)
        self.assertIn("All 24 time periods", html)
        self.assertIn("202001, 202002", html)

    def test_unrecognized_time_periods_are_listed_as_before(self):
        self.request.data["datasets"][0]["resource_labels"] = ["Q1", "Q2"]
        self.request.save()

        html = self.render()

        self.assertIn("<td>Q1, Q2</td>", html)
        self.assertNotIn("time periods</summary>", html)

    def test_dataset_card_carries_a_license_row(self):
        html = self.render()

        self.assertIn("<th>License</th>", html)
        self.assertIn(
            '<a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>', html
        )

    def test_boundaries_block_names_source_license_and_citation(self):
        html = self.render()

        self.assertIn("Boundaries (1)", html)
        self.assertIn("Ghana ADM2", html)
        self.assertIn('<a href="https://www.geoboundaries.org/">geoBoundaries</a>', html)
        self.assertIn("Runfola, D. et al. (2020). geoBoundaries.", html)

    def _add_boundaries(self, titles, **overrides):
        """Boundary sets in the request, with the Ghana set's source,
        licence and citation unless overridden."""
        fields = {
            "source_name": self.fc.source_name,
            "source_url": self.fc.source_url,
            "license": self.fc.license,
            "license_url": self.fc.license_url,
            "citation": self.fc.citation,
            **overrides,
        }
        for i, title in enumerate(titles):
            fc = FeatureCollection.objects.create(
                name=f"fc_{title}_{i}", path=f"/data/boundaries/{i}.gpkg", title=title, **fields
            )
            fm = FeatMap.objects.create(fc=fc, geom=Feature.objects.create(shape="POINT(0 0)"))
            task = ExtractTask.objects.create(
                dataset_id=self.dataset.id, resource_ids=[self.resource.id], fm=fm, po=self.po
            )
            RequestMap.objects.create(
                request=self.request, task=task, dataset_id=self.dataset.id
            )

    def test_shared_citation_is_shown_once_for_every_set_it_covers(self):
        self._add_boundaries(["China ADM2", "China ADM1"])

        html = self.render()

        self.assertIn("Boundaries (3)", html)
        self.assertEqual(html.count("Runfola, D. et al. (2020). geoBoundaries."), 1)
        self.assertIn("<th>Used for</th><td>China ADM1, China ADM2, Ghana ADM2</td>", html)

    def test_different_citations_stay_on_separate_cards(self):
        self._add_boundaries(
            ["Park A"],
            source_name="WDPA",
            source_url="https://www.protectedplanet.net",
            citation="UNEP-WCMC (2024). WDPA.",
        )

        html = self.render()

        self.assertIn("Boundaries (2)", html)
        boundaries = html.split("Boundaries (2)", 1)[1]
        self.assertEqual(boundaries.count('class="dataset-card"'), 2)
        self.assertIn("<th>Boundary</th><td>Park A</td>", html)
        self.assertIn("<th>Boundary</th><td>Ghana ADM2</td>", html)
        self.assertIn("UNEP-WCMC (2024). WDPA.", html)

    def test_long_list_of_sets_collapses(self):
        self._add_boundaries([f"Country {i:02d} ADM1" for i in range(14)])

        html = self.render()

        self.assertIn("Country 09 ADM1 and 5 more", html)
        self.assertIn("All 15 boundary sets", html)
        self.assertIn("Country 13 ADM1, Ghana ADM2</p>", html)

    def test_links_without_a_scheme_are_made_absolute(self):
        # Stored bare (714 boundaries hold "geoboundaries.org"), these would
        # otherwise resolve relative to the page they are opened from.
        Dataset.objects.filter(pk=self.dataset.pk).update(
            source_url="www.protectedplanet.net", license_url="license.test/terms"
        )
        FeatureCollection.objects.filter(pk=self.fc.pk).update(source_url="geoboundaries.org")

        html = self.render()

        self.assertIn('href="https://www.protectedplanet.net"', html)
        self.assertIn('href="https://license.test/terms"', html)
        self.assertIn('href="https://geoboundaries.org"', html)

    def test_unrecorded_license_says_so_instead_of_rendering_blank(self):
        Dataset.objects.filter(pk=self.dataset.pk).update(license=None, license_url=None)
        FeatureCollection.objects.filter(pk=self.fc.pk).update(license=None)

        html = self.render()

        self.assertEqual(
            html.count("Not recorded — check the source before redistributing"), 2
        )

    def test_unrecorded_boundary_citation_says_so(self):
        FeatureCollection.objects.filter(pk=self.fc.pk).update(citation=None)

        self.assertIn("Not recorded — cite the source above", self.render())

    def test_geopackage_is_linked_as_its_own_download(self):
        html = self.render()

        url = f"http://localhost:8000/requests/{self.request.id}/request_features.gpkg"
        self.assertIn(f'<th>GeoPackage</th><td><a href="{url}">', html)

    def test_geoquery_citation_still_rendered(self):
        self.assertIn("GeoQuery: Integrating HPC systems", self.render())

    def test_request_with_no_tasks_omits_the_boundaries_block(self):
        RequestMap.objects.all().delete()

        self.assertNotIn("Boundaries (", self.render())
