---
description: "Taking geoquery.org down for maintenance in Cloudflare by switching it from the app's DNS record to a Worker that serves a static maintenance page, and bringing it back."
---

# Maintenance page

`geoquery.org` is on Cloudflare, and Cloudflare decides what a visitor gets there:

- **Live:** a DNS `CNAME` record sends `geoquery.org` to `geoquery.aiddata.wm.edu`, the app on the cluster.
- **Down for maintenance:** a Cloudflare Worker answers every request to `geoquery.org` with a static maintenance page. Nothing reaches the cluster.

Switching between the two is done in the Cloudflare dashboard. No commit or deploy is needed.

!!! warning "Remove one before adding the other"
    The `CNAME` record and the Worker's routes and production domain can't exist for `geoquery.org` at the same time. Delete the `CNAME` before adding the Worker's entries, and delete all of the Worker's entries before adding the `CNAME` back. Between those two steps `geoquery.org` doesn't resolve, so do them one straight after the other.

## Taking the site down

1. In the Cloudflare dashboard, open the `geoquery.org` zone, go to **DNS → Records** and delete the `CNAME` record for `geoquery.org` (target `geoquery.aiddata.wm.edu`). Note its settings first, so you can add it back the same way.
2. Go to **Workers & Pages**, open the maintenance Worker, and in its **Domains & Routes** settings add:
    - a route for `geoquery.org`;
    - a route for `geoquery.org/*`;
    - a production domain for `geoquery.org`.
3. Open `https://geoquery.org` and a deeper path (for example `https://geoquery.org/stats`) in a private window. Both should show the maintenance page.

## Bringing the site back

1. In the maintenance Worker's **Domains & Routes**, delete both `geoquery.org` routes and the `geoquery.org` production domain.
2. In the zone's **DNS → Records**, add the `CNAME` record back: name `geoquery.org`, target `geoquery.aiddata.wm.edu`, with the settings it had before.
3. Open `https://geoquery.org` in a private window and check that the app loads, including signing in and a page that calls the API, such as `/stats`.

## Editing the maintenance page

The page is static HTML in the Worker's code. To change the message, for example to give an expected return time, edit the Worker in the dashboard (**Workers & Pages →** the maintenance Worker **→ Edit code**) and deploy it. You can do this before taking the site down, so the right message shows from the start.

## What it covers

Only `geoquery.org` is switched. `geoquery.aiddata.wm.edu` isn't part of this change and is reached directly, so anything on the cluster that's still running can still be reached there. To stop work on the cluster itself, such as workers or beat, scale it down separately ([Cluster operations](development.md)), with the team's agreement.

This is separate from the app's own maintenance mode, which redirects the web app's pages to `/maintenance` and needs a commit and a frontend deploy ([Site notices and maintenance](../../frontend.md#site-notices-and-maintenance)). Use the Cloudflare switch when the app or the cluster can't serve anything, such as during cluster work or a database migration that needs everything stopped. Use the app's mode when the app itself can stay up to show the notice.
