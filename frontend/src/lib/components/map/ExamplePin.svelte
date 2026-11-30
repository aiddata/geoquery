<script lang="ts">
	import type { ExamplePopout } from '#lib/api.js';
	import * as Popover from '#lib/components/ui/popover/index.js';
	import { Button } from '#lib/components/ui/button/index.js';
	import * as Collapsible from '#lib/components/ui/collapsible/index.js';
	import { ChevronDown, Sparkles } from '@lucide/svelte';

	/**
	 * A featured example on the landing map (GEO-30): a round thumbnail that
	 * names the example on hover, and opens a card about it on click, linking
	 * to /examples/<slug>, which loads its boundaries and datasets.
	 */
	interface Props {
		example: ExamplePopout;
		open?: boolean;
	}

	let { example, open = $bindable(false) }: Props = $props();

	let detailsOpen = $state(false);
	const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;
	let includes = $derived(
		[
			plural(example.boundaries.length, 'boundary set', 'boundary sets'),
			example.datasets.length > 0 ? plural(example.datasets.length, 'dataset', 'datasets') : null
		]
			.filter(Boolean)
			.join(', ')
	);
</script>

<Popover.Root bind:open>
	<Popover.Trigger
		class="group relative block size-12 cursor-pointer rounded-full border-[3px] border-primary bg-card shadow-lg ring-2 ring-card transition-transform hover:scale-110 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring motion-reduce:transition-none motion-reduce:hover:scale-100 data-[state=open]:scale-110 data-[state=open]:ring-primary/40"
		aria-label="Example request: {example.title}"
	>
		{#if example.image}
			<img src={example.image} alt="" class="size-full rounded-full object-cover" loading="lazy" />
		{:else}
			<span class="flex size-full items-center justify-center rounded-full bg-primary text-primary-foreground">
				<Sparkles class="size-5" aria-hidden="true" />
			</span>
		{/if}
		<!-- The name on hover or focus; the button's label already says it -->
		<span
			aria-hidden="true"
			class="pointer-events-none absolute left-1/2 top-full mt-1.5 -translate-x-1/2 whitespace-nowrap rounded-full border border-primary bg-card px-2 py-0.5 font-ui text-xs font-bold text-foreground opacity-0 shadow-md transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100 group-data-[state=open]:opacity-0"
		>
			{example.title}
		</span>
	</Popover.Trigger>
	<Popover.Content side="right" align="start" sideOffset={12} collisionPadding={16} class="w-72 overflow-hidden border-2 border-primary p-0 shadow-xl">
		{#if example.image}
			<img src={example.image} alt="" class="aspect-[5/2] w-full border-b border-primary/30 object-cover" />
		{/if}
		<div class="flex flex-col gap-2.5 p-3.5">
			<div class="flex flex-col gap-0.5">
				<p class="font-ui text-xs font-bold uppercase tracking-wide text-muted-foreground">Example request</p>
				<h3 class="text-base font-bold leading-snug text-balance">{example.title}</h3>
			</div>
			{#if example.summary}
				<p class="text-sm leading-snug">{example.summary}</p>
			{/if}
			<!-- What it includes, as counts until opened: dataset titles are long -->
			<Collapsible.Root bind:open={detailsOpen} class="rounded-md border text-xs">
				<Collapsible.Trigger
					class="flex w-full cursor-pointer items-center justify-between gap-2 rounded-md px-2.5 py-1.5 text-left font-ui hover:bg-muted focus-visible:outline-2 focus-visible:outline-ring"
				>
					<span class="font-bold">{includes}</span>
					<ChevronDown
						class="size-4 shrink-0 text-muted-foreground transition-transform motion-reduce:transition-none {detailsOpen ? 'rotate-180' : ''}"
						aria-hidden="true"
					/>
				</Collapsible.Trigger>
				<Collapsible.Content class="flex flex-col gap-2 border-t px-2.5 py-2 leading-snug">
					<div>
						<p class="font-bold">Boundaries</p>
						<ul class="text-muted-foreground">
							{#each example.boundaries as b (b)}<li>{b}</li>{/each}
						</ul>
					</div>
					{#if example.datasets.length > 0}
						<div>
							<p class="font-bold">Data</p>
							<ul class="flex flex-col gap-0.5 text-muted-foreground">
								{#each example.datasets as d (d)}<li>{d}</li>{/each}
							</ul>
						</div>
					{/if}
				</Collapsible.Content>
			</Collapsible.Root>
			<Button size="sm" class="w-full" href="/examples/{example.slug}">Start with this example</Button>
		</div>
	</Popover.Content>
</Popover.Root>
