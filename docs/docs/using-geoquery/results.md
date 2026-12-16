---
description: "What's in a GeoQuery results download, the separate boundaries GeoPackage, how the results CSV is laid out, the long and panel reshaped downloads, and how to join results to the boundaries in GIS software."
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

## Reshaped downloads: long and panel

The results CSV is *wide*: one row per feature, with each year or month of a dataset in its own column. For analysis over time, your request's page offers two other layouts of the same values, under **Reshape results**. They are made from the results CSV when you click, so they are always in step with it.

**Long CSV** has one row per value. After the feature's own columns come `dataset`, `date`, `measure` and `value`. Empty cells in the results CSV have no row.

```text
feature_collection,geom_id,boundary.shapeName,dataset,date,measure,value
gB_GHA_ADM1,12,Ashanti,esa_landcover,2015,mean,0.42
gB_GHA_ADM1,12,Ashanti,esa_landcover,2020,mean,0.45
gB_GHA_ADM1,12,Ashanti,viirs_ntl,2015,sum,1203
```

**Panel CSV** has one row per feature per date, with a column for each dataset and measure, named `<dataset>.<measure>`. This is the layout panel models in Stata, R and Python expect.

```text
feature_collection,geom_id,boundary.shapeName,date,esa_landcover.mean,viirs_ntl.sum,slope.mean
gB_GHA_ADM1,12,Ashanti,2015,0.42,1203,3.5
gB_GHA_ADM1,12,Ashanti,2020,0.45,1588,3.5
```

How the date is worked out:

- **Datasets with a date per file**, such as yearly or monthly rasters, use that date at the dataset's own precision: `2015` for yearly data, `2015-03` for monthly data.
- **Datasets of events or locations** split by year (for example `my_acled_data.acled_filter_agg_1990`) use that year. Other splits stay part of the measure.
- **Values with no date**, such as a static dataset or a total over all years, have an empty `date` in the long CSV. In the panel CSV they repeat on every row of their feature, like any value that doesn't change over time.

In the panel CSV, yearly and monthly datasets in one request sit on separate rows (`2015` and `2015-03` are different dates). Use a request of one time resolution, or combine them yourself, if you need them side by side.

To load the panel CSV and declare it as a panel:

**Python (pandas):**

```python
import pandas as pd

panel = pd.read_csv("<request id>_results_panel.csv", dtype={"date": str})
panel = panel.set_index(["feature_collection", "geom_id", "date"])
```

**R:**

```r
library(plm)

panel <- read.csv("<request id>_results_panel.csv", colClasses = c(date = "character"))
panel$unit <- paste(panel$feature_collection, panel$geom_id)
panel <- pdata.frame(panel, index = c("unit", "date"))
```

**Stata:**

```stata
import delimited "<request id>_results_panel.csv", clear
egen unit = group(feature_collection geom_id)
* yearly data; for monthly data use: gen t = monthly(date, "YM")
gen t = real(string(date))
xtset unit t
```

Stata variable names can't contain dots, so `import delimited` renames columns such as `esa_landcover.mean` and keeps the original name as the variable label.

## Mapping your results

To map your results, download `request_features.gpkg` and join the CSV to it on both `feature_collection` and `geom_id`. In QGIS, for example, add both files as layers, then open the GeoPackage layer's properties and add a join on those fields.

## Citing your results

Please cite GeoQuery and each dataset you use. The citations are in the documentation file, and [Citing GeoQuery](../citing.md) explains what to include.
