<script lang="ts">
	import { onMount } from 'svelte';
	import { fetchStats } from '#lib/api.js';
	import ArrowLink from './ArrowLink.svelte';

	// The catalog in one line. The count is the stats snapshot's
	// datasets_available, as in Figures; until it loads, or if it can't,
	// the heading says "Dozens". Every theme named is in the production
	// catalog (checked 2026-12-08).
	let count = $state<number | null>(null);
	onMount(async () => {
		try {
			count = (await fetchStats()).datasets_available ?? null;
		} catch {
			count = null;
		}
	});
</script>

<section class="bg-band py-16 md:py-20" aria-labelledby="datasets-heading">
	<div class="mx-auto max-w-6xl px-6">
		<h2 id="datasets-heading" class="text-h2">{count ? `${count} datasets` : 'Dozens of datasets'} and counting</h2>
		<p class="mt-4 max-w-[40rem] text-standfirst text-muted-foreground">
			GeoQuery provides a curated set of datasets, including population, landcover, precipitation, nighttime lights and
			distance to gemstone deposits.
		</p>
		<p class="mt-6">
			<ArrowLink href="/about/data/datasets/" docs>Browse the datasets</ArrowLink>
		</p>
	</div>
</section>
