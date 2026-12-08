"""Check availability from pair cursors against availability read from tasks.

Read-only, and on the "replica" alias like the readers themselves, so it is
safe to run against production from any backend pod. The task read is the
slow path this replaces: on a large collection it can take minutes and reads
every task of the selection. ``--max-features`` keeps a random sample to
collections it can afford.

A difference is either the documented blind spot of the cursor path (a
feature below a cursor whose task is queued or failed rather than complete)
or a bug. Either way it is printed per dataset and option, with the counts
from both sides.
"""

import random
import time

from django.core.management.base import BaseCommand, CommandError
from django.db.models import Count

from analytics.availability import selection_availability
from analytics.models import ProcessingOption
from features.models import FeatureCollection

_DB = "replica"


class Command(BaseCommand):
    help = "Compare cursor-derived availability with a full task read, per collection (read-only)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--boundary", action="append", default=[],
            help="Collection name to check; repeatable.",
        )
        parser.add_argument(
            "--sample", type=int, default=0,
            help="Also check this many random selectable collections.",
        )
        parser.add_argument(
            "--max-features", type=int, default=2000,
            help="Largest collection --sample may pick (default 2000).",
        )
        parser.add_argument("--seed", type=int, default=None, help="Seed for --sample.")

    def handle(self, *args, **options):
        collections = list(
            FeatureCollection.objects.using(_DB)
            .filter(name__in=options["boundary"])
            .values_list("id", "name")
        )
        missing = set(options["boundary"]) - {name for _, name in collections}
        if missing:
            raise CommandError(f"No collection named: {', '.join(sorted(missing))}")

        if options["sample"]:
            candidates = list(
                FeatureCollection.objects.using(_DB)
                .filter(active=True, is_user_upload=False)
                .annotate(n=Count("featmap"))
                .filter(n__gt=0, n__lte=options["max_features"])
                .exclude(id__in=[fc_id for fc_id, _ in collections])
                .values_list("id", "name")
            )
            rng = random.Random(options["seed"])
            collections += rng.sample(candidates, min(options["sample"], len(candidates)))

        if not collections:
            raise CommandError("Nothing to check: pass --boundary and/or --sample.")

        po_ids = list(
            ProcessingOption.objects.using(_DB)
            .filter(active=True, dataset__active=True)
            .values_list("id", flat=True)
        )

        differing = 0
        totals = {"cursor": 0.0, "tasks": 0.0}
        for fc_id, name in collections:
            started = time.perf_counter()
            fast = selection_availability([fc_id], po_ids, using=_DB)
            cursor_s = time.perf_counter() - started
            started = time.perf_counter()
            slow = selection_availability([fc_id], po_ids, using=_DB, force_live=True)
            tasks_s = time.perf_counter() - started
            totals["cursor"] += cursor_s
            totals["tasks"] += tasks_s

            diffs = _differences(fast, slow)
            differing += bool(diffs)
            self.stdout.write(
                f"{'DIFF' if diffs else 'ok  '} {name}: {fast.total_features} features, "
                f"{len(slow.options)} options ready; cursor {cursor_s * 1000:.0f} ms "
                f"({len(fast.live_dataset_ids)} datasets read from tasks), "
                f"tasks {tasks_s * 1000:.0f} ms"
            )
            for line in diffs:
                self.stdout.write(f"     {line}")

        self.stdout.write(
            f"\n{len(collections) - differing}/{len(collections)} collections agree. "
            f"Total: cursor {totals['cursor']:.1f} s, tasks {totals['tasks']:.1f} s."
        )


def _differences(fast, slow) -> list[str]:
    lines = []
    for dataset_id in sorted(set(fast.datasets) | set(slow.datasets)):
        a, b = fast.datasets.get(dataset_id, 0), slow.datasets.get(dataset_id, 0)
        if a != b:
            lines.append(f"dataset {dataset_id}: cursor {a} features, tasks {b}")
    for key in sorted(set(fast.options) | set(slow.options)):
        a, b = fast.options.get(key, 0), slow.options.get(key, 0)
        if a != b:
            lines.append(f"dataset {key[0]} option {key[1]}: cursor {a} features, tasks {b}")
    return lines
