<script lang="ts">
	import { Button } from '#lib/components/ui/button/index.js';
	import ClearSearchButton from '#lib/components/ClearSearchButton.svelte';
	import { Input } from '#lib/components/ui/input/index.js';
	import * as Tooltip from '#lib/components/ui/tooltip/index.js';
	import { ChevronRight, Search } from '@lucide/svelte';
	import type { Snippet } from 'svelte';
	import { searchBoundaries, type BoundaryPreset, type BoundaryResult, type BoundarySearchResult } from '#lib/api.js';
	import { colorForIndex, lineWidthForLevel } from '#lib/utils/boundaryStyle.js';
	import SelectionLegend, { type LegendItem } from './SelectionLegend.svelte';
	import RequestLimitNotice from '#lib/components/layout/RequestLimitNotice.svelte';

	interface Props {
		featuredBoundaries?: BoundaryResult[];
		proceedLabel?: string;
		proceedTooltip?: string;
		proceedDisabled?: boolean;
		selectedBoundaries?: BoundaryResult[]; // External selection state (optional)
		onSelect?: (boundaries: BoundaryResult[]) => void;
		onProceed?: (boundaries: BoundaryResult[]) => void;
		/** Put the cursor in the search box when it first appears (GEO-148) */
		autofocus?: boolean;
		/** Clears the whole selection; shown at the left of the proceed row. */
		onClear?: () => void;
		/** Rendered directly under the search box, e.g. a note about the selection. */
		belowSearch?: Snippet;
		/** Other ways to start, under Featured Boundaries, until something is selected. */
		startOptions?: Snippet;
		/** Rendered directly under the selection list, above the proceed button, e.g. coverage status. */
		belowSelection?: Snippet;
		/** At the right of the "What boundaries are available?" row, e.g. Custom upload */
		linkRowEnd?: Snippet;
		/** About the selection, behind an info button beside the selection count */
		selectionInfo?: Snippet;
		/** Show the selection list as its header only; its header calls onSelectionExpand */
		selectionCollapsed?: boolean;
		onSelectionExpand?: () => void;
		/** The search box text; bindable so the page's Restart can clear it. */
		searchText?: string;
		/** Presets offered in the search results, each with the boundary sets it adds */
		presets?: { preset: BoundaryPreset; members: BoundaryResult[] }[];
		/** How each selected set is drawn on the map, in selection order; derived from the selection when absent. */
		legendItems?: LegendItem[];
		/** Zoom the map to a selected set (a click on its row). */
		onZoom?: (id: number) => void;
		/** Highlight a selected set on the map, or clear it with null. */
		onHighlight?: (id: number | null) => void;
	}

	let {
		featuredBoundaries = [],
		proceedLabel = 'Find Data',
		proceedTooltip,
		proceedDisabled = false,
		selectedBoundaries: externalSelection = undefined,
		onSelect,
		onProceed,
		onClear,
		autofocus = false,
		belowSearch,
		startOptions,
		belowSelection,
		selectionInfo,
		linkRowEnd,
		selectionCollapsed = false,
		onSelectionExpand,
		searchText = $bindable(''),
		presets = [],
		legendItems,
		onZoom,
		onHighlight
	}: Props = $props();

	// Presets whose name, description or an alias matches the search, with members to add
	const presetMatches = $derived.by(() => {
		const q = searchText.trim().toLowerCase();
		if (!q) return [];
		return presets.filter(
			({ preset, members }) =>
				members.length > 0 &&
				[preset.name, preset.description ?? '', ...(preset.aliases ?? [])].some((text) =>
					text.toLowerCase().includes(q)
				)
		);
	});

	/** Add every boundary set of a preset not already selected, each as its own row. */
	function addPreset(members: BoundaryResult[]) {
		const have = new Set(selectedBoundaries.map((b) => b.id));
		const newSelection = [...selectedBoundaries, ...members.filter((b) => !have.has(b.id))];
		if (externalSelection === undefined) internalSelection = newSelection;
		onSelect?.(newSelection);
		searchText = '';
		autocompleteResults = [];
		inputEl?.focus();
	}

	let internalSelection = $state<BoundaryResult[]>([]);
	let searchFocused = $state(false);

	// Use external selection if provided, otherwise use internal
	let selectedBoundaries = $derived(externalSelection ?? internalSelection);

	let inputEl = $state<HTMLInputElement | null>(null);

	// Landing on the page, the search box is where to start. Not on narrow
	// screens, where focusing it would open the keyboard over the page.
	let focusedOnce = false;
	$effect(() => {
		if (!autofocus || focusedOnce || !inputEl) return;
		focusedOnce = true;
		if (window.matchMedia('(min-width: 48rem)').matches) inputEl.focus({ preventScroll: true });
	});

	let legend = $derived<LegendItem[]>(
		legendItems ??
			selectedBoundaries.map((b, idx) => ({
				id: b.id,
				title: b.title || b.name,
				color: colorForIndex(idx),
				lineWidth: lineWidthForLevel(b.group_level),
				level: b.group_level,
				source: b.source_name,
				group: b.group_title
			}))
	);

	let autocompleteResults = $state<BoundarySearchResult[]>([]);

	// Why a set matched when its title doesn't say: "includes Utah" (GEO-59),
	// "also known as Ivory Coast", or that it's a close spelling (GEO-58)
	function matchNote(b: BoundarySearchResult): string | null {
		const notes: string[] = [];
		if (b.matched_alias) notes.push(`also known as ${b.matched_alias}`);
		const names = b.matched_places ?? [];
		if (names.length > 0) {
			const count = b.matched_place_count ?? names.length;
			// Names are distinct, so a count above them means repeats or more names
			const listed =
				names.length === 1 && count > 1
					? `${count.toLocaleString()} named ${names[0]}`
					: names.join(', ') + (count > names.length ? ` +${(count - names.length).toLocaleString()} more` : '');
			notes.push(b.matched_places_approximate ? `closest match: ${listed}` : `includes ${listed}`);
		}
		if (notes.length === 0 && b.approximate) notes.push('closest match');
		return notes.length > 0 ? notes.join(' · ') : null;
	}
	let isLoading = $state(false);

	// Debounced autocomplete from API
	$effect(() => {
		const query = searchText.trim();

		if (!query) {
			autocompleteResults = [];
			return;
		}

		isLoading = true;
		const timeout = setTimeout(async () => {
			try {
				autocompleteResults = await searchBoundaries(query, 50, { places: true });
			} catch (e) {
				console.error('Autocomplete fetch failed:', e);
				autocompleteResults = [];
			} finally {
				isLoading = false;
			}
		}, 300);

		return () => {
			clearTimeout(timeout);
			isLoading = false;
		};
	});

	function addBoundary(result: BoundarySearchResult) {
		// The selection holds the set itself, not why the search found it
		const { matched_places, matched_place_count, matched_places_approximate, matched_alias, approximate, ...boundary } =
			result;
		// Avoid duplicates
		if (!selectedBoundaries.some((b) => b.id === boundary.id)) {
			const newSelection = [...selectedBoundaries, boundary];
			if (externalSelection === undefined) {
				internalSelection = newSelection;
			}
			onSelect?.(newSelection);
		}
		searchText = '';
		autocompleteResults = [];
		inputEl?.focus();
	}


	// The search box is a combobox (WAI-ARIA 1.2) over a listbox of the presets
	// and boundary sets it found: arrow keys move through them while the cursor
	// stays in the box, Enter adds the highlighted one, Escape closes the list
	// (or, closed, clears the box). The count is announced as results arrive.
	const uid = $props.id();
	const listboxId = `${uid}-results`;
	type Option = { key: string; disabled: boolean; choose: () => void };
	const options = $derived<Option[]>([
		...presetMatches.map(({ preset, members }) => ({
			key: 'preset-' + preset.name,
			disabled: members.every((m) => selectedBoundaries.some((b) => b.id === m.id)),
			choose: () => addPreset(members)
		})),
		...(isLoading
			? []
			: autocompleteResults.map((b) => ({
					key: 'set-' + b.id,
					disabled: selectedBoundaries.some((s) => s.id === b.id),
					choose: () => addBoundary(b)
				})))
	]);
	/** Escape closed the list; typing opens it again */
	let dismissed = $state(false);
	let active = $state(-1);
	const open = $derived(!dismissed && !!searchText.trim() && (autocompleteResults.length > 0 || presetMatches.length > 0));
	const optionId = (i: number) => `${listboxId}-${i}`;

	// A new search, or new results, start from no highlight
	$effect(() => {
		searchText;
		options.length;
		active = -1;
	});
	$effect(() => {
		searchText;
		dismissed = false;
	});
	// Keep the highlighted option in view as the arrows move past the edge
	$effect(() => {
		if (active >= 0) document.getElementById(optionId(active))?.scrollIntoView({ block: 'nearest' });
	});

	function onSearchKeydown(e: KeyboardEvent) {
		const n = options.length;
		if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
			if (!searchText.trim() || n === 0) return;
			e.preventDefault();
			dismissed = false;
			const step = e.key === 'ArrowDown' ? 1 : -1;
			active = active < 0 ? (step === 1 ? 0 : n - 1) : (active + step + n) % n;
		} else if ((e.key === 'Home' || e.key === 'End') && open && active >= 0) {
			e.preventDefault();
			active = e.key === 'Home' ? 0 : n - 1;
		} else if (e.key === 'Enter' && open && active >= 0) {
			e.preventDefault();
			const option = options[active];
			if (option && !option.disabled) option.choose();
		} else if (e.key === 'Escape') {
			if (open) {
				e.preventDefault();
				dismissed = true;
				active = -1;
			} else if (searchText) {
				e.preventDefault();
				searchText = '';
			}
		}
	}

	/** What the status line says, for screen readers */
	const resultsMessage = $derived.by(() => {
		if (!searchText.trim()) return '';
		if (isLoading) return 'Searching…';
		const count = presetMatches.length + autocompleteResults.length;
		if (count === 0) return `No boundaries matching "${searchText.trim()}"`;
		return `${count} result${count === 1 ? '' : 's'}. Use the up and down arrows to choose one.`;
	});

	function removeBoundary(id: number) {
		const newSelection = selectedBoundaries.filter((b) => b.id !== id);
		if (externalSelection === undefined) {
			internalSelection = newSelection;
		}
		onSelect?.(newSelection);
	}

	function proceed() {
		if (selectedBoundaries.length > 0 && !proceedDisabled) {
			onProceed?.(selectedBoundaries);
		}
	}
</script>

<!-- No box of its own: its parts are items of the panel's column (RequestPanel
     fill), so the selection list can shrink and scroll while the rest stays put -->
<div class="contents">
	<!-- Above the input and always shown, so typing doesn't move the search box -->
	<div class="flex items-center justify-between gap-2">
		<p class="text-sm">
			<a
				href="/about/data/boundaries/"
				target="_blank"
				rel="noopener noreferrer"
				class="inline-block min-h-6 py-0.5 text-link hover:text-link-hover hover:underline">What boundaries are available?</a
			>
		</p>
		{@render linkRowEnd?.()}
	</div>

	<!-- Search Input -->
	<div class="relative">
		<Search class="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden="true" />
		<Input
			type="text"
			bind:ref={inputEl}
			bind:value={searchText}
			placeholder="Search boundaries..."
			aria-label="Search boundaries"
			role="combobox"
			aria-autocomplete="list"
			aria-expanded={open}
			aria-controls={listboxId}
			aria-activedescendant={open && active >= 0 ? optionId(active) : undefined}
			autocomplete="off"
			class="pl-10 pr-8"
			onkeydown={onSearchKeydown}
			onfocus={() => (searchFocused = true)}
			onblur={() => (searchFocused = false)}
		/>
		<p class="sr-only" role="status" aria-live="polite">{resultsMessage}</p>
		<ClearSearchButton
			value={searchText}
			onClear={() => {
				searchText = '';
				inputEl?.focus();
			}}
		/>

		<!-- Autocomplete dropdown -->
		{#if open}
			<!-- Options take no focus: the cursor stays in the box (aria-activedescendant).
			     mousedown is cancelled so a click doesn't blur the box first. -->
			<div
				id={listboxId}
				role="listbox"
				aria-label="Search results"
				tabindex="-1"
				class="absolute z-10 mt-1 max-h-60 w-full overflow-auto rounded-md border bg-popover text-popover-foreground shadow-card"
				onmousedown={(e) => e.preventDefault()}
			>
				<!-- Presets first: one click adds each of their boundary sets -->
				{#each presetMatches as { preset, members }, i (preset.name)}
					{@const allIn = members.every((m) => selectedBoundaries.some((b) => b.id === m.id))}
					<!-- svelte-ignore a11y_click_events_have_key_events (the search box handles the keys) -->
					<div
						id={optionId(i)}
						role="option"
						tabindex="-1"
						aria-selected={active === i}
						aria-disabled={allIn}
						class="flex w-full cursor-pointer items-baseline justify-between gap-2 border-b px-4 py-2 text-left text-sm hover:bg-accent aria-disabled:cursor-default aria-disabled:opacity-50 aria-selected:bg-accent"
						onclick={() => !allIn && addPreset(members)}
					>
						<span class="font-bold">{preset.name}</span>
						<span class="shrink-0 text-xs text-muted-foreground">Group · {members.length} boundary set{members.length === 1 ? '' : 's'}{allIn ? ', all selected' : ''}</span>
					</div>
				{/each}
				{#if isLoading}
					<div class="px-4 py-2 text-sm text-muted-foreground" aria-hidden="true">Searching...</div>
				{:else}
					{#each autocompleteResults as boundary, j (boundary.id)}
						{@const i = presetMatches.length + j}
						{@const note = matchNote(boundary)}
						{@const chosen = selectedBoundaries.some((b) => b.id === boundary.id)}
						<!-- svelte-ignore a11y_click_events_have_key_events (the search box handles the keys) -->
						<div
							id={optionId(i)}
							role="option"
							tabindex="-1"
							aria-selected={active === i}
							aria-disabled={chosen}
							class="w-full cursor-pointer px-4 py-2 text-left text-sm hover:bg-accent aria-disabled:cursor-default aria-disabled:opacity-50 aria-selected:bg-accent"
							onclick={() => !chosen && addBoundary(boundary)}
						>
							<span class="block">{boundary.title || boundary.name}{#if chosen}<span class="sr-only">, already selected</span>{/if}</span>
							{#if note}
								<span class="block truncate text-xs text-muted-foreground">{note}</span>
							{/if}
						</div>
					{/each}
				{/if}
			</div>
		{/if}

		{#if searchText.trim() && autocompleteResults.length === 0 && presetMatches.length === 0 && !isLoading}
			<div class="absolute z-10 mt-1 w-full rounded-md border bg-popover p-4 text-sm text-muted-foreground shadow-card" aria-hidden="true">
				No boundaries matching "{searchText}" were found.
			</div>
		{/if}
	</div>

	{@render belowSearch?.()}

	<!-- Featured boundaries: a way to start, so only until something is selected -->
	{#if !searchText.trim() && featuredBoundaries.length > 0 && selectedBoundaries.length === 0}
		<!-- svelte-ignore a11y_no_static_element_interactions -->
		<div onmousedown={(e) => e.preventDefault()}>
			<p class="text-sm text-muted-foreground">
				<strong>Featured Boundaries: </strong>
				{#each featuredBoundaries as boundary, i}
					<button
						class="inline-block min-h-6 py-0.5 text-left text-link hover:text-link-hover hover:underline disabled:opacity-50"
						disabled={selectedBoundaries.some((b) => b.id === boundary.id)}
						onclick={() => addBoundary(boundary)}
					>
						{boundary.title || boundary.name}{i < featuredBoundaries.length - 1 ? ', ' : ''}
					</button>
				{/each}
			</p>
		</div>
	{/if}

	{#if startOptions && !searchText.trim() && selectedBoundaries.length === 0}
		{@render startOptions()}
	{/if}

	<!-- The selection as a key to the map, then whatever the page shows about it -->
	{#if selectedBoundaries.length > 0}
		<SelectionLegend
			items={legend}
			onZoom={onZoom}
			onRemove={removeBoundary}
			onHighlight={onHighlight}
			info={selectionInfo}
			collapsed={selectionCollapsed}
			onExpand={onSelectionExpand}
		/>
		<!-- Said here, while the selection can still change, not first on Review -->
		<RequestLimitNotice context="boundaries" />
		{@render belowSelection?.()}
	{/if}

	<!-- Action buttons: the proceed button always, disabled until something is
	     selected; Clear All once there's something to clear -->
	{#snippet proceedButton()}
		<Button size="sm" disabled={proceedDisabled || selectedBoundaries.length === 0} onclick={proceed}>
			{proceedLabel}
			<ChevronRight />
		</Button>
	{/snippet}
	<div class="flex items-center justify-between gap-2 pt-2">
		{#if onClear && selectedBoundaries.length > 0}
				<Button
					size="sm"
					variant="outline"
					onclick={onClear}
					class="text-muted-foreground hover:text-destructive"
				>
					Clear All
				</Button>
			{:else}
				<span></span>
			{/if}
		{#if proceedTooltip}
			<Tooltip.Root>
				<Tooltip.Trigger>{@render proceedButton()}</Tooltip.Trigger>
				<Tooltip.Content>{proceedTooltip}</Tooltip.Content>
			</Tooltip.Root>
		{:else}
			{@render proceedButton()}
		{/if}
	</div>
</div>