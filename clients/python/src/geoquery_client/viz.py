"""Maps and charts of what ``GeoQuery.data`` returns. Needs the ``viz`` extra.

Both draw on a matplotlib Axes and return it, so anything can be adjusted.
"""

from __future__ import annotations

from ._client import _need

# The site's default map colors and no-value grey, so a map drawn here and
# the same map on GeoQuery look alike
YLGN = ["#ffffcc", "#c2e699", "#78c679", "#31a354", "#006837"]
NO_VALUE = "#7b8985"
# In a fixed order, checked for color-blind separation between neighbors
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
INK, MUTED, GRID = "#191919", "#666666", "#e6e6e6"


def _number(value: float) -> str:
    return f"{value:,.0f}" if abs(value) >= 1000 else f"{value:.3g}"


def _describe(df, column) -> str:
    info = df.attrs.get("columns", {}).get(column)
    if not info:
        return column
    label = info.get("label") or info.get("measure") or column
    parts = [info.get("dataset_title"), label, str(info["year"]) if info.get("year") else None]
    return ", ".join(p for p in parts if p)


def _credit(ax, df):
    text = df.attrs.get("attribution", {}).get("text")
    if text:
        ax.annotate(
            text, (0, 0), (0, -34), xycoords="axes fraction", textcoords="offset points",
            fontsize=7, color=MUTED, va="top", annotation_clip=False, wrap=True,
        )


def map(gdf, column: str | None = None, *, classes: int = 5, title: str | None = None, ax=None):
    """A choropleth of one column, in classes holding equal numbers of features.

    ``column`` may be left out when there's only one. Features with no value
    are grey, and named in the legend.
    """
    _need("matplotlib", "viz")
    import matplotlib.pyplot as plt
    from matplotlib.colors import LinearSegmentedColormap, to_hex
    from matplotlib.patches import Patch

    if column is None:
        candidates = [c for c in gdf.columns if c in gdf.attrs.get("columns", {})]
        if len(candidates) != 1:
            raise ValueError(f"Say which column to map: {', '.join(candidates) or 'none found'}")
        column = candidates[0]
    if ax is None:
        _, ax = plt.subplots(figsize=(8, 7), layout="constrained")

    values = gdf[column].astype(float)
    present = values.dropna()
    legend = []
    if len(present):
        edges = sorted(set(present.quantile([i / classes for i in range(classes + 1)])))
        if len(edges) == 1:
            edges = edges * 2
        count = len(edges) - 1
        ramp = LinearSegmentedColormap.from_list("geoquery", YLGN)
        colors = [to_hex(ramp(i / (count - 1) if count > 1 else 0.5)) for i in range(count)]
        # Which class each value falls in; the last one includes its upper edge
        which = present.apply(lambda v: min(sum(v >= e for e in edges[1:]), count - 1))
        for i in range(count):
            part = gdf.loc[which.index[which == i]]
            if len(part):
                part.plot(ax=ax, color=colors[i], edgecolor="white", linewidth=0.5)
            label = _number(edges[i])
            if edges[i] != edges[i + 1]:
                label += f" to {_number(edges[i + 1])}"
            legend.append(Patch(facecolor=colors[i], label=label))
    missing = gdf[values.isna() & gdf.geometry.notna()]
    if len(missing):
        missing.plot(ax=ax, color=NO_VALUE, edgecolor="white", linewidth=0.5)
        legend.append(Patch(facecolor=NO_VALUE, label="No value"))

    unit = (gdf.attrs.get("columns", {}).get(column) or {}).get("unit")
    ax.legend(
        handles=legend, title=unit, loc="center left", bbox_to_anchor=(1.01, 0.5),
        frameon=False, labelcolor=INK, alignment="left",
    )
    ax.set_title(title or _describe(gdf, column), loc="left", color=INK)
    ax.set_axis_off()
    _credit(ax, gdf)
    return ax


def trend(df, places=None, *, title: str | None = None, ax=None):
    """Values over the years, a line per place, from ``data(..., shape="long")``.

    Shows up to eight places: name the ones you want with ``places``.
    """
    _need("matplotlib", "viz")
    import matplotlib.pyplot as plt
    from matplotlib.ticker import MaxNLocator

    if "year" not in df or "series" not in df:
        raise ValueError("trend() needs data(..., shape='long')")
    if places is not None:
        places = [places] if isinstance(places, str) else list(places)
        absent = [p for p in places if p not in set(df["name"])]
        if absent:
            raise ValueError(f"Not in this data: {', '.join(absent)}")
        df = _keep(df, df["name"].isin(places))
    df = _keep(df, df["year"].notna())
    measures = df["series"].unique()
    if len(measures) != 1:
        raise ValueError(
            f"trend() draws one measure, not {len(measures)}. Choose an extract_type: "
            + ", ".join(measures)
        )
    # By feature, not name: two districts can share one
    groups = sorted(df.groupby("feature_id"), key=lambda g: g[1]["name"].iloc[0] or "")
    if len(groups) > len(SERIES):
        raise ValueError(f"{len(groups)} places is too many to tell apart; choose up to {len(SERIES)}.")
    if ax is None:
        _, ax = plt.subplots(figsize=(8, 4.5), layout="constrained")

    for color, (_, group) in zip(SERIES, groups):
        group = group.sort_values("year")
        ax.plot(
            group["year"].astype(int), group["value"].astype(float), color=color, linewidth=2,
            marker="o", markersize=6, markeredgecolor="white", label=group["name"].iloc[0],
            solid_capstyle="round", solid_joinstyle="round",
        )
    if len(groups) > 1:
        ax.legend(
            loc="center left", bbox_to_anchor=(1.01, 0.5), frameon=False, labelcolor=INK
        )
    first = next(iter(df["column"]), None)
    info = df.attrs.get("columns", {}).get(first, {})
    default = measures[0] if len(groups) != 1 else f"{measures[0]}, {groups[0][1]['name'].iloc[0]}"
    ax.set_title(title or default, loc="left", color=INK)
    ax.set_ylabel(info.get("unit") or "", color=MUTED)
    ax.xaxis.set_major_locator(MaxNLocator(integer=True))
    ax.grid(axis="y", color=GRID, linewidth=1)
    ax.set_axisbelow(True)
    ax.tick_params(colors=MUTED, length=0)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(GRID)
    _credit(ax, df)
    return ax


def _keep(df, rows):
    kept = df[rows]
    kept.attrs = df.attrs
    return kept
