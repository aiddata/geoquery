"""IBTrACS tropical cyclone track segments: storms crossing a feature.

The dataset (geo-datasets datasets/ibtracs) has one row per segment between
consecutive track points, with the earlier point's year, month, basin, nature
and Saffir-Simpson category. A storm counts once per feature however many of
its segments cross it, so filters select the part of the track over the
feature: "category 3 to 5" counts storms that were at least category 3 there.
"""

import logging
import re
import sqlite3
from itertools import product

import geopandas as gpd
import numpy as np
import shapely
from analytics.processors import sql_filters


logger = logging.getLogger(__name__)

TABLE_NAME = "ibtracs_segments"

# storm_count: distinct storms (sid) with a matching segment intersecting the
# feature. storm_hours: summed duration of those segments (a whole segment
# counts if any part of it crosses).
OUTCOMES = ("storm_count", "storm_hours")


def _candidate_rowids(dataset_path, feat):
    """Rowids whose R-tree box overlaps any part of feat, or None if no index.

    Each part is looked up by its own bounds, so a feature with parts on both
    sides of the antimeridian doesn't match the whole table (see
    landmarkmap_filter_agg._candidate_rowids).
    """
    try:
        with sqlite3.connect(str(dataset_path)) as conn:
            row = conn.execute(
                "SELECT column_name FROM gpkg_geometry_columns WHERE table_name = ?",
                (TABLE_NAME,),
            ).fetchone()
            geom_col = row[0] if row else "geom"
            rtree = f"rtree_{TABLE_NAME}_{geom_col}"
            query = (
                f'SELECT id FROM "{rtree}" '
                "WHERE minx <= ? AND maxx >= ? AND miny <= ? AND maxy >= ?"
            )
            rowids = set()
            for part in shapely.get_parts(feat):
                minx, miny, maxx, maxy = part.bounds
                rowids.update(r[0] for r in conn.execute(query, (maxx, minx, maxy, miny)))
        return sorted(rowids)
    except Exception:
        logger.warning(
            "IBTrACS R-tree lookup failed, falling back to full-table scan",
            exc_info=True,
        )
        return None


def _measure(gdf, feat, outcome):
    """storm_count or storm_hours over the rows of gdf that intersect feat."""
    if gdf.empty:
        return _zero(outcome)
    shapely.prepare(feat)
    hits = shapely.intersects(feat, np.asarray(gdf.geometry.values))
    if outcome == "storm_count":
        return int(gdf.loc[hits, "sid"].nunique())
    return float(gdf.loc[hits, "hours"].sum())


def _zero(outcome):
    """0 in the outcome's own type, so a column holds one type for every feature."""
    return 0.0 if outcome == "storm_hours" else 0


def _safe_label(value) -> str:
    """Convert a filter value to a safe column name segment."""
    s = re.sub(r"[^a-zA-Z0-9]+", "_", str(value)).strip("_")
    return s[:32] if len(s) > 32 else s


def ibtracs_v04r01_dynamic_filter_and_agg(feat, dataset_path, name, outcome="storm_count", **filters):
    """Filter IBTrACS segments, then count storms (or sum hours) crossing feat.

    Filters with aggregate=True are applied together in one query. Categorical
    filters with aggregate=False (year) give one output column per selected
    value, or per combination when there are several. Returns a list of
    (column_name, value) tuples.
    """
    if outcome not in OUTCOMES:
        raise ValueError(f"Unknown IBTrACS outcome {outcome!r}")
    agg_filters = {}
    non_agg_filters = {}
    for key, value in filters.items():
        if not isinstance(value, dict):
            continue
        if value.get("aggregate", True) or value["type"] == "range":
            agg_filters[key] = value
        elif value["type"] == "categorical":
            non_agg_filters[key] = value.get("selected", [])

    combos = list(product(*non_agg_filters.values())) if non_agg_filters else [()]

    def column(combo):
        return f"{name}_{'_'.join(_safe_label(v) for v in combo)}" if combo else name

    base_clauses = sql_filters.where_clauses(agg_filters)
    if feat is not None:
        rowids = _candidate_rowids(dataset_path, feat)
        if rowids is not None:
            if not rowids:
                # nothing near any part of feat: every output is 0, no read
                return [(column(combo), _zero(outcome)) for combo in combos]
            base_clauses = [f"rowid IN ({','.join(map(str, rowids))})"] + base_clauses

    results = []
    for combo in combos:
        clauses = list(base_clauses)
        for key, val in zip(non_agg_filters, combo):
            clauses.append(sql_filters.equals_clause(key, val))
        if feat is None:
            results.append((column(combo), _zero(outcome)))
            continue
        sql = f"SELECT * FROM {TABLE_NAME}"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        gdf = gpd.read_file(dataset_path, sql=sql, use_arrow=True)
        results.append((column(combo), _measure(gdf, feat, outcome)))
    return results
