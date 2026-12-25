---
date: 2026-12-16 10:00:00
slug: whats-new-december-2026
categories:
  - Features
  - Data
description: "What's new in GeoQuery since launch: new datasets including the Global Human Settlement Layer, Sentinel-5P air quality and tropical cyclones; related datasets grouped into one entry; long and panel downloads; and new ways to compare years on the map."
---

# What's new in GeoQuery: December 2026

Since GeoQuery 2.0 went live, we've been shipping changes almost daily. Here are the ones you're most likely to notice, and a quick tour of the data you can request.

<!-- more -->

## New data

We've added 17 datasets this month:

- **Global Human Settlement Layer (GHSL, release 2023A)** from the European Commission's Joint Research Centre: population counts from 1975 to 2030, in total or split into urban centres, urban clusters and rural areas; built-up surface; and the Degree of Urbanisation classification.
- **Air quality from Sentinel-5P.** Yearly averages of five atmospheric gases from 2019 to 2025: nitrogen dioxide, sulfur dioxide, carbon monoxide, formaldehyde and methane.
- **Tropical cyclones (IBTrACS).** Count the storms, or the hours of storm activity, that crossed each area, filtered by year, ocean basin, storm category, month and storm type.
- **Vegetation.** Yearly NDVI from VIIRS (NOAA-20).
- **Hazards and the economy.** NASA's global landslide susceptibility map, and gridded GDP and GDP per capita (purchasing power parity).
- **Chinese-financed seaports.** The monetary value of Chinese-financed seaport developments (CPORTS v2.0), from AidData.

## Related datasets, grouped

Related datasets now appear as one entry in the dataset list. Population by settlement type, the five Sentinel-5P gases, CRU temperature and precipitation, and elevation and slope are each a single entry now. Pick the variables you want on one panel, along with the measures and years, rather than finding each dataset separately.

When the datasets in a group use different units or grid resolutions, each option shows its own, and the documentation in your download gives each dataset's full description and citation. The dataset count on the Customize step now counts every dataset in a group.

## Selecting places

- **Whole regions in one click.** [Boundary presets](../../about/data/boundary-presets.md) select several boundary sets at once: every country in Sub-Saharan Africa, Asia or the EU, for example, or groups such as low- and middle-income countries and small island developing states.
- **Draw an area.** Draw a box on the map to pick up every boundary set inside it.
- **Select in bulk.** Shift-click to select a run of boundary sets, time periods or measures at once.
- **Search that forgives.** Boundary search finds countries by their other names and by close spellings, so "Ivory Coast" finds Côte d'Ivoire.

## Sharing and reusing requests

- **Share links.** Every step of a request, and every finished request, has a link you can send to a colleague. It opens with the same boundaries and datasets already chosen.
- **Start from a past request.** Duplicate a request to rerun it, or use it as the starting point for a new one.
- **Examples to start from.** The map's front page suggests example requests, for anyone wondering where to begin.

## Downloads

- **Long and panel layouts.** Alongside the results CSV, your request's page offers two other layouts of the same values. **Long** has one row per value, with its dataset, date and measure. **Panel** has one row per area per year or month, with a column for each dataset, ready for panel models in Stata, R or Python. See [Using your results](../../docs/using-geoquery/results.md) for details.
- **The boundaries download is separate.** The GeoPackage of boundaries is no longer inside your results zip. A request covering hundreds of boundary sets can produce a GeoPackage of several gigabytes when the results themselves are a few megabytes. Download it from the request page only if you need it for mapping. The page shows its size.
- **Tidier documentation.** The documentation in each download summarizes long runs of years as ranges, and lists a boundary source's citation once instead of once per boundary set.

## The data in GeoQuery 2.0

GeoQuery 2.0 offers 80 datasets and 719 boundary sets, with nearly a million areas between them. Some highlights:

- **Recent versions of core datasets**, including WorldPop population counts through 2030 (release 2025A), the Malaria Atlas Project's malaria incidence through 2025, MODIS daytime and nighttime land surface temperature through 2025, surface PM2.5 by year or by month, and protected areas as of July 2026.
- **Events and locations, filtered to what you need.** For datasets of individual events and projects (ACLED conflict events, UCDP conflict deaths, tropical cyclone tracks, AidData's Chinese development finance (GeoGCDF v3.0.1) and LandMark's Indigenous Peoples' and community lands), choose the categories you want, and for most of them the years, and GeoQuery summarizes them for each area.
- **Boundaries for 232 countries and territories** from [geoBoundaries](https://www.geoboundaries.org), down to the finest level each country publishes, plus sets such as city extents.

Every dataset and boundary set has its own page in [the data documentation](../../about/data/index.md), with its source, coverage, license and citation.

## Also new

- **Dark mode.** Choose a light or dark theme from the Account menu.
- **Usage and status.** The [usage and status page](https://geoquery.aiddata.wm.edu/stats) shows whether requests are flowing normally, how quickly they finish, and what people request most. Its figures are also available from the public API.
- **Account deletion.** You can delete your account and its data yourself from your account settings.
- **Easier with a keyboard and screen reader.** Search, the request steps and the charts work better without a mouse and with assistive technology.
- **A new look.** GeoQuery has a new home page.

As always, tell us what you'd like to see next: [geo@aiddata.wm.edu](mailto:geo@aiddata.wm.edu).
