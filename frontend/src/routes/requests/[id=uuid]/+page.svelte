<script lang="ts">
	import Seo from '#lib/components/layout/Seo.svelte';
	import BackButton from '#lib/components/layout/BackButton.svelte';
	import { page } from '$app/state';
	import { createShareLink, fetchDatasetDetail, fetchRequestDetail, fetchRequestRecipe, type DatasetDetail, type RequestDetail } from '#lib/api.js';
	import ShareLinkButton from '#lib/components/ShareLinkButton.svelte';
	import * as DropdownMenu from '#lib/components/ui/dropdown-menu/index.js';
	import * as Tooltip from '#lib/components/ui/tooltip/index.js';
	import DatasetEntryDetails from '#lib/components/datasets/DatasetEntryDetails.svelte';
	import { entryColumns } from '#lib/utils/outputColumns.js';
	import { Button } from '#lib/components/ui/button/index.js';
	import * as Card from '#lib/components/ui/card/index.js';
	import * as Collapsible from '#lib/components/ui/collapsible/index.js';
	import * as Alert from '#lib/components/ui/alert/index.js';
	import StatusBadge, { requestStatusMeaning } from '#lib/components/StatusBadge.svelte';
	import { Download, RefreshCw, ChevronDown, ChevronRight, CircleAlert, CopyPlus, ExternalLink, Link, Map } from '@lucide/svelte';
	import { features } from '#lib/stores/features.js';

	const TERMINAL_STATUSES = new Set([1, -2]);

	let request = $state<RequestDetail | null>(null);
	let loading = $state(true);
	let error = $state<string | null>(null);

	async function load() {
		loading = true;
		error = null;
		try {
			// The [id=uuid] route only matches with an id, so it is always set.
			request = await fetchRequestDetail(page.params.id as string);
		} catch (e) {
			error = e instanceof Error ? e.message : 'Failed to load request.';
		} finally {
			loading = false;
		}
	}

	$effect(() => { load(); });

	$effect(() => {
		if (!request || TERMINAL_STATUSES.has(request.status)) return;
		const interval = setInterval(load, 15000);
		return () => clearInterval(interval);
	});

	function fmt(dateStr: string | null) {
		if (!dateStr) return '—';
		return new Date(dateStr).toLocaleString();
	}

	/** A file size in bytes as "4.9 GB", "25 MB" */
	function formatSize(bytes: number) {
		const units = ['byte', 'kilobyte', 'megabyte', 'gigabyte', 'terabyte'];
		let value = bytes;
		let i = 0;
		while (value >= 1000 && i < units.length - 1) {
			value /= 1000;
			i++;
		}
		return new Intl.NumberFormat(undefined, {
			style: 'unit',
			unit: units[i],
			unitDisplay: 'short',
			maximumFractionDigits: value < 10 ? 1 : 0
		}).format(value);
	}

	let featureCount = $derived(request?.data?.feature_ids?.length ?? 0);

	const plural = (n: number, word: string) => `${n.toLocaleString()} ${word}${n === 1 ? '' : 's'}`;
	// Requests don't store how many boundary sets they used; the saved summary
	// says "N boundary sets" (or, before Nov 2026, "N boundary collections")
	// when there were several.
	let boundarySets = $derived.by(() => {
		const m = request?.data?.selection_detail?.match(/(\d+) boundary (?:sets?|collections?)/);
		return m ? Number(m[1]) : 1;
	});
	let boundarySummary = $derived(
		request?.data?.is_custom_boundary
			? `${plural(featureCount, 'feature')} in a custom boundary`
			: `${plural(featureCount, 'feature')} across ${boundarySets === 1 ? '1 boundary set' : `${boundarySets} boundary sets`}`
	);

	// Each stored dataset as the column helper and details component read it
	const entries = $derived(
		(request?.data?.datasets ?? []).map((d) => ({
			...d,
			source: { kwargs: d.kwargs ?? undefined, extractTypes: d.extract_types ?? [], resources: d.resources ?? [] }
		}))
	);
	let totalColumns = $derived(entries.reduce((n, e) => n + entryColumns(e.source), 0));

	// Dataset definitions, for titles, display names and filter details
	let details = $state<Record<string, DatasetDetail>>({});
	$effect(() => {
		for (const name of new Set(entries.map((e) => e.dataset_name))) {
			if (details[name]) continue;
			fetchDatasetDetail(name)
				.then((d) => (details = { ...details, [name]: d }))
				.catch(() => {});
		}
	});

	// "Duplicate request" (GEO-126, GEO-146): this request's share link
	// (/s/<id>), the link to its boundaries, datasets and options that the
	// request builder's Copy share link makes. Open in a new tab opens it, so
	// the request being built in this tab is left alone; Copy link copies it
	// for someone else to start their own from. The same recipe always gives
	// the same link, so it's made when the menu opens, and opening it is a
	// plain link (a tab opened after waiting on a request would be blocked).
	let shareUrl = $state<string | null>(null);
	let sharePromise: Promise<string> | null = null;
	let dupCopied = $state(false);
	let dupManual = $state<string | null>(null); // shown when the clipboard wasn't available
	let dupError = $state<string | null>(null);
	let dupTimer: ReturnType<typeof setTimeout> | undefined;

	function ensureShareLink(): Promise<string> {
		if (!request) return Promise.reject(new Error('No request'));
		dupError = null;
		sharePromise ??= fetchRequestRecipe(request.id)
			.then(({ recipe }) => createShareLink(recipe))
			.then(({ path }) => (shareUrl = new URL(path, window.location.origin).toString()));
		sharePromise.catch((e) => {
			sharePromise = null; // try again next time
			dupError = e instanceof Error ? e.message : "The link couldn't be created.";
		});
		return sharePromise;
	}

	// Visualize Data: the request's share link, opened on the Map & Visualize
	// step. A new tab starts with no request in progress, so nothing is
	// replaced. The tab opens on the click, before the link exists, or a
	// popup blocker would stop it.
	let vizError = $state<string | null>(null);
	async function openOnMap() {
		vizError = null;
		const tab = window.open('about:blank', '_blank');
		try {
			const link = await ensureShareLink();
			const url = `${link}?to=visualize`;
			if (tab) {
				tab.opener = null;
				tab.location.href = url;
			} else {
				window.location.href = url;
			}
		} catch {
			tab?.close();
			vizError = dupError ?? "The map couldn't be opened.";
		}
	}

	async function copyDuplicateLink() {
		dupManual = null;
		let link: string;
		try {
			link = await ensureShareLink();
		} catch {
			return; // dupError says why
		}
		try {
			await navigator.clipboard.writeText(link);
			dupCopied = true;
			clearTimeout(dupTimer);
			dupTimer = setTimeout(() => (dupCopied = false), 3000);
		} catch {
			dupManual = link;
		}
	}

	function formatOperation(op: { type: string; params: Record<string, unknown> }): string {
		if (op.type === 'buffer') return `Buffer — ${op.params.distance ?? ''} ${op.params.units ?? 'km'}`;
		if (op.type === 'simplify') return `Simplify — tolerance ${op.params.tolerance ?? ''}°`;
		if (op.type === 'union') return 'Union features';
		return op.type;
	}
</script>

<Seo title="Request" noindex />

<div class="container mx-auto max-w-2xl px-4 py-8">
	<div class="mb-6">
		<BackButton fallback="/requests" />
	</div>

	{#if loading && !request}
		<p class="text-muted-foreground">Loading…</p>
	{:else if error}
		<h1 class="mb-2 text-h3">Request unavailable</h1>
		<p class="text-danger-text" role="alert">{error}</p>
	{:else if request}
		<div class="space-y-4">

			<!-- Header -->
			<div class="card-surface p-6">
				<div class="flex items-start justify-between gap-4">
					<div>
						<h1 class="text-h3">{request.name || 'Unnamed Request'}</h1>
						<p class="mt-0.5 text-xs text-muted-foreground">ID: <span class="font-ui font-bold">{request.id}</span></p>
					</div>
					<div class="flex items-center gap-2">
						<StatusBadge meaning={requestStatusMeaning(request.status)}>
							{request.status_label}
						</StatusBadge>
						{#if !TERMINAL_STATUSES.has(request.status)}
							<Button variant="ghost" size="icon-sm" onclick={load} class="text-muted-foreground" aria-label="Refresh status">
								<RefreshCw />
							</Button>
						{/if}
					</div>
				</div>

				<div class="mt-4 grid grid-cols-2 gap-3 text-sm">
					<div>
						<p class="text-xs font-bold text-muted-foreground">Submitted</p>
						<p>{fmt(request.submit_time)}</p>
					</div>
					<div>
						<p class="text-xs font-bold text-muted-foreground">Completed</p>
						<p>{fmt(request.complete_time)}</p>
					</div>
				</div>

				<!-- A link to this page: access is by its id, so anyone with it can see
				     the request and download its results -->
				<ShareLinkButton
					class="mt-4"
					url={`/requests/${request.id}`}
					label="Copy results link"
					hint="Copies a link to this page, where anyone with it can see this request's status and download its results"
				/>

				{#if request.download_url}
					<Alert.Root variant="success" role="status" class="mt-4 p-4">
						<Alert.Title class="mb-2">Your data is ready to download.</Alert.Title>
						<Alert.Description class="flex flex-col gap-3">
							<div class="flex flex-wrap gap-2">
								<Button href={request.download_url} target="_blank" rel="noopener noreferrer">
									<Download />
									Download Results
								</Button>
								{#if request.features_url}
									<Button variant="outline" href={request.features_url}>
										<Download />
										Download GeoPackage{#if request.features_size != null}&nbsp;<span class="text-muted-foreground">({formatSize(request.features_size)})</span>{/if}
									</Button>
								{/if}
								{#if request.visualization_url}
									<Button variant="outline" onclick={openOnMap}>
										<Map />
										Visualize Data
									</Button>
								{/if}
								{#if request.documentation_url}
									<Button variant="outline" href={request.documentation_url} target="_blank" rel="noopener noreferrer">
										Read Documentation
									</Button>
								{/if}
							</div>
							{#if request.features_url}
								<p class="text-sm text-muted-foreground">
									The GeoPackage has your features' boundaries, for mapping your results in GIS software. It's a separate download from the results zip.
								</p>
							{/if}
							<div class="flex flex-col gap-2">
								<div class="flex flex-wrap items-center gap-2">
									<span class="text-sm font-medium">Reshape results:</span>
									<Button variant="outline" size="sm" href={`/api/analytics/requests/${request.id}/reshape/?shape=long`}>
										<Download />
										Long CSV
									</Button>
									<Button variant="outline" size="sm" href={`/api/analytics/requests/${request.id}/reshape/?shape=panel`}>
										<Download />
										Panel CSV
									</Button>
								</div>
								<p class="text-sm text-muted-foreground">
									Long: one row per value, with its dataset, date and measure. Panel: one row per feature per year or month, with a column per dataset measure.
								</p>
							</div>
							{#if vizError}
								<p class="text-sm text-destructive" role="alert">{vizError}</p>
							{/if}
							{#if $features.has('notebook_export')}
								<div class="flex items-center gap-2">
									<a href={`/api/visualize/request/${request.id}/export/?format=colab`} target="_blank" rel="noopener noreferrer">
										<img src="https://colab.research.google.com/assets/colab-badge.svg" alt="Open In Colab" />
									</a>
									<a href={`/api/visualize/request/${request.id}/export/?format=marimo`} target="_blank" rel="noopener noreferrer">
										<img src="https://marimo.io/molab-shield.svg" alt="Open in molab" />
									</a>
								</div>
							{/if}
						</Alert.Description>
					</Alert.Root>
				{:else if request.status_label === 'completed'}
					<p class="mt-4 text-sm text-muted-foreground">Your data is ready. Check your email for a download link.</p>
				{:else if request.status !== -2}
					<p class="mt-4 text-sm text-muted-foreground">Your request is being processed. You'll receive an email when it's ready.</p>
				{/if}

				{#if request.status === -2}
					<Alert.Root variant="destructive" class="mt-4">
						<CircleAlert />
						<Alert.Description>
							This request encountered an error during processing. Please contact support if this persists.
						</Alert.Description>
					</Alert.Root>
				{/if}

				<div class="mt-4 flex min-w-0 flex-wrap items-center gap-x-3 gap-y-2">
					{#if request.data?.is_custom_boundary}
						<!-- Unavailable, but still focusable (aria-disabled) so its tooltip
						     says why -->
						<Tooltip.Root>
							<Tooltip.Trigger>
								{#snippet child({ props })}
									<Button {...props} variant="outline" size="sm" aria-disabled="true" class="cursor-not-allowed opacity-50">
										<CopyPlus />
										Duplicate request
									</Button>
								{/snippet}
							</Tooltip.Trigger>
							<Tooltip.Content>Requests with a custom upload can't be duplicated.</Tooltip.Content>
						</Tooltip.Root>
					{:else}
						<DropdownMenu.Root onOpenChange={(open) => open && ensureShareLink().catch(() => {})}>
							<DropdownMenu.Trigger>
								{#snippet child({ props })}
									<Button {...props} variant="outline" size="sm">
										<CopyPlus />
										Duplicate request
										<ChevronDown />
									</Button>
								{/snippet}
							</DropdownMenu.Trigger>
							<DropdownMenu.Content align="start" class="w-72">
								{#if shareUrl}
									<DropdownMenu.Item>
										{#snippet child({ props })}
											<a {...props} href={shareUrl} target="_blank" rel="noopener">
												<ExternalLink />
												<span class="flex flex-col">
													<span>Open in a new tab</span>
													<span class="text-xs text-muted-foreground">Change it and submit it as a new request</span>
												</span>
											</a>
										{/snippet}
									</DropdownMenu.Item>
								{:else}
									<DropdownMenu.Item disabled>
										<ExternalLink />
										<span class="flex flex-col">
											<span>Open in a new tab</span>
											<span class="text-xs text-muted-foreground">{dupError ? "The link couldn't be created" : 'Preparing the link…'}</span>
										</span>
									</DropdownMenu.Item>
								{/if}
								<DropdownMenu.Item onSelect={copyDuplicateLink}>
									<Link />
									<span class="flex flex-col">
										<span>Copy link</span>
										<span class="text-xs text-muted-foreground">Anyone with it can start their own copy</span>
									</span>
								</DropdownMenu.Item>
							</DropdownMenu.Content>
						</DropdownMenu.Root>
						<span class="text-xs text-muted-foreground" role="status">{dupCopied ? 'Link copied' : ''}</span>
						{#if dupManual}
							<a href={dupManual} title="Copy this link" class="min-w-0 truncate text-xs text-link underline select-all hover:text-link-hover">{dupManual}</a>
						{/if}
						{#if dupError}
							<p class="min-w-0 truncate text-xs text-danger-text" role="alert" title={dupError}>{dupError}</p>
						{/if}
					{/if}
				</div>
			</div>

			<!-- Geographic selection -->
			{#if request.data?.selection_label}
				<Card.Root>
					<Card.Header class="pb-3">
						<p class="text-xs font-bold text-muted-foreground">
							{request.data.is_custom_boundary ? 'Custom Boundary' : 'Geographic Selection'}
						</p>
						<!-- Wrapped, not truncated: a hover title was the only way to read the rest -->
						<p class="mt-1 font-bold break-words">{request.data.selection_label}</p>
						{#if request.data.selection_detail}
							<p class="truncate text-sm text-muted-foreground">{request.data.selection_detail}</p>
						{/if}
						{#if featureCount > 0}
							<p class="mt-0.5 text-xs text-muted-foreground">{boundarySummary}</p>
						{/if}
						{#if request.data.boundary_operations?.length}
							<div class="mt-2 border-t pt-2">
								<p class="text-xs font-bold text-muted-foreground">
									Operations applied ({request.data.boundary_operations.length})
								</p>
								<ol class="mt-1 space-y-0.5 pl-4 text-xs text-muted-foreground list-decimal">
									{#each request.data.boundary_operations as op}
										<li>{formatOperation(op)}</li>
									{/each}
								</ol>
							</div>
						{/if}
					</Card.Header>
				</Card.Root>
			{/if}

			<!-- Dataset items -->
			{#if entries.length > 0}
				<div class="space-y-3">
					<p class="text-xs text-muted-foreground">
						{plural(totalColumns, 'column')} across {plural(entries.length, 'dataset selection')}
					</p>
					{#each entries as item, i (i)}
						{@const title = details[item.dataset_name]?.title ?? item.dataset_name}
						<Card.Root>
							<Card.Header class="pb-3">
								<Collapsible.Root class="min-w-0">
									<div class="min-w-0 flex items-center gap-3">
										<Collapsible.Trigger>
											{#snippet child({ props })}
												<Button {...props} variant="ghost" size="icon-sm" class="text-muted-foreground" aria-label="Show details for {item.name ?? title}">
													<ChevronRight class="transition-transform [[data-state=open]_&]:rotate-90" />
												</Button>
											{/snippet}
										</Collapsible.Trigger>
										<div class="min-w-0 flex-1">
											<p class="truncate text-sm font-bold">{item.name ?? title}</p>
											{#if item.name}<p class="truncate text-xs text-muted-foreground">{title}</p>{/if}
										</div>
										<span class="shrink-0 text-xs tabular-nums text-muted-foreground">
											{plural(entryColumns(item.source), 'column')}
										</span>
									</div>

									<Collapsible.Content class="mt-3 pl-7">
										<DatasetEntryDetails
											extractTypes={item.extract_types}
											resources={item.resources}
											resourceLabels={item.resource_labels}
											kwargs={item.kwargs}
											detail={details[item.dataset_name]}
										/>
									</Collapsible.Content>
								</Collapsible.Root>
							</Card.Header>
						</Card.Root>
					{/each}
				</div>
			{/if}

		</div>
	{/if}
</div>
