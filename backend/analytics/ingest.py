"""
Ingest helpers for user-uploaded custom boundaries submitted with a data request.
Features are created via bulk_create to bypass Django signals intentionally.

An ingest can be cut off partway (a rollout replacing the workers) and run
again from the saved upload (GEO-188), so it is resumable: the collection
and its features are made in one transaction and recorded on the request,
and a later run reuses them; tasks are created idempotently; and the request
is linked to its tasks and queued in one final transaction, only while it is
still at status 3.
"""

import json
import uuid

from django.contrib.gis.geos import GEOSGeometry
from django.db import transaction
from django.utils import timezone

from analytics.models import ExtractTask, Request, RequestMap, RequestUpload
from analytics.task_options import InvalidOptions, clean_task_kwargs
from catalog.access import visible_datasets, visible_processing_options_for_dataset
from datasets.models import Dataset, DatasetResource
from features.models import FeatMap, Feature, FeatureCollection

INGESTING = 3

# ExtractTask rows per insert. One upload can mean millions of tasks (every
# feature by every selected resource and measure); inserting them in batches
# keeps each statement bounded and lets the ingest show it's still alive.
TASK_BATCH = 50_000


def heartbeat(request_id) -> None:
    """Mark the ingest of this request as still working (see RequestUpload)."""
    RequestUpload.objects.filter(request_id=request_id).update(heartbeat_at=timezone.now())


def _feature_name(properties: dict | None):
    properties = properties or {}
    return properties.get("name") or properties.get("NAME") or None


def _create_collection(req: Request, geojson_fc: dict) -> tuple[FeatureCollection, list[str]]:
    fc_uid = str(uuid.uuid4())
    fc = FeatureCollection.objects.create(
        name=f"user_upload_{fc_uid}",
        path=f"user_uploads/{fc_uid}",
        is_user_upload=True,
        active=True,
        public=False,
        upload_metadata=(req.data or {}).get("upload_metadata") or {},
    )

    # bulk_create bypasses post_save signals — intentional for user uploads
    valid_raw: list[dict] = []
    features: list[Feature] = []
    skipped = 0
    for f in geojson_fc.get("features") or []:
        geom = f.get("geometry")
        if not geom:
            skipped += 1
            continue
        try:
            shape = GEOSGeometry(json.dumps(geom))
        except Exception:
            skipped += 1
            continue
        valid_raw.append(f)
        features.append(Feature(shape=shape))

    features = Feature.objects.bulk_create(features)
    FeatMap.objects.bulk_create(
        [
            FeatMap(
                fc=fc,
                geom=feature,
                name=_feature_name(raw.get("properties")),
                attr=raw.get("properties") or None,
            )
            for feature, raw in zip(features, valid_raw)
        ]
    )
    fc.refresh_feature_count()
    warnings = [f"{skipped} feature(s) skipped due to null or invalid geometry."] if skipped else []
    return fc, warnings


def _collection_for(req: Request, geojson_fc: dict) -> tuple[FeatureCollection | None, list[str]]:
    """The request's uploaded collection, made now unless an earlier attempt
    already made it. None when the request has left status 3."""
    with transaction.atomic():
        locked = Request.objects.select_for_update().get(pk=req.pk)
        if locked.status != INGESTING:
            return None, []
        fc_id = (locked.data or {}).get("fc_id")
        fc = FeatureCollection.objects.filter(id=fc_id).first() if fc_id else None
        if fc is not None:
            return fc, []
        fc, warnings = _create_collection(locked, geojson_fc)
        locked.data = {**(locked.data or {}), "fc_id": fc.id}
        locked.save(update_fields=["data"])
        req.data = locked.data
        return fc, warnings


def _create_tasks(request_id, dataset_obj, feat_maps, resources, pos, task_kwargs) -> None:
    rows = (
        ExtractTask(
            dataset_id=dataset_obj.id,
            resource_ids=[resource.id],
            fm=fm,
            po=po,
            kwargs=task_kwargs,
            priority=1,
        )
        for fm in feat_maps
        for resource in resources
        for po in pos
    )
    batch: list[ExtractTask] = []
    for row in rows:
        batch.append(row)
        if len(batch) == TASK_BATCH:
            # ignore_conflicts relies on the migration 0022 unique indexes on
            # (dataset_id, fm_id, po_id, resource_ids[, kwargs hash]): it makes
            # a resubmission, or a re-run of this ingest, idempotent.
            ExtractTask.objects.bulk_create(batch, ignore_conflicts=True)
            heartbeat(request_id)
            batch = []
    if batch:
        ExtractTask.objects.bulk_create(batch, ignore_conflicts=True)


def ingest_custom_boundary(
    geojson_fc: dict,
    datasets: list[dict],
    req: "Request",
    user=None,
) -> tuple[int, list[str]]:
    """
    Ingest a user-uploaded GeoJSON FeatureCollection into an existing Request.

    Creates FeatureCollection, Feature, and FeatMap records with is_user_upload=True
    (or reuses those an interrupted earlier attempt made), then builds
    ExtractTasks directly from the selected datasets without coverage checks.
    Updates req.data with the ingested feature IDs and fc_id, and sets req.status = -1.

    Returns (task_count, warnings); (0, []) when the request was no longer
    ingesting, so there was nothing to do.
    Raises ValueError if no extract tasks can be created.
    """
    fc, warnings = _collection_for(req, geojson_fc)
    if fc is None:
        return 0, []
    heartbeat(req.pk)

    feat_maps = list(FeatMap.objects.filter(fc=fc).order_by("id"))

    # {task_id: dataset_id}: RequestMap carries dataset_id per row, and the
    # dict dedupes on task_id while keeping each task's dataset.
    all_task_ids: dict[int, int] = {}
    valid_datasets: list[dict] = []

    for ds in datasets:
        dataset_name = (ds.get("datasetName") or "").strip()
        extract_types = ds.get("extractTypes") or []
        resources_filter = ds.get("resources") or []
        task_kwargs = ds.get("kwargs") or None

        if not dataset_name:
            continue

        # `user` is the submitter (None when anonymous). Custom-boundary
        # submissions are gated the same way as standard ones.
        try:
            dataset_obj = visible_datasets(user).get(name=dataset_name)
        except Dataset.DoesNotExist:
            warnings.append(f"Dataset '{dataset_name}' not found or not available.")
            continue

        # Options reach the processing function as arguments, and the filter
        # processors' SQL: only what the dataset declares (as create_request)
        if task_kwargs is not None:
            try:
                task_kwargs = clean_task_kwargs(dataset_obj, task_kwargs)
            except InvalidOptions as exc:
                warnings.append(f"Skipped dataset '{dataset_name}': {exc}.")
                continue

        resource_qs = DatasetResource.objects.filter(dataset=dataset_obj)
        if resources_filter:
            resource_qs = resource_qs.filter(name__in=resources_filter)

        po_qs = visible_processing_options_for_dataset(user, dataset_obj)
        if extract_types:
            po_qs = po_qs.filter(short_name__in=extract_types)

        resources = list(resource_qs)
        pos = list(po_qs)

        if not resources or not pos:
            warnings.append(
                f"No resources or processing options found for dataset '{dataset_name}'."
            )
            continue

        _create_tasks(req.pk, dataset_obj, feat_maps, resources, pos, task_kwargs)
        heartbeat(req.pk)

        lookup = {"kwargs__isnull": True} if task_kwargs is None else {"kwargs": task_kwargs}
        task_ids = ExtractTask.objects.filter(
            fm__in=feat_maps,
            dataset_id=dataset_obj.id,
            po__in=pos,
            resource_ids__overlap=[r.id for r in resources],
            **lookup,
        ).values_list("id", flat=True)
        all_task_ids.update({tid: dataset_obj.id for tid in task_ids})

        valid_datasets.append(
            {
                "dataset_name": dataset_name,
                "dataset_type": (ds.get("datasetType") or "").strip() or None,
                "extract_types": extract_types,
                "resources": resources_filter,
                "resource_labels": ds.get("resourceLabels") or [],
                "kwargs": task_kwargs,
            }
        )

    if not all_task_ids:
        raise ValueError(
            "No extract tasks could be created for the submitted datasets."
        )

    feature_ids = [fm.geom_id for fm in feat_maps]

    # One transaction, so the completion sweep never sees the request queued
    # without its RequestMap rows. task_count lets the sweep tell tasks
    # deleted later (with a boundary or resource) from a smaller request.
    # Locked and checked again: another attempt may have finished meanwhile.
    with transaction.atomic():
        locked = Request.objects.select_for_update().get(pk=req.pk)
        if locked.status != INGESTING:
            return 0, []
        RequestMap.objects.bulk_create(
            [
                RequestMap(request=locked, task_id=task_id, dataset_id=dataset_id)
                for task_id, dataset_id in all_task_ids.items()
            ]
        )
        locked.data = {
            **(locked.data or {}),
            "feature_ids": feature_ids,
            "datasets": valid_datasets,
            "fc_id": fc.id,
            "task_count": len(all_task_ids),
        }
        locked.status = -1
        locked.save(update_fields=["data", "status"])
        RequestUpload.objects.filter(request_id=locked.pk).delete()
    req.data, req.status = locked.data, locked.status

    return len(all_task_ids), warnings
