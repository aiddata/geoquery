---
description: "How GeoQuery supports accessibility: the standard we design to, what we do for keyboard and screen-reader users, colour and contrast, and how to tell us about a problem."
---

# Accessibility

GeoQuery exists to make geospatial data usable by people who don't have specialist GIS skills or software. Making the site itself usable by everyone, including people who use a keyboard, a screen reader, magnification or other assistive technologies, is part of the same goal.

We design the GeoQuery application and this documentation site to the [Web Content Accessibility Guidelines (WCAG) 2.2](https://www.w3.org/TR/WCAG22/) at level AA. We test with automated tools, keyboard walk-throughs and screen-reader checks as we build.

## What we focus on

**Keyboard access.** You can move through the site with a keyboard, and the focused item always has a visible outline. A "Skip to main content" link lets you jump past the header. The boundary search works like any standard search with suggestions: arrow keys move through the results and Enter adds one.

**Screen readers.** Pages have clear headings and labelled regions, and every control has a name. Changes that matter are announced, such as how many search results were found, a dataset being added to your request, or whether a request was submitted. When something isn't available yet, you're told why.

**Colour and contrast.** Text meets AA contrast in both the light and dark themes, and GeoQuery follows your system's high-contrast setting. Colour is never the only way something is shown: statuses come with an icon and a label, selected areas on the map get a heavier outline, and chart series are told apart by shape or direct labels as well as colour. Our chart and map colours are chosen to stay distinguishable for people with colour blindness.

**Charts and maps.** Charts come with their values: as labels, in a data table, or in a text description for screen readers. Maps have legends, and the data behind them can be downloaded as a table.

**Motion, zoom and screen size.** Map animations respect your system's reduced-motion setting. The layout adapts to browser zoom, narrow windows and phones.

**The data itself.** Results come as plain CSV files with documentation, so you can work with them in a spreadsheet, a screen reader or any analysis tool, without a GIS.

## Always improving

Accessibility is ongoing work, not a box we've ticked. We regularly review GeoQuery against WCAG, fix what we find, and check new features as they're built. Our aim is to make geospatial data accessible to everyone.

## Tell us about a problem

If something in GeoQuery is hard to use, or you need data in a different format, please tell us at [geo@aiddata.wm.edu](mailto:geo@aiddata.wm.edu). Let us know the page, what you were trying to do, and the browser and assistive technology you use. We'll do our best to help, including by preparing your data for you.
