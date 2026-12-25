<script lang="ts">
	import Seo from '#lib/components/layout/Seo.svelte';
	import { goToStep } from '#lib/steps.js';
	import { currentStep } from '#lib/stores/ui.js';
	import { cart, cartCount, type CartItem } from '#lib/stores/cart.js';
	import { datasetChoices } from '#lib/stores/datasetChoices.js';
	import { selection, selectionSummary, selectionFcIds, canCustomize } from '#lib/stores/selection.js';
	import DetailBack from '#lib/components/layout/DetailBack.svelte';
	import { requestForm } from '#lib/stores/requestForm.js';
	import { recipeNotice } from '#lib/loadRecipe.js';
	import { openDetail } from '#lib/stepDetail.js';
	import { customBoundary } from '#lib/stores/customBoundary.js';
	import { requestSize } from '#lib/stores/requestLimit.js';
	import RequestLimitNotice from '#lib/components/layout/RequestLimitNotice.svelte';
	import { fetchDatasetDetail, fetchSelectionProgress, submitRequest, type DatasetDetail, type CustomBoundaryPayload } from '#lib/api.js';
	import { auth } from '#lib/stores/auth.js';
	import { gtagEvent } from '#lib/analytics.js';
	import { Button } from '#lib/components/ui/button/index.js';
	import { Input } from '#lib/components/ui/input/index.js';
	import { Label } from '#lib/components/ui/label/index.js';
	import { Separator } from '#lib/components/ui/separator/index.js';
	import * as Card from '#lib/components/ui/card/index.js';
	import * as Collapsible from '#lib/components/ui/collapsible/index.js';
	import * as Alert from '#lib/components/ui/alert/index.js';
	import { Checkbox } from '#lib/components/ui/checkbox/index.js';
	import RequestPanel from '#lib/components/layout/RequestPanel.svelte';
	import { ArrowLeft, ChartColumn, ChevronRight, ChevronDown, FileDown, Map as MapIcon, Pencil, Share2, Trash2, Send, CheckCircle, CircleAlert, TriangleAlert } from '@lucide/svelte';
	import { cleanVersionName, entryColumns, invalidVersionNames } from '#lib/utils/outputColumns.js';
	import DatasetEntryDetails from '#lib/components/datasets/DatasetEntryDetails.svelte';
	import { requestDatasets } from '#lib/utils/requestDatasets.js';
	import { submittedRequest, requestContents, sameContents } from '#lib/stores/submittedRequest.js';
	import { canVisualize, visualizeStepOffered } from '#lib/stores/visualize.js';
	import { Badge } from '#lib/components/ui/badge/index.js';
	import ShareLinkButton from '#lib/components/ShareLinkButton.svelte';
	import { currentRecipe } from '#lib/recipe.js';
	import { selectionCoverageQuery, selectionFeatureCount } from '#lib/utils/selectionSize.js';
	import { pendingView } from '#lib/visualizeView.js';
	import { groupKey, groupSummaryLine, reviewRows } from '#lib/utils/datasetGroups.js';

	// Step 3, Explore your data (GEO-205), in two of its views: explore, the
	// hub, with what can be done with the request above an overview of it; and
	// review, the same overview beside the form to submit it. Its third view,
	// Map & Visualize, is VisualizeStep.
	let { view }: { view: 'explore' | 'review' } = $props();

	$effect(() => {
		currentStep.set(view);
	});

	// Multi-boundary selections list every collection; past this many, the rest
	// sit behind a "Show all" toggle. (One extra is shown rather than hidden.)
	const BOUNDARY_PREVIEW = 5;
	let showAllBoundaries = $state(false);
	const selectedFcs = $derived($selection?.mode === 'multi' ? $selection.fcs : []);
	const boundariesCollapsible = $derived(selectedFcs.length > BOUNDARY_PREVIEW + 1);
	const visibleFcs = $derived(
		boundariesCollapsible && !showAllBoundaries ? selectedFcs.slice(0, BOUNDARY_PREVIEW) : selectedFcs
	);

	// Per-set area counts, so a multi-set selection reads as a stack of sets
	// (16 + 260 = 276 rows), not an intersection: each set's stored count
	// (GEO-222). Without every count, the card leaves the total out.
	const rowTotal = $derived(
		selectedFcs.length > 1 && selectedFcs.every((fc) => typeof fc.feature_count === 'number')
			? selectedFcs.reduce((n, fc) => n + (fc.feature_count ?? 0), 0)
			: null
	);
	const featureCount = (n: number) => `${n.toLocaleString()} feature${n === 1 ? '' : 's'}`;

	// Redirect only if there was nothing to review on arrival (e.g. direct URL
	// access): no dataset, or no boundaries. If the user empties the cart
	// themselves, let them stay.
	const arrivedEmpty = $cartCount === 0 || !$canCustomize;
	$effect(() => {
		if (arrivedEmpty && ($cartCount === 0 || !$canCustomize)) {
			goToStep('map', { replace: true });
		}
	});

	// Kept for the session (lib/stores/requestForm.ts), so leaving the step and
	// coming back finds the form as it was left
	const savedForm = $requestForm;
	let requestName = $state(
		savedForm.name ??
			`Request ${new Date().toLocaleDateString()} ${new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}`
	);
	let email = $state(savedForm.email);

	// Signed-in users submit under their account email so the request is
	// linked to their account; anonymous users type an email as before.
	let isSignedIn = $derived($auth.status === 'authenticated');
	$effect(() => {
		if ($auth.status === 'authenticated') {
			email = $auth.user.email;
		}
	});

	// Arriving at this step, start in the email box if it still needs filling.
	// Once sign-in is known (a signed-in user's is filled in and locked), and
	// only once, without taking focus from anything the user has gone to.
	let emailInput = $state<HTMLInputElement | null>(null);
	let emailFocusChecked = false;
	$effect(() => {
		if (emailFocusChecked || $auth.status === 'loading' || !emailInput) return;
		emailFocusChecked = true;
		const idle = !document.activeElement || document.activeElement === document.body;
		if (!email && idle) emailInput.focus();
	});

	let submitting = $state(false);
	let submitError = $state<string | null>(null);
	let boundaryConsent = $state(savedForm.boundaryConsent);

	$effect(() => {
		const name = requestName;
		const consent = boundaryConsent;
		// A signed-in user's email is their account's, not something they typed
		const typed = isSignedIn ? undefined : email;
		requestForm.update((f) => ({
			name,
			email: typed ?? f.email,
			boundaryConsent: consent
		}));
	});

	// Features selected, from the sets' stored counts; null when they aren't known
	const selectedFeatures = $derived(selectionFeatureCount($selection));
	// The selection as the server takes it (GEO-225): its sets, plus the
	// features picked on the map for part of one set
	const selectionQuery = $derived(selectionCoverageQuery($selection));
	// Feature versions need distinct, non-empty names (they prefix output columns)
	let invalidNames = $derived(invalidVersionNames($cart));

	const plural = (n: number, word: string) => `${n.toLocaleString()} ${word}${n === 1 ? '' : 's'}`;
	// Section summaries, as in the request panel
	const totalColumns = $derived($cart.reduce((n, item) => n + entryColumns(item), 0));
	const boundarySummary = $derived.by(() => {
		if (isCustomMode) return $customBoundary.featureCount ? `${plural($customBoundary.featureCount, 'feature')} in a custom boundary` : null;
		if (!selectedFeatures) return null;
		const sets = $selectionFcIds.length;
		return `${plural(selectedFeatures, 'feature')} across ${sets === 1 ? '1 boundary set' : `${sets} boundary sets`}`;
	});

	// Dataset definitions, for the entries' display names and filter details
	let details = $state<Record<string, DatasetDetail>>({});
	$effect(() => {
		// Group cards show the group, not their members' definitions
		for (const name of new Set($cart.filter((i) => !i.group).map((i) => i.datasetName))) {
			if (details[name]) continue;
			fetchDatasetDetail(name)
				.then((d) => (details = { ...details, [name]: d }))
				.catch(() => {});
		}
	});

	let isCustomMode = $derived($customBoundary.saved && $customBoundary.active);
	// What's selected now, to tell whether it's the request already submitted
	// (GEO-204). The selection stays after a submit; changing its boundaries or
	// data makes it a new request, and Submit comes back.
	const contents = $derived(
		requestContents({
			datasets: requestDatasets($cart),
			fcIds: isCustomMode ? [] : $selectionFcIds,
			featureIds: !isCustomMode && $selection?.mode === 'single' ? $selection.featureIds : [],
			custom: isCustomMode
				? {
						features: $customBoundary.finalFeatures,
						operations: $customBoundary.operations,
						fileName: $customBoundary.fileName,
						featureCount: $customBoundary.featureCount
					}
				: null
		})
	);
	const alreadySubmitted = $derived(
		$submittedRequest && sameContents($submittedRequest.contents, contents) ? $submittedRequest : null
	);
	const showVisualize = $derived($visualizeStepOffered && $canVisualize);

	// How much of the selection is computed already (GEO-216): often most of
	// it, so the map and charts can show it right away. Asked by text key, so
	// the stores re-emitting the same selection doesn't ask again.
	const progressKey = $derived(
		view === 'explore' && showVisualize && selectionQuery && $cart.length
			? JSON.stringify({ ...selectionQuery, datasets: requestDatasets($cart) })
			: null
	);
	// Datasets with filters aren't counted: Map & Visualize can't show them,
	// and they're computed only for the request that asks for them
	let progressResult = $state<{ key: string; total: number; done: number; filtered: string[] } | null>(null);
	$effect(() => {
		const key = progressKey;
		if (!key) return;
		let cancelled = false;
		fetchSelectionProgress(JSON.parse(key))
			.then(({ progress, unavailable }) => {
				if (!cancelled) progressResult = { key, total: progress.total, done: progress.done, filtered: unavailable };
			})
			// Not known: the line is left out, rather than checking forever
			.catch(() => {
				if (!cancelled) progressResult = { key, total: 0, done: 0, filtered: [] };
			});
		return () => {
			cancelled = true;
		};
	});
	// The share ready now, 0–100, rounded down so 100 means all of it; null
	// while checking, or when nothing in the cart can be mapped before submitting
	const readyPercent = $derived(
		progressResult && progressResult.key === progressKey && progressResult.total > 0
			? Math.floor((progressResult.done / progressResult.total) * 100)
			: null
	);
	const checkingReady = $derived(!!progressKey && progressResult?.key !== progressKey);
	const filteredDatasets = $derived(progressResult && progressResult.key === progressKey ? progressResult.filtered : []);
	// What the share counts: everything, or only the datasets without filters
	const readyOf = $derived(filteredDatasets.length ? 'your datasets without filters' : 'your data');
	// Mostly ready: Map it and Chart it come before Get the data
	const MAP_FIRST_PERCENT = 80;
	const mapFirst = $derived(readyPercent !== null && readyPercent >= MAP_FIRST_PERCENT);

	// Explore's Share card: the same link as the panel's Copy share link
	const recipeKey = $derived.by(() => {
		void $selection;
		void $cart;
		return JSON.stringify(currentRecipe());
	});

	// Over the request size limit (#lib/stores/requestLimit): never submitted.
	// The server refuses it too.
	let overLimit = $derived($requestSize.over);
	let canSubmit = $derived(
		requestName.trim() !== '' &&
		/^[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}$/.test(email) &&
		$cartCount > 0 &&
		invalidNames.size === 0 &&
		(!!selectionQuery || isCustomMode) &&
		(!isCustomMode || boundaryConsent) &&
		!overLimit &&
		!submitting &&
		!alreadySubmitted
	);

	/** Clear the selection and the form, and start over on the map. */
	function startNewRequest() {
		cart.clear();
		selection.clear();
		customBoundary.reset();
		requestForm.resetAfterSubmit();
		submittedRequest.set(null);
		// Don't carry the last Map & Visualize view into the new request
		pendingView.set(null);
		goToStep('map');
	}

	function formatOperation(op: { type: string; params: Record<string, unknown> }): string {
		if (op.type === 'buffer') {
			const d = op.params.distance ?? '';
			const u = op.params.units ?? 'km';
			return `Buffer — ${d} ${u}`;
		}
		if (op.type === 'simplify') {
			const t = op.params.tolerance ?? '';
			return `Simplify — tolerance ${t}°`;
		}
		if (op.type === 'union') return 'Union features';
		return op.type;
	}

	/** Back to Customize, or to the map when there are no boundaries to customize for. */
	function openCustomize() {
		goToStep($canCustomize ? 'search' : 'map');
	}

	/** Open an item's dataset on Customize with that item's options loaded. */
	function editItem(item: CartItem) {
		// Rasters load from the cart itself; a feature item's filters are put
		// back as the dataset's current choices, so Customize shows exactly
		// this version (as already in the request).
		if (item.kwargs != null) {
			const outcome = item.kwargs.outcome;
			datasetChoices.save(item.datasetName, {
				filterSelections: item.filterSelections,
				selectedOutcome: typeof outcome === 'string' ? outcome : undefined,
				kwargs: item.kwargs,
				// Customize edits this entry, saving changes to it as they happen.
				editingKey: JSON.stringify(item.kwargs)
			});
		}
		if ($canCustomize) goToStep('search', { dataset: item.datasetName });
		else goToStep('map');
	}

	function removeItem(index: number) {
		const item = $cart[index];
		cart.removeItem(index);
		// A raster's options live in the cart; removing it starts the dataset over.
		if (item && item.kwargs == null) datasetChoices.clear(item.datasetName);
	}

	/** A group's dimension values in the order its entries list them (GEO-52). */
	function orderOf(items: CartItem[]): Record<string, string[]> {
		const order: Record<string, string[]> = {};
		for (const i of items) {
			for (const [dim, v] of Object.entries(i.group?.dimensions ?? {})) {
				order[dim] ??= [];
				if (!order[dim].includes(v)) order[dim].push(v);
			}
		}
		return order;
	}

	function editGroup(name: string) {
		if ($canCustomize) goToStep('search', { dataset: groupKey(name) });
		else goToStep('map');
	}

	function removeGroup(name: string) {
		cart.setGroupItems(name, []);
		datasetChoices.clear(groupKey(name));
	}

	const selectionCount = $derived(reviewRows($cart).length);

	async function handleSubmit() {
		if (!canSubmit) return;
		submitting = true;
		submitError = null;
		const submittedContents = contents;

		try {
			const customBoundaryPayload: CustomBoundaryPayload | undefined = isCustomMode && $customBoundary.finalFeatures
				? {
					features: $customBoundary.finalFeatures,
					operations: $customBoundary.operations,
					fileName: $customBoundary.fileName,
					featureCount: $customBoundary.featureCount,
				}
				: undefined;

			const result = await submitRequest({
				name: requestName,
				email,
				selectionLabel: isCustomMode ? $customBoundary.fileName : $selectionSummary?.label,
				selectionDetail: isCustomMode
					? `Custom upload · ${$customBoundary.featureCount} features`
					: $selectionSummary?.detail,
				// Whole sets go as their ids alone; the server lists their features
				...(isCustomMode ? {} : (selectionQuery ?? {})),
				customBoundary: customBoundaryPayload,
				datasets: requestDatasets($cart)
			});
			// Contents as submitted: what's selected may change while the request is in flight
			submittedRequest.set({
				id: result.id,
				email,
				warnings: result.warnings ?? [],
				contents: submittedContents
			});
			gtagEvent('request_submitted', {
				boundary_type: isCustomMode ? 'custom' : 'standard',
				dataset_count: $cart.length,
				feature_count: isCustomMode ? $customBoundary.featureCount : (selectedFeatures ?? undefined),
			});
			recipeNotice.set(null);
		} catch (err) {
			submitError = err instanceof Error ? err.message : 'Submission failed. Please try again.';
		} finally {
			submitting = false;
		}
	}
</script>

<!-- Explore's options (GEO-205): what can be done with the request. In the
     main area above the overview, or in the panel on narrow screens. -->
{#snippet options()}
	{#if $visualizeStepOffered && $canVisualize && (readyPercent !== null || checkingReady || filteredDatasets.length > 0)}
		<!-- How much can be mapped now (GEO-216) -->
		<div class="mb-3 space-y-1.5 text-sm" role="status">
			{#if checkingReady}
				<p class="text-muted-foreground">Checking how much of your data is ready…</p>
			{:else if readyPercent !== null}
				<div class="flex items-center gap-3">
					<div class="h-1.5 w-24 shrink-0 overflow-hidden rounded-full bg-muted" aria-hidden="true">
						<div class="h-full rounded-full bg-primary" style="width: {readyPercent}%"></div>
					</div>
					<p>
						{#if readyPercent === 100}
							<strong>All of {readyOf} is ready.</strong> Map or chart it right away.
						{:else if readyPercent > 0}
							<strong>{readyPercent}% of {readyOf} is ready now.</strong> Map or chart it right away; the rest fills in as it's computed.
						{:else if progressResult && progressResult.done > 0}
							<strong>Some of {readyOf} is ready now.</strong> The rest fills in on the map as it's computed.
						{:else}
							None of {readyOf} is computed yet. Opening the map starts it, and areas fill in as they're ready.
						{/if}
					</p>
				</div>
			{/if}
			{#if !checkingReady && filteredDatasets.length > 0}
				<p class="text-xs text-muted-foreground">
					Not counted: {filteredDatasets.length === 1 ? '1 dataset' : `${filteredDatasets.length} datasets`} with your own
					filters ({filteredDatasets.join(', ')}). {filteredDatasets.length === 1 ? 'It is' : "They're"} computed
					when you submit, so {filteredDatasets.length === 1 ? 'it' : 'they'} may take longer and can't be mapped before then.
				</p>
			{/if}
		</div>
	{/if}
	<div class="grid gap-3 sm:grid-cols-2">
		{#if !mapFirst}{@render getData()}{/if}
		{@render visualizeCards()}
		{#if mapFirst}{@render getData()}{/if}
		{@render share()}
	</div>
{/snippet}

{#snippet getData()}
	{@const cardClass = 'flex w-full flex-col items-start gap-1.5 rounded-lg border bg-card p-4 text-left shadow-card transition-colors'}
	{@const action = 'hover:border-primary hover:bg-accent focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring'}
		<button type="button" class="{cardClass} {action}" onclick={() => goToStep('review')}>
			<span class="flex items-center gap-2 font-heading text-base font-semibold">
				<FileDown class="size-4 text-primary" aria-hidden="true" />
				Get the data
			</span>
			{#if alreadySubmitted}
				<span class="flex items-center gap-1.5 text-sm text-success-text">
					<CheckCircle class="size-4" aria-hidden="true" />
					Submitted. We'll email {alreadySubmitted.email} when it's ready.
				</span>
			{:else}
				<span class="text-sm text-muted-foreground">
					Review and submit a request. We'll email you a link to download the results.
					{#if readyPercent === 100 && filteredDatasets.length === 0}It's all computed already, so it should be ready soon.{/if}
				</span>
			{/if}
		</button>
{/snippet}

{#snippet visualizeCards()}
	{@const cardClass = 'flex w-full flex-col items-start gap-1.5 rounded-lg border bg-card p-4 text-left shadow-card transition-colors'}
	{@const action = 'hover:border-primary hover:bg-accent focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring'}

		{#if $visualizeStepOffered}
			{@const mapBlocked = $canVisualize ? null : "A custom upload can't be mapped until it's submitted."}
			<!-- Blocked, the reason replaces the description, where keyboard and
			     screen-reader users reach it too: the buttons stay focusable
			     (aria-disabled), and dashed rather than faded, so it stays legible -->
			<button
				type="button"
				class="{cardClass} {mapBlocked ? 'cursor-not-allowed border-dashed shadow-none' : action}"
				aria-disabled={mapBlocked ? 'true' : undefined}
				onclick={() => !mapBlocked && goToStep('visualize')}
			>
				<span class="flex items-center gap-2 font-heading text-base font-semibold">
					<MapIcon class="size-4 text-primary" aria-hidden="true" />
					Map it
					<Badge variant="secondary">Beta</Badge>
				</span>
				<span class="text-sm text-muted-foreground">
					{mapBlocked ?? "See your data on a map now, no request needed. Areas still being computed fill in as they're ready."}
				</span>
			</button>
			<button
				type="button"
				class="{cardClass} {mapBlocked ? 'cursor-not-allowed border-dashed shadow-none' : action}"
				aria-disabled={mapBlocked ? 'true' : undefined}
				onclick={() => !mapBlocked && goToStep('visualize', { vizView: 'charts' })}
			>
				<span class="flex items-center gap-2 font-heading text-base font-semibold">
					<ChartColumn class="size-4 text-primary" aria-hidden="true" />
					Chart it
					<Badge variant="secondary">Beta</Badge>
				</span>
				<span class="text-sm text-muted-foreground">
					{mapBlocked ?? "Compare areas and datasets in charts, from the same data as the map."}
				</span>
			</button>
		{/if}
{/snippet}

{#snippet share()}
	{@const cardClass = 'flex w-full flex-col items-start gap-1.5 rounded-lg border bg-card p-4 text-left shadow-card transition-colors'}
		<div class={cardClass}>
			<span class="flex items-center gap-2 font-heading text-base font-semibold">
				<Share2 class="size-4 text-primary" aria-hidden="true" />
				Share
			</span>
			<span class="text-sm text-muted-foreground">
				Copy a link to this selection. Anyone who opens it gets their own copy to change.
			</span>
			<ShareLinkButton
				getRecipe={currentRecipe}
				current={recipeKey}
				unavailable={isCustomMode ? "Requests with a custom upload can't be shared." : null}
			/>
		</div>
{/snippet}

<Seo title={view === 'explore' ? 'Explore your data' : 'Review Request'} noindex />

<div class="flex h-[calc(100dvh-var(--header-height,8rem)-var(--banner-height,0px))] flex-col">
	<!-- The form in the panel; what's being submitted in the main area -->
	<div class="flex min-h-0 flex-1">
		<RequestPanel active={view}>
						<div class="space-y-4">
							<!-- Narrow screens: the review is optional, a view of its own (lib/stepDetail.ts) -->
							<button
								type="button"
								onclick={openDetail}
								class="flex w-full items-center justify-between gap-3 rounded-md border px-3 py-2 text-left transition-colors hover:bg-accent md:hidden"
							>
								<span class="min-w-0">
									<span class="block text-sm font-bold">Review your request</span>
									<span class="block truncate text-xs text-muted-foreground">
										{[isCustomMode ? $customBoundary.fileName : $selectionSummary?.label, plural(selectionCount, 'dataset selection')]
											.filter(Boolean)
											.join(' · ')}
									</span>
								</span>
								<ChevronRight class="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
							</button>

							{#if view === 'explore'}
								<p class="text-sm text-muted-foreground">
									Choose what to do with your selection. Nothing is submitted until you review and
									submit a request; you can map it or share it without one.
								</p>
								<!-- Narrow screens show the panel first: the options are here too -->
								<div class="md:hidden">{@render options()}</div>
							{:else}
							<Button variant="ghost" size="sm" class="-ml-2 self-start text-muted-foreground" onclick={() => goToStep('explore')}>
								<ArrowLeft />
								Other options
							</Button>

							<div class="space-y-2">
								<Label for="request-name">Request Name</Label>
								<Input
									id="request-name"
									bind:value={requestName}
									placeholder="My data request"
								/>
							</div>

							<div class="space-y-2">
								<Label for="email">Email</Label>
								<Input
									id="email"
									type="email"
									bind:ref={emailInput}
									bind:value={email}
									placeholder="you@example.com"
									disabled={isSignedIn}
								/>
								{#if isSignedIn}
									<p class="text-xs text-muted-foreground">
										Submitting as {email} — this request will be linked to your account.
										Manage addresses in <a href="/account" class="underline">your account</a>.
									</p>
								{:else}
									<p class="text-xs text-muted-foreground">
										We'll send a download link to this address when your data is ready.
									</p>
								{/if}
							</div>

							<Separator />

							<p class="text-xs text-muted-foreground">
								All datasets will be extracted for the same
								{!selectedFeatures
									? 'feature selection'
									: selectedFeatures === 1
										? '1 feature'
										: `${selectedFeatures.toLocaleString()} features`}.
								Actual dataset coverage may vary across selected features.
							</p>

							{#if isCustomMode}
								<Alert.Root variant="warning" role="note" class="p-3">
									<TriangleAlert />
									<Alert.Title>Custom boundary data notice</Alert.Title>
									<Alert.Description class="space-y-3">
									<p>
										Your uploaded boundary data will be stored on GeoQuery's servers and included with your
										request results. Anyone with your request link can view it — results pages are not
										publicly listed, but are not access-controlled beyond the unique request ID URL.
									</p>
									<p>
										Result files are stored on W&amp;M's computing infrastructure and are not publically available but also not protected by  security measures other than standard file system permissions. The uploaded data will not be used for any purpose other than processing your request without your explicit permission.
									</p>
									<div class="flex items-start gap-2">
										<Checkbox id="boundary-consent" bind:checked={boundaryConsent} class="mt-0.5 shrink-0" />
										<label for="boundary-consent" class="cursor-pointer font-bold">I understand, confirm I have permission to upload this data, and consent to my boundary data being stored and shared as described above.</label>
									</div>
									</Alert.Description>
								</Alert.Root>
							{/if}

							<RequestLimitNotice context="review" />

							{#if submitError}
								<Alert.Root variant="destructive">
									<CircleAlert />
									<Alert.Description>{submitError}</Alert.Description>
								</Alert.Root>
							{/if}

							<Button class="w-full" size="lg" disabled={!canSubmit} onclick={handleSubmit}>
								{#if alreadySubmitted}
									<CheckCircle />
									Submitted
								{:else}
									<Send />
									{submitting ? 'Submitting…' : 'Submit Request'}
								{/if}
							</Button>
							{#if alreadySubmitted}
								<p class="text-xs text-muted-foreground" role="status">
									This request was submitted
									(<a href="/requests/{alreadySubmitted.id}" class="underline">view it</a>).
									Change its boundaries or data to submit another.
								</p>
							{/if}
							{/if}

						</div>
		</RequestPanel>

		<div class="step-main relative min-w-0 flex-1 overflow-auto p-4 md:p-6">
			<DetailBack label={view === 'explore' ? 'Options' : 'Submit'} class="mb-4" />
			<div class="mx-auto max-w-3xl">
			{#if view === 'explore'}
				<section aria-labelledby="explore-heading" class="mb-8 hidden md:block">
					<h2 id="explore-heading" class="mb-3 text-h4">What would you like to do?</h2>
					{@render options()}
				</section>
			{/if}
			{#if view === 'review' && alreadySubmitted}
				<Alert.Root variant="success" class="mb-6" role="status">
					<CheckCircle />
					<Alert.Title>Request submitted</Alert.Title>
					<Alert.Description class="space-y-3">
						<p>
							It's in the queue. We'll send a download link to
							<strong>{alreadySubmitted.email}</strong> when your data is ready.
							Request ID: <span class="font-ui font-bold">{alreadySubmitted.id}</span>
						</p>
						{#if alreadySubmitted.warnings.length > 0}
							<div>
								<p class="font-bold">Some items could not be added:</p>
								<ul class="mt-1 list-inside list-disc space-y-0.5">
									{#each alreadySubmitted.warnings as w}
										<li>{w}</li>
									{/each}
								</ul>
							</div>
						{/if}
						<p>Your selections are still here: visualize them, or change them to submit another request.</p>
						<div class="flex flex-wrap gap-2">
							<Button size="sm" href="/requests/{alreadySubmitted.id}">View request</Button>
							{#if showVisualize}
								<Button size="sm" variant="outline" onclick={() => goToStep('visualize')}>Visualize data</Button>
							{/if}
							<Button size="sm" variant="outline" onclick={startNewRequest}>Start a new request</Button>
						</div>
					</Alert.Description>
				</Alert.Root>
			{/if}
			<section aria-labelledby="review-heading" class="space-y-4">
				<h2 id="review-heading" class="text-h4">Review your Selections</h2>

				<div class="flex items-center justify-between">
					<div>
						<h3 class="text-base font-semibold">Boundary Sets</h3>
						{#if boundarySummary}<p class="text-xs text-muted-foreground" title="A feature is one area in a boundary set, such as a single district in Ghana ADM2.">{boundarySummary}</p>{/if}
					</div>
					<Button variant="outline" size="sm" onclick={() => goToStep('map')}>
						<Pencil />
						Modify Boundary Sets
					</Button>
				</div>

				{#if isCustomMode}
					<Card.Root class="bg-muted/40">
						<Card.Header class="pb-3">
							<div class="flex items-start justify-between gap-2">
								<div class="min-w-0 flex-1 cursor-default">
									<p class="text-xs font-bold text-muted-foreground">Custom Boundary</p>
									<p class="mt-1 truncate font-bold">{$customBoundary.fileName}</p>
									<p class="text-sm text-muted-foreground">
										{$customBoundary.featureCount} feature{$customBoundary.featureCount === 1 ? '' : 's'}
									</p>
									{#if $customBoundary.operations.length > 0}
										<div class="mt-2">
											<p class="text-xs font-bold text-muted-foreground">
												Operations applied ({$customBoundary.operations.length})
											</p>
											<ol class="mt-1 space-y-0.5 pl-4 text-xs text-muted-foreground list-decimal">
												{#each $customBoundary.operations as op}
													<li>{formatOperation(op)}</li>
												{/each}
											</ol>
										</div>
									{/if}
								</div>
							</div>
						</Card.Header>
					</Card.Root>
				{:else if $selectionSummary}
					<Card.Root class="bg-muted/40">
						<Card.Header class="pb-3">
							<div class="min-w-0 flex items-start justify-between gap-2">
								<div class="min-w-0 flex-1 cursor-default">
									<p class="text-xs font-bold text-muted-foreground">Geographic Selection</p>
									{#if selectedFcs.length > 1}
										<ul id="review-boundary-list" class="mt-1 space-y-0.5 font-bold">
											{#each visibleFcs as fc (fc.id)}
												<li class="break-words">
													{fc.title ?? fc.name}{#if typeof fc.feature_count === 'number'}<span class="ml-1 font-normal text-muted-foreground">· {featureCount(fc.feature_count)}</span>{/if}
												</li>
											{/each}
										</ul>
										{#if boundariesCollapsible}
											<Button
												variant="ghost"
												size="sm"
												class="mt-1 -ml-2 text-muted-foreground"
												aria-expanded={showAllBoundaries}
												aria-controls="review-boundary-list"
												onclick={() => (showAllBoundaries = !showAllBoundaries)}
											>
												<ChevronDown class="transition-transform {showAllBoundaries ? 'rotate-180' : ''}" />
												{showAllBoundaries ? 'Show fewer' : `Show all ${selectedFcs.length}`}
											</Button>
										{/if}
									{:else}
										<p class="mt-1 break-words font-bold">{$selectionSummary.label}</p>
									{/if}
									<p class="text-sm text-muted-foreground">{$selectionSummary.detail}</p>
									{#if rowTotal !== null}
										<p class="mt-0.5 text-xs text-muted-foreground">
											{rowTotal.toLocaleString()} row{rowTotal === 1 ? '' : 's'} in your results: one for each
											feature in each set. Overlapping sets are kept separate, not combined.
										</p>
									{:else if selectedFeatures}
										<p class="mt-0.5 text-xs text-muted-foreground">
											{selectedFeatures.toLocaleString()} feature{selectedFeatures === 1 ? '' : 's'} total
										</p>
									{/if}
								</div>
							</div>
						</Card.Header>
					</Card.Root>
				{/if}

				<div class="flex items-center justify-between">
					<div>
						<h3 class="text-base font-semibold">Datasets</h3>
						{#if $cartCount > 0}
							<p class="text-xs text-muted-foreground">
								{plural(totalColumns, 'column')} across {plural(selectionCount, 'dataset selection')}
							</p>
						{/if}
					</div>
					<Button variant="outline" size="sm" onclick={openCustomize}>
						Add Another Dataset
					</Button>
				</div>

				{#if $cartCount === 0}
					<div class="rounded-md border border-dashed p-6 text-center text-sm text-muted-foreground">
						No datasets selected.
						<button class="underline hover:text-foreground" onclick={openCustomize}>
							Add a dataset
						</button>
						to continue.
					</div>
				{/if}

				{#each reviewRows($cart) as row (row.kind === 'item' ? `i${row.index}` : `g${row.group.name}`)}
					{#if row.kind === 'group'}
						{@const cols = row.items.reduce((n, it) => n + entryColumns(it), 0)}
						<Card.Root>
							<Card.Header class="pb-3">
								<div class="flex min-w-0 items-center gap-3">
									<div class="min-w-0 flex-1 pl-11">
										<p class="font-bold">{row.group.title}</p>
										<p class="text-xs text-muted-foreground">{groupSummaryLine(row.items, orderOf(row.items))}</p>
									</div>
									<span class="shrink-0 text-xs tabular-nums text-muted-foreground">{plural(cols, 'column')}</span>
									<Button variant="ghost" size="sm" class="shrink-0 text-muted-foreground" onclick={() => editGroup(row.group.name)}>
										<Pencil />
										Edit options
									</Button>
									<Button
										variant="ghost"
										size="icon-sm"
										onclick={() => removeGroup(row.group.name)}
										class="text-muted-foreground hover:text-destructive"
										aria-label="Remove {row.group.title}"
									>
										<Trash2 />
									</Button>
								</div>
							</Card.Header>
						</Card.Root>
					{:else}
						{@const item = row.item}
						{@const i = row.index}
						<Card.Root>
							<Card.Header class="pb-3">
								<div class="min-w-0 flex items-center gap-3">
									<Collapsible.Root class="min-w-0 flex-1">
										<div class="min-w-0 flex items-center gap-3">
											<Collapsible.Trigger>
												{#snippet child({ props })}
													<Button {...props} variant="ghost" size="icon-sm" class="text-muted-foreground" aria-label="Show details">
														<ChevronRight class="transition-transform [[data-state=open]_&]:rotate-90" />
													</Button>
												{/snippet}
											</Collapsible.Trigger>
											<label for="review-item-name-{i}" class="sr-only">Selection name</label>
											<Input
												id="review-item-name-{i}"
												type="text"
												value={item.customName}
												oninput={(e) => {
													const el = e.target as HTMLInputElement;
													// Feature versions name output columns: keep the name clean as typed
													if (item.kwargs) el.value = cleanVersionName(el.value);
													cart.updateItemName(i, el.value);
												}}
												aria-invalid={invalidNames.has(i) || undefined}
												aria-describedby={invalidNames.has(i) ? `review-item-name-error-${i}` : undefined}
												class="flex-1 font-bold"
											/>
											<span class="shrink-0 text-xs tabular-nums text-muted-foreground">
												{plural(entryColumns(item), 'column')}
											</span>
											<Button
												variant="ghost"
												size="sm"
												class="shrink-0 text-muted-foreground"
												onclick={() => editItem(item)}
											>
												<Pencil />
												Edit options
											</Button>
											<Button
												variant="ghost"
												size="icon-sm"
												onclick={() => removeItem(i)}
												class="text-muted-foreground hover:text-destructive"
												aria-label="Remove {item.customName || item.datasetTitle}"
											>
												<Trash2 />
											</Button>
										</div>
										{#if invalidNames.has(i)}
											<p id="review-item-name-error-{i}" class="mt-1 pl-11 text-xs text-destructive">
												{item.customName ? 'Another version already uses this name.' : 'Give this version a name.'}
												It names this version's columns in your results.
											</p>
										{/if}

										<Collapsible.Content class="mt-3 space-y-2 pl-7">
											{#if item.kwargs && item.customName !== item.datasetTitle}
												<p class="text-xs text-muted-foreground">{item.datasetTitle}</p>
											{/if}
											<DatasetEntryDetails
												extractTypes={item.extractTypes}
												resources={item.resources}
												resourceLabels={item.resourceLabels}
												kwargs={item.kwargs}
												detail={details[item.datasetName]}
											/>
										</Collapsible.Content>
									</Collapsible.Root>
								</div>
							</Card.Header>
						</Card.Root>
					{/if}
				{/each}
			</section>
			</div>
		</div>
	</div>
</div>
