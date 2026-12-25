---
title: Where GeoQuery runs
description: "GeoQuery runs on William & Mary's own research computing cluster, fully on premises, using open-source software. What that means for the people and organizations who rely on it."
---

# Where GeoQuery runs

GeoQuery runs on William & Mary's own computers. It doesn't rent space from a commercial cloud, so its future doesn't depend on a cloud provider's prices or a company's priorities.

## On the university's own hardware

The computing that processes each request, the database that stores the results, and the data itself all live on William & Mary's research computing cluster: an academic cluster, on premises, run by the university for research.

That has two consequences for the people who rely on GeoQuery:

- **No metered costs.** A commercial cloud bills for every hour of computing and every gigabyte stored, so a popular free tool gets more expensive to run the more it's used. GeoQuery's hardware is already in place, so more use means a longer queue at busy times, never a bigger bill.
- **Data stays where it's processed.** The datasets and the results computed from them are stored next to the computers that process them, under the university's care.

## Built on open-source software

GeoQuery is built entirely on open-source software, run the same way on any cluster:

- [Kubernetes](https://kubernetes.io), which runs and scales GeoQuery's services
- [PostgreSQL](https://www.postgresql.org) and [PostGIS](https://postgis.net), the database and its geospatial extension
- [Django](https://www.djangoproject.com) and [SvelteKit](https://svelte.dev), the server and the web app

There's no proprietary platform underneath, no license to renew and no vendor whose terms could change. If GeoQuery ever needed a new home, it could move to any cluster that runs Kubernetes.

## Open source itself

GeoQuery's own code is public on [GitHub](https://github.com/aiddata/geoquery), under the [BSD 3-Clause License](https://github.com/aiddata/geoquery/blob/main/LICENSE). Anyone can read how a result is computed, check it, reuse the code, or run their own copy. The approach is described in a peer-reviewed paper: [GeoQuery: Integrating HPC systems and public web-based geospatial data tools](https://doi.org/10.1016/j.cageo.2018.10.009) (*Computers & Geosciences*, 2019).

## What comes from elsewhere

A few supporting pieces come from outside services. None of them holds GeoQuery's data or does its computing, and each could be replaced:

- **GitHub** hosts the code and publishes these documentation pages.
- **Protomaps** provides the map's background, the roads, place names and coastlines under the boundaries.
- **GitHub** also provides sign-in for GeoQuery accounts. No account is needed to make a request: an email address is enough.

[Supporting GeoQuery](support.md) explains how this keeps GeoQuery free, and how to help.
