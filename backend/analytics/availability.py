"""What a selection of boundaries can already be read for, mostly without reading its tasks.

"Which datasets and extract types are processed for these features, and for
how many of them?" is what the Explore picker and the MCP server's
list_available_data ask. Answering it from ``extract_tasks`` means touching
every task of the selection: one row per feature, extract type and resource
set, about 2,900 per feature in production. A Kenya ADM2 selection (290
features) touched ~830k task rows twice and took over a minute; a 650k-feature
collection could not be answered at all.

Most of the answer is already recorded elsewhere, in the pairs'
``cursor_fm_id``. A current pair's cursor means every *eligible* feature at or
below it is accounted for: it has a task row, sits in an outstanding lease, or
belongs to a scope whose durable rewind is still pending (see
ExtractTaskBuildProgress). Rule those last two out (no overlapping lease, both
scopes clean), and every eligible feature at or below the cursor has a task.
Pairs walk feat_map in two laps (analytics.first_pass): on lap 1 the cursor
speaks only for first-pass features (ADM0-3 and collections without a level),
and a pair on lap 2 has accounted for every first-pass feature as well as
everything up to its cursor. So a selection made only of first-pass
collections is vouched for by any lap-2 pair, or by a lap-1 cursor past its
highest feature; any other selection only by a lap-2 cursor past it.
When, for every extract type of a dataset, some current pair vouches for the
selection that way, the features processed are exactly the
eligible ones: all of them for a global dataset, the covered ones
(``coverage.status = 1``) for any other. Lease pages draw only from those.
That costs a few small-table reads, plus a count of the selection's
features and, for a non-global dataset, of its covered ones: no task is
read, though those two counts still grow with the selection.

Everything the cursor cannot vouch for falls back to reading tasks, as before,
restricted to the datasets concerned so each scan stays inside its own
partition:

* a dataset whose input state is missing, dirty, unavailable or holds a
  pending rewind, or that has pending targeted-reset items;
* an extract type with no current pair (request-only options), or whose
  pairs do not yet vouch for the whole selection;
* an outstanding lease of one of its extract types over the selection;
* the whole selection, when a collection's state is not clean, a feature
  in it has a pending targeted reset, or it holds a user upload or an
  inactive collection (the lease page skips both, so no cursor speaks for
  them).

The fallback reads exactly what readers may serve (``only_valid``, completed,
standard or current-pair tasks), so a reset in progress makes a dataset read
as unprocessed here exactly as it does in get_data.

What the cursor path does not see: a feature below the cursor whose task
exists but is not completed. A request task still queued (the pair skipped
the feature because a task already existed), or one that failed every
attempt. Such a feature counts as processed here, and get_data and show_map
report it per column as not yet processed. In steady state there are none
(zero pending, claimed and failed tasks in production, 2026-11-19);
``manage.py compare_availability`` measures the difference on a live database.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import dataclass, field

from django.db import connections, transaction
from django.db.models import Q

from analytics.changes import only_valid
from analytics.first_pass import first_pass_sql
from analytics.models import ExtractTask, ExtractTaskBuildProgress

logger = logging.getLogger(__name__)

# Clean and settled: nothing sync still has to reconcile, none of the flags
# that make a scope unavailable (analytics.changes.UNAVAILABLE_SQL), and no
# rewind that leaves features below a cursor without tasks.
_CLEAN_STATE_SQL = """
    s.generation = s.applied_generation
    AND s.rewind_from IS NULL
    AND NOT (s.reset_tasks OR s.reset_coverage OR s.bootstrap_pending)
"""

def _selection_sql():
    return f"""
    SELECT
        (SELECT count(*) FROM feat_map fm WHERE fm.fc_id = ANY(%(fc_ids)s::int[])),
        (SELECT max(fm.id) FROM feat_map fm WHERE fm.fc_id = ANY(%(fc_ids)s::int[])),
        EXISTS (SELECT 1 FROM feature_collections fc
                WHERE fc.id = ANY(%(fc_ids)s::int[])
                  AND (fc.is_user_upload OR NOT fc.active)),
        (SELECT count(*) FROM extract_input_state s
         WHERE s.kind = 'collection' AND s.object_id = ANY(%(fc_ids)s::int[])
           AND {_CLEAN_STATE_SQL}),
        EXISTS (SELECT 1 FROM extract_invalid_items i
                JOIN feat_map fm ON fm.id = i.item_id
                WHERE i.item_kind = 'feature' AND fm.fc_id = ANY(%(fc_ids)s::int[])),
        NOT EXISTS (SELECT 1 FROM feature_collections fc
                    WHERE fc.id = ANY(%(fc_ids)s::int[]) AND NOT {first_pass_sql("fc")})
"""

# One row per requested extract type: how far its current pairs have walked
# feat_map, on any lap and on lap 2 (NULL with no such pair), whether any is
# on lap 2, and whether anything about its dataset or its in-flight work stops
# those cursors from vouching for it.
_OPTIONS_SQL = f"""
    WITH in_flight AS (
        SELECT DISTINCT l.po_id
        FROM extract_task_leases l
        WHERE l.po_id = ANY(%(po_ids)s::int[])
          AND EXISTS (SELECT 1 FROM feat_map fm
                      WHERE fm.id = ANY(l.fm_ids) AND fm.fc_id = ANY(%(fc_ids)s::int[]))
    )
    SELECT po.dataset_id, po.id, d.is_global,
           w.any_lap, w.second_lap, w.on_second_lap,
           EXISTS (SELECT 1 FROM extract_input_state s
                   WHERE s.kind = 'dataset' AND s.object_id = po.dataset_id
                     AND {_CLEAN_STATE_SQL}),
           EXISTS (SELECT 1 FROM extract_invalid_items i
                   WHERE i.scope_kind = 'dataset' AND i.scope_id = po.dataset_id),
           po.id IN (SELECT po_id FROM in_flight)
    FROM processing_options po
    JOIN datasets d ON d.id = po.dataset_id
    CROSS JOIN LATERAL (
        SELECT max(p.cursor_fm_id) AS any_lap,
               max(p.cursor_fm_id) FILTER (WHERE p.lap = 2) AS second_lap,
               COALESCE(bool_or(p.lap = 2), false) AS on_second_lap
        FROM extract_task_build_progress p
        WHERE p.po_id = po.id AND p.current
    ) w
    WHERE po.id = ANY(%(po_ids)s::int[])
"""


def _walked_to(any_lap, second_lap, on_second_lap, first_pass_only, max_fm_id):
    """The highest feature id an extract type's current pairs vouch for, for
    this selection (None: no pair speaks for it)."""
    if first_pass_only:
        return max_fm_id if on_second_lap else any_lap
    return second_lap

# Features a non-global dataset's leases may draw from: those its coverage
# has confirmed (the lease page's own _COVERED rule).
_COVERED_SQL = """
    SELECT c.dataset_id, count(*)
    FROM feat_map fm
    JOIN coverage c ON c.geom_id = fm.geom_id AND c.status = 1
    WHERE fm.fc_id = ANY(%(fc_ids)s::int[]) AND c.dataset_id = ANY(%(dataset_ids)s::int[])
    GROUP BY c.dataset_id
"""


@dataclass(frozen=True)
class Availability:
    """Completed extracts for a selection of features.

    ``options`` maps (dataset_id, po_id) to the number of features with a
    completed extract for that option, for at least one resource. ``datasets``
    maps dataset_id to the number with one for any of the requested options. An
    absent key means none. ``live_dataset_ids`` are the datasets answered by
    reading tasks rather than from pair cursors.
    """

    total_features: int = 0
    options: dict[tuple[int, int], int] = field(default_factory=dict)
    datasets: dict[int, int] = field(default_factory=dict)
    live_dataset_ids: frozenset[int] = frozenset()

    def coverage_fraction(self, dataset_id: int) -> float:
        if not self.total_features:
            return 0.0
        return round(self.datasets.get(dataset_id, 0) / self.total_features, 3)


@contextmanager
def _one_snapshot(using):
    """Every statement from one snapshot, so a reset committing midway is seen
    by all of them or none. Inside an outer transaction (tests) the reads
    already share one."""
    if connections[using].in_atomic_block:
        yield
        return
    with transaction.atomic(using=using):
        with connections[using].cursor() as cursor:
            cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        yield


def selection_availability(
    fc_ids, po_ids, *, using: str = "replica", force_live: bool = False
) -> Availability:
    """Completed extracts of these options over these collections' features.

    The caller is responsible for having narrowed both id lists to what the
    requesting user may see (catalog.access). ``force_live`` reads tasks for
    every dataset, which is what ``compare_availability`` checks the cursor
    path against.
    """
    fc_ids = sorted({int(i) for i in fc_ids})
    po_ids = sorted({int(i) for i in po_ids})
    if not fc_ids:
        return Availability()

    params = {"fc_ids": fc_ids, "po_ids": po_ids}
    with _one_snapshot(using):
        with connections[using].cursor() as cursor:
            cursor.execute(_selection_sql(), params)
            (total, max_fm_id, never_leased, clean_collections, invalid_features,
             first_pass_only) = cursor.fetchone()
            if not total or not po_ids:
                return Availability(total_features=total)

            cursor.execute(_OPTIONS_SQL, params)
            options = [
                (dataset_id, po_id, is_global,
                 _walked_to(any_lap, second_lap, on_second_lap, first_pass_only, max_fm_id),
                 *rest)
                for dataset_id, po_id, is_global, any_lap, second_lap, on_second_lap, *rest
                in cursor.fetchall()
            ]

            selection_trusted = not (
                force_live
                or never_leased
                or invalid_features
                or clean_collections != len(fc_ids)
            )

            by_dataset: dict[int, list] = defaultdict(list)
            for row in options:
                by_dataset[row[0]].append(row)

            cursor_datasets, live_datasets = {}, set()
            for dataset_id, rows in by_dataset.items():
                trusted = selection_trusted and all(
                    walked_to is not None
                    and walked_to >= max_fm_id
                    and clean
                    and not invalid_items
                    and not in_flight
                    for _, _, _, walked_to, clean, invalid_items, in_flight in rows
                )
                if trusted:
                    cursor_datasets[dataset_id] = rows
                else:
                    live_datasets.add(dataset_id)

            eligible = {
                dataset_id: total
                for dataset_id, rows in cursor_datasets.items()
                if rows[0][2]  # is_global
            }
            partial = sorted(set(cursor_datasets) - set(eligible))
            if partial:
                cursor.execute(_COVERED_SQL, {"fc_ids": fc_ids, "dataset_ids": partial})
                eligible.update(dict(cursor.fetchall()))

        option_counts: dict[tuple[int, int], int] = {}
        dataset_counts: dict[int, int] = {}
        for dataset_id, rows in cursor_datasets.items():
            n = eligible.get(dataset_id, 0)
            if not n:
                continue
            dataset_counts[dataset_id] = n
            for _, po_id, *_ in rows:
                option_counts[(dataset_id, po_id)] = n

        if live_datasets:
            live_options, live_dataset_counts = _read_tasks(
                using, fc_ids, po_ids, sorted(live_datasets)
            )
            option_counts.update(live_options)
            dataset_counts.update(live_dataset_counts)

    if live_datasets and not force_live:
        logger.debug(
            "Availability for collections %s read tasks for datasets %s",
            fc_ids, sorted(live_datasets),
        )
    return Availability(
        total_features=total,
        options=option_counts,
        datasets=dataset_counts,
        live_dataset_ids=frozenset(live_datasets),
    )


def _read_tasks(using, fc_ids, po_ids, dataset_ids):
    """Count completed features from the tasks themselves, in one pass.

    Grouping sets give the per-option and the per-dataset distinct counts
    from the same scan; the per-dataset count is a union over options (a
    feature processed for any of them), which the per-option rows cannot be
    summed into.
    """
    tasks = only_valid(
        ExtractTask.objects.using(using)
        .filter(
            dataset_id__in=dataset_ids,
            fm__fc_id__in=fc_ids,
            po_id__in=po_ids,
            status=1,
        )
        .filter(
            Q(resource_ids__len=1)
            | Q(
                pair_id__in=ExtractTaskBuildProgress.objects.using(using)
                .filter(current=True)
                .values("id")
            )
        )
    ).values("dataset_id", "po_id", "fm_id")
    inner, params = tasks.query.get_compiler(using=using).as_sql()
    sql = (
        "SELECT dataset_id, po_id, count(DISTINCT fm_id) "
        f"FROM ({inner}) AS t "
        "GROUP BY GROUPING SETS ((dataset_id, po_id), (dataset_id))"
    )
    options, datasets = {}, {}
    with connections[using].cursor() as cursor:
        cursor.execute(sql, params)
        for dataset_id, po_id, n in cursor.fetchall():
            if po_id is None:
                datasets[dataset_id] = n
            else:
                options[(dataset_id, po_id)] = n
    return options, datasets
