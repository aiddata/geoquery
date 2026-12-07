"""only_valid must exclude exactly what the extract_valid_tasks view excludes.

only_valid applies the view's conditions directly rather than joining the view,
so the two definitions live apart (migration 0031 and analytics.changes). These
tests build one task per condition and check both agree.
"""

from django.db import connection
from django.test import TestCase

from analytics.changes import only_valid
from analytics.models import ExtractInputState, ExtractInvalidItem, ExtractTask
from analytics.tests.extract_helpers import make_collection, make_dataset, settle_inputs


class OnlyValidTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.dataset, cls.po, (cls.r1, cls.r2) = make_dataset("valid", resources=2)
        cls.reset, cls.reset_po, (cls.reset_r,) = make_dataset("valid-reset")
        cls.boot, cls.boot_po, (cls.boot_r,) = make_dataset("valid-boot")
        cls.fc, cls.fms = make_collection("valid-fc", 3)
        settle_inputs()

    def task(self, dataset, po, resource_ids, fm):
        return ExtractTask.objects.create(
            dataset_id=dataset.id, po=po, resource_ids=resource_ids, fm=fm, status=1,
        )

    def invalid(self, scope_id, item_kind, item_id):
        ExtractInvalidItem.objects.create(
            scope_kind="dataset", scope_id=scope_id, item_kind=item_kind, item_id=item_id,
        )

    def view_ids(self):
        with connection.cursor() as cursor:
            cursor.execute("SELECT id FROM extract_valid_tasks")
            return {row[0] for row in cursor.fetchall()}

    def test_excludes_what_the_view_excludes_and_nothing_else(self):
        fm_ok, fm_bad, fm_other = self.fms
        valid = self.task(self.dataset, self.po, [self.r1.id], fm_ok)
        grouped = self.task(self.dataset, self.po, [self.r1.id, self.r2.id], fm_other)
        bad_feature = self.task(self.dataset, self.po, [self.r1.id], fm_bad)
        reset = self.task(self.reset, self.reset_po, [self.reset_r.id], fm_ok)
        boot = self.task(self.boot, self.boot_po, [self.boot_r.id], fm_ok)

        ExtractInputState.objects.filter(kind="dataset", object_id=self.reset.id).update(reset_tasks=True)
        ExtractInputState.objects.filter(kind="dataset", object_id=self.boot.id).update(bootstrap_pending=True)
        self.invalid(self.dataset.id, "feature", fm_bad.id)

        expected = {valid.id, grouped.id}
        everything = ExtractTask.objects.filter(
            id__in=[valid.id, grouped.id, bad_feature.id, reset.id, boot.id]
        )
        self.assertEqual(set(only_valid(everything).values_list("id", flat=True)), expected)
        self.assertEqual(self.view_ids(), expected)

    def test_an_invalid_option_or_resource_excludes_only_its_own_dataset(self):
        fm = self.fms[0]
        a = self.task(self.dataset, self.po, [self.r1.id], fm)
        # r2 appears second in the array, so ANY() must look past the first element
        b = self.task(self.dataset, self.po, [self.r1.id, self.r2.id], self.fms[1])
        other = self.task(self.reset, self.reset_po, [self.reset_r.id], fm)

        self.invalid(self.dataset.id, "resource", self.r2.id)
        valid_ids = set(only_valid(ExtractTask.objects.all()).values_list("id", flat=True))
        self.assertEqual(valid_ids, {a.id, other.id})
        self.assertEqual(self.view_ids(), valid_ids)

        self.invalid(self.dataset.id, "option", self.po.id)
        valid_ids = set(only_valid(ExtractTask.objects.all()).values_list("id", flat=True))
        self.assertEqual(valid_ids, {other.id})
        self.assertEqual(self.view_ids(), valid_ids)
        self.assertNotIn(b.id, valid_ids)
