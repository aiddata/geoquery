<script lang="ts">
	import { onMount } from 'svelte';
	import { fetchStats, type Stats } from '#lib/api.js';
	import ArrowLink from './ArrowLink.svelte';

	// GeoQuery in numbers, from the same snapshot as the Status page (/stats),
	// so they keep themselves up to date. Completed requests count those from
	// earlier versions too. A figure the snapshot doesn't have shows a dash.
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

	const figures = $derived([
		{
			label: 'Completed requests',
			value: stats ? (stats.status_counts?.completed ?? 0) + (stats.legacy_request_count ?? 0) : null
		},
		{ label: 'Organizations served', value: stats?.organizations },
		{ label: 'Boundaries available', value: stats?.boundary_features_available },
		{ label: 'Datasets', value: stats?.datasets_available }
	]);
</script>

<section class="bg-band py-16" aria-labelledby="figures-heading">
	<div class="mx-auto max-w-6xl px-6">
		<h2 id="figures-heading" class="text-h2">10 years of GeoQuery</h2>
		<p class="mt-4 max-w-[40rem] text-standfirst text-muted-foreground">
			AidData is committed to keeping GeoQuery available for free.
			<a
				href="https://www.aiddata.org/geoquery"
				target="_blank"
				rel="noopener noreferrer"
				class="font-bold whitespace-nowrap text-link underline underline-offset-4 hover:text-link-hover"
				>Partner with us<span class="sr-only"> (opens in a new tab)</span></a
			>
			to support GeoQuery's development.
		</p>
		{#if !failed}
			<dl class="mt-10 grid grid-cols-2 gap-6 lg:grid-cols-4" aria-busy={!stats}>
				{#each figures as { label, value } (label)}
					<div class="card-surface flex flex-col p-5">
						<dt class="text-sm text-muted-foreground">{label}</dt>
						<dd class="order-first font-heading text-h2 font-bold tabular-nums">
							{#if stats}{fmt(value)}{:else}<span
									class="inline-block h-[1em] w-24 animate-pulse rounded bg-muted align-middle"
								></span><span class="sr-only">Loading</span>{/if}
						</dd>
					</div>
				{/each}
			</dl>
		{/if}
		<p class="mt-6">
			<ArrowLink href="/stats">See site status and usage statistics</ArrowLink>
		</p>
	</div>
</section>
