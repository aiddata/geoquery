<script lang="ts">
	import { onMount } from 'svelte';
	import { fetchStats, type Stats } from '#lib/api.js';
	import ArrowLink from './ArrowLink.svelte';
	import Marquee from './Marquee.svelte';
	import { PROVIDERS, USERS } from './organizations.js';

	// "Building on a decade of research with GeoQuery" (GEO-208): the six
	// headline figures from the Usage and Status page (/stats), then two
	// carousels: the data providers, and the organizations using it. The figures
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
			<dl class="mt-10 grid gap-4 sm:grid-cols-2 lg:grid-cols-3" aria-busy={!stats}>
				{#each figures as { label, value, note } (label)}
					<div class="card-surface flex flex-col p-5">
						<dt class="text-sm font-bold text-muted-foreground">{label}</dt>
						<dd class="order-first font-heading text-h2 font-bold tabular-nums">
							{#if stats}{fmt(value)}{:else}<span
									class="inline-block h-[1em] w-24 animate-pulse rounded bg-muted align-middle"
								></span><span class="sr-only">Loading</span>{/if}
						</dd>
						{#if note && stats}
							<dd class="mt-1 text-xs text-muted-foreground">{note}</dd>
						{/if}
					</div>
				{/each}
			</dl>
		{/if}
		<p class="mt-6">
			<ArrowLink href="/stats">See site status and usage statistics</ArrowLink>
		</p>

		<h3 id="sources-heading" class="mt-4 text-right text-h2">Data from the source you trust.</h3>
		<div class="mt-3">
			<Marquee items={PROVIDERS} label="Data providers" />
		</div>
		<p class="mt-4 text-right">
			<ArrowLink href="/about/data/datasets/" docs>Browse the datasets</ArrowLink>
		</p>

		<h3 id="users-heading" class="mt-4 text-h2">Used by organizations making a difference.</h3>
		<div class="mt-3">
			<Marquee items={USERS} label="Organizations using GeoQuery" reverse />
		</div>
	</div>
</section>
