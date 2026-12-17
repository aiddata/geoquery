<script lang="ts">
	import { Input } from '#lib/components/ui/input/index.js';
	import ClearSearchButton from '#lib/components/ClearSearchButton.svelte';
	import * as Select from '#lib/components/ui/select/index.js';
	import * as Card from '#lib/components/ui/card/index.js';
	import { ScrollArea } from '#lib/components/ui/scroll-area/index.js';
	import { Button } from '#lib/components/ui/button/index.js';
	import { Badge } from '#lib/components/ui/badge/index.js';
	import * as Tooltip from '#lib/components/ui/tooltip/index.js';
	import { Search, ArrowDownWideNarrow, ArrowUpNarrowWide, CircleAlert } from '@lucide/svelte';
	import type { DatasetSummary, DatasetCategory } from '#lib/api.js';
	import CoverageChip from './CoverageChip.svelte';
	import CoveragePie from './CoveragePie.svelte';
	import {
		buildEntries,
		entryCoverage,
		entryDatasets,
		entryDateUpdated,
		entryInCategory,
		entryKey,
		entryMatchesSearch,
		entryTitle,
		datasetCount,
		groupKey,
		type DatasetEntry,
		type GroupEntry
	} from '#lib/utils/datasetGroups.js';

	interface Props {
		datasets: DatasetSummary[];
		categories: DatasetCategory[];
		selectedDataset: DatasetSummary | null;
		onSelect: (dataset: DatasetSummary) => void;
		outOfRangeNames?: Set<string>;
		/** Feature datasets with a selection started but not complete (not in the request); marked with an exclamation. */
		unsavedNames?: Set<string>;
		/** Columns each dataset adds to the output, across its entries in the request */
		columnCounts?: Map<string, number>;
		/**
		 * The selected boundary sets, when there are several: datasets covering
		 * only some of them get a coverage chip, and the list can sort by it.
		 */
		boundarySets?: { id: number; title: string }[];
		/** The open dataset group, if any (GEO-52) */
		selectedGroupName?: string | null;
		onSelectGroup?: (entry: GroupEntry) => void;
	}

	let {
		datasets,
		categories,
		selectedDataset,
		onSelect,
		outOfRangeNames = new Set(),
		unsavedNames = new Set(),
		columnCounts = new Map(),
		boundarySets = [],
		selectedGroupName = null,
		onSelectGroup = () => {}
	}: Props = $props();

	let searchText = $state('');
	let searchInput = $state<HTMLInputElement | null>(null);
	let selectedCategory = $state('all');
	type SortField = 'title' | 'coverage' | 'date_updated';
	const SORT_LABELS: Record<SortField, string> = { title: 'Name', coverage: 'Coverage', date_updated: 'Date updated' };
	// Each field's natural order: A to Z, most coverage first, newest first
	const NATURAL_ASC: Record<SortField, boolean> = { title: true, coverage: false, date_updated: false };
	const DIRECTION: Record<SortField, [asc: string, desc: string]> = {
		title: ['A to Z', 'Z to A'],
		coverage: ['least coverage first', 'most coverage first'],
		date_updated: ['oldest first', 'newest first']
	};
	let sortField = $state<SortField>('title');
	let sortAsc = $state(true);

	const entries = $derived(buildEntries(datasets));

	/** How many of the selected boundary sets an entry covers (all, when not reported). */
	function coveredCount(e: DatasetEntry): number {
		return entryCoverage(e)?.length ?? boundarySets.length;
	}
	const isPartial = (e: DatasetEntry) => {
		const covered = entryCoverage(e);
		return boundarySets.length > 1 && !!covered && covered.length < boundarySets.length;
	};
	// Coverage sorting only does something when some entry is partial
	const anyPartial = $derived(entries.some(isPartial));
	const entryColumns = (e: DatasetEntry) =>
		entryDatasets(e).reduce((n, d) => n + (columnCounts.get(d.name) ?? 0), 0);
	const entryUnsaved = (e: DatasetEntry) =>
		e.kind === 'dataset'
			? unsavedNames.has(e.dataset.name)
			: unsavedNames.has(groupKey(e.group.name)) || e.members.some((m) => unsavedNames.has(m.name));
	const isSelected = (e: DatasetEntry) =>
		e.kind === 'dataset' ? selectedDataset?.name === e.dataset.name : selectedGroupName === e.group.name;
	const sortFields = $derived<SortField[]>(anyPartial ? ['title', 'coverage', 'date_updated'] : ['title', 'date_updated']);
	const activeSort = $derived<SortField>(sortFields.includes(sortField) ? sortField : 'title');
	const activeAsc = $derived(activeSort === sortField ? sortAsc : NATURAL_ASC.title);
	const directionLabel = $derived(DIRECTION[activeSort][activeAsc ? 0 : 1]);

	function setSort(field: SortField) {
		sortField = field;
		sortAsc = NATURAL_ASC[field];
	}

	let filteredEntries = $derived.by(() => {
		let result = entries;

		// Filter by category: any of the category's tags (settings.DATASET_CATEGORIES);
		// a group matches when any member does
		if (selectedCategory !== 'all') {
			const wanted = new Set(categories.find((c) => c.tag === selectedCategory)?.tags ?? []);
			result = result.filter((e) => entryInCategory(e, wanted));
		}

		// Filter by search text: a title or tag, or the name of a category it's in
		// (GEO-154); a group matches on its title or any member's
		if (searchText.trim()) {
			const q = searchText.trim().toLowerCase();
			const categoryTags = new Set(
				categories.filter((c) => c.display.toLowerCase().includes(q)).flatMap((c) => c.tags)
			);
			result = result.filter((e) => entryMatchesSearch(e, q, categoryTags));
		}

		// Sort; ties in coverage or date fall back to name, A to Z
		const byName = (a: DatasetEntry, b: DatasetEntry) => entryTitle(a).localeCompare(entryTitle(b));
		result = [...result].sort((a, b) => {
			let cmp: number;
			if (activeSort === 'date_updated') {
				cmp = entryDateUpdated(a).localeCompare(entryDateUpdated(b));
			} else if (activeSort === 'coverage') {
				cmp = coveredCount(a) - coveredCount(b);
			} else {
				return activeAsc ? byName(a, b) : byName(b, a);
			}
			return (activeAsc ? cmp : -cmp) || byName(a, b);
		});

		return result;
	});

</script>

<div class="flex h-full flex-col">
	<!-- Search (which also matches category names), category and sort, kept
	     compact to leave room for the list -->
	<div class="space-y-2 border-b px-4 pb-3 pt-1">
		<div class="flex gap-2">
		<div class="relative min-w-0 flex-1">
			<Search class="absolute left-2.5 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground" />
			<Input
				bind:ref={searchInput}
				bind:value={searchText}
				placeholder="Search datasets or categories…"
				aria-label="Search datasets or categories"
				class="h-8 pl-8 pr-8 text-sm"
			/>
			<ClearSearchButton
				value={searchText}
				onClear={() => {
					searchText = '';
					searchInput?.focus();
				}}
			/>
		</div>
		<Select.Root type="single" bind:value={selectedCategory}>
			<Select.Trigger
				class="h-8 max-w-36 shrink-0 gap-1 px-2.5 text-xs {selectedCategory === 'all' ? 'text-muted-foreground' : ''}"
				aria-label="Dataset category"
			>
				<span class="truncate">
					{selectedCategory === 'all'
						? 'All categories'
						: categories.find((c) => c.tag === selectedCategory)?.display ?? selectedCategory}
				</span>
			</Select.Trigger>
			<Select.Content align="end">
				<Select.Item value="all" label="All categories" />
				{#each categories as cat}
					<Select.Item value={cat.tag} label={cat.display} />
				{/each}
			</Select.Content>
		</Select.Root>
		</div>

		<!-- Sort: a field, and a button that reverses its order -->
		<div class="flex items-center gap-1 text-xs">
			<span class="mr-1 text-muted-foreground">Sort by</span>
			<Select.Root type="single" value={activeSort} onValueChange={(v) => setSort(v as SortField)}>
				<Select.Trigger size="sm" class="h-7 gap-1 px-2 text-xs" aria-label="Sort datasets by">
					{SORT_LABELS[activeSort]}
				</Select.Trigger>
				<Select.Content>
					{#each sortFields as field (field)}
						<Select.Item value={field} label={SORT_LABELS[field]} class="text-xs" />
					{/each}
				</Select.Content>
			</Select.Root>
			<Tooltip.Root>
				<Tooltip.Trigger>
					{#snippet child({ props })}
						<Button
							{...props}
							variant="ghost"
							size="icon-sm"
							class="size-7 text-muted-foreground"
							aria-label="Sorted {directionLabel}. Reverse the order"
							onclick={() => {
								sortField = activeSort;
								sortAsc = !activeAsc;
							}}
						>
							{#if activeAsc}<ArrowUpNarrowWide class="size-3.5" />{:else}<ArrowDownWideNarrow class="size-3.5" />{/if}
						</Button>
					{/snippet}
				</Tooltip.Trigger>
				<Tooltip.Content>Sorted {directionLabel}</Tooltip.Content>
			</Tooltip.Root>
			<span class="ml-auto tabular-nums text-muted-foreground" aria-live="polite">
				{datasetCount(filteredEntries)} of {datasetCount(entries)} datasets
			</span>
		</div>
		{#if anyPartial}
			<p class="flex items-center gap-1.5 text-xs text-muted-foreground">
				<CoveragePie fraction={0.5} class="size-3 shrink-0" />
				Covers only some of your selected boundary sets
			</p>
		{/if}
	</div>

	<!-- Dataset list -->
	<ScrollArea class="min-h-0 flex-1">
		<div class="space-y-1 p-2">
			{#if filteredEntries.length === 0}
				<p class="px-4 py-8 text-center text-sm text-muted-foreground">No datasets found.</p>
			{:else}
				{#each filteredEntries as entry (entryKey(entry))}
					{@const partial = isPartial(entry)}
					{@const cols = entryColumns(entry)}
					{@const outOfRange = entryDatasets(entry).every((d) => outOfRangeNames.has(d.name))}
					<!-- The whole row selects; the selected dataset's metadata is in
					     the centre panel. The coverage chip sits over the row's top
					     right, outside the button, so it can have its own tooltip. -->
					<div class="relative">
					<button
						type="button"
						class="block w-full cursor-pointer rounded-md px-3 py-2.5 text-left transition-colors
							{isSelected(entry) ? 'bg-primary/10 text-primary' : 'hover:bg-muted'}"
						aria-pressed={isSelected(entry)}
						onclick={() => (entry.kind === 'dataset' ? onSelect(entry.dataset) : onSelectGroup(entry))}
					>
						<p class="flex items-start gap-2 text-sm font-bold leading-snug {partial ? 'pr-6' : ''}">
							<span class="min-w-0 flex-1">{entryTitle(entry)}</span>
							{#if entryUnsaved(entry)}
								<CircleAlert class="mt-0.5 size-4 shrink-0 text-warning-text" aria-hidden="true" />
								<span class="sr-only">(a selection not complete yet)</span>
							{/if}
							{#if partial}
								<span class="sr-only">(covers {coveredCount(entry)} of {boundarySets.length} selected boundary sets)</span>
							{/if}
						</p>
						<!-- A group says how many datasets it holds; any entry shows an
						     out-of-range flag or what it adds to the output -->
						{#if entry.kind === 'group' || outOfRange || cols}
						<div class="mt-px flex items-center gap-1.5">
							{#if entry.kind === 'group'}
								<span class="text-xs text-muted-foreground">{entry.members.length} dataset{entry.members.length === 1 ? '' : 's'}</span>
							{/if}
							{#if outOfRange}
								<Badge variant="warning">out of range</Badge>
							{/if}
							{#if cols}
								<span class="ml-auto text-xs tabular-nums text-muted-foreground">
									{cols.toLocaleString()} column{cols === 1 ? '' : 's'}<span class="sr-only">{' '}in your request</span>
								</span>
							{/if}
						</div>
						{/if}
					</button>
					{#if partial}
						<div class="absolute right-2 top-2">
							<CoverageChip sets={boundarySets} covered={entryCoverage(entry) ?? []} />
						</div>
					{/if}
					</div>
				{/each}
			{/if}
		</div>
	</ScrollArea>
</div>
