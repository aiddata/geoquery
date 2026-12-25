<script lang="ts">
	import { Button } from '#lib/components/ui/button/index.js';
	import { Check, ChevronDown, Copy, ExternalLink } from '@lucide/svelte';
	import type { DatasetDetail, DatasetGroupDetail, VaryingField } from '#lib/api.js';
	import { groupedList, groupVaries, valuesByDimension, varyingBy } from '#lib/utils/datasetGroups.js';
	import {
		formatAddedUpdated,
		formatResolution,
		formatSpatialCoverage,
		formatTimeCoverage,
		linkParts
	} from './datasetMetadata.js';

	interface Props {
		/** A dataset, or a dataset group's shared metadata (GEO-52) */
		dataset: DatasetDetail | DatasetGroupDetail;
		/** From the dataset list: the detail endpoint does not carry the extent. */
		bbox?: [number, number, number, number] | null;
		/** Kept by the page so a panel stays open while switching datasets. */
		citeOpen?: boolean;
		moreOpen?: boolean;
	}

	let {
		dataset,
		bbox = null,
		citeOpen = $bindable(false),
		moreOpen = $bindable(false)
	}: Props = $props();

	let copied = $state(false);
	let copiedTimer: ReturnType<typeof setTimeout> | undefined;

	async function copyCitation() {
		if (!dataset.citation) return;
		try {
			await navigator.clipboard.writeText(dataset.citation);
			copied = true;
			clearTimeout(copiedTimer);
			copiedTimer = setTimeout(() => (copied = false), 2000);
		} catch {
			// Clipboard can be refused (insecure context, permissions); the
			// citation is on screen to select by hand.
		}
	}

	// A dataset group whose members have their own units, resolution, notes or citation
	const group = $derived('members' in dataset ? dataset : null);

	/** A varying field per dimension value, or a fallback when no one dimension determines it */
	function perValue(field: VaryingField, separator: string, format?: (v: string | number) => string | null) {
		if (!group) return null;
		const dim = varyingBy(group, field);
		if (!dim) return 'Varies by dataset';
		return groupedList(valuesByDimension(group, field, dim, format), separator) || null;
	}

	let unitsText = $derived.by(() => {
		if (!group || !groupVaries(group, 'variable_description')) return dataset.variable_description;
		const dim = varyingBy(group, 'variable_description');
		return dim ? `vary by ${dim}` : "vary by dataset; see your download's documentation";
	});
	let resolutionText = $derived(
		group && groupVaries(group, 'resolution')
			? perValue('resolution', '; ', (v) => formatResolution(Number(v)))
			: formatResolution(dataset.resolution)
	);
	let notesText = $derived(
		group && groupVaries(group, 'details') ? perValue('details', '\n') : dataset.details?.trim() || null
	);
	let citationsVary = $derived(!!group && groupVaries(group, 'citation'));

	// The name when there is one; otherwise the link's host, so a source with
	// only a URL still reads as a source.
	let sourceLabel = $derived.by(() => {
		const name = dataset.source_name?.trim();
		if (name) return name;
		if (dataset.source_url) {
			try {
				return new URL(dataset.source_url).hostname.replace(/^www\./, '');
			} catch {
				return dataset.source_url;
			}
		}
		return group && groupVaries(group, 'source_url') ? 'varies by dataset' : 'not recorded';
	});

	// Rows with no value are left out rather than shown as blanks.
	let rows = $derived(
		[
			['Resolution', resolutionText],
			['Time coverage', formatTimeCoverage(dataset)],
			['Spatial coverage', formatSpatialCoverage(dataset.is_global, bbox)],
			['Processing notes', notesText],
			['Version', dataset.version],
			['Type', dataset.processing_class === 'filter_and_agg' ? 'Feature' : 'Raster'],
			['Added / updated', formatAddedUpdated(dataset.date_added, dataset.date_updated)]
		].filter((r): r is [string, string] => !!r[1])
	);
</script>

<div class="mt-2 space-y-2 text-sm">
	<!-- Always visible: short, and needed to read the results. -->
	<p class="flex flex-wrap items-center gap-x-2 gap-y-1 text-muted-foreground">
		<span>
			Source:
			{#if dataset.source_url}
				<a
					href={dataset.source_url}
					target="_blank"
					rel="noopener noreferrer"
					class="inline-flex items-center gap-1 text-link underline hover:text-link-hover"
				>
					{sourceLabel}<ExternalLink class="h-3 w-3" />
				</a>
			{:else}
				{sourceLabel}
			{/if}
		</span>
		{#if unitsText}
			<span aria-hidden="true">·</span>
			<span>Units: {unitsText}</span>
		{/if}
	</p>

	<div class="flex flex-wrap gap-2">
		{#if dataset.citation}
			<Button
				variant="outline"
				size="xs"
				aria-expanded={citeOpen}
				aria-controls="dataset-citation"
				onclick={() => (citeOpen = !citeOpen)}
			>
				How to cite
				<ChevronDown class="h-3.5 w-3.5 transition-transform {citeOpen ? 'rotate-180' : ''}" />
			</Button>
		{/if}
		<Button
			variant="outline"
			size="xs"
			aria-expanded={moreOpen}
			aria-controls="dataset-more-metadata"
			onclick={() => (moreOpen = !moreOpen)}
		>
			More metadata
			<ChevronDown class="h-3.5 w-3.5 transition-transform {moreOpen ? 'rotate-180' : ''}" />
		</Button>
	</div>

	{#if citeOpen && dataset.citation}
		<div id="dataset-citation" class="rounded-md border bg-card p-3">
			<div class="flex items-start gap-3">
				<p class="flex-1 leading-snug">
					{#each linkParts(dataset.citation) as part, i (i)}
						{#if part.href}
							<a
								href={part.href}
								target="_blank"
								rel="noopener noreferrer"
								class="break-all text-link underline hover:text-link-hover">{part.text}</a
							>
						{:else}{part.text}{/if}
					{/each}
				</p>
				<Button variant="ghost" size="xs" onclick={copyCitation} aria-live="polite">
					{#if copied}
						<Check class="h-3.5 w-3.5" /> Copied
					{:else}
						<Copy class="h-3.5 w-3.5" /> Copy
					{/if}
				</Button>
			</div>
			{#if citationsVary}
				<p class="mt-2 text-xs text-muted-foreground">
					Each dataset in this group has its own citation. Cite the specific datasets you use;
					each one's exact citation is in your download's documentation.
				</p>
			{/if}
			<p class="mt-2 text-xs text-muted-foreground">
				Cite GeoQuery as well; both citations are in the documentation that comes with your
				request.
			</p>
		</div>
	{/if}

	{#if moreOpen}
		<dl
			id="dataset-more-metadata"
			class="grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1.5 rounded-md border bg-card p-3"
		>
			{#each rows as [label, value] (label)}
				<dt class="text-muted-foreground">{label}</dt>
				<dd class={label === 'Processing notes' && group ? 'whitespace-pre-line' : undefined}>
					{#each linkParts(value) as part, i (i)}
						{#if part.href}
							<a
								href={part.href}
								target="_blank"
								rel="noopener noreferrer"
								class="break-all text-link underline hover:text-link-hover">{part.text}</a
							>
						{:else}{part.text}{/if}
					{/each}
				</dd>
			{/each}
		</dl>
	{/if}
</div>
