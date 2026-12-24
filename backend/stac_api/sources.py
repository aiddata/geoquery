import re
from dataclasses import dataclass, field

from django.utils.text import slugify

from datasets.models import Dataset, DatasetResource
from features.models import FeatureCollection


# The STAC API is a read-only view of the public catalog, which changes only on
# ingest or curation, so every read here runs on a standby. Instances loaded
# from these querysets keep their related lookups there too (see
# geoquery.dbrouter).
_DB = "replica"


def dataset_queryset():
    return Dataset.objects.using(_DB).filter(active=True, public=True).order_by("name")


def feature_collection_queryset():
    return FeatureCollection.objects.using(_DB).filter(active=True, public=True).order_by("name")


# gB_57dcd43_NPL_ADM1 -> build 57dcd43: a later geoBoundaries build is a new source
_GB_NAME = re.compile(r"^gB_([^_]+)_[A-Za-z]{3}_ADM\d+$")


@dataclass
class BoundarySource:
    """One source of boundary sets (e.g. geoBoundaries v6) as one STAC collection.

    Each boundary set is an item of it: a source can hold hundreds of sets
    (714 for geoBoundaries v6), which as collections of their own would bury
    the datasets in the catalog's collection list.
    """

    name: str  # the collection id
    title: str
    source_name: str | None
    members: list = field(default_factory=list)


def _source_key(fc):
    match = _GB_NAME.match(fc.name)
    return (fc.source_name or fc.name, match.group(1) if match else None)


def _source_title(members):
    """The sets' shared title prefix ("geoBoundaries v6 - Aruba ADM0" ->
    "geoBoundaries v6"), else the source's name."""
    titles = [fc.title or "" for fc in members]
    prefixes = {t.split(" - ", 1)[0].strip() for t in titles}
    if all(" - " in t for t in titles) and len(prefixes) == 1:
        return prefixes.pop()
    return members[0].source_name or members[0].title or members[0].name


def boundary_sources():
    """Every active+public boundary set, grouped by source, ordered by title.

    Each member carries its source as ``stac_source``, so an item knows its
    collection without regrouping.
    """
    groups = {}
    for fc in feature_collection_queryset():
        groups.setdefault(_source_key(fc), []).append(fc)
    sources, taken = [], set()
    for members in groups.values():
        title = _source_title(members)
        name = base = slugify(title) or "boundaries"
        n = 2
        while name in taken:
            name, n = f"{base}-{n}", n + 1
        taken.add(name)
        source = BoundarySource(name=name, title=title, source_name=members[0].source_name, members=members)
        for fc in members:
            fc.stac_source = source
        sources.append(source)
    return sorted(sources, key=lambda s: s.title.lower())


def get_collection_source(name):
    """The active+public Dataset or BoundarySource backing a collection id.

    Checks Dataset first: nothing enforces uniqueness between dataset names
    and boundary source ids, so a hypothetical collision needs a
    deterministic winner rather than an arbitrary one. Dataset wins.
    """
    dataset = dataset_queryset().filter(name=name).first()
    if dataset is not None:
        return dataset
    return next((s for s in boundary_sources() if s.name == name), None)


def all_collection_sources():
    """Every active+public Dataset and boundary source, combined and name-ordered."""
    return sorted(list(dataset_queryset()) + boundary_sources(), key=lambda source: source.name)


def boundary_set_location(name):
    """(source collection id, item id) for a boundary set by name, or None.

    Boundary sets used to be collections of their own; this lets their old
    URLs redirect to where they are now.
    """
    for source in boundary_sources():
        for fc in source.members:
            if fc.name == name:
                return source.name, item_stac_id(fc)
    return None


def is_boundary_source(source):
    return isinstance(source, BoundarySource)


def is_feature_collection(source):
    """Whether a collection/item source or item is a FeatureCollection rather than a Dataset/DatasetResource.

    Centralized here so other modules (e.g. serializers.py) can reuse
    the same type discrimination instead of re-deriving their own
    isinstance check against FeatureCollection.
    """
    return isinstance(source, FeatureCollection)


def get_items_for_collection(source):
    """A Dataset's DatasetResources, or a boundary source's boundary sets."""
    if is_boundary_source(source):
        return list(source.members)
    return list(
        DatasetResource.objects.using(_DB)
        .filter(dataset=source)
        .select_related("dataset")
        .order_by("name")
    )


def items_for_sources(sources):
    """Every item of these sources, in source order then by name.

    One query for all the datasets' resources, where asking source by source
    costs one each.
    """
    by_dataset = {}
    resources = (
        DatasetResource.objects.using(_DB)
        .filter(dataset__in=[s.pk for s in sources if not is_boundary_source(s)])
        .order_by("name")
    )
    datasets = {s.pk: s for s in sources if not is_boundary_source(s)}
    for resource in resources:
        resource.dataset = datasets[resource.dataset_id]
        by_dataset.setdefault(resource.dataset_id, []).append(resource)
    items = []
    for source in sources:
        items.extend(source.members if is_boundary_source(source) else by_dataset.get(source.pk, []))
    return items


def item_stac_id(item):
    return item.name


def get_item(source, item_id):
    for item in get_items_for_collection(source):
        if item_stac_id(item) == item_id:
            return item
    return None
