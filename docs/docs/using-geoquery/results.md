---
description: "What's in a GeoQuery results download, the separate boundaries GeoPackage, how the results CSV is laid out, and how to join it to the boundaries in GIS software."
---

# Using your results

When your request is ready, we email you a link to download a zip file of your results, and a link to the boundaries as a separate GeoPackage file. Both are also on your request's page. This page explains what's in them and how to work with them.

## What's in the download

| File | What it's for |
|------|---------------|
| `<request id>_results.csv` | Your extracted values: one row per feature |
| `<request id>_documentation.html` | Metadata for each dataset in your request: description, source, license and citation |
| `request_details.json` | The full details of your request, for scripts and record keeping |
| `GeoQuery_Goodman2019.pdf` | The paper describing GeoQuery's methods |

The boundaries of your features are a separate download, `request_features.gpkg`: a GeoPackage for QGIS, ArcGIS, R, Python and other GIS tools. You only need it to map your results. It isn't in the zip because it can be large: a request across many boundary sets can have a GeoPackage of several gigabytes when the zip is a few megabytes. Your request's page shows its size.

## Reading the results CSV

Each row is one feature from your request. If you selected several boundary sets, each set's features are listed separately, so a feature that appears in two sets appears in two rows.

The columns are:

- **`feature_collection`**: the boundary set the feature belongs to, for example `gB_57dcd43_GHA_ADM1`.
- **`geom_id`**: GeoQuery's ID for the feature's boundary. Together with `feature_collection`, it identifies the row and links it to the boundary in `request_features.gpkg`.
- **`boundary.…`**: the attributes the boundary's source publishes for each feature, such as its name and code. geoBoundaries features, for example, have `boundary.shapeName`, `boundary.shapeISO`, `boundary.shapeID`, `boundary.shapeType` and `boundary.shapeGroup`. Other boundary sets have their own fields.
- **One column per value you requested**, named `<dataset and period>.<measure>`. For example, `map_pf_incidence_rate_202608_2001.mean` is the mean of the Malaria Atlas Project's incidence rate for 2001. A request for several periods or measures adds one column for each. Categorical datasets, such as land cover, have one column for each category.
- **For datasets of events or locations**, such as conflict events, the columns start with the name of that selection of the dataset, for example `my_acled_data.acled_filter_agg_1990`. Each selection has its own name, so selections of the same dataset never share columns. Change the name on the selection's card on Customize, or on Review. Names can use letters, numbers and underscores; spaces become underscores.

An empty cell means the dataset has no data for that feature and period, for example because the feature lies outside the dataset's coverage or the source has no values there. It is not a zero.

The documentation file describes each dataset in your request, including its units and how to cite it.

## Mapping your results

To map your results, download `request_features.gpkg` and join the CSV to it on both `feature_collection` and `geom_id`. In QGIS, for example, add both files as layers, then open the GeoPackage layer's properties and add a join on those fields.

## Citing your results

Please cite GeoQuery and each dataset you use. The citations are in the documentation file, and [Citing GeoQuery](../citing.md) explains what to include.
