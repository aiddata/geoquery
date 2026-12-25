---
description: "How GeoQuery's SvelteKit frontend is organised: routes, the stores that hold a request, tab state, recipes and share links, styling, maps and charts, and conventions."
---

# Frontend

`frontend/` is a SvelteKit 3 app using Svelte 5 runes (`$state`, `$derived`, `$effect`, `$props`), built with Vite and served by `adapter-node`. Use `bun` for everything: `bun install`, `bun run dev`, `bun run build`, `bun test`, `bun run check`.

## Conventions

- **Imports.** Use the `#lib/…` alias (declared in `package.json` `imports`), not `$lib`. `bun test` can't resolve it, so modules you unit-test import their own dependencies by relative path ([Testing](testing.md#frontend)).
- **Environment.** SvelteKit 3's modules are `$app/env` (for `browser`) and `$app/env/public` (for `PUBLIC_*` variables).
- **Components.** shadcn-svelte components are installed into `src/lib/components/ui/` (`bunx shadcn-svelte@next add <name>`), built on bits-ui. Icons are `@lucide/svelte`.
- **Styling.** Tailwind CSS v4, configured in CSS. `src/routes/layout.css` lists the folders Tailwind scans with `@source`: classes in a new folder outside them won't compile until it's added. The colour tokens, type and chart rules are in `design-system.md` at the repository root.
- **SSR.** Pages render on the server too, so anything touching `window`, `sessionStorage` or MapLibre runs in `onMount` or behind `browser`.

## Routes

| Route | Page |
|---|---|
| `/` | The home page: a section per component in `lib/components/landing/`, with the example answers' numbers in `landing/examples.ts` |
| `/app` | The request steps, one page ([The request steps](#the-request-steps)): Select Boundaries, Customize Datasets and Explore your data, whose views are the explore hub, Review & Submit, and Map & Visualize (beta) |
| `/app/[slug]` | Opens a share link, after a confirmation if a request is in progress, then goes on to its step on `/app` |
| `/requests/[id]` | One request: status, contents, download, **Copy results link** (the page's own address), and **Duplicate request**, which opens the request's share link in a new tab or copies it |
| `/requests/[[token]]` | Past Requests (signed out, with an emailed token) or My Requests (signed in) |
| `/legacy/[id]` | A request from the previous GeoQuery |
| `/stats` | Usage and Status |
| `/account`, `/account/…` | Account, email addresses, GitHub sign-in callbacks |
| `/viz/…` | The map and visualize views (beta) |
| `/health/ready`, `/maintenance` | The readiness probe, and the maintenance page ([Site notices and maintenance](#site-notices-and-maintenance)) |

Keep new routes off `/requests/<id>/…`: the production proxy sends every path two or more segments under `/requests/` to the backend, which serves request downloads from there, so a page there works from an in-app link but 404s on a full page load, including one opened in a new tab ([Helm chart](deploying/kubernetes/helm-chart.md)).

Account, Past Requests, a request, a legacy request and Usage and Status have a **Back** button (`BackButton`), which returns to the page they were opened from, or to a fallback (the map, or Past Requests for one request) when they were opened directly. `lib/backNav.ts` records where from in the root layout's `afterNavigate`; arriving through a Back button records nothing, so a chain of these pages unwinds in order.

`RequestPanel` (`lib/components/layout/`) is the left-hand panel shared by the three steps, with the step headings, the request summary and a footer with **Copy share link** and, after a request is loaded from a link or template, the notice saying so. On the first two steps the summary (features and boundary sets, columns and dataset selections) sits under **Explore your data**; on step 3 it's under each step's own header. The open step is raised on the card colour and the others sit on `--band` with smaller headings; each step's badge shows its state: open, done (it has boundaries, or a dataset in the request), reachable, or not yet reachable.

### Narrow screens

There's no minimum width. Below Tailwind's `md` breakpoint (48rem) a step page shows either its panel or its detail view (the map, a dataset, the review), not both. `lib/stepDetail.ts` opens the detail as a shallow history entry, so the phone's back gesture closes it, and `layout.css` ("Narrow step pages") does the showing and hiding from `data-detail` on the layout's wrapper. Each detail view has a back button (`DetailBack`).

## The request being built

A request lives in Svelte stores in `src/lib/stores/` until it's submitted:

| Store | Holds |
|---|---|
| `selection` | The boundary selection: one set with optional feature ids, or several whole sets. `canCustomize` says whether step 2 can open |
| `customBoundary` | An uploaded boundary file (beta) |
| `cart` | The datasets in the request and their options |
| `datasetChoices` | Per dataset: a raster's options while they're incomplete, or the feature selection being edited ([Saving dataset options](#saving-dataset-options)) |
| `requestForm` | The request's name and email |
| `submittedRequest` | The request last submitted and what it contained, so Review shows it as submitted, with Submit disabled, until the boundaries or data change (GEO-204). Submitting keeps the other stores as they are |
| `features` | The caller's beta features, from `/api/config/` |
| `ui` | The current step and panel state |

### The request steps

The steps are components in `lib/components/steps/` (`SelectStep`, `CustomizeStep`, `ReviewStep`, `VisualizeStep`), shown one at a time by `routes/app/[[slug]]/+page.svelte`. Step 3, **Explore your data** (GEO-205), has three views, each a `Step` of its own: `explore`, the hub, with option cards (Get the data, Map it, Chart it, Share) above the overview of the request; `review`, the same overview beside the form to submit it; and `visualize`. `ReviewStep` is the first two (its `view` prop), `VisualizeStep` the third; `RequestPanel` opens its step 3 section for all three (`isExploreView` in `stores/ui.ts`), and each view has **Other options** back to the hub. `goToStep('visualize', { vizView: 'charts' })` opens Visualize on its charts. A step has no URL of its own. `lib/steps.ts` keeps the open step in shallow history state (`page.state.step`), so Back and Forward move between steps, and in `sessionStorage`, so a refresh, or a return from Account or a request, reopens the step the tab was on. Move between steps only with `goToStep()`, which also runs the step transition; `goToStep('search', { dataset })` opens Customize on one dataset (Review's **Edit options**). A narrow screen's detail view (`lib/stepDetail.ts`) is a shallow entry too, and keeps the step's state.

### Saving dataset options

There's no "Add to Request": options save to the cart as they change (`lib/components/steps/CustomizeStep.svelte`).

- **Rasters** have one cart entry per dataset, replaced on every change once it's complete: at least one measure, and a time period when the dataset has them. Incomplete options wait in `datasetChoices`.
- **Feature datasets** (`processing_class` `filter_and_agg`) can have several **selections**, each its own cart entry with its own name, which prefixes its columns. The one being edited is in `datasetChoices`, with `editingKey` set to its cart entry's kwargs (as JSON) while it's complete. A selection is complete with a measure chosen and at least one value in each field it splits by (`aggregate: false`); many feature datasets split by nothing. `saveFeatureChoices()` replaces the entry in place with `cart.replaceAt()`, which never merges it with another entry, adds it once it's complete, and takes it out (keeping its name in `datasetChoices.customName`) when it becomes incomplete or identical to another selection. `VersionCards` shows the selections, and **New selection** starts another.

A new selection, like a fresh raster, has nothing required chosen (the measure isn't preselected even when there's only one), so opening a dataset never adds it. The required cards with nothing chosen are outlined once anything in the dataset has been chosen (`MissingNote`, `MISSING_CARD`), and `OutputSummary` is the one-line status under "Select Dataset Options", with Reset at its end. A feature dataset's filters (`aggregate` true or unset) are behind **Custom filters**, open by default only when the selection narrows one.

A dataset with options started but not finished, so not in the request, is flagged in the list (`unsavedNames`): a raster with options waiting in `datasetChoices`, or a feature selection outside the cart with something chosen (`started`: a measure, a split value or a narrowed filter). Above the panel's footer, one line counts those other than the open dataset ("Options for 2 datasets not finished"); clicking it opens the first, and its tooltip names them all (GEO-168).

Review's **Edit options** saves a feature entry to `datasetChoices` with its `editingKey` before opening Customize, so that entry is the one being edited. Raster period labels are formatted for display by `lib/utils/periods.ts` ("199501" as "1995 January"); the stored labels are left as they are, since recipes and the request documentation use them.

### Tab state

`stores/tabState.ts` saves the selection, cart, choices, form and last submitted request to `sessionStorage` under `geoquery-working-request`, debounced and flushed on `pagehide`, and `+layout.svelte` restores it before any page reads the stores. So a refresh keeps the request, two tabs don't overwrite each other, and closing the tab discards it. Nothing is saved while a custom upload is in use.

`sessionStorage` is copied into a tab opened from another, so a link opened in a new tab starts with the opener's request.

### Recipes, templates and share links

`lib/recipe.ts` defines the **recipe**: a versioned `{v: 1, boundaries, datasets}` description of a request, without its name or email. `currentRecipe()` builds one from the stores, `parseRecipe()` checks one from storage or the network, and `applyRecipe()` loads one into the stores. Tab state is stored as a recipe too.

`lib/loadRecipe.ts` loads a recipe from elsewhere (a share link at `/app/[slug]`, which is also how a request's **Duplicate request** opens it). It replaces the current request, sets `recipeNotice` (shown by `RecipeNotice` in the request panel's footer, beside **Copy share link**: one line, amber if anything couldn't be loaded, with the details in its tooltip), and returns the step to open: Review if there are datasets, otherwise the map.

Featured examples (GEO-30) are share links, and open through `/app/[slug]`. The map page shows them while nothing is selected: as pins on the map (`ExamplePin`, drawn through `MapFrame`'s `pins` and `pin` props, which keep page content at a map position as it moves), and as an **Example requests** line in the panel. Which examples appear in each is configured separately. Both link to the share link rather than loading in place, because the map page writes its own selection back to the store. Thumbnails are in `static/examples/`. The **Map options** menu in the map's tool column hides the pins, the Example requests line and the Featured Boundaries line, each on its own. Each choice is kept in `localStorage` (`geoquery-hide-example-popouts`, `geoquery-hide-example-requests`, `geoquery-hide-featured-boundaries`).

`ShareLinkButton` posts the current recipe to `/api/analytics/shares/` and copies the link. Given a `current` key that changes with the request, it offers **Copy updated link** once the request changes after copying. Given a `url` (and a `label`) instead, it copies that address as it is: the request page's **Copy results link**. The backend side is in [APIs › Share links](apis.md#share-links-and-recipes).

## Talking to the backend

All API calls are in `src/lib/api.ts`, with their response types. `apiFetch` adds the CSRF header for writes. In development Vite proxies `/api` to the backend; in the cluster nginx does.

Authentication goes through django-allauth's headless API (`lib/allauth.ts`, `stores/auth.ts`).

## Site notices and maintenance

Both are switched on in `lib/config/status.ts`, which is built into the frontend image, so turning either on, off or changing its text means a commit and a frontend deploy.

- **`banner`** shows `StatusBanner` (`lib/components/layout/`), a slim bar above the header on every page, rendered by the root layout. Set `enabled`, a `type` (`info`, `warning` or `error`, coloured as in `design-system.md` §11) and the `message`. It shows on every page while enabled, with no way to close it. The docs site shows the same notice above its header: the docs workflow runs `.github/scripts/status_banner.py`, which reads `banner` from `status.ts` and writes it into every docs page. A change to `status.ts` rebuilds the docs straight away, while the app only changes on its next deploy, so for a short while the two can differ. To see the notice in a local docs preview, run that script before `zensical serve`.
- **`maintenance`** takes the web app offline: `hooks.server.ts` redirects every page to `/maintenance` (307), which shows the `heading`, the `message` and, if set, `estimatedReturn`. It only covers the SvelteKit app. `/api/…` and request downloads go to the backend directly, so the API, the MCP server and the workers keep running unless they're scaled down separately. To take all of `geoquery.org` offline instead, switch it to the Cloudflare maintenance page ([Maintenance page](deploying/kubernetes/maintenance.md)).

Nothing switches these on by itself. If the backend can't be reached, the app still loads: `initAuth()` treats the visitor as signed out, and only the pages that fetch something show an error. `/stats` is the one place that says so, showing **Offline** when `/api/stats/status/` fails.

## Maps and charts

- **Maps** are MapLibre GL with a Protomaps basemap (`lib/map/`). Boundaries are vector tiles from `/api/features/tiles/…`. MapLibre is browser-only, so it's created in `onMount`.
- **Charts** use Observable Plot (`lib/charts/`, `lib/components/charts/`), following `design-system.md`.
- **The MCP map app** in `frontend/mcp-map/` is a separate single-file build (`bun run build:mcp-map`) written into `backend/mcp_server/apps/static/` for the MCP server to serve.

## Beta features

Gate a feature on `$features` (from `stores/features.ts`), with its name added to `FeatureName` and to `BETA_FEATURES` in `backend/accounts/features.py`. The backend decides who has it. Releasing it means removing it from `BETA_FEATURES`; the frontend checks can go afterwards.
