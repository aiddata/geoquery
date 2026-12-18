---
date: 2026-12-15 10:00:00
slug: how-geoquery-2-works
categories:
  - Development
description: "What runs GeoQuery 2.0: Kubernetes on William & Mary's own research cluster, open-source software throughout, and the changes that make it faster and more reliable than the platform it replaced."
---

# Under the hood of GeoQuery 2.0

GeoQuery has always run on-premises within William & Mary's High Performance Computing cluster. With 2.0, it moved from a collection of scripts and scheduled jobs running on a traditional research HPC stack, onto a new purpose built Kubernetes cluster, still on the university's own hardware. In this post we will take a brief look at what has changed, and why it matters if you rely on GeoQuery.

<!-- more -->

## Where we started

Earlier versions of GeoQuery were built around traditional academic and research systems for HPC clusters, involving queues designed for batch processing of large research computations shared across the university, with allocated time slots. Timed scripts would periodically check for new requests and submitted batch jobs to the cluster's shared queue, and the request data lived in a database on a separate server.

That design worked for a decade and nearly 50,000 requests, but it has been showing its age. A job waited its turn in a queue shared with other research projects. The occassional failed job often might require some manual intervention to get things back on track. And setting up or changing the system meant careful work by hand. This only got worse as 7 of the original 10 nodes in the cluster have now gone offline due to various hardware issues over the years.

## What runs GeoQuery now

Over the past decade we have learned a lot. About our users and what they need, as well as data engineering, system design, and much more. GeoQuery 2.0 is built on that knowledge, and on a new cluster and stack of open-source software that makes it faster, more reliable, and easier to scale, extend, and maintain.

The design of GeoQuery 2.0 is primarily based around [Kubernetes](https://kubernetes.io) - a container orchestration platform that manages the deployment and scaling of containerized applications which handle everything from the web interface, database, and processing. Kubernetes runs each of these parts of GeoQuery as a service it keeps healthy, and that it can restart if anything stops, or scale if demand increases. It also makes it easier to deploy new versions of GeoQuery, and to roll back if something goes wrong.

- **Workers scale with demand.** When a large request arrives, Kubernetes starts more workers to process it, and stops them again when the queue is empty.
- **The database has standby copies.** Results are stored in [PostgreSQL](https://www.postgresql.org) with [PostGIS](https://postgis.net). It keeps standby copies, ready to take over if the main copy fails, and takes scheduled backups.
- **Interruptions don't lose work.** When a worker is stopped partway through, whether by an update or a hardware fault, its work goes back in the queue and another worker picks it up.
- **Every change is reviewed and recorded.** No part of GeoQuery is deployed by hand. A release is a recorded change to its configuration, which the cluster applies automatically, so each version can be traced and rolled back.
- **Problems raise alerts.** Monitoring tracks requests, workers and the database, and alerts the team when something looks wrong.
- **Updates are easier and quicker.** The team can resond to bugs, feature requests, dataset updates, and other changes more quickly, because the system is easier to update and maintain.

## Faster, too

GeoQuery 2.0 keeps one shared library of results: every value comes from one dataset, one time period, one area and one statistic, and is reused by every request that needs it. That library now holds over 3 billion results and is growing. Over the past month, half of all requests finished in under 10 seconds.

## Open all the way down

Everything GeoQuery runs on is open source, from Kubernetes and PostgreSQL to [Django](https://www.djangoproject.com) and [SvelteKit](https://svelte.dev). GeoQuery's own [code](https://github.com/aiddata/geoquery) is public too. There's no proprietary platform underneath, and no cloud bill that grows with use: if GeoQuery ever needs a new home, it can move to any cluster that runs Kubernetes.

To learn more about the software and hardware that runs GeoQuery, see [Where GeoQuery runs](../../about/where-it-runs.md). And check out the [usage and status page](https://geoquery.aiddata.wm.edu/stats) to see how the platform is doing right now.
