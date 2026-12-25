<script lang="ts">
	import { onMount } from 'svelte';
	import { fetchStats, type Stats } from '#lib/api.js';
	import { BookOpen, Database } from '@lucide/svelte';
	import ArrowLink from './ArrowLink.svelte';

	// "Building on a decade of research with GeoQuery" (GEO-208): the six
	// headline figures from the Usage and Status page (/stats), then two cards
	// linking to the datasets and to research using GeoQuery. The organizations
	// named on the research card are from the email domains on requests
	// (GeoQuery 1.0 and 2.0, read 2026-12-09), as the old carousel was. The figures
	// come from the same stats snapshot as /stats, so they keep themselves up
	// to date. A figure the snapshot doesn't have shows a dash.
	let stats = $state<Stats | null>(null);
	let failed = $state(false);

	onMount(async () => {
		try {
			stats = await fetchStats();
		} catch {
			failed = true;
		}
	});

	const fmt = (n: number | undefined | null) => (n == null ? '—' : n.toLocaleString('en-US'));

	// /stats counts GeoQuery 2.0's requests with 1.0's in a note; here, where
	// the point is the decade, they're one figure.
	const figures = $derived([
		{
			label: 'Requests completed',
			value: stats ? (stats.status_counts?.completed ?? 0) + (stats.legacy_request_count ?? 0) : null,
			note: 'GeoQuery 1.0 and 2.0'
		},
		{ label: 'Results extracted', value: stats?.extract_counts?.completed, note: 'one per feature, dataset and period' },
		{ label: 'Users', value: stats?.users, note: null },
		{ label: 'Organizations', value: stats?.organizations, note: null },
		{ label: 'Datasets available', value: stats?.datasets_available, note: null },
		{
			label: 'Boundary sets available',
			value: stats?.boundary_sets_available,
			note: stats?.boundary_features_available != null ? `${fmt(stats.boundary_features_available)} features` : null
		}
	]);
</script>

<section class="bg-band py-16 md:py-20" aria-labelledby="figures-heading">
	<div class="mx-auto max-w-6xl px-6">
		<h2 id="figures-heading" class="text-h2">Building on a decade of research with GeoQuery</h2>
		<p class="mt-4 max-w-[40rem] text-standfirst text-muted-foreground">
			AidData is committed to keeping GeoQuery available for free.
			<a
				href="https://www.aiddata.org/geoquery"
				target="_blank"
				rel="noopener noreferrer"
				class="font-bold whitespace-nowrap text-link underline underline-offset-4 hover:text-link-hover"
				>Partner with us<span class="sr-only">{' '}(opens in a new tab)</span></a
			>
			to support GeoQuery's development.
		</p>
		{#if !failed}
			<!-- Plain figures on the band, each under a gold rule: not cards, so
			     they read as numbers rather than as more things to click -->
			<dl class="mx-auto mt-10 grid max-w-3xl grid-cols-2 gap-x-8 gap-y-6 text-center sm:grid-cols-3" aria-busy={!stats}>
				{#each figures as { label, value, note } (label)}
					<div class="flex flex-col border-t-2 border-gold pt-3">
						<dt class="text-sm font-bold text-muted-foreground">{label}</dt>
						<dd class="order-first font-heading text-h2 font-bold tabular-nums">
							{#if stats}{fmt(value)}{:else}<span
									class="inline-block h-[1em] w-20 animate-pulse rounded bg-muted align-middle"
								></span><span class="sr-only">Loading</span>{/if}
						</dd>
						{#if note && stats}
							<dd class="mt-1 text-xs text-muted-foreground">{note}</dd>
						{/if}
					</div>
				{/each}
			</dl>
		{/if}
		<p class="mt-6 text-center">
			<ArrowLink href="/stats">See site status and usage statistics</ArrowLink>
		</p>

		<div class="mt-12 grid gap-6 md:grid-cols-2">
			<article class="card-surface flex flex-col p-6">
				<Database class="size-6 text-primary" aria-hidden="true" />
				<h3 class="mt-4 text-h4">Data from sources you trust</h3>
				<p class="mt-2 flex-1 text-muted-foreground">
					Datasets from NASA, WorldPop, ACLED, the Malaria Atlas Project and more, each with its own page on where the
					data comes from and how to cite it.
				</p>
				<ArrowLink href="/about/data/datasets/" docs class="mt-4 self-start">Browse the datasets</ArrowLink>
			</article>
			<article class="card-surface flex flex-col p-6">
				<BookOpen class="size-6 text-primary" aria-hidden="true" />
				<h3 class="mt-4 text-h4">Used in research that makes a difference</h3>
				<p class="mt-2 flex-1 text-muted-foreground">
					Used by people at the World Bank, the IMF, UNDP, the OECD and the Inter-American Development Bank, and
					cited in research on aid, conflict, climate, poverty and more.
				</p>
				<ArrowLink href="/about/research/" docs class="mt-4 self-start">See research and use cases</ArrowLink>
			</article>
		</div>
	</div>
</section>
