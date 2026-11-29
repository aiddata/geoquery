"""Featured examples (GEO-30): ready-made requests offered on the landing page.

Defined in config/featured_examples.yaml by boundary set and dataset *names*,
so the same file works in every environment. Loading one turns it into a
request recipe (analytics.recipe) and checks it the way a share link is
checked, so whatever no longer applies is left out and reported.
"""

from __future__ import annotations

import logging
from pathlib import Path

import yaml

from catalog.access import visible_datasets, visible_feature_collections
from datasets.models import DatasetResource

from .recipe import RECIPE_VERSION, check_recipe

logger = logging.getLogger(__name__)

CONFIG_PATH = Path(__file__).parent.parent / "config" / "featured_examples.yaml"

_cache: list[dict] | None = None
_cache_mtime: float | None = None


def _normalize(raw: dict) -> dict | None:
    """One example from the YAML, or None (logged) if it's malformed."""
    slug = str(raw.get("slug") or "").strip()
    title = str(raw.get("title") or "").strip()
    location = raw.get("location")
    boundaries = raw.get("boundaries")
    if not slug or not title:
        logger.warning("featured example without slug or title skipped: %r", raw)
        return None
    if (
        not isinstance(location, list)
        or len(location) != 2
        or not all(isinstance(v, (int, float)) for v in location)
    ):
        logger.warning("featured example %s: location must be [lon, lat]", slug)
        return None
    if not isinstance(boundaries, list) or not boundaries:
        logger.warning("featured example %s: needs at least one boundary set", slug)
        return None
    datasets = []
    for d in raw.get("datasets") or []:
        if not isinstance(d, dict) or not d.get("dataset"):
            logger.warning("featured example %s: dataset entry without a name skipped", slug)
            continue
        datasets.append(
            {
                "dataset": str(d["dataset"]),
                "measures": [str(m) for m in d.get("measures") or []],
                "periods": [str(p) for p in d.get("periods") or []],
            }
        )
    return {
        "slug": slug,
        "title": title,
        "summary": " ".join(str(raw.get("summary") or "").split()),
        "image": raw.get("image") or None,
        "location": [float(location[0]), float(location[1])],
        "boundaries": [str(b) for b in boundaries],
        "datasets": datasets,
        "sort_order": raw.get("sort_order", 999),
    }


def load_examples() -> list[dict]:
    """Every well-formed example, in sort order. The YAML is reloaded when its
    mtime changes, so edits apply without a restart."""
    global _cache, _cache_mtime
    try:
        mtime = CONFIG_PATH.stat().st_mtime
    except FileNotFoundError:
        _cache, _cache_mtime = [], None
        return _cache
    if _cache is not None and _cache_mtime == mtime:
        return _cache
    with open(CONFIG_PATH) as f:
        data = yaml.safe_load(f) or {}
    examples = [e for e in (_normalize(r) for r in data.get("examples") or []) if e]
    seen: set[str] = set()
    unique = []
    for e in examples:
        if e["slug"] in seen:
            logger.warning("featured example %s: duplicate slug skipped", e["slug"])
            continue
        seen.add(e["slug"])
        unique.append(e)
    _cache = sorted(unique, key=lambda e: e["sort_order"])
    _cache_mtime = mtime
    return _cache


def _boundary_sets(user, names: list[str]) -> list | None:
    """The example's boundary sets in its order, or None if the viewer can't
    see every one of them (an example is all or nothing on boundaries)."""
    found = {fc.name: fc for fc in visible_feature_collections(user).filter(name__in=names)}
    if any(n not in found for n in names):
        return None
    return [found[n] for n in names]


def visible_examples(user) -> list[dict]:
    """The examples this viewer can open, as the landing page lists them."""
    examples = load_examples()
    if not examples:
        return []
    all_dataset_names = {d["dataset"] for e in examples for d in e["datasets"]}
    dataset_titles = dict(
        visible_datasets(user)
        .filter(name__in=all_dataset_names)
        .values_list("name", "title")
    )
    out = []
    for e in examples:
        fcs = _boundary_sets(user, e["boundaries"])
        if fcs is None:
            continue
        extents = [fc.spatial_extent.extent for fc in fcs if fc.spatial_extent]
        bbox = (
            [
                min(x[0] for x in extents),
                min(x[1] for x in extents),
                max(x[2] for x in extents),
                max(x[3] for x in extents),
            ]
            if extents
            else None
        )
        out.append(
            {
                "slug": e["slug"],
                "title": e["title"],
                "summary": e["summary"],
                "image": e["image"],
                "location": e["location"],
                "bbox": bbox,
                "boundaries": [fc.title or fc.name for fc in fcs],
                "datasets": [
                    dataset_titles[d["dataset"]] or d["dataset"]
                    for d in e["datasets"]
                    if d["dataset"] in dataset_titles
                ],
            }
        )
    return out


def example_recipe(user, slug: str) -> dict | None:
    """The example as a checked recipe (check_recipe's shape), or None if
    there's no such example or the viewer can't open it."""
    example = next((e for e in load_examples() if e["slug"] == slug), None)
    if example is None:
        return None
    fcs = _boundary_sets(user, example["boundaries"])
    if fcs is None:
        return None
    # Period labels ("2023") as Customize shows them; without them the recipe
    # check would label each period with its resource name.
    period_names = [p for d in example["datasets"] for p in d["periods"]]
    labels = dict(
        DatasetResource.objects.filter(name__in=period_names).values_list("name", "label")
    )
    recipe = {
        "v": RECIPE_VERSION,
        "boundaries": {"fcIds": [fc.id for fc in fcs], "featureIds": []},
        # Cart items as far as a recipe needs them; check_recipe fills in
        # titles, types and period labels from the catalog.
        "datasets": [
            {
                "datasetName": d["dataset"],
                "customName": "",
                "processingClass": "",
                "extractTypes": d["measures"],
                "resources": d["periods"],
                "resourceLabels": [labels.get(p) or p for p in d["periods"]],
            }
            for d in example["datasets"]
        ],
    }
    return check_recipe(user, recipe)
