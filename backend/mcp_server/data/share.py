"""Links into the web app: a share link (``/app/<id>``) for a selection.

The same links the web app's Share button makes (GEO-126), so "Open in
GeoQuery" lands on the page users already know, and the link can be passed
on. Saving the same selection and styling again reuses the stored link.

For a caller with Map & Visualize (a beta feature), the recipe carries a view
that opens the map tab on the same column, palette and classification the
chat showed. Without it, the link opens the selection's Explore step.

Only what ``resolve_selection`` already let the caller see goes into a
recipe, since saving one does no catalog check of its own.
"""

from __future__ import annotations

import logging

from django.conf import settings

from analytics.models import ProcessingOption, Request
from analytics.recipe import InvalidRecipe, request_recipe, save_share
from datasets.models import DatasetResource

from .columns import describe_columns
from .selection import Selection

logger = logging.getLogger(__name__)

# The web app's classification methods; the MCP's are a subset.
_METHODS = ("quantile", "equal", "jenks")


def share_url(
    selection: Selection,
    payload: dict | None = None,
    *,
    column: str | None = None,
    palette: str | None = None,
    classification: str | None = None,
) -> str | None:
    """A ``/app/<id>`` link to this selection, or None when there can't be one.

    ``payload`` narrows a live selection's periods to the ones it has columns
    for: opening Map & Visualize queues processing for every pending column
    in the recipe, and the link should show what the chat showed, not start
    work the user never asked for.
    """
    base = getattr(settings, "FRONTEND_BASE_URL", "").rstrip("/")
    if not base:
        return None
    recipe = _recipe(selection, payload)
    if recipe is None:
        return None
    if selection.can_visualize:
        view = _map_view(column, palette, classification)
        if view:
            recipe["view"] = view
    try:
        sid, _ = save_share(recipe)
    except InvalidRecipe:
        # A selection too large to share, say. The result is still useful
        # without the link.
        logger.warning("could not save a share link for %s", selection.fc_names, exc_info=True)
        return None
    return f"{base}/app/{sid}"


def _recipe(selection: Selection, payload: dict | None) -> dict | None:
    if selection.request_id:
        req = Request.objects.get(id=selection.request_id)
        if (req.data or {}).get("is_custom_boundary"):
            # An uploaded boundary has no recipe; the web app can't rebuild it.
            return None
        return request_recipe(selection.user, req)["recipe"]

    dataset = selection.datasets[0]
    title = dataset.title or dataset.name
    extract_types = list(
        ProcessingOption.objects.filter(id__in=selection.po_ids)
        .order_by("id")
        .values_list("short_name", flat=True)
    )
    resources = DatasetResource.objects.filter(dataset=dataset)
    columns = [c for c in (payload or {}).get("columns") or [] if not c.startswith("~")]
    if columns:
        # Measures as well as periods: a selection with no extract type allows
        # every option, but only those with columns were shown.
        shown = {info.measure for info in describe_columns(columns).values() if info.measure}
        extract_types = [t for t in extract_types if t in shown] or extract_types
        resources = resources.filter(name__in={c.partition(".")[0] for c in columns})
    elif selection.resource_ids is not None:
        resources = resources.filter(id__in=selection.resource_ids)
    else:
        resources = resources.none()  # every period, as the selection asked
    resources = list(resources.order_by("temporal", "name"))
    return {
        "v": 1,
        "boundaries": {"fcIds": list(selection.fc_ids), "featureIds": []},
        "datasets": [
            {
                "customName": title,
                "datasetName": dataset.name,
                "datasetTitle": title,
                "datasetType": dataset.type,
                "processingClass": dataset.processing_class,
                "extractTypes": extract_types,
                "resources": [r.name for r in resources],
                "resourceLabels": [r.label or r.name for r in resources],
            }
        ],
    }


def _map_view(column: str | None, palette: str | None, classification: str | None) -> dict | None:
    """Map & Visualize's saved state for the map tab, showing ``column``.

    A formula column has no single layer to point at, so it gets the page's
    default layer with the same palette and method.
    """
    info = describe_columns([column]).get(column) if column else None
    view = {
        "tab": "map",
        "mapped": None,
        "hover": [],
        "choices": [],
        "palette": palette,
        "method": classification if classification in _METHODS else None,
        "charts": None,
        "camera": None,
    }
    if info and info.dataset_name and info.measure and info.period:
        layer = {"dataset": info.dataset_name, "version": None, "n": 0}
        view["mapped"] = layer
        view["hover"] = [layer]
        view["choices"] = [{"layer": layer, "measure": info.measure, "period": info.period}]
    return view
