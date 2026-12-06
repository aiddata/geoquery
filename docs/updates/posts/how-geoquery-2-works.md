---
date: 2026-11-13 11:00:00
slug: how-geoquery-2-works
categories:
  - Development
description: "What runs GeoQuery 2.0: Kubernetes on William & Mary's own research cluster, open-source software throughout, and the changes that make it faster and more reliable than the platform it replaced."
---

# Under the hood of GeoQuery 2.0

GeoQuery has always run at William & Mary. With 2.0, it moved from a collection of scripts and scheduled jobs onto Kubernetes, still on the university's own hardware. Here's what changed, and why it matters if you rely on GeoQuery.

<!-- more -->

## Where we started

Earlier versions of GeoQuery ran on SciClone, William & Mary's high-performance computing cluster. Timed scripts checked for new requests and submitted batch jobs to the cluster's shared queue, and the request data lived in a MongoDB database on a separate server.

It worked for a decade and nearly 49,000 requests, but it showed its age. A job waited its turn in a queue shared with the rest of the university. A failed job often needed someone to notice and restart it. And setting up or changing the system meant careful work by hand.

## What runs GeoQuery now

GeoQuery 2.0 runs on [Kubernetes](https://kubernetes.io) on William & Mary's research computing cluster. Kubernetes runs each part of GeoQuery (the website, the API, the workers that compute results, the database) as a service it keeps healthy, and it restarts anything that stops.

- **Workers scale with demand.** When a large request arrives, Kubernetes starts more workers to process it, and stops them again when the queue is empty.
- **The database has standby copies.** Results are stored in [PostgreSQL](https://www.postgresql.org) with [PostGIS](https://postgis.net). It keeps standby copies, ready to take over if the main copy fails, and takes scheduled backups.
- **Interruptions don't lose work.** When a worker is stopped partway through, whether by an update or a hardware fault, its work goes back in the queue and another worker picks it up.
- **Every change is reviewed and recorded.** No part of GeoQuery is deployed by hand. A release is a recorded change to its configuration, which the cluster applies automatically, so each version can be traced and rolled back.
- **Problems raise alerts.** Monitoring tracks requests, workers and the database, and alerts the team when something looks wrong.

## Faster, too

GeoQuery 2.0 keeps one shared library of results: every value comes from one dataset, one time period, one area and one statistic, and is reused by every request that needs it. That library now holds about 2.9 billion results. Over the past month, half of all requests finished in under 10 seconds.

## Open all the way down

Everything GeoQuery runs on is open source, from Kubernetes and PostgreSQL to [Django](https://www.djangoproject.com) and [SvelteKit](https://svelte.dev). GeoQuery's own [code](https://github.com/aiddata/geoquery) is public too. There's no proprietary platform underneath, and no cloud bill that grows with use: if GeoQuery ever needs a new home, it can move to any cluster that runs Kubernetes.

[Where GeoQuery runs](../../about/where-it-runs.md) has more on the hardware and software, and the [usage and status page](https://geoquery.aiddata.wm.edu/stats) shows how the platform is doing right now.
