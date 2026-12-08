<script lang="ts">
	import { Button } from '#lib/components/ui/button/index.js';
	import { ArrowRight } from '@lucide/svelte';
	import CopyPromptButton from './CopyPromptButton.svelte';
	import ArrowLink from './ArrowLink.svelte';
	import Sources from './Sources.svelte';
	import { GHANA_LIGHTS, signedPct } from './examples.js';

	// The longest bar is three quarters of the row, leaving room for its label
	const longest = Math.max(...GHANA_LIGHTS.rows.map((r) => r.pct));
	const barWidth = (pct: number) => `${(pct / longest) * 75}%`;

	// The globe drawn faintly behind the hero: a circle, meridians as ellipses
	// and parallels every 20 units
	const parallels = [-80, -60, -40, -20, 0, 20, 40, 60, 80];
</script>

<section class="relative isolate overflow-hidden border-b-4 border-gold bg-hero-bg text-cream">
	<svg
		class="pointer-events-none absolute -top-24 -right-40 -z-10 h-[46rem] w-[46rem] text-sage-gray opacity-25 max-lg:opacity-15"
		viewBox="-110 -110 220 220"
		aria-hidden="true"
	>
		<g fill="none" stroke="currentColor" stroke-width="0.4">
			<circle r="100" />
			{#each [20, 40, 60, 80] as rx (rx)}<ellipse {rx} ry="100" />{/each}
			{#each parallels as y (y)}
				{@const x = Math.sqrt(100 * 100 - y * y)}
				<line x1={-x} x2={x} y1={y} y2={y} />
			{/each}
		</g>
	</svg>

	<div class="mx-auto grid max-w-6xl items-center gap-12 px-6 py-16 md:py-24 lg:grid-cols-[1.1fr_1fr]">
		<div>
			<!-- While GeoQuery 2.0 is in beta; the site-wide banner (lib/config/status.ts) says more -->
			<p class="mb-5 inline-flex items-center gap-2 font-ui text-xs font-bold tracking-wide text-gold uppercase">
				<span class="rounded-full border border-gold px-2.5 py-0.5">Beta</span>
				<span class="text-silver normal-case tracking-normal">GeoQuery 2.0 is new, and still changing</span>
			</p>
			<h1 class="text-[clamp(2.2rem,5vw,3.25rem)] leading-[1.08] tracking-[-0.015em]">
				Ask questions about the world. Get answers you can trust.
			</h1>
			<p class="mt-6 max-w-[40rem] text-standfirst text-silver">
				GeoQuery summarizes dozens of global datasets, from elevation to population, for every district, province
				and country.
			</p>
			<div class="mt-8 flex flex-wrap items-center gap-3">
				<Button href="/app" size="lg" class="bg-gold text-forest hover:bg-[#ffc83d]">
					Start querying <ArrowRight aria-hidden="true" />
				</Button>
				<CopyPromptButton onDark />
			</div>
		</div>

		<figure class="card-surface p-6" aria-labelledby="example-question">
			<h2 id="example-question" class="text-h4">{GHANA_LIGHTS.question}</h2>
			<table class="mt-1 w-full border-separate border-spacing-y-2 text-sm">
				<caption class="sr-only">Change in mean nighttime radiance, by region</caption>
				<thead class="sr-only">
					<tr><th scope="col">Region</th><th scope="col">Change</th></tr>
				</thead>
				<tbody>
					{#each GHANA_LIGHTS.rows as row (row.name)}
						<tr>
							<th scope="row" class="w-32 pr-3 text-left font-body font-normal">{row.name}</th>
							<td>
								<div class="flex items-center gap-2">
									<div class="h-4 rounded-r-sm bg-chart-1" style:width={barWidth(row.pct)}></div>
									<span class="font-ui text-xs font-bold">{signedPct(row.pct)}</span>
								</div>
							</td>
						</tr>
					{/each}
					<tr>
						<th scope="row" class="pr-3 text-left font-body font-normal">
							<span class="block pl-1 text-h3 leading-none text-muted-foreground" aria-hidden="true">⋮</span>
							<span class="sr-only">{GHANA_LIGHTS.more} more regions not shown</span>
						</th>
						<td></td>
					</tr>
				</tbody>
			</table>
			<figcaption class="mt-4 space-y-1.5 rounded-md bg-band p-3 text-xs text-muted-foreground">
				<Sources measure={GHANA_LIGHTS.measure} data={GHANA_LIGHTS.data}>
					<ArrowLink href={GHANA_LIGHTS.href} external small>Open this map in GeoQuery</ArrowLink>
				</Sources>
			</figcaption>
		</figure>
	</div>
</section>
