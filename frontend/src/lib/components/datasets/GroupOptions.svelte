<script lang="ts">
	import { untrack } from 'svelte';
	import { get } from 'svelte/store';
	import { cart } from '#lib/stores/cart.js';
	import { datasetChoices } from '#lib/stores/datasetChoices.js';
	import { fetchDatasetGroup, type DatasetGroupDetail } from '#lib/api.js';
	import { entryColumns } from '#lib/utils/outputColumns.js';
	import { Button } from '#lib/components/ui/button/index.js';
	import { CircleAlert, CircleCheck, RotateCcw, TriangleAlert } from '@lucide/svelte';
	import DatasetMetadata from './DatasetMetadata.svelte';
	import RasterOptions from './RasterOptions.svelte';
	import DimensionCard from './DimensionCard.svelte';
	import {
		emptyGroupSelection,
		groupCartItems,
		groupColumns,
		groupComplete,
		groupItemsIn,
		groupKey,
		groupMissing,
		groupMissingText,
		groupStarted,
		selectionFromItems,
		selectionMatchesItems,
		valuesByDimension,
		varyingBy,
		type GroupSelection
	} from '#lib/utils/datasetGroups.js';

	// A dataset group's options on Customize (GEO-52). Every ticked
	// combination becomes an ordinary raster entry for that member, kept in
	// the cart as the ticks change, like a raster dataset's options. Only the
	// user's changes (apply) write to the cart; opening the group never does.
	interface Props {
		name: string;
		/**
		 * The members the dataset list shows (those covering the selection, or
		 * all for a custom boundary): the only ones offered, and the group's
		 * size, as the list and cart tags count it.
		 */
		memberNames: string[];
		citeOpen?: boolean;
		moreOpen?: boolean;
	}

	let { name, memberNames, citeOpen = $bindable(false), moreOpen = $bindable(false) }: Props = $props();

	let detail = $state<DatasetGroupDetail | null>(null);
	let loadError = $state<string | null>(null);
	let selection = $state<GroupSelection>({ extractTypes: [], resources: [], dimensions: {} });
	// The request holds a selection from this group that the ticks can't
	// reproduce (e.g. edited on Review), until the first change
	let partial = $state(false);

	$effect(() => {
		const wanted = name;
		detail = null;
		loadError = null;
		partial = false;
		const listed = new Set(untrack(() => memberNames));
		let cancelled = false;
		fetchDatasetGroup(wanted)
			.then((fetched) => {
				if (cancelled) return;
				const members = fetched.members.filter((m) => listed.has(m.name));
				// Only the values some listed member carries
				const order = Object.fromEntries(
					Object.entries(fetched.order).map(([k, vs]) => [k, vs.filter((v) => members.some((m) => m.dimensions[k] === v))])
				);
				const d = { ...fetched, members, order };
				const items = get(cart);
				const fromItems = selectionFromItems(d, items);
				selection =
					fromItems ??
					structuredClone(datasetChoices.get(groupKey(wanted))?.groupSelection) ??
					emptyGroupSelection(d.order);
				partial = !!fromItems && !selectionMatchesItems(d, fromItems, items);
				detail = d;
			})
			.catch((err) => {
				if (!cancelled) loadError = err.message;
			});
		return () => {
			cancelled = true;
		};
	});

	function apply(next: GroupSelection) {
		selection = next;
		partial = false;
		const d = detail;
		if (!d) return;
		const plain = $state.snapshot(next) as GroupSelection;
		const items = groupComplete(d, plain) ? groupCartItems(d, plain, get(cart)) : [];
		if (items.length > 0) {
			cart.setGroupItems(d.name, items);
			datasetChoices.clear(groupKey(d.name));
		} else {
			// Not complete (or nothing ticked has data): out of the request, but
			// keep what's been ticked
			cart.setGroupItems(d.name, []);
			if (groupStarted(plain)) datasetChoices.save(groupKey(d.name), { groupSelection: plain });
			else datasetChoices.clear(groupKey(d.name));
		}
	}

	const missing = $derived(detail ? groupMissing(detail, selection) : null);
	const missingText = $derived(missing ? groupMissingText(missing) : '');
	const started = $derived(groupStarted(selection));
	// Real entries: a member without any ticked period is skipped
	const itemCount = $derived(detail ? groupCartItems(detail, selection, []).length : 0);
	const columns = $derived(detail ? groupColumns(detail, selection) : 0);
	const inRequest = $derived(!!detail && groupComplete(detail, selection) && itemCount > 0);
	// While the request holds a partial selection, the status describes it
	const partialItems = $derived(partial && detail ? groupItemsIn(detail, $cart) : []);
	const partialCount = $derived(partialItems.length);
	const partialColumns = $derived(partialItems.reduce((n, i) => n + entryColumns(i), 0));

	// Units, when they differ by one dimension, are shown under its values
	const unitsDim = $derived(detail ? varyingBy(detail, 'variable_description') : null);
	const unitHints = $derived(
		detail && unitsDim ? valuesByDimension(detail, 'variable_description', unitsDim) : undefined
	);
</script>

{#if loadError}
	<div class="px-4 py-6">
		<p class="font-bold text-destructive">Failed to load this dataset group</p>
		<p class="mt-2 text-sm text-muted-foreground">{loadError}</p>
	</div>
{:else if !detail}
	<div class="flex h-full items-center justify-center">
		<p class="text-muted-foreground">Loading dataset details...</p>
	</div>
{:else}
	{@const d = detail}
	<div class="border-b bg-muted/30 px-4 py-3">
		<h2>{d.title ?? d.name}</h2>
		{#if d.description}
			<p class="mt-1 text-sm text-muted-foreground">{d.description}</p>
		{/if}
		<p class="mt-1 text-xs text-muted-foreground">
			{d.members.length} datasets, one for each combination of {Object.keys(d.order).join(' and ')}.
		</p>
		<DatasetMetadata dataset={d} bind:citeOpen bind:moreOpen />
	</div>

	<!-- Pinned while the options scroll, as a dataset's are -->
	<div class="sticky top-0 z-10 border-b bg-background pb-3">
		<h3 class="px-4 pt-4 text-base font-semibold">Select Dataset Options</h3>
		<section
			aria-label="Options status"
			class="mx-4 mt-3 flex flex-wrap items-center gap-x-3 gap-y-2 rounded-md border bg-muted/40 px-3 py-2.5 text-sm"
		>
			<p class="flex min-w-0 flex-1 items-center gap-2" role="status">
				{#if partialCount > 0}
					<CircleCheck class="size-5 shrink-0 text-success-text" aria-hidden="true" />
					<span class="min-w-0">
						In your request: {partialCount} dataset{partialCount === 1 ? '' : 's'},
						{partialColumns.toLocaleString()} column{partialColumns === 1 ? '' : 's'} per feature.
					</span>
				{:else if inRequest}
					<CircleCheck class="size-5 shrink-0 text-success-text" aria-hidden="true" />
					<span class="min-w-0">
						In your request: {itemCount} dataset{itemCount === 1 ? '' : 's'},
						{columns.toLocaleString()} column{columns === 1 ? '' : 's'} per feature.
					</span>
				{:else}
					<CircleAlert class="size-5 shrink-0 text-warning-text" aria-hidden="true" />
					<span class="min-w-0">Not in your request yet. Choose {missingText}.</span>
				{/if}
			</p>
			{#if started}
				<Button
					variant="outline"
					size="sm"
					onclick={() => apply(emptyGroupSelection(d.order))}
					title="Clear this group’s options and remove its datasets from your request. Other datasets are kept."
				>
					<RotateCcw />
					Reset this group
				</Button>
			{/if}
		</section>
	</div>

	{#if partialCount > 0}
		<div class="mx-4 mt-3 flex items-center gap-2 rounded-md bg-warning-bg px-3 py-2 text-sm text-foreground" role="note">
			<TriangleAlert class="size-4 shrink-0 text-warning-text" aria-hidden="true" />
			<span>
				Your request has a partial selection from this group ({partialCount} dataset{partialCount === 1 ? '' : 's'}).
				Changing any option here replaces it with every combination of the values ticked.
			</span>
		</div>
	{/if}

	<RasterOptions
		dataset={d}
		options={{ extractTypes: selection.extractTypes, resources: selection.resources }}
		onOptionsChange={(o) => apply({ ...selection, ...o })}
		missing={{ measure: started && !!missing?.measure, periods: started && !!missing?.periods }}
		columnCount={partial ? partialColumns : columns}
	>
		{#snippet splits()}
			{#each Object.entries(d.order) as [dim, values] (dim)}
				<DimensionCard
					name={dim}
					{values}
					hints={dim === unitsDim ? unitHints : undefined}
					selected={selection.dimensions[dim] ?? []}
					missing={started && !!missing?.dimensions.includes(dim)}
					onChange={(picked) => apply({ ...selection, dimensions: { ...selection.dimensions, [dim]: picked } })}
				/>
			{/each}
		{/snippet}
	</RasterOptions>
{/if}
