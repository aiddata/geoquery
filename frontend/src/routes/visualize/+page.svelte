<script lang="ts">
	import Seo from '#lib/components/layout/Seo.svelte';
	import { onMount, onDestroy, untrack } from 'svelte';
	import { get } from 'svelte/store';
	import * as maplibregl from 'maplibre-gl';
	import '#lib/map/maplibreWorker.js';
	import 'maplibre-gl/dist/maplibre-gl.css';
	import * as Alert from '#lib/components/ui/alert/index.js';
	import * as Select from '#lib/components/ui/select/index.js';
	import { Button } from '#lib/components/ui/button/index.js';
	import { Checkbox } from '#lib/components/ui/checkbox/index.js';
	import RequestPanel from '#lib/components/layout/RequestPanel.svelte';
	import DetailBack from '#lib/components/layout/DetailBack.svelte';
	import MapLegend from '#lib/components/viz/MapLegend.svelte';
	import { currentStep } from '#lib/stores/ui.js';
	import { cart } from '#lib/stores/cart.js';
	import { selection, selectionFcIds } from '#lib/stores/selection.js';
	import { canVisualize, visualizeStepOffered } from '#lib/stores/visualize.js';
	import { openDetail } from '#lib/stepDetail.js';
	import { requestDatasets } from '#lib/utils/requestDatasets.js';
	import { basemapStyle, followTheme } from '#lib/map/basemap.js';
	import { addChoroplethLayers, refreshChoroplethTheme, fcFillId, fcLineId, fcSourceId } from '#lib/map/choropleth.js';
	import { exportMapImage as drawMapExport } from '#lib/map/exportMapImage.js';
	import { protomapsApiKey } from '#lib/map/protomapsKey.js';
	import { resolvedTheme } from '#lib/stores/theme.js';
	import { boundaryTileUrl, fetchFeatureIds, fetchSelectionData, type SelectionPayload } from '#lib/api.js';
	import {
		PALETTES, DEFAULT_PALETTE, NO_VALUE_COLOR, quantileBreaks, equalBreaks, buildColorExpression,
		fmt, prettyColumn, escapeHtml, computeStats
	} from '#lib/viz.js';
	import { AlertCircle, ChartColumn, Download, Map as MapIcon } from '@lucide/svelte';

	// The fourth request step (beta): the boundaries and datasets chosen in the
	// first two, on the map, before (or instead of) submitting them. The panel
	// holds the styling; the map is the step's main area. Only what has already
	// been computed can be shown: the rest arrives once the request is
	// submitted, and the panel says so.
	onMount(() => currentStep.set('visualize'));

	// ── Data for the selection and cart ───────────────────────────────────────
	let data = $state<SelectionPayload | null>(null);
	let loading = $state(false);
	let loadError = $state('');

	// Boundaries are saved as they're picked, so a whole boundary set's
	// features may not be resolved yet (a reload, say): resolve them here,
	// as Review does.
	$effect(() => {
		if (!$selection || $selection.resolvedFeatureIds.length > 0) return;
		const fcIds = $selectionFcIds;
		if (!fcIds.length) return;
		fetchFeatureIds(fcIds)
			.then((ids) => selection.setResolvedFeatureIds(ids))
			.catch(console.error);
	});

	// Refetched whenever the selection or the cart changes
	const query = $derived.by(() => {
		if (!$canVisualize || !$selection?.resolvedFeatureIds.length) return null;
		return {
			fcIds: $selectionFcIds,
			featureIds: $selection.resolvedFeatureIds,
			datasets: requestDatasets($cart)
		};
	});

	// Compared as text, so the store re-emitting the same selection doesn't refetch
	const queryKey = $derived(query ? JSON.stringify(query) : null);

	// The first load asks for whatever isn't computed yet to be queued, at
	// the priority a submitted request gets; then the page polls, more slowly
	// as it goes, until nothing is pending, filling the map in as results land.
	const POLL_FIRST_MS = 3000;
	const POLL_MAX_MS = 15000;

	$effect(() => {
		const key = queryKey;
		if (!key || !$visualizeStepOffered) return;
		const q = JSON.parse(key) as NonNullable<typeof query>;
		let cancelled = false;
		let timer: ReturnType<typeof setTimeout> | undefined;
		loading = true;
		loadError = '';

		const load = async (compute: boolean, wait: number) => {
			try {
				const result = await fetchSelectionData({ ...q, compute });
				if (cancelled) return;
				data = result;
				if (!activeColumn || !result.columns.includes(activeColumn)) {
					activeColumn = result.columns[0] ?? null;
					popupColumns = activeColumn ? new Set([activeColumn]) : new Set();
				}
				if (result.progress.pending > 0) {
					timer = setTimeout(() => load(false, Math.min(wait * 1.5, POLL_MAX_MS)), wait);
				}
			} catch (e) {
				if (!cancelled) loadError = e instanceof Error ? e.message : 'The data could not be loaded.';
			} finally {
				if (!cancelled) loading = false;
			}
		};
		void load(true, POLL_FIRST_MS);
		return () => {
			cancelled = true;
			clearTimeout(timer);
		};
	});

	// Columns that only some features have a value for
	const partialCols = $derived.by(() => {
		const partial = new Set<string>();
		if (!data) return partial;
		const records = Object.values(data.features);
		for (const col of data.columns) {
			const missing = records.filter((f) => f[col] === null || f[col] === undefined).length;
			if (missing > 0 && missing < records.length) partial.add(col);
		}
		return partial;
	});

	// ── Styling ───────────────────────────────────────────────────────────────
	let activeColumn = $state<string | null>(null);
	// Shown in the popup beside the mapped column
	let popupColumns = $state<Set<string>>(new Set());
	let currentPalette = $state<string>(DEFAULT_PALETTE);
	let currentMethod = $state<'quantile' | 'equal' | 'jenks'>('quantile');
	let currentBreaks = $state<number[] | null>(null);
	let stats = $state<{ min: number; max: number; mean: number; n: number } | null>(null);

	const METHOD_LABELS = {
		quantile: 'Quantile',
		equal: 'Equal interval',
		jenks: 'Natural Breaks (Jenks)'
	} as const;

	function togglePopupColumn(col: string, checked: boolean) {
		const next = new Set(popupColumns);
		if (checked) next.add(col);
		else next.delete(col);
		popupColumns = next;
	}

	function mapColumn(col: string) {
		activeColumn = col;
		popupColumns = new Set([...popupColumns, col]);
	}

	// ── Map ───────────────────────────────────────────────────────────────────
	let mapContainer = $state<HTMLDivElement>();
	let map: maplibregl.Map | null = null;
	let mapReady = $state(false);
	let fcOnMap = $state<string[]>([]);
	let fittedExtent = '';
	let activeTab = $state<'map' | 'charts'>('map');
	let popup: maplibregl.Popup | null = null;
	let stopTheme: (() => void) | undefined;
	const loadChartPanel = () => import('#lib/components/viz/ChartPanel.svelte');

	onMount(async () => {
		const key = await protomapsApiKey();
		if (!mapContainer) return;
		map = new maplibregl.Map({
			container: mapContainer,
			canvasContextAttributes: { preserveDrawingBuffer: true },
			style: basemapStyle(get(resolvedTheme), key),
			center: [0, 20],
			zoom: 2
		});
		map.on('load', () => (mapReady = true));
		stopTheme = followTheme(map, key, () => {
			if (map) refreshChoroplethTheme(map, fcOnMap);
		});
	});

	onDestroy(() => {
		stopTheme?.();
		popup?.remove();
		map?.remove();
		map = null;
	});

	// The selection's boundary sets as layers, showing only its features
	$effect(() => {
		if (!mapReady || !map || !data) return;
		const m = map;
		const wanted = data.fc_names;
		// The layers already there; read untracked, as this effect sets them
		const previous = untrack(() => fcOnMap);
		for (const fc of previous.filter((name) => !wanted.includes(name))) {
			if (m.getLayer(fcFillId(fc))) m.removeLayer(fcFillId(fc));
			if (m.getLayer(fcLineId(fc))) m.removeLayer(fcLineId(fc));
			if (m.getSource(fcSourceId(fc))) m.removeSource(fcSourceId(fc));
		}
		for (const fc of wanted) {
			if (!m.getSource(fcSourceId(fc))) {
				addChoroplethLayers(m, fc, boundaryTileUrl(fc));
				bindHover(fc);
			}
			const ids = Object.entries(data.features)
				.filter(([, f]) => f.fc === fc)
				.map(([id]) => parseInt(id));
			const filter: maplibregl.FilterSpecification = ['in', ['get', 'id'], ['literal', ids]];
			m.setFilter(fcFillId(fc), filter);
			m.setFilter(fcLineId(fc), filter);
		}
		fcOnMap = [...wanted];
		// Fit to the selection when it changes, not each time a poll brings
		// in more results
		const extent = JSON.stringify(data.bbox);
		if (data.bbox && extent !== fittedExtent) {
			const [w, s, e, n] = data.bbox;
			m.fitBounds([[w, s], [e, n]], { padding: 40, maxZoom: 10, duration: 0 });
			fittedExtent = extent;
		}
	});

	function bindHover(fc: string) {
		if (!map) return;
		const m = map;
		let hovered: number | null = null;
		m.on('mousemove', fcFillId(fc), (e) => {
			const feature = e.features?.[0];
			if (!feature) return;
			const id = feature.id as number;
			if (hovered !== null && hovered !== id)
				m.setFeatureState({ source: fcSourceId(fc), sourceLayer: fc, id: hovered }, { hover: false });
			hovered = id;
			m.setFeatureState({ source: fcSourceId(fc), sourceLayer: fc, id }, { hover: true });
			const record = data?.features[String(feature.properties?.id ?? id)];
			if (!record) return;
			popup ??= new maplibregl.Popup({ closeButton: false, closeOnClick: false, maxWidth: '300px' });
			popup.setLngLat(e.lngLat).setHTML(popupHtml(record)).addTo(m);
		});
		m.on('mouseleave', fcFillId(fc), () => {
			if (hovered !== null) m.setFeatureState({ source: fcSourceId(fc), sourceLayer: fc, id: hovered }, { hover: false });
			hovered = null;
			popup?.remove();
			popup = null;
		});
	}

	function popupHtml(record: { name: string; fc: string; [k: string]: unknown }): string {
		const lines = [
			`<div class="popup-name">${escapeHtml(record.name)}</div>`,
			`<div class="popup-fc">${escapeHtml(record.fc)}</div>`
		];
		for (const col of popupColumns) {
			const value = record[col];
			const meta = [data?.col_dataset_titles[col], data?.col_temporal[col]].filter(Boolean).join(' · ');
			if (meta) lines.push(`<div class="popup-desc">${escapeHtml(meta)}</div>`);
			lines.push(
				`<div class="popup-row${col === activeColumn ? ' popup-row-active' : ''}"><span class="popup-col">${escapeHtml(prettyColumn(col))}</span><span class="popup-val">${escapeHtml(value === null || value === undefined ? '—' : String(value))}</span></div>`
			);
		}
		return lines.join('');
	}

	async function applyColors() {
		if (!map || !mapReady) return;
		const m = map;
		const paintAll = (color: string) => {
			for (const fc of fcOnMap) if (m.getLayer(fcFillId(fc))) m.setPaintProperty(fcFillId(fc), 'fill-color', color);
		};
		const values = data && activeColumn
			? Object.values(data.features)
					.map((f) => f[activeColumn!])
					.filter((v) => v !== null && v !== undefined && !isNaN(Number(v)))
					.map(Number)
			: [];
		if (!data || !activeColumn || values.length === 0) {
			stats = null;
			currentBreaks = null;
			paintAll(NO_VALUE_COLOR);
			return;
		}
		let breaks: number[];
		if (currentMethod === 'quantile') breaks = quantileBreaks(values, 5);
		else if (currentMethod === 'equal') breaks = equalBreaks(values, 5);
		else breaks = (await import('simple-statistics')).jenks(values, 5) as number[];
		const palette = PALETTES[currentPalette].colors;
		for (const fc of fcOnMap) {
			if (!m.getLayer(fcFillId(fc))) continue;
			const expr = buildColorExpression(fc, activeColumn, breaks, palette, data.features);
			m.setPaintProperty(fcFillId(fc), 'fill-color', expr as maplibregl.ExpressionSpecification);
		}
		currentBreaks = breaks;
		stats = computeStats(values);
	}

	$effect(() => {
		void activeColumn; void currentPalette; void currentMethod; void fcOnMap; void data;
		if (mapReady) void applyColors();
	});

	// The canvas has no size while the charts cover it: resize on return
	$effect(() => {
		if (activeTab === 'map' && mapReady) requestAnimationFrame(() => map?.resize());
	});

	function saveImage() {
		if (!map) return;
		const date = new Date().toISOString().slice(0, 10);
		void drawMapExport(map, {
			title: data?.fc_names.join(', ') || 'GeoQuery',
			columnLabel: activeColumn ? prettyColumn(activeColumn) : null,
			palette: PALETTES[currentPalette].colors,
			breaks: currentBreaks,
			stats,
			filename: `geoquery-${(activeColumn ?? 'map').replace(/[^\w.-]+/g, '_')}-${date}.png`
		});
	}
</script>

<Seo title="Map & Visualize" noindex />

<div class="flex h-[calc(100dvh-var(--header-height,8rem))]">
	<RequestPanel active="visualize" fill>
		{#if !$visualizeStepOffered}
			<p class="text-sm text-muted-foreground">Mapping your selection is in beta and isn't available to everyone yet.</p>
		{:else if !$canVisualize}
			<p class="text-sm text-muted-foreground">
				Select boundaries and add at least one dataset, and they'll be mapped here.
			</p>
		{:else if loading && !data}
			<p class="text-sm text-muted-foreground">Loading the data for your selection…</p>
		{:else if loadError}
			<Alert.Root variant="destructive">
				<AlertCircle />
				<Alert.Description>{loadError}</Alert.Description>
			</Alert.Root>
		{:else if data}
			<Button size="sm" variant="outline" class="self-start md:hidden" onclick={openDetail}>
				<MapIcon />
				Show map
			</Button>

			{#if data.progress.pending > 0}
				{@const pct = data.progress.total ? Math.round((100 * data.progress.done) / data.progress.total) : 0}
				<div class="space-y-1.5" role="status">
					<p class="flex items-center justify-between gap-2 text-sm">
						<span class="font-bold text-foreground">Computing your data…</span>
						<span class="text-xs tabular-nums text-muted-foreground"
							>{data.progress.done.toLocaleString()} of {data.progress.total.toLocaleString()}</span
						>
					</p>
					<div class="h-1.5 overflow-hidden rounded-full bg-muted">
						<div class="h-full rounded-full bg-primary transition-[width] duration-500" style:width="{pct}%"></div>
					</div>
					<p class="text-xs text-muted-foreground">
						The map fills in as results are ready. You don't need to submit a request to see them.
					</p>
				</div>
			{/if}
			{#if data.progress.failed > 0}
				<p class="flex items-center gap-1.5 text-xs text-warning-text">
					<AlertCircle class="size-3.5 shrink-0" aria-hidden="true" />
					{data.progress.failed.toLocaleString()} result{data.progress.failed === 1 ? '' : 's'} couldn't be computed; those
					features show as grey.
				</p>
			{/if}

			{#if data.columns.length === 0}
				{#if data.progress.pending === 0}
					<p class="text-sm text-muted-foreground">There's no data for these boundaries and datasets.</p>
				{/if}
			{:else}
				<section class="flex min-h-0 flex-col gap-1.5" aria-labelledby="viz-columns">
					<h2 id="viz-columns" class="panel-title">Data</h2>
					<p class="text-xs text-muted-foreground">Click a column to map it; tick it to show it when you hover.</p>
					{#if partialCols.size > 0}
						<p class="flex items-center gap-1.5 text-xs text-warning-text">
							<AlertCircle class="size-3.5 shrink-0" aria-hidden="true" />
							Some columns only have values for some features; the rest are grey.
						</p>
					{/if}
					<div class="min-h-24 flex-1 space-y-2 overflow-y-auto rounded-md border p-1.5">
						{#each Object.entries(data.col_groups) as [group, cols] (group)}
							<div>
								<p class="px-1 text-xs font-bold text-muted-foreground">
									{data.col_dataset_titles[cols[0]] ?? group}{#if data.col_temporal[cols[0]]}<span class="font-normal"> · {data.col_temporal[cols[0]]}</span>{/if}
								</p>
								{#each cols as col (col)}
									<div class="col-row {activeColumn === col ? 'col-row-active' : ''}">
										<Checkbox
											checked={popupColumns.has(col)}
											onCheckedChange={(checked) => togglePopupColumn(col, checked)}
											aria-label="Show {prettyColumn(col)} on hover"
										/>
										<button
											type="button"
											class="col-name flex-1 text-left"
											onclick={() => mapColumn(col)}
											title={data.col_filter_desc?.[col] || data.col_descriptions[col] || col}
										>{prettyColumn(col)}</button>
										{#if partialCols.has(col)}
											<AlertCircle class="size-3.5 shrink-0 text-warning-text" aria-label="Values for some features only" />
										{/if}
										{#if activeColumn === col}<span class="active-badge">map</span>{/if}
									</div>
								{/each}
							</div>
						{/each}
					</div>
				</section>

				<div class="grid grid-cols-2 gap-2">
					<div>
						<div class="panel-title" id="palette-label">Colors</div>
						<Select.Root type="single" bind:value={currentPalette}>
							<Select.Trigger size="sm" class="w-full" aria-labelledby="palette-label">
								{PALETTES[currentPalette].label}
							</Select.Trigger>
							<Select.Content>
								{#each Object.entries(PALETTES) as [key, p] (key)}
									<Select.Item value={key} label={p.label} />
								{/each}
							</Select.Content>
						</Select.Root>
					</div>
					<div>
						<div class="panel-title" id="method-label">Classes</div>
						<Select.Root type="single" value={currentMethod} onValueChange={(v) => (currentMethod = v as typeof currentMethod)}>
							<Select.Trigger size="sm" class="w-full" aria-labelledby="method-label">
								{METHOD_LABELS[currentMethod]}
							</Select.Trigger>
							<Select.Content>
								{#each Object.entries(METHOD_LABELS) as [key, label] (key)}
									<Select.Item value={key} {label} />
								{/each}
							</Select.Content>
						</Select.Root>
					</div>
				</div>

				<div class="stats-grid">
					<div><div class="stat-label">Min</div><div class="stat-value">{stats ? fmt(stats.min) : '—'}</div></div>
					<div><div class="stat-label">Max</div><div class="stat-value">{stats ? fmt(stats.max) : '—'}</div></div>
					<div><div class="stat-label">Mean</div><div class="stat-value">{stats ? fmt(stats.mean) : '—'}</div></div>
					<div><div class="stat-label">Features</div><div class="stat-value">{stats?.n ?? '—'}</div></div>
				</div>
			{/if}

			{#if data.unavailable.length > 0}
				<p class="rounded-md bg-band p-2.5 text-xs text-muted-foreground" role="note">
					<strong class="text-foreground">Only after submitting:</strong>
					{data.unavailable.join(', ')}, which use your own filters.
				</p>
			{/if}
		{/if}
	</RequestPanel>

	<div class="step-main relative flex min-w-0 flex-1 flex-col">
		<DetailBack label="Styling" class="absolute left-4 top-14 z-20 shadow-card" />
		<!-- Map or charts of the same data -->
		<div class="flex items-center justify-end gap-1 border-b bg-card px-3 py-1.5">
			<Button
				variant="ghost"
				size="sm"
				onclick={() => (activeTab = 'map')}
				aria-pressed={activeTab === 'map'}
				class={activeTab === 'map' ? 'bg-muted text-foreground' : 'text-muted-foreground'}
			>
				<MapIcon />
				Map
			</Button>
			<Button
				variant="ghost"
				size="sm"
				onclick={() => (activeTab = 'charts')}
				aria-pressed={activeTab === 'charts'}
				disabled={!data || data.columns.length === 0}
				class={activeTab === 'charts' ? 'bg-muted text-foreground' : 'text-muted-foreground'}
			>
				<ChartColumn />
				Charts
			</Button>
			<span class="mx-1 h-5 w-px bg-border" aria-hidden="true"></span>
			<Button variant="ghost" size="sm" onclick={saveImage} disabled={!mapReady || activeTab !== 'map'} title="Save the map as a PNG">
				<Download />
				Save image
			</Button>
		</div>
		<div class="relative min-h-0 flex-1">
			<div bind:this={mapContainer} class="h-full w-full {activeTab !== 'map' ? 'invisible pointer-events-none' : ''}"></div>
			{#if activeTab === 'map' && currentBreaks && activeColumn}
				<div class="card-surface absolute bottom-6 left-3 z-10 w-56 p-3">
					<p class="mb-1.5 truncate text-sm font-bold text-foreground" title={prettyColumn(activeColumn)}>
						{prettyColumn(activeColumn)}
					</p>
					<MapLegend palette={PALETTES[currentPalette].colors} breaks={currentBreaks} />
				</div>
			{/if}
			{#if activeTab === 'charts' && data}
				<div class="absolute inset-0 z-10 overflow-auto bg-background">
					{#await loadChartPanel() then { default: ChartPanel }}
						<ChartPanel {data} />
					{/await}
				</div>
			{/if}
		</div>
	</div>
</div>

<style>
	.panel-title {
		font-family: var(--font-heading);
		font-size: var(--text-sm);
		font-weight: 700;
		color: var(--foreground);
		margin-bottom: 4px;
	}
	.col-row {
		display: flex;
		align-items: center;
		gap: 6px;
		padding: 2px 4px;
		border-radius: 4px;
		font-size: var(--text-sm);
	}
	.col-row:hover { background: var(--muted); }
	.col-row-active { background: var(--accent); }
	.col-name {
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		color: var(--foreground);
		cursor: pointer;
	}
	.active-badge {
		font-family: var(--font-ui);
		font-size: var(--text-xs);
		font-weight: 700;
		line-height: 1.4;
		color: var(--primary-foreground);
		background: var(--primary);
		border-radius: 9999px;
		padding: 0 6px;
		flex-shrink: 0;
	}
	.stats-grid {
		display: grid;
		grid-template-columns: repeat(4, 1fr);
		gap: 6px;
	}
	.stat-label { font-size: var(--text-xs); color: var(--muted-foreground); }
	.stat-value {
		font-family: var(--font-ui);
		font-size: var(--text-sm);
		font-weight: 700;
		color: var(--foreground);
		font-variant-numeric: tabular-nums;
	}
</style>
