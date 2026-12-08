<script lang="ts">
	import { CodeXml, Link2 } from '@lucide/svelte';
	import ArrowLink from './ArrowLink.svelte';
</script>

{#snippet step(n: number, title: string)}
	<div class="flex items-center gap-3">
		<span
			class="flex size-10 shrink-0 items-center justify-center rounded-full bg-primary font-ui text-sm font-bold text-primary-foreground"
			aria-hidden="true">{n}</span
		>
		<h3 class="text-h3">{title}</h3>
	</div>
{/snippet}

<section class="mx-auto max-w-6xl px-6 py-16 md:py-20" aria-labelledby="how-heading">
	<h2 id="how-heading" class="max-w-2xl text-h2">From a question to an answer in three steps…</h2>
	<ol class="mt-10 grid gap-8 md:grid-cols-3">
		<li>
			{@render step(1, 'Select boundary')}
			<p class="mt-2 max-w-[65ch] text-muted-foreground">
				Pick out the countries, provinces and districts you care about, with boundaries provided by
				<a
					href="https://www.geoboundaries.org/"
					target="_blank"
					rel="noopener noreferrer"
					class="font-bold text-link underline underline-offset-4 hover:text-link-hover"
					>geoBoundaries<span class="sr-only">{' '}(opens in a new tab)</span></a
				>, or upload your own.
			</p>
		</li>
		<li>
			{@render step(2, 'Customize datasets')}
			<p class="mt-2 max-w-[65ch] text-muted-foreground">
				Choose from dozens of datasets, such as population, rainfall and conflict events, and pick the years you need.
			</p>
		</li>
		<li>
			{@render step(3, 'Explore results')}
			<p class="mt-2 max-w-[65ch] text-muted-foreground">
				Explore the results on a map right away, or save your request as a reproducible download you can share and
				cite.
			</p>
		</li>
	</ol>

	<div class="mt-20" role="group" aria-labelledby="reproduce-heading">
		<h2 id="reproduce-heading" class="text-center text-h2">…with results you can reproduce.</h2>
		<div class="mt-10 grid gap-6 md:grid-cols-2">
			<article class="card-surface flex flex-col p-6">
				<Link2 class="size-6 text-primary" aria-hidden="true" />
				<h3 class="mt-4 text-h4">A permanent link for every request</h3>
				<p class="mt-2 flex-1 text-muted-foreground">
					Every request gets a permanent link. Remix requests, link to them in publications, or open them in a code
					notebook.
				</p>
				<ArrowLink href="/docs/using-geoquery/results/" docs class="mt-4 self-start">
					See what's in a download
				</ArrowLink>
			</article>
			<article class="card-surface flex flex-col p-6">
				<CodeXml class="size-6 text-primary" aria-hidden="true" />
				<h3 class="mt-4 text-h4">Open-source code</h3>
				<p class="mt-2 flex-1 text-muted-foreground">
					Our entire stack is free and open source software. We offer full transparency into how we import source data
					and calculate zonal statistics.
				</p>
				<ArrowLink href="https://github.com/aiddata/geoquery" external class="mt-4 self-start">
					View the source on GitHub
				</ArrowLink>
			</article>
		</div>
	</div>
</section>
