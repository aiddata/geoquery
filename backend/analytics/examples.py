"""Featured examples (GEO-30): ready-made requests offered on the landing page.

Each example is a share link (/app/<id>, GEO-126) with a title and summary, set
in config/featured_examples.yaml. Build the request in GeoQuery, share it, and
paste the link: whatever a request can hold (feature datasets and their
filters included) an example can too, and opening one is opening its link.
The file has three sections:

- ``examples``: the requests themselves (title, summary, share link)
- ``popouts``: which examples get a pin and card on the map, where, with what image
- ``example_requests``: which examples the panel's "Example requests" line lists
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

import yaml

from catalog.access import visible_datasets, visible_feature_collections

from .models import SharedRecipe

logger = logging.getLogger(__name__)

CONFIG_PATH = Path(__file__).parent.parent / "config" / "featured_examples.yaml"

EMPTY = {"examples": {}, "popouts": [], "requests": []}

# A share link as pasted from the app (any host), its path, or the bare id
_SHARE_LINK = re.compile(r"^(?:.*/)?app/([0-9A-Za-z]{10,16})/?$|^([0-9A-Za-z]{10,16})$")

_cache: dict | None = None
_cache_mtime: float | None = None


def share_id_of(link) -> str | None:
    """The share id in a share link, its /app/<id> path, or a bare id."""
    m = _SHARE_LINK.match(str(link or "").strip())
    return (m.group(1) or m.group(2)) if m else None


def _normalize_example(raw: dict) -> dict | None:
    """One example from the YAML, or None (logged) if it's malformed."""
    if not isinstance(raw, dict):
        logger.warning("featured example that isn't a mapping skipped: %r", raw)
        return None
    slug = str(raw.get("slug") or "").strip()
    title = str(raw.get("title") or "").strip()
    if not slug or not title:
        logger.warning("featured example without slug or title skipped: %r", raw)
        return None
    share = share_id_of(raw.get("link"))
    if share is None:
        logger.warning("featured example %s: link must be a share link (/app/<id>)", slug)
        return None
    return {
        "slug": slug,
        "title": title,
        "summary": " ".join(str(raw.get("summary") or "").split()),
        "share": share,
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


def visible_examples(user) -> dict:
    """What the landing page shows this viewer: the map's popouts (full cards)
    and the panel's example requests (links). An example is left out of both
    when its share link doesn't exist, or the viewer can't see every one of
    its boundary sets (opening the link would load a different request)."""
    config = load_config()
    examples = config["examples"]
    used = {p["example"] for p in config["popouts"]} | set(config["requests"])
    if not used:
        return {"popouts": [], "requests": []}

    shares = dict(
        SharedRecipe.objects.filter(id__in={examples[s]["share"] for s in used}).values_list(
            "id", "recipe"
        )
    )
    recipes = {}
    for slug in used:
        recipe = shares.get(examples[slug]["share"])
        if recipe is None:
            logger.warning("featured example %s: share link %s doesn't exist", slug, examples[slug]["share"])
        else:
            recipes[slug] = recipe

    fc_ids = {i for r in recipes.values() for i in r["boundaries"]["fcIds"]}
    fcs = {fc.id: fc for fc in visible_feature_collections(user).filter(id__in=fc_ids)}
    shown = {
        slug for slug, r in recipes.items() if all(i in fcs for i in r["boundaries"]["fcIds"])
    }

    def link(slug: str) -> dict:
        e = examples[slug]
        return {"slug": slug, "title": e["title"], "summary": e["summary"], "link": f"/app/{e['share']}"}

    pinned = [p for p in config["popouts"] if p["example"] in shown]
    dataset_names = {
        d["datasetName"] for p in pinned for d in recipes[p["example"]]["datasets"]
    }
    dataset_titles = dict(
        visible_datasets(user).filter(name__in=dataset_names).values_list("name", "title")
    )

    popouts = []
    for p in pinned:
        recipe = recipes[p["example"]]
        sets = [fcs[i] for i in recipe["boundaries"]["fcIds"]]
        extents = [fc.spatial_extent.extent for fc in sets if fc.spatial_extent]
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
                "boundaries": [fc.title or fc.name for fc in sets],
                "datasets": [
                    dataset_titles[d["datasetName"]] or d["datasetName"]
                    for d in recipe["datasets"]
                    if d["datasetName"] in dataset_titles
                ],
            }
        )
    requests = [link(slug) for slug in config["requests"] if slug in shown]
    return {"popouts": popouts, "requests": requests}
