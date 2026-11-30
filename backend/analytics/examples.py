"""Featured examples (GEO-30): ready-made requests offered on the landing page.

Defined in config/featured_examples.yaml by boundary set and dataset *names*,
so the same file works in every environment. The file has three sections:

- ``examples``: the requests themselves (title, summary, boundaries, datasets)
- ``popouts``: which examples get a pin and card on the map, where, with what image
- ``example_requests``: which examples the panel's "Example requests" line lists

Loading one turns it into a request recipe (analytics.recipe) and checks it
the way a share link is checked, so whatever no longer applies is left out
and reported.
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

EMPTY = {"examples": {}, "popouts": [], "requests": []}

_cache: dict | None = None
_cache_mtime: float | None = None


def _normalize_example(raw: dict) -> dict | None:
    """One example from the YAML, or None (logged) if it's malformed."""
    if not isinstance(raw, dict):
        logger.warning("featured example that isn't a mapping skipped: %r", raw)
        return None
    slug = str(raw.get("slug") or "").strip()
    title = str(raw.get("title") or "").strip()
    boundaries = raw.get("boundaries")
    if not slug or not title:
        logger.warning("featured example without slug or title skipped: %r", raw)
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
        "boundaries": [str(b) for b in boundaries],
        "datasets": datasets,
    }


def _normalize_popout(raw, examples: dict) -> dict | None:
    """One map popout, or None (logged) if it's malformed or names no example."""
    if not isinstance(raw, dict):
        logger.warning("popout that isn't a mapping skipped: %r", raw)
        return None
    slug = str(raw.get("example") or "").strip()
    location = raw.get("location")
    if slug not in examples:
        logger.warning("popout for unknown example %r skipped", slug)
        return None
    if (
        not isinstance(location, list)
        or len(location) != 2
        or not all(isinstance(v, (int, float)) for v in location)
    ):
        logger.warning("popout %s: location must be [lon, lat]", slug)
        return None
    return {
        "example": slug,
        "location": [float(location[0]), float(location[1])],
        "image": raw.get("image") or None,
    }


def _parse(data: dict) -> dict:
    examples: dict[str, dict] = {}
    for raw in data.get("examples") or []:
        e = _normalize_example(raw)
        if e is None:
            continue
        if e["slug"] in examples:
            logger.warning("featured example %s: duplicate slug skipped", e["slug"])
            continue
        examples[e["slug"]] = e

    popouts, pinned = [], set()
    for raw in data.get("popouts") or []:
        p = _normalize_popout(raw, examples)
        if p is None:
            continue
        if p["example"] in pinned:
            logger.warning("popout %s: duplicate skipped", p["example"])
            continue
        pinned.add(p["example"])
        popouts.append(p)

    requests: list[str] = []
    for raw in data.get("example_requests") or []:
        slug = str(raw or "").strip()
        if slug not in examples:
            logger.warning("example request for unknown example %r skipped", slug)
        elif slug not in requests:
            requests.append(slug)

    return {"examples": examples, "popouts": popouts, "requests": requests}


def load_config() -> dict:
    """The well-formed examples (by slug), popouts and example requests, each
    list in file order. The YAML is reloaded when its mtime changes, so edits
    apply without a restart."""
    global _cache, _cache_mtime
    try:
        mtime = CONFIG_PATH.stat().st_mtime
    except FileNotFoundError:
        _cache, _cache_mtime = EMPTY, None
        return _cache
    if _cache is not None and _cache_mtime == mtime:
        return _cache
    with open(CONFIG_PATH) as f:
        data = yaml.safe_load(f) or {}
    _cache = _parse(data)
    _cache_mtime = mtime
    return _cache


def _boundary_sets(user, names: list[str]) -> list | None:
    """The example's boundary sets in its order, or None if the viewer can't
    see every one of them (an example is all or nothing on boundaries)."""
    found = {fc.name: fc for fc in visible_feature_collections(user).filter(name__in=names)}
    if any(n not in found for n in names):
        return None
    return [found[n] for n in names]


def visible_examples(user) -> dict:
    """What the landing page shows this viewer: the map's popouts (full cards)
    and the panel's example requests (links). An example is left out of both
    unless the viewer can see every one of its boundary sets."""
    config = load_config()
    examples = config["examples"]
    used = [p["example"] for p in config["popouts"]] + config["requests"]
    if not used:
        return {"popouts": [], "requests": []}

    boundary_sets = {slug: _boundary_sets(user, examples[slug]["boundaries"]) for slug in set(used)}

    def link(slug: str) -> dict:
        e = examples[slug]
        return {"slug": slug, "title": e["title"], "summary": e["summary"]}

    popout_datasets = {
        d["dataset"] for p in config["popouts"] for d in examples[p["example"]]["datasets"]
    }
    dataset_titles = dict(
        visible_datasets(user).filter(name__in=popout_datasets).values_list("name", "title")
    )

    popouts = []
    for p in config["popouts"]:
        fcs = boundary_sets[p["example"]]
        if fcs is None:
            continue
        e = examples[p["example"]]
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
        popouts.append(
            {
                **link(p["example"]),
                "image": p["image"],
                "location": p["location"],
                "bbox": bbox,
                "boundaries": [fc.title or fc.name for fc in fcs],
                "datasets": [
                    dataset_titles[d["dataset"]] or d["dataset"]
                    for d in e["datasets"]
                    if d["dataset"] in dataset_titles
                ],
            }
        )
    requests = [link(slug) for slug in config["requests"] if boundary_sets[slug] is not None]
    return {"popouts": popouts, "requests": requests}


def example_recipe(user, slug: str) -> dict | None:
    """The example as a checked recipe (check_recipe's shape, plus the
    example's title), or None if there's no such example or the viewer can't
    open it. Any example in the file can be opened by its link, whether or not
    it's a popout or listed in the panel."""
    example = load_config()["examples"].get(slug)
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
    return {**check_recipe(user, recipe), "title": example["title"]}
