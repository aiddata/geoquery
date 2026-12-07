<script lang="ts">
	import type { Snippet } from 'svelte';
	import { fetchDatasetsForFeatures } from '#lib/api.js';
	import { knownCoverage, rememberCoverage } from '#lib/stores/coverageCounts.js';
	import CoverageStatus from '#lib/components/map/CoverageStatus.svelte';
	import { goToStep } from '#lib/steps.js';
	import { ArrowRight, Check, Pencil } from '@lucide/svelte';
	import { selection, selectionFcIds, selectionSummary, canCustomize } from '#lib/stores/selection.js';
	import { customBoundary } from '#lib/stores/customBoundary.js';
	import { cart, cartCount } from '#lib/stores/cart.js';
	import { entryColumns } from '#lib/utils/outputColumns.js';
	import type { Step } from '#lib/stores/ui.js';
	import ShareLinkButton from '#lib/components/ShareLinkButton.svelte';
	import RecipeNotice from '#lib/components/layout/RecipeNotice.svelte';
	import { recipeNotice } from '#lib/loadRecipe.js';
	import { currentRecipe } from '#lib/recipe.js';
	import { canVisualize, visualizeStepOffered } from '#lib/stores/visualize.js';

	// The request's steps as one docked column, the same on every step
	// page: the current step's section is expanded (its page passes the body),
	// the others are one-line headers that navigate to their step once it can
	// be reached.
	interface Props {
		active: Step;
		children: Snippet;
		/** Controls at the right of the expanded section's header, e.g. Restart */
		actions?: Snippet;
		/** The body brings its own padding and scrolling (e.g. the dataset list) */
		bare?: boolean;
		/**
		 * The body is a flex column (gap-3), so a part of it given a minimum
		 * height can shrink and scroll on its own before the whole body does
		 */
		fill?: boolean;
		/**
		 * Added after a collapsed step's summary. Customize Datasets gets the
		 * stored selection's dataset count unless the page gives its own (the
		 * map page counts its working selection as it changes).
		 */
		notes?: Partial<Record<Step, Snippet>>;
	}

	let { active, children, actions, bare = false, fill = false, notes = {} }: Props = $props();

	// How many datasets cover the stored selection, for the Customize Datasets
	// summary on pages that don't count it themselves: the count the map or
	// Customize page found, or asked for here if neither has (a reload on
	// Review). Not for a custom upload, whose coverage isn't recorded.
	let coverageCount = $state<number | null>(null);
	let coverageLoading = $state(false);
	let coverageError = $state(false);
	const countsOwnCoverage = $derived(active === 'search' || !!notes.search);

	$effect(() => {
		const ids = $selection && !$customBoundary.active ? $selection.resolvedFeatureIds : [];
		coverageError = false;
		if (countsOwnCoverage || ids.length === 0) {
			coverageCount = null;
			coverageLoading = false;
			return;
		}
		const known = knownCoverage(ids);
		if (known !== undefined) {
			coverageCount = known;
			coverageLoading = false;
			return;
		}
		let cancelled = false;
		coverageLoading = true;
		fetchDatasetsForFeatures(ids)
			.then((datasets) => {
				rememberCoverage(ids, datasets.length);
				if (!cancelled) coverageCount = datasets.length;
			})
			.catch(() => {
				if (!cancelled) {
					coverageCount = null;
					coverageError = true;
				}
			})
			.finally(() => {
				if (!cancelled) coverageLoading = false;
			});
		return () => {
			cancelled = true;
		};
	});

	const stepNotes = $derived<Partial<Record<Step, Snippet>>>(
		!countsOwnCoverage && (coverageLoading || coverageError || coverageCount !== null)
			? { ...notes, search: storedCoverage }
			: notes
	);

	// Shown wherever feature counts first appear, for readers new to GIS terms
	const FEATURE_DEFINITION = 'A feature is one area in a boundary set, such as a single district in Ghana ADM2.';

	// A summary is text and counts, so the counts can be set in bold (and digits
	// in a name, like a boundary's "ADM2", aren't)
	type Part = string | { count: number };

	const plural = (n: number, word: string): Part[] => [{ count: n }, ` ${word}${n === 1 ? '' : 's'}`];

	// "X features across Y boundary sets selected"; the boundary name until the
	// feature count has resolved.
	const boundaryLabel = $derived.by((): Part[] | null => {
		if ($customBoundary.saved && $customBoundary.active) {
			const n = $customBoundary.featureCount;
			return n
				? [...plural(n, 'feature'), ' in a custom boundary']
				: [$customBoundary.fileName || 'Custom boundary'];
		}
		if (!$selection) return null;
		const features = $selection.resolvedFeatureIds.length;
		const sets = $selectionFcIds.length;
		if (features > 0) return [...plural(features, 'feature'), ' across ', ...plural(sets, 'boundary set'), ' selected'];
		return $selectionSummary?.label ? [$selectionSummary.label] : null;
	});

	// "Copy share link" (GEO-126), on every step once boundaries are chosen.
	// A custom upload can't be shared, so the button says why instead.
	const customInUse = $derived($customBoundary.active && !!$customBoundary.finalFeatures);
	// Changes whenever the shareable request does, so the share button can tell
	// a copied link has gone out of date.
	const recipeKey = $derived.by(() => {
		void $selection;
		void $cart;
		return JSON.stringify(currentRecipe());
	});
	const showShare = $derived(customInUse || (!!$selection && !$customBoundary.active));

	const totalColumns = $derived($cart.reduce((n, item) => n + entryColumns(item), 0));

	type Section = {
		id: Step;
		/** Its place in the sequence, shown in its badge */
		number: number;
		title: string;
		/** It can be opened from its collapsed header */
		reachable: boolean;
		/** Second line of the collapsed header */
		summary: Part[];
		/** Lines under the header instead, one each: Review & Submit's request summary */
		lines?: Part[][];
		/** Why a collapsed header can't be clicked yet */
		blocked: string;
	};

	const boundarySummary = $derived<Part[]>(boundaryLabel ?? ['No boundary sets selected']);
	// Every entry counts, so two versions of one dataset are two selections
	const datasetSummary = $derived<Part[]>(
		$cart.length > 0
			? [...plural(totalColumns, 'column'), ' across ', ...plural($cart.length, 'dataset selection')]
			: ['No datasets added yet']
	);
	// Where the request summary goes (GEO-151): on the boundary and dataset
	// steps, together under Review & Submit, as what will be submitted; on
	// Review, each under its own step, beside the review itself.
	const summaryUnderReview = $derived(active !== 'review');

	const sections = $derived<Section[]>([
		{
			id: 'map',
			number: 1,
			title: 'Select Boundaries',
			reachable: true,
			summary: summaryUnderReview ? [] : boundarySummary,
			blocked: ''
		},
		{
			id: 'search',
			number: 2,
			title: 'Customize Datasets',
			reachable: $canCustomize,
			summary: summaryUnderReview ? [] : datasetSummary,
			blocked: 'Select boundaries first'
		},
		{
			id: 'review',
			number: 3,
			title: 'Review & Submit',
			// Needs boundaries as well as a dataset: datasets can stay in the
			// request after its boundaries are cleared
			reachable: $canCustomize && $cartCount > 0,
			summary: [],
			lines: summaryUnderReview ? [boundarySummary, datasetSummary] : undefined,
			blocked: $canCustomize ? 'Add a dataset first' : 'Select boundaries first'
		},
		// Beta: the selection's data on the map, before (or instead of)
		// submitting. Reachable once there's something to show, like Review.
		...($visualizeStepOffered
			? [
					{
						id: 'visualize' as const,
						number: 4,
						title: 'Map & Visualize',
						reachable: $canVisualize,
						summary: [],
						blocked: $customBoundary.active ? "A custom upload can't be mapped until it's submitted" : 'Add a dataset first'
					}
				]
			: [])
	]);

	// Each step's state, shown by its badge (GEO-147): the open one; done, once
	// it has something in it (boundaries chosen, a dataset in the request);
	// reachable but not done; or not reachable yet. Review is never "done": it
	// ends in submitting, which leaves these pages.
	type StepState = 'active' | 'done' | 'reachable' | 'blocked';
	const hasBoundaries = $derived(
		($customBoundary.saved && $customBoundary.active) || ($selection?.resolvedFeatureIds.length ?? 0) > 0
	);
	const done = $derived<Record<Step, boolean>>({ map: hasBoundaries, search: $cartCount > 0, review: false, visualize: false });
	const stateOf = (s: Section): StepState =>
		s.id === active ? 'active' : !s.reachable ? 'blocked' : done[s.id] ? 'done' : 'reachable';
	// Read before the title, as the badge is hidden from screen readers
	const STATE_TEXT: Record<StepState, string> = {
		active: '',
		done: ', done',
		reachable: '',
		blocked: ', not available yet'
	};
</script>

{#snippet partsText(parts: Part[])}{#each parts as part, i (i)}{#if typeof part === 'string'}{part}{:else}<strong>{part.count.toLocaleString()}</strong>{/if}{/each}{/snippet}

{#snippet summaryLines(s: Section)}
	{#each s.lines ?? [] as line, i (i)}
		<span class="block truncate text-xs text-muted-foreground" title={i === 0 ? FEATURE_DEFINITION : undefined}
			>{@render partsText(line)}</span
		>
	{/each}
{/snippet}

<!-- The step's number in a circle: filled for the open step, a check once
     done, outlined while reachable, dashed and faded until it can be reached -->
{#snippet badge(s: Section, state: StepState)}
	<span
		aria-hidden="true"
		class="flex shrink-0 items-center justify-center rounded-full text-xs font-bold {state === 'active'
			? 'size-6 bg-primary text-primary-foreground'
			: state === 'done'
				? 'size-5.5 border-[1.5px] border-primary bg-card text-primary'
				: state === 'reachable'
					? 'size-5.5 border-[1.5px] border-input text-muted-foreground'
					: 'size-5.5 border-[1.5px] border-dashed border-input/70 text-muted-foreground/70'}"
	>
		{#if state === 'done'}<Check class="size-3.5" stroke-width={3} />{:else}{s.number}{/if}
	</span>
{/snippet}
{#snippet stepLabel(s: Section, state: StepState)}<span class="sr-only">Step {s.number}{STATE_TEXT[state]}: </span>{s.title}{/snippet}

{#snippet storedCoverage()}
	<CoverageStatus loading={coverageLoading} count={coverageCount} error={coverageError} inline />
{/snippet}

<!-- Full width on narrow screens, where it takes turns with the main area (layout.css) -->
<nav
	aria-label="Request steps"
	class="request-panel relative flex h-full w-full shrink-0 flex-col overflow-hidden bg-band md:w-[28rem] md:max-w-[45vw] md:border-r"
>
	<!-- The open step is raised (the card colour); the others sit behind it on
	     the band, with smaller headings, so where you are reads at a glance -->
	{#each sections as s (s.id)}
		{@const state = stateOf(s)}
		{#if s.id === active}
			<section
				aria-labelledby="panel-{s.id}"
				class="flex min-h-0 flex-1 flex-col border-b bg-card last:border-b-0"
				style:view-transition-name="panel-{s.id}"
			>
				<div class="flex items-center justify-between gap-2 px-4 pt-4 {bare ? 'pb-1' : 'pb-2'}">
					<!-- The page's one top-level heading on each request step -->
					<span class="flex min-w-0 items-center gap-2.5">
						{@render badge(s, state)}
						<h1 id="panel-{s.id}" class="text-h4 text-foreground" aria-current="step">{@render stepLabel(s, state)}</h1>
					</span>
					{@render actions?.()}
				</div>
				<div
					class={bare
						? 'flex min-h-0 flex-1 flex-col'
						: `relative min-h-0 flex-1 overflow-y-auto px-4 pb-4 pt-1 ${fill ? 'flex flex-col gap-3' : ''}`}
				>
					{@render children()}
				</div>
			</section>
		{:else if s.reachable}
			<button
				type="button"
				onclick={() => goToStep(s.id)}
				style:view-transition-name="panel-{s.id}"
				class="group flex w-full items-center justify-between gap-3 border-b px-4 py-2 text-left transition-colors last:border-b-0 hover:bg-background focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring"
			>
				<span class="flex min-w-0 items-start gap-2.5">
					{@render badge(s, state)}
					<span class="min-w-0">
					<span class="block font-heading text-field font-semibold leading-[1.375rem] text-foreground">{@render stepLabel(s, state)}</span>
					{#if s.summary.length > 0 || stepNotes[s.id]}
						{@const note = stepNotes[s.id]}
						<span
							class="block truncate text-xs text-muted-foreground"
							title={s.id === 'map' ? FEATURE_DEFINITION : undefined}
							>{@render partsText(s.summary)}{#if note}{#if s.summary.length > 0}<span class="mx-1.5" aria-hidden="true">·</span>{/if}{@render note()}{/if}</span
						>
					{/if}
					{@render summaryLines(s)}
					</span>
				</span>
				{#if s.id === 'review' || s.id === 'visualize'}
					<!-- Moving on is the step page's own button (Continue to Review);
					     the header goes there too, but quietly. -->
					<ArrowRight class="size-4 shrink-0 text-muted-foreground group-hover:text-foreground" aria-hidden="true" />
				{:else}
					<Pencil class="size-4 shrink-0 text-muted-foreground group-hover:text-foreground" aria-hidden="true" />
				{/if}
			</button>
		{:else}
			<div
				class="flex cursor-not-allowed items-center justify-between gap-3 border-b px-4 py-2 last:border-b-0"
				aria-disabled="true"
				title={s.blocked}
				style:view-transition-name="panel-{s.id}"
			>
				<span class="flex min-w-0 items-start gap-2.5">
					{@render badge(s, state)}
					<span class="min-w-0">
						<span class="block font-heading text-field font-semibold leading-[1.375rem] text-muted-foreground">{@render stepLabel(s, state)}</span>
						{@render summaryLines(s)}
					</span>
				</span>
			</div>
		{/if}
	{/each}
	<!-- The footer: Copy share link, and the notice after a request is loaded
	     from a link or template, the same on every step -->
	{#if showShare || $recipeNotice}
		<div class="flex items-center gap-2 border-t px-4 py-2">
			{#if showShare}
				<ShareLinkButton
					getRecipe={currentRecipe}
					current={recipeKey}
					unavailable={customInUse ? "Requests with a custom upload can't be shared." : null}
				/>
			{/if}
			<RecipeNotice />
		</div>
	{/if}
</nav>
