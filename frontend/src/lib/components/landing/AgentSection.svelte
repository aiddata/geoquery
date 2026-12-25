<script lang="ts">
	import { BadgeCheck, Bot, Map, Table2 } from '@lucide/svelte';
	import { Badge } from '#lib/components/ui/badge/index.js';
	import CopyPromptButton from './CopyPromptButton.svelte';
	import AnswerMap from './AnswerMap.svelte';
	import ArrowLink from './ArrowLink.svelte';
	import Sources from './Sources.svelte';
	import { PERU_POPULATION } from './examples.js';

	// What GeoQuery's MCP server gives an AI assistant, beside an example
	// conversation in which one draws a map with it.
	const features = [
		{
			icon: Map,
			title: 'Embedded maps and charts',
			text: 'Interactive maps and charts of any processed selection, drawn right in the chat.'
		},
		{
			icon: BadgeCheck,
			title: 'Real numbers, with citations',
			text: 'Values come straight from GeoQuery, not hallucinated. Artifacts come with citations baked in.'
		},
		{
			icon: Table2,
			title: 'Access to structured data',
			text: 'Your coding assistant can pull statistics directly from GeoQuery and plug them into custom analysis logic.'
		}
	];
</script>

<section class="py-16 md:py-20" aria-labelledby="agent-heading">
	<div class="mx-auto grid max-w-6xl items-center gap-12 px-6 lg:grid-cols-[1fr_1fr]">
		<div>
			<Badge variant="secondary" class="mb-3">Coming soon!</Badge>
			<h2 id="agent-heading" class="text-h2">Your agent can access GeoQuery, too</h2>
			<p class="mt-4 max-w-[40rem] text-standfirst text-muted-foreground">
				GeoQuery's MCP server gives AI tools like Claude and ChatGPT direct access to its database and processing
				system, with citations attached to every answer.
			</p>
			<ul class="mt-8 space-y-5">
				{#each features as { icon: Icon, title, text } (title)}
					<li class="flex gap-4">
						<!-- One heading line tall, so the icon sits level with the heading -->
						<span class="flex h-[calc(var(--text-h4)*var(--text-h4--line-height))] shrink-0 items-center">
							<Icon class="size-6 text-primary" aria-hidden="true" />
						</span>
						<div>
							<h3 class="text-h4">{title}</h3>
							<p class="text-muted-foreground">{text}</p>
						</div>
					</li>
				{/each}
			</ul>
			<div class="mt-8 flex flex-wrap items-center gap-x-6 gap-y-3">
				<CopyPromptButton />
				<a
					href="/docs/using-geoquery/api/#ai-assistants"
					data-sveltekit-reload
					class="font-bold text-link underline-offset-4 hover:text-link-hover hover:underline">Documentation</a
				>
			</div>
		</div>

		<figure class="card-surface p-6" aria-label="Example conversation with an AI assistant using GeoQuery">
			<div class="flex justify-end">
				<p class="max-w-[85%] rounded-lg rounded-br-sm bg-primary px-4 py-2.5 text-sm text-primary-foreground">
					{PERU_POPULATION.prompt}
				</p>
			</div>
			<div class="mt-5 flex gap-3">
				<span class="flex size-8 shrink-0 items-center justify-center rounded-full bg-band" aria-hidden="true">
					<Bot class="size-4 text-muted-foreground" />
				</span>
				<div class="min-w-0 flex-1 space-y-3 text-sm">
					<p>
						<span class="rounded-full border px-2.5 py-0.5 font-ui text-xs font-bold text-muted-foreground"
							>GeoQuery · show_map</span
						>
					</p>
					<div class="overflow-hidden rounded-md border bg-band">
						<AnswerMap />
					</div>
					<div class="max-w-[95%] rounded-lg rounded-tl-sm bg-band px-4 py-3">
						<p>{PERU_POPULATION.answer}</p>
						<div class="mt-3 space-y-1.5 border-t pt-3 text-xs text-muted-foreground">
							<Sources data={PERU_POPULATION.data} doi={PERU_POPULATION.doi} license={PERU_POPULATION.license}>
								<ArrowLink href={PERU_POPULATION.href} small>Open this request</ArrowLink>
							</Sources>
						</div>
					</div>
				</div>
			</div>
		</figure>
	</div>
</section>
