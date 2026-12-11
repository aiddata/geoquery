"""Request submission, decoupled from HTTP.

``RequestView.post`` used to be the only way to create a Request, so the rules
that decide what an extraction actually covers -- which datasets and boundaries
the caller may reach, which ExtractTasks get reused rather than recreated, which
skipped inputs produce a warning -- lived inside a DRF view and could only be
reached with a request object. The MCP server needs exactly those rules, from a
process with no HTTP layer at all, so they live here and the view calls in.

This is a move, not a rewrite: the standard (non-custom-boundary) path behaves
byte for byte as it did, down to warning wording and order, because both the
web API's response shape and its test suite pin it.

The custom-boundary path deliberately stayed in the view -- it does not create
tasks at all, it hands a GeoJSON upload to a Celery ingest task, and the MCP
server does not offer uploads.

``_build_tasks`` issues a bounded number of queries per batch of
TASK_BATCH tasks -- one SELECT, one bulk INSERT, one re-SELECT -- rather than
per task, and holds only one batch's rows in memory at a time.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import timedelta
from typing import NamedTuple

from django.conf import settings
from django.db import IntegrityError, connection, transaction
from django.db.models import Count, Q, QuerySet
from django.db.models.expressions import RawSQL
from django.utils import timezone

from accounts.features import VISUALIZE, has_feature
from accounts.limits import request_feature_limit
from catalog.access import (
    visible_datasets,
    visible_feature_collections,
    visible_processing_options_for_dataset,
)
from datasets.models import Dataset, DatasetResource
from features.models import FeatMap

from .models import (
    ExtractTask,
    ExtractTaskBuildProgress,
    LegacyRequest,
    ProcessingOption,
    Request,
    RequestMap,
)
from .task_options import InvalidOptions, clean_task_kwargs

logger = logging.getLogger(__name__)

# Request.status as a word. Also imported by analytics.views, which exposed
# this mapping long before the service existed.
# The boundaries of a request's features: written beside the results zip,
# not inside it, because with many boundary sets it can run to gigabytes
FEATURES_GPKG = "request_features.gpkg"

STATUS_LABELS = {
    -2: "error",
    -1: "queued",
    0: "processing",
    1: "completed",
    2: "preparing",
    3: "ingesting",
    4: "materializing",
}


class MaterializationDeferred(Exception):
    """An input of the request is mid-reset; try again shortly.

    Not a user error: the request stays at status=4 and is materialized once
    sync has reconciled the change (materialize_request_tasks reschedules
    itself, and reset_stale_requests re-dispatches as a backstop).
    """


class NoExtractTasksError(Exception):
    """Nothing in the submission resolved to a single extract task.

    Carries the accumulated warnings, which are the only explanation of *why*
    -- a dataset name that does not exist, or one the caller cannot see, or a
    selection with no features in it all land here.
    """

    def __init__(self, warnings: list[str]):
        super().__init__("No extract tasks found for the submitted datasets.")
        self.warnings = warnings


# Tasks built or counted per batch: one batch's rows are in memory at a time.
# A request for every boundary set in the catalog (255k features, one dataset
# with custom options; 2026-12-04) built all 255k tasks in one go and ran a
# 2 GiB worker out of memory.
TASK_BATCH = 10_000
# Feature ids per query when resolving a selection's features.
FEATURE_ID_BATCH = 20_000


def _batches(items, size):
    for start in range(0, len(items), size):
        yield items[start : start + size]


class FeatureRef(NamedTuple):
    """One requested feature in one collection: a FeatMap row's id and fc_id,
    which is all building or counting tasks needs of it."""

    id: int
    fc_id: int


class RequestTooLarge(Exception):
    """A submission over the caller's request size limit (accounts.limits)."""

    def __init__(self, feature_count: int, limit: int):
        self.feature_count = feature_count
        self.limit = limit
        super().__init__(
            f"This request has {feature_count:,} features. A request may hold up to "
            f"{limit:,} features across several boundary sets, or one whole boundary "
            "set of any size. Ask the GeoQuery team for access to larger requests."
        )


# Feature ids per query when checking which boundary sets a selection spans.
_SIZE_CHECK_BATCH = 20_000


def check_request_size(user, feature_ids: list[int]) -> None:
    """Raise RequestTooLarge if ``user`` may not request these features.

    Within the limit, or with no limit, nothing is read. Over it, the
    selection's boundary sets are read a batch at a time, stopping at the
    second one: features from a single set are always allowed.
    """
    limit = request_feature_limit(user)
    distinct = sorted(set(feature_ids))
    if limit is None or len(distinct) <= limit:
        return
    collections = set()
    visible_fcs = visible_feature_collections(user)
    for start in range(0, len(distinct), _SIZE_CHECK_BATCH):
        batch = distinct[start : start + _SIZE_CHECK_BATCH]
        collections.update(
            FeatMap.objects.filter(geom_id__in=batch, fc__in=visible_fcs)
            .values_list("fc_id", flat=True)
            .distinct()[:2]
        )
        if len(collections) > 1:
            raise RequestTooLarge(len(distinct), limit)


@dataclass(frozen=True)
class TaskSet:
    """The resources one task covers, with one processing option.

    A single resource for most datasets. For a grouped dataset
    (task_group_period) it is the whole bucket the background pair computes
    -- every resource of that period, in the pair's order -- so a request
    reuses the pair's results instead of recomputing each resource on its own.
    ``pair_id`` is that pair; None for a single-resource set.
    """

    po: ProcessingOption
    resource_ids: tuple[int, ...]
    pair_id: int | None = None


@dataclass(frozen=True)
class ResolvedDataset:
    """One submitted dataset spec, resolved against what the caller may see."""

    spec: dict
    dataset: Dataset
    pos: list[ProcessingOption]
    resources: list[DatasetResource]
    fms: list[FeatureRef]
    task_kwargs: dict | None
    task_sets: tuple[TaskSet, ...] = ()
    # Feature datasets only: the prefix for this spec's output columns
    column_name: str | None = None

    @property
    def task_count(self) -> int:
        # Every (feature, task set) pair is distinct, so the product is the
        # exact task count, not an upper bound.
        return len(self.fms) * len(self.task_sets)


_NAME_DISALLOWED = re.compile(r"[^A-Za-z0-9_]")


def clean_column_name(name: str) -> str:
    """A feature-dataset version's output column prefix: spaces become
    underscores and anything but letters, digits and underscores is dropped."""
    return _NAME_DISALLOWED.sub("", (name or "").strip().replace(" ", "_"))


def _unique_name(base: str, taken: set[str]) -> str:
    name, n = base, 2
    while name.lower() in taken:
        name, n = f"{base}_{n}", n + 1
    taken.add(name.lower())
    return name


def canonical_kwargs(kwargs: dict | None) -> str:
    """Key-order-independent form of task kwargs, for matching tasks to specs."""
    return json.dumps(kwargs, sort_keys=True)


def _task_sets(dataset, pos, resources, task_kwargs) -> tuple[TaskSet, ...]:
    """The task sets a request for these resources and options needs.

    Background extraction computes a grouped dataset one bucket at a time:
    one task per (feature, bucket, option), whose resource_ids hold every
    resource of the bucket. A request that keyed its tasks on single
    resources could never match those, so it recomputed everything the
    background had already done. Instead each requested resource maps to its
    bucket's current pair, and the request uses that pair's task: done
    already, or computed now at request priority and then found done by the
    lease scan. Asking for part of a bucket computes the whole bucket, which
    the background would do anyway, once.

    A resource with no current pair (sync has not reconciled it yet) keeps a
    task of its own, so a request never waits on sync. Custom kwargs keep
    single-resource tasks too: no pair computes them, so there is nothing to
    share.
    """
    singles = lambda rs: [TaskSet(po, (r.id,)) for po in pos for r in rs]
    if task_kwargs is not None or not dataset.task_group_period:
        return tuple(singles(resources))

    bucket_of = {}
    for pair_id, po_id, resource_ids in ExtractTaskBuildProgress.objects.filter(
        dataset_id=dataset.id, current=True, po_id__in=[po.id for po in pos]
    ).values_list("id", "po_id", "resource_ids"):
        for resource_id in resource_ids:
            bucket_of[(po_id, resource_id)] = (tuple(resource_ids), pair_id)

    sets = {}
    for po in pos:
        for resource in resources:
            bucket = bucket_of.get((po.id, resource.id))
            if bucket is None:
                sets.setdefault((po.id, (resource.id,)), TaskSet(po, (resource.id,)))
            else:
                ids, pair_id = bucket
                sets.setdefault((po.id, ids), TaskSet(po, ids, pair_id))
    return tuple(sets.values())


@dataclass(frozen=True)
class RequestPlan:
    """What a submission would do, worked out without writing anything.

    ``preview_request`` hands this straight to the user; ``create_request``
    builds one and then acts on it. Resolving and creating are the same code
    path either way, so a preview cannot drift from the submission it previews.
    """

    resolved: list[ResolvedDataset] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def task_count(self) -> int:
        return sum(r.task_count for r in self.resolved)


@dataclass(frozen=True)
class CreatedRequest:
    request: Request
    task_count: int
    warnings: list[str]

    def as_response_dict(self) -> dict:
        """The exact JSON body ``POST /api/analytics/requests/`` has always returned.

        ``warnings`` is present only when non-empty -- clients distinguish
        "submitted cleanly" from "submitted with skips" by the key's presence.
        """
        data = {
            "id": str(self.request.id),
            "name": self.request.custom_name,
            "status": self.request.status,
            "status_label": STATUS_LABELS.get(self.request.status, "unknown"),
            "submit_time": self.request.submit_time,
            "task_count": self.task_count,
        }
        if self.warnings:
            data["warnings"] = self.warnings
        return data


def resolve_request_plan(user, feature_ids: list[int], datasets: list[dict]) -> RequestPlan:
    """Resolve submitted dataset specs against the caller's visibility.

    Creates nothing. Every dataset that cannot be fully resolved is skipped
    with a warning rather than failing the whole submission, because a
    selection spanning many datasets is normal and one stale name should not
    discard the rest.
    """
    resolved: list[ResolvedDataset] = []
    warnings: list[str] = []
    visible_fcs = visible_feature_collections(user)
    # The features don't depend on the dataset, so every spec shares one list,
    # read the first time a spec needs it.
    fms: list[FeatureRef] | None = None
    # Output column prefixes of feature-dataset versions, kept unique so two
    # versions of one dataset never write to the same columns.
    taken_names: set[str] = set()

    for ds in datasets:
        dataset_name = (ds.get("datasetName") or "").strip()
        extract_types = ds.get("extractTypes") or []
        resources = ds.get("resources") or []
        task_kwargs = ds.get("kwargs") or None

        if not dataset_name:
            warnings.append(f"Skipped dataset missing datasetName: {ds}")
            continue

        # Resolve the dataset through the visibility rule for BOTH branches.
        # This previously only happened on the kwargs path, and only checked
        # `active`, so an active-but-not-public dataset was submittable by
        # name even though it never appeared in /api/datasets/.
        try:
            dataset_obj = visible_datasets(user).get(name=dataset_name)
        except Dataset.DoesNotExist:
            warnings.append(f"Dataset '{dataset_name}' not found or not available.")
            continue

        # Options reach the processing function as arguments, and the
        # filter processors' SQL: only what the dataset declares
        if task_kwargs is not None:
            try:
                task_kwargs = clean_task_kwargs(dataset_obj, task_kwargs)
            except InvalidOptions as exc:
                warnings.append(f"Skipped dataset '{dataset_name}': {exc}.")
                continue

        po_qs = visible_processing_options_for_dataset(user, dataset_obj)
        if extract_types:
            po_qs = po_qs.filter(short_name__in=extract_types)

        resource_qs = DatasetResource.objects.filter(dataset=dataset_obj)
        if resources:
            resource_qs = resource_qs.filter(name__in=resources)

        pos = list(po_qs)
        resource_list = list(resource_qs)
        # Feature ids reachable only through a collection the caller
        # cannot see must not produce tasks.
        if fms is None:
            fms = _feature_refs(feature_ids, visible_fcs)

        if not pos or not resource_list or not fms:
            warnings.append(
                f"No processing options, resources, or features found for dataset '{dataset_name}'."
            )
            continue

        column_name = None
        if task_kwargs is not None:
            base = clean_column_name(ds.get("name") or "") or clean_column_name(dataset_name) or "dataset"
            column_name = _unique_name(base, taken_names)

        resolved.append(
            ResolvedDataset(
                spec=ds,
                dataset=dataset_obj,
                pos=pos,
                resources=resource_list,
                fms=fms,
                task_kwargs=task_kwargs,
                task_sets=_task_sets(dataset_obj, pos, resource_list, task_kwargs),
                column_name=column_name,
            )
        )

    return RequestPlan(resolved=resolved, warnings=warnings)


def _feature_refs(feature_ids: list[int], visible_fcs) -> list[FeatureRef]:
    """The FeatMap rows of these features in collections the caller can see,
    in id order, read FEATURE_ID_BATCH ids at a time."""
    refs = set()
    for batch in _batches(sorted(set(feature_ids)), FEATURE_ID_BATCH):
        refs.update(
            FeatMap.objects.filter(geom_id__in=batch, fc__in=visible_fcs).values_list(
                "id", "fc_id"
            )
        )
    return [FeatureRef(*ref) for ref in sorted(refs)]


def _fm_batches(resolved: ResolvedDataset):
    """A resolved dataset's features in batches of about TASK_BATCH tasks."""
    size = max(1, TASK_BATCH // max(1, len(resolved.task_sets)))
    return _batches(resolved.fms, size)


def _get_or_create_task(resolved: ResolvedDataset, fm: FeatureRef, task_set: TaskSet):
    """Reuse the matching ExtractTask if there is one, else create it.

    The functional unique indexes (migration 0024) are:
      (dataset_id, fm_id, po_id, resource_ids_hash) WHERE kwargs IS NULL
      (dataset_id, fm_id, po_id, resource_ids_hash, MD5(kwargs::text))
          WHERE kwargs IS NOT NULL
    resource_ids_hash is a stored generated column computed via the
    extract_tasks_resource_ids_hash(integer[]) SQL function (see migration
    0024 -- plain hashtext(resource_ids::text) can't back a GENERATED column
    since the generic array cast is only STABLE, not IMMUTABLE). Filtering on
    it directly here, via the same function, lets Postgres use an exact index
    hit on all four columns instead of a 3-column prefix (dataset_id, fm_id,
    po_id) followed by a heap recheck of resource_ids. Still also filter on
    resource_ids itself (not just the hash) so a hash collision -- vanishingly
    unlikely, but hashtext() is a 32-bit hash -- can never return the wrong
    row; the hash is purely an index-selectivity optimization, resource_ids
    remains the actual correctness check.

    Django JSONField maps None to JSON null for equality queries, but rows with
    no kwargs (background lease tasks, and most requests') have SQL NULL. Use isnull lookup
    for the None case so the GET matches SQL NULL rows.
    """
    task_kwargs = resolved.task_kwargs
    if task_kwargs is None:
        kwargs_lookup = {"kwargs__isnull": True}
    else:
        kwargs_lookup = {"kwargs": task_kwargs}

    resource_ids = list(task_set.resource_ids)
    resource_ids_hash = RawSQL("extract_tasks_resource_ids_hash(%s)", [resource_ids])
    lookup = {
        "dataset_id": resolved.dataset.id,
        "resource_ids": resource_ids,
        "resource_ids_hash": resource_ids_hash,
        "fm_id": fm.id,
        "po": task_set.po,
        **kwargs_lookup,
    }
    try:
        return ExtractTask.objects.get(**lookup)
    except ExtractTask.DoesNotExist:
        try:
            # resource_ids_hash is NOT set here -- it's a generated column
            # (migration 0024), Postgres computes it automatically from
            # resource_ids on INSERT; explicitly setting a generated column's
            # value raises an error. The savepoint keeps a conflict from
            # aborting materialize_request's enclosing transaction.
            with transaction.atomic():
                return ExtractTask.objects.create(**_new_task_fields(resolved, fm, task_set))
        except IntegrityError:
            return ExtractTask.objects.get(**lookup)


def _new_task_fields(resolved: ResolvedDataset, fm: FeatureRef, task_set: TaskSet) -> dict:
    """Column values for a task this request creates.

    A grouped set is created exactly as its pair's lease would create it
    (pair_id and task_group_period included), so the lease scan finds it and
    skips the feature rather than computing it a second time.
    """
    grouped = task_set.pair_id is not None
    return {
        "dataset_id": resolved.dataset.id,
        "resource_ids": list(task_set.resource_ids),
        "task_group_period": resolved.dataset.task_group_period if grouped else None,
        "pair_id": task_set.pair_id,
        "fm_id": fm.id,
        "po": task_set.po,
        "kwargs": resolved.task_kwargs,
    }


def _existing_tasks(resolved: ResolvedDataset, fms: list[FeatureRef]) -> QuerySet[ExtractTask]:
    """The tasks that already exist in a resolved dataset's requested space,
    for these of its features (one batch from _fm_batches).

    One query for this dataset x the requested (fm, resource, po) space.
    resource_ids__overlap narrows to rows that share at least one element
    with the requested resources; callers key the rows on
    (fm_id, tuple(resource_ids), po_id) to enforce an exact match.
    """
    qs = ExtractTask.objects.filter(
        dataset_id=resolved.dataset.id,
        fm_id__in=[fm.id for fm in fms],
        po_id__in=[po.id for po in resolved.pos],
        resource_ids__overlap=[r.id for r in resolved.resources],
    )
    if resolved.task_kwargs is None:
        return qs.filter(kwargs__isnull=True)
    return qs.filter(kwargs=resolved.task_kwargs)


def _build_task_batch(resolved: ResolvedDataset, fms: list[FeatureRef]) -> list[int]:
    """_build_tasks for one batch of a resolved dataset's features: the ids of
    their tasks, reused or created."""
    qs = _existing_tasks(resolved, fms)

    existing: dict[tuple, int] = {}
    to_bump: list[int] = []
    for t in qs.only("id", "fm_id", "resource_ids", "po_id", "priority"):
        key = (t.fm_id, tuple(t.resource_ids), t.po_id)
        existing[key] = t.id
        if t.priority < 1:
            to_bump.append(t.id)

    # Single UPDATE for all low-priority existing tasks. dataset_id
    # included (redundant with id, which is already unique) so Postgres
    # prunes to this one partition instead of scanning all of them --
    # extract_tasks is LIST partitioned on dataset_id, and an UPDATE
    # filtered by id alone doesn't get the same partition-constraint
    # propagation a SELECT does. See claim_pending_tasks' docstring in
    # analytics/tasks/processing.py for the fully worked-out example
    # (0.2ms pruned vs 4.1s unpruned, measured against production).
    if to_bump:
        ExtractTask.objects.filter(
            id__in=to_bump, dataset_id=resolved.dataset.id
        ).update(priority=1)

    task_ids = []
    missing: list[tuple] = []
    for fm in fms:
        for task_set in resolved.task_sets:
            key = (fm.id, task_set.resource_ids, task_set.po.id)
            if key in existing:
                task_ids.append(existing[key])
            else:
                missing.append((fm, task_set))

    if missing:
        # One INSERT for every task this dataset still needs, rather than
        # a get-or-create round trip each. The per-task version was the
        # dominant cost of materialization, and not because the
        # statements were slow: measured on production 2026-10-01,
        # materializing 1,935 tasks took 11m56s while the inserts
        # themselves consumed 691ms of database time in total (1,440
        # calls at ~0.5ms). The remaining ~99.9% was queueing for a
        # PgBouncer server slot behind processing-worker, which saturates
        # its pool. Round trips, not query time -- see
        # docs/get-involved/contributing/dev/database.md section 7.
        #
        # priority=1 is set here at insert time instead of by a follow-up
        # UPDATE per task. Those updates were already partition-pruned
        # (see the bulk bump above and its test), so each was fast, but
        # there was still one per task; setting the value on the way in
        # removes the statement entirely.
        #
        # ignore_conflicts makes this ON CONFLICT DO NOTHING, so a
        # concurrent submission inserting the same triple is a no-op
        # rather than an IntegrityError. The cost is that Postgres
        # returns no ids for skipped rows and Django cannot populate
        # pks, hence the re-read below.
        ExtractTask.objects.bulk_create(
            [
                ExtractTask(**_new_task_fields(resolved, fm, task_set), priority=1)
                for fm, task_set in missing
            ],
            ignore_conflicts=True,
        )

        # Re-read the same (fm, resource, po) space to pick up ids for
        # the rows just inserted and for any a concurrent writer got in
        # first. .only() clones the queryset, so this re-executes rather
        # than serving the earlier evaluation's cache.
        raced: list[int] = []
        for t in qs.only("id", "fm_id", "resource_ids", "po_id", "priority"):
            key = (t.fm_id, tuple(t.resource_ids), t.po_id)
            if key in existing:
                continue
            existing[key] = t.id
            if t.priority < 1:
                # Someone else created this one at the default priority.
                raced.append(t.id)

        if raced:
            # dataset_id rides along for partition pruning, same as the
            # bulk bump above.
            ExtractTask.objects.filter(
                id__in=raced, dataset_id=resolved.dataset.id
            ).update(priority=1)

        for fm, task_set in missing:
            key = (fm.id, task_set.resource_ids, task_set.po.id)
            if key in existing:
                task_ids.append(existing[key])
            else:
                # Only reachable if a row conflicted on the unique index
                # without matching this key -- i.e. a resource_ids_hash
                # collision, since the index keys on the 32-bit hash
                # while this dict keys on the array itself. Vanishingly
                # unlikely, but resolve it the old way rather than
                # KeyError on it.
                task = _get_or_create_task(resolved, fm, task_set)
                if task.priority < 1:
                    ExtractTask.objects.filter(
                        id=task.id, dataset_id=task.dataset_id
                    ).update(priority=1)
                task_ids.append(task.id)

    return task_ids


def _build_tasks(plan: RequestPlan) -> tuple[dict[int, int], list[dict]]:
    """Materialize a plan's ExtractTasks.

    Returns ``({task_id: dataset_id}, valid_datasets)``. A dict rather than a
    flat set[int] because RequestMap carries dataset_id per row (the
    partition-key-adjacent column): it dedupes on task_id the same way the old
    set did, while still recording which dataset each task belongs to.

    Bounded round trips per batch of about TASK_BATCH tasks (_fm_batches),
    however many tasks the dataset contributes: one SELECT for what already
    exists, one bulk INSERT for what doesn't, one re-SELECT to resolve the
    inserted ids, and up to two priority UPDATEs. Only one batch's rows are in
    memory at a time; what is kept across batches is the task ids. Tasks are still created on demand when
    background extraction hasn't reached this (fm, resource, po) space yet, and
    concurrent submissions are still safe -- the insert is ON CONFLICT DO
    NOTHING and the re-SELECT picks up whatever the other writer created.

    This matters because materialization is latency-bound, not work-bound. On
    production 2026-10-01 a 45-boundary x 8-dataset request spent 11m56s
    materializing 1,935 tasks while its inserts consumed 691ms of database
    time in total: the per-task version issued ~2,900 statements that each
    waited on a PgBouncer server slot. The dataset-at-a-time version issues
    four.

    _get_or_create_task survives only as the resolution path for a
    resource_ids_hash collision, which is why it still handles IntegrityError.
    """
    all_task_ids: dict[int, int] = {}
    valid_datasets: list[dict] = []

    for resolved in plan.resolved:
        task_ids = []
        for fms in _fm_batches(resolved):
            task_ids.extend(_build_task_batch(resolved, fms))
        all_task_ids.update({tid: resolved.dataset.id for tid in task_ids})
        valid_datasets.append(_dataset_record(resolved))

    return all_task_ids, valid_datasets


def _dataset_record(resolved: ResolvedDataset) -> dict:
    """What a materialized request records about one of its datasets
    (request.data["datasets"])."""
    ds = resolved.spec
    return {
        "dataset_name": resolved.dataset.name,
        "dataset_id": resolved.dataset.id,
        # Feature datasets: the prefix of this version's output columns
        "name": resolved.column_name,
        "dataset_type": (ds.get("datasetType") or "").strip() or None,
        "extract_types": ds.get("extractTypes") or [],
        "resources": ds.get("resources") or [],
        "resource_labels": ds.get("resourceLabels") or [],
        "kwargs": resolved.task_kwargs,
        # What was asked for. A grouped task covers its whole bucket,
        # so output keeps only these positions (requested_resource_ids).
        "resource_ids": [r.id for r in resolved.resources],
    }


def queue_plan_tasks(plan: RequestPlan) -> int:
    """Create a plan's missing tasks at request priority, with no Request.

    For the visualize step, which maps a selection before (or instead of)
    submitting it: the same tasks a submission would build, created or
    raised to request priority the same way, so a later submission reuses
    them. Idle extract workers claim them like any other pending task.
    Raises MaterializationDeferred while an input is being reset, as
    materialize_request does. Returns how many tasks the plan covers.
    """
    with transaction.atomic():
        _guard_materialization(
            [r.dataset.id for r in plan.resolved],
            {fm.fc_id for r in plan.resolved for fm in r.fms},
        )
        task_ids, _ = _build_tasks(plan)
    return len(task_ids)


@dataclass(frozen=True)
class PlanProgress:
    """How much of a plan's work is done, counted in tasks."""

    total: int
    done: int
    failed: int
    # (dataset_id, po_id, resource_ids) of each task set with any finished
    # task -> (done, failed): every feature needs each set once, so a set's
    # total is the plan's feature count for that dataset
    by_task_set: dict[tuple[int, int, tuple[int, ...]], tuple[int, int]] = field(default_factory=dict)

    @property
    def pending(self) -> int:
        """Tasks still to compute, including ones not created yet."""
        return self.total - self.done - self.failed


# Features per counting query in plan_progress. Only counts come back, so
# this bounds the size of the fm_id list, not the rows fetched.
PROGRESS_BATCH = 10_000


def plan_progress(plan: RequestPlan) -> PlanProgress:
    """Count a plan's tasks by outcome, in the database.

    A task counts only if its (feature, resources, option) is exactly one the
    plan needs: the same match _build_task_batch makes, applied in SQL. The
    unique indexes allow at most one task per match (see _get_or_create_task),
    so counting rows counts matches. Each feature needs every task set, so the
    total is a product, and a task the plan needs but that doesn't exist yet
    counts as pending.

    This used to load every existing task and match them in Python: for all
    ADM2s (~49,000 features) and a three-dataset cart, 1.3 million rows and
    about 24 s, which with the rest of the visualize step's payload ran past
    the proxy's timeout.
    """
    total = done = failed = 0
    by_task_set: dict[tuple[int, int, tuple[int, ...]], tuple[int, int]] = {}
    for resolved in plan.resolved:
        total += resolved.task_count
        if not resolved.task_count:
            continue
        # The plan's task sets, as (resources, options) pairs: an exact array
        # match on resource_ids, so a task covering more or other resources
        # doesn't count
        pos_by_resources: dict[tuple[int, ...], list[int]] = {}
        for task_set in resolved.task_sets:
            pos_by_resources.setdefault(task_set.resource_ids, []).append(task_set.po.id)
        wanted = Q()
        for resource_ids, po_ids in pos_by_resources.items():
            wanted |= Q(resource_ids=list(resource_ids), po_id__in=po_ids)
        for fms in _batches(resolved.fms, PROGRESS_BATCH):
            counts = (
                _existing_tasks(resolved, fms)
                .filter(wanted, status__in=(1, -1))
                .order_by()
                .values("status", "po_id", "resource_ids")
                .annotate(n=Count("id"))
            )
            for row in counts:
                key = (resolved.dataset.id, row["po_id"], tuple(row["resource_ids"]))
                set_done, set_failed = by_task_set.get(key, (0, 0))
                if row["status"] == 1:
                    done += row["n"]
                    set_done += row["n"]
                else:
                    failed += row["n"]
                    set_failed += row["n"]
                by_task_set[key] = (set_done, set_failed)
    return PlanProgress(total=total, done=done, failed=failed, by_task_set=by_task_set)


def requested_resource_ids(request: Request) -> set[int] | None:
    """The resources a request asked for, or None to keep every position.

    A grouped task covers its whole bucket, so a request for some months of a
    year links tasks holding all twelve; its output keeps only the positions
    it asked for. None for requests materialized before resource ids were
    recorded, whose tasks each cover exactly what was asked.
    """
    datasets = (request.data or {}).get("datasets") or []
    if not datasets or any("resource_ids" not in d for d in datasets):
        return None
    return {rid for d in datasets for rid in d["resource_ids"]}


def feature_column_names(request: Request) -> dict[tuple[int, str], str]:
    """Output column prefix for each feature-dataset version in a request,
    keyed by (dataset id, canonical kwargs). Empty for requests made before
    versions were named, which keep the "{dataset}_{outcome}" prefix."""
    names = {}
    for d in (request.data or {}).get("datasets") or []:
        if d.get("name") and d.get("kwargs") is not None and d.get("dataset_id") is not None:
            names[(d["dataset_id"], canonical_kwargs(d["kwargs"]))] = d["name"]
    return names


def create_request(
    *,
    user,
    contact: str,
    name: str | None,
    feature_ids: list[int],
    datasets: list[dict],
    fc_ids: list[int] | None = None,
    selection_label: str | None = None,
    selection_detail: str | None = None,
    source: str = "web",
) -> CreatedRequest:
    """Create a Request at status=4 (materializing) and defer ExtractTask/
    RequestMap creation to a background task.

    Validates the submission synchronously -- resolve_request_plan is
    read-only and already exposes task_count, so a bad dataset name or an
    empty selection still fails the request immediately, exactly as before.
    Only the expensive per-task materialization work (_build_tasks, one DB
    round-trip per (feature, resource, option) triple that isn't already
    pre-built) moves to the background -- a submission spanning enough
    time-series datasets can touch tens of thousands of triples, which was
    taking long enough to 504 even after the per-triple DB operations
    themselves were fixed to be fast (see analytics/tasks/processing.py and
    the resource_ids_hash partition-pruning fixes).

    Saving the Request fires the post_save receiver in analytics.signals,
    which schedules materialize_request_tasks for this status=4 request
    (see analytics.signals.on_request_submitted) -- creating the Request is
    the only thing this function needs to do; the signal handles getting
    the background task scheduled once the transaction commits.
    """
    # Before the plan: resolving a request for most of the catalog only to
    # refuse it would cost the web worker its every feature.
    check_request_size(user, feature_ids)
    plan = resolve_request_plan(user, feature_ids, datasets)

    if not plan.resolved:
        raise NoExtractTasksError(plan.warnings)

    req = Request.objects.create(
        contact=contact,
        custom_name=name or None,
        user=user,
        source=source,
        status=4,
        data={
            "selection_label": selection_label,
            "selection_detail": selection_detail,
            "feature_ids": feature_ids,
            # The boundary sets picked, so the request can be used as a
            # template (GEO-126); older requests have only feature_ids.
            "fc_ids": fc_ids or None,
            "datasets": [],
            "dataset_specs": datasets,
        },
    )

    return CreatedRequest(
        request=req, task_count=plan.task_count, warnings=plan.warnings
    )


# A materialization claim not renewed for this long is taken to be a dead run,
# and another run may take the request over. Each batch renews it, and a batch
# takes seconds.
MATERIALIZE_CLAIM_STALE = timedelta(minutes=10)


class MaterializationClaimLost(Exception):
    """Another run took this request over; stop without touching it further."""


def materialize_request(request: Request, *, rerun: bool = False) -> bool:
    """The deferred half of create_request: build ExtractTasks, link them to the
    request with RequestMap rows, and move it from status=4 (materializing) to
    status=-1 (queued) -- the transition that makes it visible to the
    completion sweep for the first time.

    Returns False, doing nothing, when the request is not at status 4 or
    another live run is materializing it (see the claim below), and True once
    it is queued. ``rerun=True`` also takes a request already queued (-1) and
    materializes it again, for a manual re-trigger.

    Re-resolves the plan against current state (feature_ids and dataset_specs,
    both stored on the request at submission time) rather than trusting a stale
    snapshot. Raises NoExtractTasksError if nothing resolves anymore -- the
    caller (materialize_request_tasks) turns that into a status=-2 error, the
    same way create_request turns it into an HTTP 400 at submission time.

    Works in batches of about TASK_BATCH tasks, each in its own short
    transaction that builds its tasks and links them, so memory and lock time
    stay the same however large the request (a 255k-feature request built
    everything in one transaction and ran workers out of memory, 2026-12-04).
    Each batch:

    - renews the claim, and stops if another run has taken the request over;
    - takes the input-state guards for its own dataset and collections
      (_guard_materialization), and defers the request if any is resetting;
    - rereads its features after the guard and drops any no longer in the
      collection they were resolved in (a guard protects only what is read
      after it; see analytics.changes);
    - builds its tasks and links them in the same commit. Linking matters: a
      reset deletes tasks no request links and returns linked ones to pending,
      so a task committed unlinked could be deleted out from under the request.

    Safe to interrupt and to rerun. The request stays at status=4 until the
    last step, and the completion sweep never looks at 4, so it never sees a
    half-linked request. A rerun deletes the request's links and starts over,
    reusing every task already built. Two specs can reach the same task (one
    dataset asked for twice, or overlapping resources), so the last step
    removes duplicate links before counting: _check_request_tasks counts links,
    and a duplicate would leave the request one short of done forever.

    The claim. Broker redelivery or a re-dispatch can start two runs of one
    request at once (four copies of one ran together on 2026-12-04). The first
    writes process_time under the request's row lock; a run that finds a
    claim renewed within MATERIALIZE_CLAIM_STALE returns False. Each batch,
    under the same lock, checks process_time is still the value it last wrote
    and renews it. A run that stops early -- deferred, failed or interrupted --
    releases its claim, so a retry need not wait for it to go stale.
    """
    # Claimed before the plan is resolved: a copy that finds the request
    # taken, or no longer at 4, stops before reading every feature.
    claim = _claim_materialization(request.id, (4, -1) if rerun else (4,))
    if claim is None:
        logger.info("Request %s is not materializing, or another run has it", request.id)
        return False

    finished = False
    try:
        plan = resolve_request_plan(
            request.user, request.data["feature_ids"], request.data["dataset_specs"]
        )
        if not plan.resolved:
            raise NoExtractTasksError(plan.warnings)

        valid_datasets = []
        for resolved in plan.resolved:
            linked = 0
            for fms in _fm_batches(resolved):
                with transaction.atomic():
                    # Kept as the claim only once the batch commits: a batch
                    # that raises rolls the renewal back with everything else.
                    renewed = _renew_claim(request.id, claim)
                    _guard_materialization([resolved.dataset.id], {fm.fc_id for fm in fms})
                    _check_inputs_unchanged(resolved)
                    fms = _still_mapped(fms)
                    if fms:
                        links = RequestMap.objects.bulk_create(
                            [
                                RequestMap(
                                    request=request, task_id=task_id,
                                    dataset_id=resolved.dataset.id,
                                )
                                for task_id in _build_task_batch(resolved, fms)
                            ]
                        )
                        linked += len(links)
                claim = renewed
            # A dataset none of whose features are left contributes nothing
            if linked:
                valid_datasets.append(_dataset_record(resolved))

        with transaction.atomic():
            _renew_claim(request.id, claim)
            task_count = _dedupe_request_links(request.id)
            if not task_count:
                raise NoExtractTasksError(plan.warnings)
            request.status = -1
            request.process_time = None
            # task_count lets the completion sweep tell a request whose tasks
            # were later deleted (with a boundary or resource) from a smaller one.
            request.data = {
                **request.data,
                "datasets": valid_datasets,
                "task_count": task_count,
            }
            request.save(update_fields=["status", "process_time", "data"])
        finished = True
        return True
    except MaterializationClaimLost:
        logger.info("Request %s was taken over by another run; stopping", request.id)
        finished = True  # the claim is the other run's now; leave it be
        return False
    finally:
        if not finished:
            Request.objects.filter(id=request.id, status=4, process_time=claim).update(
                process_time=None
            )


def _claim_materialization(request_id, statuses=(4,)):
    """Claim a request for materializing; the claim time, or None if it is
    not at one of ``statuses`` or another live run holds it.

    Only status 4 by default: a copy of the message that arrives after
    another run queued the request (-1) must not pull it back. A rerun that
    asks for -1 moves the request back to 4 first, so it is out of the
    completion sweep's sight until it is queued again.
    """
    with transaction.atomic():
        row = (
            Request.objects.select_for_update()
            .filter(id=request_id, status__in=statuses)
            .values("status", "process_time")
            .first()
        )
        if row is None:
            return None
        now = timezone.now()
        held = row["status"] == 4 and row["process_time"] is not None
        if held and now - row["process_time"] < MATERIALIZE_CLAIM_STALE:
            return None
        Request.objects.filter(id=request_id).update(status=4, process_time=now)
        RequestMap.objects.filter(request_id=request_id).delete()
        return now


def _renew_claim(request_id, claim):
    """Inside a transaction: lock the request, check the claim is still ours,
    and renew it. Returns the new claim time; raises MaterializationClaimLost
    if another run has taken the request over."""
    renewed = timezone.now()
    if not Request.objects.filter(id=request_id, status=4, process_time=claim).update(
        process_time=renewed
    ):
        raise MaterializationClaimLost
    return renewed


def _check_inputs_unchanged(resolved: ResolvedDataset) -> None:
    """Defer if a resource or processing option the plan resolved is gone.

    The guard covers only what is read after it, and the plan was resolved
    before the first batch. Should one go between batches, after its reset
    has also finished (so the guard sees a clean scope), later batches would
    build tasks naming it. A retry resolves the plan afresh.
    """
    resource_ids = {r.id for r in resolved.resources}
    po_ids = {po.id for po in resolved.pos}
    if (
        DatasetResource.objects.filter(id__in=resource_ids).count() != len(resource_ids)
        or ProcessingOption.objects.filter(id__in=po_ids).count() != len(po_ids)
    ):
        raise MaterializationDeferred(
            f"dataset {resolved.dataset.id}'s resources or options changed"
        )


def _still_mapped(fms: list[FeatureRef]) -> list[FeatureRef]:
    """The features still in the collection they were resolved in."""
    current = dict(
        FeatMap.objects.filter(id__in=[fm.id for fm in fms]).values_list("id", "fc_id")
    )
    return [fm for fm in fms if current.get(fm.id) == fm.fc_id]


_DEDUPE_REQUEST_LINKS_SQL = """
    DELETE FROM request_map a USING request_map b
    WHERE a.req_id = %(request)s AND b.req_id = %(request)s
      AND a.task_id = b.task_id AND a.dataset_id = b.dataset_id AND a.id > b.id
"""


def _dedupe_request_links(request_id) -> int:
    """Remove the request's duplicate links and return how many remain."""
    with connection.cursor() as cursor:
        cursor.execute(_DEDUPE_REQUEST_LINKS_SQL, {"request": request_id})
        cursor.execute("SELECT count(*) FROM request_map WHERE req_id = %s", [request_id])
        return cursor.fetchone()[0]


# A scope materialization must wait for: being reset as a whole, still
# bootstrapping, or with a targeted reset pending (its existing tasks' values
# may be about to be discarded, and linking one now would keep them).
_MATERIALIZATION_STATES_SQL = """
    SELECT kind, object_id,
           reset_tasks OR bootstrap_pending
           OR EXISTS (SELECT 1 FROM extract_invalid_items i
                      WHERE i.scope_kind = extract_input_state.kind
                        AND i.scope_id = extract_input_state.object_id)
    FROM extract_input_state
    WHERE (kind = 'dataset' AND object_id = ANY(%s::int[]))
       OR (kind = 'collection' AND object_id = ANY(%s::int[]))
    ORDER BY kind = 'collection', object_id
    FOR SHARE SKIP LOCKED
"""


def _guard_materialization(dataset_ids, collection_ids) -> None:
    """Share-lock these input states for the rest of the transaction; raise
    MaterializationDeferred if any is resetting.

    A state held by a writer (an ingest mid-transaction) is skipped by SKIP
    LOCKED and also defers: its outcome is unknown, and waiting for it would
    hold this transaction open behind someone else's.
    """
    from django.db import connection

    dataset_ids = sorted(set(dataset_ids))
    collection_ids = sorted(set(collection_ids))
    with connection.cursor() as cursor:
        cursor.execute(_MATERIALIZATION_STATES_SQL, [dataset_ids, collection_ids])
        rows = cursor.fetchall()
    seen = {(kind, object_id) for kind, object_id, _ in rows}
    blocked = [f"{kind} {object_id}" for kind, object_id, resetting in rows if resetting]
    wanted = {("dataset", i) for i in dataset_ids} | {("collection", i) for i in collection_ids}
    unavailable = sorted(wanted - seen)
    if blocked or unavailable:
        raise MaterializationDeferred(
            "inputs are being reset or changed: "
            + ", ".join(blocked + [f"{kind} {object_id}" for kind, object_id in unavailable])
        )


def requests_for_user(user) -> QuerySet[Request]:
    """Every request belonging to ``user``, newest first.

    Union of FK-claimed rows and live contact matches on verified emails, so
    the list is correct even before a claim sweep runs. Shared with
    ``MyRequestsView`` so the web history and the MCP export list can never
    disagree about what someone owns.
    """
    from allauth.account.models import EmailAddress

    q = Q(user=user)
    emails = EmailAddress.objects.filter(user=user, verified=True).values_list(
        "email", flat=True
    )
    for email in emails:
        q |= Q(contact__iexact=email)

    return Request.objects.filter(q).order_by("-submit_time")


def legacy_requests_for_user(user) -> QuerySet[LegacyRequest]:
    """Every legacy request belonging to ``user``, newest first.

    Deliberately mirrors ``requests_for_user`` rather than generalizing it:
    the two read side by side, so if ownership semantics ever drift apart the
    difference is visible in a diff.
    """
    from allauth.account.models import EmailAddress

    q = Q(user=user)
    emails = EmailAddress.objects.filter(user=user, verified=True).values_list(
        "email", flat=True
    )
    for email in emails:
        q |= Q(contact__iexact=email)

    return LegacyRequest.objects.filter(q).order_by("-submit_time")


def request_progress(request: Request) -> tuple[int, int]:
    """``(completed_tasks, total_tasks)`` for a request.

    Delegates to the same check the completion sweep runs, in dry-run mode so
    it neither bumps priorities nor writes anything -- reading a status must
    not change what the workers do next.
    """
    from analytics.management.commands.manage_user_requests import _check_request_tasks

    # failed tasks stay in the total but never in completed, so a request
    # held up by one shows progress stalled short of 100% rather than
    # appearing complete.
    pending, completed, _failed = _check_request_tasks(request, dry_run=True)
    return len(completed), len(completed) + pending


def request_links(request: Request, user) -> dict:
    """Download, documentation and visualization URLs for a completed request.

    ``features_url`` is the boundaries GeoPackage, a separate download from
    the zip, with its size in bytes as ``features_size`` so the page can say
    how large it is before anyone starts downloading it.

    Empty until the request completes: the zip and the documentation page do
    not exist before then, and a link to a half-built visualization is worse
    than no link. Each base URL is checked independently because a deployment
    may configure one and not the other. The visualization link is shown only
    to ``user`` -- the viewer, not the request's owner -- if they may use it.
    """
    if request.status != 1:
        return {}

    links: dict[str, str | int] = {}
    base = getattr(settings, "DOWNLOAD_BASE_URL", "").rstrip("/")
    if base:
        links["download_url"] = f"{base}/requests/{request.id}/{request.id}.zip"
        links["documentation_url"] = (
            f"{base}/requests/{request.id}/{request.id}_documentation.html"
        )
        # Linked only when the file is there to download: a request whose
        # features produced no geometry has none.
        try:
            size = (settings.REQUESTS_DIR / str(request.id) / FEATURES_GPKG).stat().st_size
        except OSError:
            size = None
        if size is not None:
            links["features_url"] = f"{base}/requests/{request.id}/{FEATURES_GPKG}"
            links["features_size"] = size
    frontend_base = getattr(settings, "FRONTEND_BASE_URL", "").rstrip("/")
    if frontend_base and has_feature(user, VISUALIZE):
        links["visualization_url"] = f"{frontend_base}/viz/{request.id}"
    return links


def legacy_request_links(legacy_request) -> dict:
    """Download URL for an imported legacy request.

    Only a zip: the old system produced no equivalent of the documentation
    page or the visualization, and every imported row is already complete, so
    there is no "not ready yet" state.

    Empty only when ``LEGACY_DOWNLOAD_BASE_URL`` is explicitly set to an empty
    value. Leaving it unset inherits ``DOWNLOAD_BASE_URL``, so the link is live
    by default -- the empty value is the deliberate switch for deploying before
    the zips are copied.

    Served at ``requests/legacy/<id>/<id>.zip``: inside the requests share,
    nested exactly like the ``requests/<id>/<id>.zip`` layout of current
    results. That reuses machinery already proven in production -- the same NFS
    volume, the same ``^requests/`` serve pattern in ``geoquery.urls``, and the
    same ``^/requests/[^/]+/.+`` proxy regex. A sibling directory outside the
    share would have needed its own PV, mount, setting and routing rule.

    The nesting is load-bearing. The archive used to be flat at
    ``requests/legacy/<id>.zip`` while the detail page sat at
    ``/requests/legacy/<id>`` -- and the proxy's current-results regex,
    ``^/requests/[^/]+/.+``, matches anything two segments under
    ``/requests/``, so it swallowed the page URL too. The page worked on an
    in-app click but 404ed on refresh, since only a full page load reaches the
    server. The page now lives at ``/legacy/<id>``, off that prefix entirely.

    Nesting also keeps the archive out of the document root, where a directory
    listing would expose all 48,666 filenames at once -- the ids are derivable
    from one another (a known id yields a neighbour's for a third of the
    archive), so the filenames are not the secret they look like.

    The ``legacy/`` segment is part of the path rather than the configured base
    URL, so it cannot be left out by a misconfiguration;
    ``LEGACY_DOWNLOAD_BASE_URL`` should therefore NOT itself end in
    ``/legacy``.
    """
    base = getattr(settings, "LEGACY_DOWNLOAD_BASE_URL", "").rstrip("/")
    if not base:
        return {}
    rid = legacy_request.id
    return {"download_url": f"{base}/requests/legacy/{rid}/{rid}.zip"}
