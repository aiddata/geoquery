<script lang="ts">
	import Seo from '#lib/components/layout/Seo.svelte';
	import Loading from '#lib/components/layout/Loading.svelte';
	import { onMount, onDestroy, untrack } from 'svelte';
	import { SvelteSet } from 'svelte/reactivity';
	import { page } from '$app/state';
	import { goToStep } from '#lib/steps.js';
	import { get } from 'svelte/store';
	import * as maplibregl from 'maplibre-gl';
	import '#lib/map/maplibreWorker.js';
	import 'maplibre-gl/dist/maplibre-gl.css';
	import * as Alert from '#lib/components/ui/alert/index.js';
	import { Button } from '#lib/components/ui/button/index.js';
	import { Checkbox } from '#lib/components/ui/checkbox/index.js';
	import RequestPanel from '#lib/components/layout/RequestPanel.svelte';
	import DetailBack from '#lib/components/layout/DetailBack.svelte';
	import MapLegend from '#lib/components/viz/MapLegend.svelte';
	import { currentStep } from '#lib/stores/ui.js';
	import { cart } from '#lib/stores/cart.js';
	import { selection } from '#lib/stores/selection.js';
	import { canVisualize, visualizeStepOffered } from '#lib/stores/visualize.js';
	import { openDetail } from '#lib/stepDetail.js';
	import { requestDatasets } from '#lib/utils/requestDatasets.js';
	import { mergeColumns, mergeValues, planValueFetches, withNames } from '#lib/utils/selectionColumns.js';
	import { selectionCoverageQuery } from '#lib/utils/selectionSize.js';
	import { parseMeasure } from '#lib/utils/measures.js';
	import { basemapStyle, followTheme } from '#lib/map/basemap.js';
	import { addChoroplethLayers, refreshChoroplethTheme, fcFillId, fcLineId, fcSourceId } from '#lib/map/choropleth.js';
	import { exportMapImage as drawMapExport } from '#lib/map/exportMapImage.js';
	import { protomapsApiKey } from '#lib/map/protomapsKey.js';
	import { resolvedTheme } from '#lib/stores/theme.js';
	import { boundaryTileUrl, fetchSelectionData, fetchSelectionNames, fetchSelectionValues, type SelectionLayer, type SelectionPayload } from '#lib/api.js';
	import {
		PALETTES, DEFAULT_PALETTE, NO_VALUE_COLOR, quantileBreaks, equalBreaks, buildColorExpression,
		fmt, prettyColumn, escapeHtml, computeStats
	} from '#lib/viz.js';
	import { AlertCircle, ArrowLeft, ChartColumn, ChartColumnIncreasing, ChevronDown, Download, Info, Map as MapIcon, Palette } from '@lucide/svelte';
	import * as Tooltip from '#lib/components/ui/tooltip/index.js';
	import * as DropdownMenu from '#lib/components/ui/dropdown-menu/index.js';
	import { layerKeyOf, layerRefs, liveView, pendingView, type Camera, type VisualizeView } from '#lib/visualizeView.js';
	import type { ChartCard } from '#lib/components/viz/chartTypes.js';

	// Map & Visualize (beta), a view of step 3, Explore your data (GEO-205): the
	// boundaries and datasets chosen in the first two steps, on the map, before
	// (or instead of) submitting them. The panel
	// holds the styling; the map is the step's main area. Only what has already
	// been computed can be shown: the rest arrives once the request is
	// submitted, and the panel says so.
	onMount(() => currentStep.set('visualize'));

	// A view saved with the share link that opened the page (GEO-215), taken
	// once: whatever still fits the request is applied as it loads
	let savedView: VisualizeView | null = get(pendingView);
	pendingView.set(null);

	// ── Data for the selection and cart ───────────────────────────────────────
	// Values come only for the columns on screen (GEO-219): every column is
	// listed from the start, and the values for one are fetched the first time
	// the map, the popup or a chart shows it. Polling refreshes those.
	let data = $state<SelectionPayload | null>(null);
	// The query `data` answers, so values for one selection aren't merged into another's
	let dataKey = $state<string | null>(null);
	let loading = $state(false);
	let loadError = $state('');
	// Columns `data` has values for, being fetched, and whose fetch failed;
	// replaced, not cleared, for each selection, so a reply for the last one
	// can't touch the next one's
	let loadedCols = $state(new SvelteSet<string>());
	let fetchingCols = $state(new SvelteSet<string>());
	let failedCols = $state(new SvelteSet<string>());
	// Values requests in flight, for any selection: a reply nobody waits for
	// still holds the database, so it counts against the cap. One at a time:
	// clicks while one runs are held, and when it finishes only what is on
	// screen then is fetched, the mapped layer first.
	let valueFetches = $state(0);
	const MAX_VALUE_FETCHES = 1;
	// Clicking through layers fetches only where the clicks stop
	const VALUE_FETCH_DELAY_MS = 250;
	// The columns the charts draw, once they've been opened
	let chartCols = $state<string[]>([]);
	let chartsOpened = $state(false);

	// Refetched whenever the selection or the cart changes. Whole boundary
	// sets are sent as their ids, and the server lists their features (GEO-225).
	const query = $derived.by(() => {
		const boundaries = selectionCoverageQuery($selection);
		if (!$canVisualize || !boundaries) return null;
		return { ...boundaries, datasets: requestDatasets($cart) };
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
		loadedCols = new SvelteSet();
		fetchingCols = new SvelteSet();
		failedCols = new SvelteSet();

		const load = async (compute: boolean, wait: number) => {
			// The first load asks for whatever is on screen already (nothing on a
			// first visit; the mapped column when the cart changes); polls
			// refresh what has been loaded since
			const first = compute;
			const loaded = untrack(() => loadedCols);
			const sent = first ? untrack(() => wantedColumns) : [...loaded];
			try {
				const result = await fetchSelectionData({ ...q, compute, columns: sent });
				if (cancelled) return;
				data = mergeColumns(first ? null : data, result, sent);
				dataKey = key;
				for (const col of sent) loaded.add(col);
				syncChoices(result.layers);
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
	// Each dataset shows one measure for one time period; one dataset is
	// mapped, and any can be ticked to show in the hover popup.
	type Choice = { measure: string; period: number };
	let choices = $state<Record<string, Choice>>({});
	let mappedLayer = $state<string | null>(null);
	let hoverLayers = $state<Set<string>>(new Set());

	const layers = $derived(data?.layers ?? []);

	// A column with at least one feature's result; every planned column is listed
	function computed(col: string | null | undefined): boolean {
		return !!col && (data?.col_progress[col]?.done ?? 0) > 0;
	}

	function columnFor(layer: SelectionLayer, choice: Choice | undefined): string | null {
		if (!choice) return null;
		const period = layer.periods[choice.period];
		return (period && layer.cells[choice.measure]?.[period.key]) ?? null;
	}

	function measureLabel(layer: SelectionLayer, key: string): string {
		const m = layer.measures.find((x) => x.key === key);
		return parseMeasure(key, m?.description).label;
	}

	// What a column shows, for the popup, the legend and the saved image
	const colInfo = $derived.by(() => {
		const info: Record<string, { layer: string; measure: string; period: string }> = {};
		for (const layer of layers) {
			for (const [measure, byPeriod] of Object.entries(layer.cells)) {
				for (const [periodKey, col] of Object.entries(byPeriod)) {
					info[col] = {
						layer: layer.title,
						measure: measureLabel(layer, measure),
						period: layer.periods.find((p) => p.key === periodKey)?.label ?? ''
					};
				}
			}
		}
		return info;
	});

	function columnLabel(col: string): string {
		const i = colInfo[col];
		return i ? [i.layer, i.measure, i.period].filter(Boolean).join(' · ') : prettyColumn(col);
	}

	const activeColumn = $derived.by(() => {
		const layer = layers.find((l) => l.key === mappedLayer);
		return layer ? columnFor(layer, choices[layer.key]) : null;
	});
	// Shown in the popup: the ticked datasets' current columns
	const popupColumns = $derived.by(() => {
		const cols: string[] = [];
		for (const layer of layers) {
			if (!hoverLayers.has(layer.key) && layer.key !== mappedLayer) continue;
			const col = columnFor(layer, choices[layer.key]);
			if (col) cols.push(col);
		}
		return cols;
	});

	// Every column on screen: mapped, in the popup, or in a chart
	const wantedColumns = $derived([...new Set([...popupColumns, ...(chartsOpened ? chartCols : [])])]);

	// The dataset each column belongs to, so values are fetched a dataset at a time
	const colLayer = $derived.by(() => {
		const of: Record<string, string> = {};
		for (const layer of layers) {
			for (const byPeriod of Object.values(layer.cells)) {
				for (const col of Object.values(byPeriod)) of[col] = layer.key;
			}
		}
		return of;
	});

	// Columns on screen with results, but no values here yet
	function needsValues(col: string | null | undefined): col is string {
		return !!col && computed(col) && !loadedCols.has(col) && !failedCols.has(col);
	}

	// Fetch the values for columns on screen, a dataset per request and at
	// most MAX_VALUE_FETCHES at once, the mapped column's first. Columns
	// still on screen are picked up as requests finish; ones clicked past
	// are never fetched.
	$effect(() => {
		const key = queryKey;
		const slots = MAX_VALUE_FETCHES - valueFetches;
		if (!key || !data || dataKey !== key || slots <= 0) return;
		const missing = wantedColumns.filter((col) => needsValues(col) && !fetchingCols.has(col));
		const batches = planValueFetches(missing, colLayer, activeColumn, slots);
		if (!batches.length) return;
		const timer = setTimeout(() => {
			for (const cols of batches) fetchValues(key, cols);
		}, VALUE_FETCH_DELAY_MS);
		return () => clearTimeout(timer);
	});

	function fetchValues(key: string, cols: string[]) {
		const loaded = loadedCols;
		const fetching = fetchingCols;
		const failed = failedCols;
		for (const col of cols) fetching.add(col);
		valueFetches++;
		const q = JSON.parse(key) as NonNullable<typeof query>;
		fetchSelectionValues({ ...q, columns: cols })
			.then((values) => {
				if (queryKey !== key || dataKey !== key || !data) return;
				data = mergeValues(data, values, cols);
				for (const col of cols) loaded.add(col);
			})
			.catch((e) => {
				console.error(e);
				for (const col of cols) failed.add(col);
			})
			.finally(() => {
				for (const col of cols) fetching.delete(col);
				valueFetches--;
			});
	}

	// Feature names, for the charts (GEO-225): the data leaves them out, and
	// the map's popup reads them from the boundary tiles. Asked for once the
	// charts are opened, and again only when the boundaries change.
	const boundariesKey = $derived(query ? JSON.stringify({ fcIds: query.fcIds, featureIds: query.featureIds }) : null);
	let names = $state<{ key: string; names: Record<string, string> } | null>(null);
	$effect(() => {
		const key = boundariesKey;
		if (!key || !chartsOpened || untrack(() => names?.key) === key) return;
		const q = untrack(() => query);
		if (!q) return;
		let cancelled = false;
		fetchSelectionNames(q)
			.then((found) => {
				if (!cancelled) names = { key, names: found };
			})
			.catch((e) => {
				console.error(e);
				// The charts go on without names rather than waiting forever
				if (!cancelled) names = { key, names: {} };
			});
		return () => {
			cancelled = true;
		};
	});
	const namesReady = $derived(!!names && names.key === boundariesKey);
	const chartData = $derived(data && names && namesReady ? withNames(data, names.names) : data);

	// Waiting on values only for what is in front of the user, so a slow
	// dataset clicked past doesn't keep the map covered
	const mapLoading = $derived(needsValues(activeColumn));
	const chartsLoading = $derived(!namesReady || chartCols.some((col) => needsValues(col)));
	const failedOnScreen = $derived(wantedColumns.filter((col) => failedCols.has(col)));

	function retryValues() {
		for (const col of failedOnScreen) failedCols.delete(col);
	}

	// New datasets start on their first computed measure and latest computed
	// period; choices already made are kept as results arrive.
	function syncChoices(next: SelectionLayer[]) {
		const saved = next.length ? takeSavedChoices(next) : null;
		const updated: Record<string, Choice> = {};
		for (const layer of next) {
			const kept = choices[layer.key] ?? saved?.choices[layer.key];
			if (kept && layer.measures.some((m) => m.key === kept.measure) && kept.period < layer.periods.length) {
				updated[layer.key] = kept;
				continue;
			}
			const hasComputed = (key: string) => Object.values(layer.cells[key] ?? {}).some(computed);
			const measure = layer.measures.find((m) => hasComputed(m.key))?.key ?? layer.measures[0]?.key ?? '';
			const byPeriod = layer.cells[measure] ?? {};
			let period = layer.periods.length - 1;
			while (period > 0 && !computed(byPeriod[layer.periods[period].key])) period--;
			updated[layer.key] = { measure, period: Math.max(period, 0) };
		}
		choices = updated;
		if (saved?.mapped) mappedLayer = saved.mapped;
		if (saved) hoverLayers = new Set(saved.hover);
		if (!next.some((l) => l.key === mappedLayer)) {
			mappedLayer =
				next.find((l) => Object.values(l.cells).some((byPeriod) => Object.values(byPeriod).some(computed)))?.key ??
				next[0]?.key ??
				null;
		}
		hoverLayers = new Set([...hoverLayers].filter((k) => next.some((l) => l.key === k)));
	}

	// The saved view's choices, mapped and hover datasets, as layer keys, the
	// first time there are layers; those no longer in the request are dropped
	function takeSavedChoices(next: SelectionLayer[]) {
		const view = savedView;
		if (!view) return null;
		const refs = layerRefs(next);
		const saved: Record<string, Choice> = {};
		for (const c of view.choices) {
			const key = layerKeyOf(refs, c.layer);
			const layer = next.find((l) => l.key === key);
			const period = layer?.periods.findIndex((p) => p.key === c.period) ?? -1;
			if (key && period >= 0) saved[key] = { measure: c.measure, period };
		}
		return {
			choices: saved,
			mapped: layerKeyOf(refs, view.mapped),
			hover: view.hover.map((r) => layerKeyOf(refs, r)).filter((k): k is string => !!k)
		};
	}

	function setChoice(key: string, patch: Partial<Choice>) {
		choices = { ...choices, [key]: { ...choices[key], ...patch } };
	}

	function selectLayer(key: string, e: Event) {
		if ((e.target as Element | null)?.closest('.hover-toggle')) return;
		mappedLayer = key;
	}

	function toggleHover(key: string, checked: boolean) {
		const next = new Set(hoverLayers);
		if (checked) next.add(key);
		else next.delete(key);
		hoverLayers = next;
	}
	let currentPalette = $state<string>(
		savedView?.palette && savedView.palette in PALETTES ? savedView.palette : DEFAULT_PALETTE
	);
	let currentMethod = $state<'quantile' | 'equal' | 'jenks'>(savedView?.method ?? 'quantile');
	let currentBreaks = $state<number[] | null>(null);
	// The summary under the legend folds away, leaving more of the map
	let statsOpen = $state(true);
	let legendOpen = $state(true);
	let stats = $state<{ min: number; max: number; mean: number; n: number } | null>(null);

	const METHOD_LABELS = {
		quantile: 'Quantile',
		equal: 'Equal interval',
		jenks: 'Natural Breaks (Jenks)'
	} as const;


	// ── Map ───────────────────────────────────────────────────────────────────
	let mapContainer = $state<HTMLDivElement>();
	let map: maplibregl.Map | null = null;
	let mapReady = $state(false);
	let fcOnMap = $state<string[]>([]);
	let fittedExtent = '';
	// Where the map is looking, for the share link; a saved view's camera
	// replaces the first fit to the selection
	let camera = $state<Camera | null>(savedView?.camera ?? null);
	let skipFit = !!savedView?.camera;
	// The charts, for the share link; a saved view's until the charts are opened
	let chartCards = $state<ChartCard[] | null>(savedView?.charts ?? null);
	const savedCharts = savedView?.charts ?? undefined;
	// The map or the charts of the same data: which card on Explore opened
	// this view (Map it or Chart it), so Back and Forward move between them
	const activeTab = $derived<'map' | 'charts'>(page.state.vizView === 'charts' ? 'charts' : 'map');

	// The charts, for Save images in the panel
	let chartPanel = $state<{ exportAll: () => Promise<void> } | null>(null);
	let chartCount = $state(0);
	let exportingCharts = $state(false);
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
			center: camera?.center ?? [0, 20],
			zoom: camera?.zoom ?? 2,
			bearing: camera?.bearing ?? 0,
			pitch: camera?.pitch ?? 0
		});
		map.on('load', () => (mapReady = true));
		map.on('moveend', () => {
			if (!map) return;
			const c = map.getCenter();
			const round = (n: number, places: number) => Math.round(n * 10 ** places) / 10 ** places;
			camera = {
				center: [round(c.lng, 5), round(c.lat, 5)],
				zoom: round(map.getZoom(), 2),
				bearing: round(map.getBearing(), 1),
				pitch: round(map.getPitch(), 1)
			};
		});
		stopTheme = followTheme(map, key, () => {
			if (map) refreshChoroplethTheme(map, fcOnMap);
		});
	});

	onDestroy(() => {
		liveView.set(null);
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
		if (data.bbox && extent !== fittedExtent && skipFit) {
			skipFit = false;
			fittedExtent = extent;
		} else if (data.bbox && extent !== fittedExtent) {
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
			// The data doesn't name features; the tiles do (GEO-225)
			const tileName = feature.properties?.name;
			const name = typeof tileName === 'string' && tileName ? tileName : record.name;
			popup ??= new maplibregl.Popup({ closeButton: false, closeOnClick: false, maxWidth: '300px' });
			popup.setLngLat(e.lngLat).setHTML(popupHtml({ ...record, name })).addTo(m);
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
			const info = colInfo[col];
			const meta = info ? [info.layer, info.period].filter(Boolean).join(' · ') : '';
			if (meta) lines.push(`<div class="popup-desc">${escapeHtml(meta)}</div>`);
			lines.push(
				`<div class="popup-row${col === activeColumn ? ' popup-row-active' : ''}"><span class="popup-col">${escapeHtml(info?.measure ?? prettyColumn(col))}</span><span class="popup-val">${escapeHtml(value === null || value === undefined ? '—' : String(value))}</span></div>`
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

	// What the page shows, for Copy share link (GEO-215): datasets by name,
	// not by position, so the link still applies if the cart changes
	$effect(() => {
		if (!layers.length) {
			liveView.set(null);
			return;
		}
		const refs = layerRefs(layers);
		liveView.set({
			tab: activeTab,
			mapped: (mappedLayer && refs.get(mappedLayer)) || null,
			hover: [...hoverLayers].flatMap((k) => refs.get(k) ?? []),
			choices: layers.flatMap((layer) => {
				const choice = choices[layer.key];
				const period = choice && layer.periods[choice.period];
				const ref = refs.get(layer.key);
				return choice && period && ref ? [{ layer: ref, measure: choice.measure, period: period.key }] : [];
			}),
			palette: currentPalette,
			method: currentMethod,
			charts: chartCards ? $state.snapshot(chartCards) : null,
			camera: camera ? $state.snapshot(camera) : null
		});
	});

	// Kept once opened, so going back and forth doesn't rebuild the charts
	$effect(() => {
		if (activeTab === 'charts') chartsOpened = true;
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
			columnLabel: activeColumn ? columnLabel(activeColumn) : null,
			palette: PALETTES[currentPalette].colors,
			breaks: currentBreaks,
			stats,
			filename: `geoquery-${(activeColumn ?? 'map').replace(/[^\w.-]+/g, '_')}-${date}.png`
		});
	}
</script>

<Seo title="Map & Visualize" noindex />

<div class="flex h-[calc(100dvh-var(--header-height,8rem)-var(--banner-height,0px))]">
	<RequestPanel active="visualize" fill>
		<Button variant="ghost" size="sm" class="-ml-2 self-start text-muted-foreground" onclick={() => goToStep('explore')}>
			<ArrowLeft />
			Other options
		</Button>
		{#if !$visualizeStepOffered}
			<p class="text-sm text-muted-foreground">Mapping your selection is in beta and isn't available to everyone yet.</p>
		{:else if !$canVisualize}
			<p class="text-sm text-muted-foreground">
				Select boundaries and add at least one dataset, and they'll be mapped here.
			</p>
		{:else if loading && !data}
			<Loading size="sm" label="Loading the data for your selection…" />
		{:else if loadError}
			<Alert.Root variant="destructive">
				<AlertCircle />
				<Alert.Description>{loadError}</Alert.Description>
			</Alert.Root>
		{:else if data}
			<Button size="sm" variant="outline" class="self-start md:hidden" onclick={openDetail}>
				{#if activeTab === 'map'}<MapIcon />Show map{:else}<ChartColumn />Show charts{/if}
			</Button>

			{#if data.progress.pending > 0}
				{@const pct = data.progress.total ? Math.round((100 * data.progress.done) / data.progress.total) : 0}
				<div class="shrink-0 space-y-1.5" role="status">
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
						{activeTab === 'map' ? 'The map fills' : 'The charts fill'} in as results are ready. You don't need to submit a request to see them.
					</p>
				</div>
			{/if}
			{#if data.progress.failed > 0}
				<p class="flex shrink-0 items-center gap-1.5 text-xs text-warning-text">
					<AlertCircle class="size-3.5 shrink-0" aria-hidden="true" />
					{data.progress.failed.toLocaleString()} result{data.progress.failed === 1 ? '' : 's'} couldn't be computed; those
					features show as grey.
				</p>
			{/if}

			{#if !data.columns.some(computed)}
				{#if data.progress.pending === 0}
					<p class="text-sm text-muted-foreground">There's no data for these boundaries and datasets.</p>
				{/if}
			{:else if activeTab === 'map'}
				<!-- Map styling; the charts have their own options beside each chart -->
				<!-- Fills the panel, scrolling inside; never shorter than about one
				     dataset (below that the whole panel scrolls). Colors, classes and
				     the summary are on the map. -->
				<section class="flex min-h-32 flex-1 flex-col gap-1.5" aria-labelledby="viz-columns">
					<div class="flex items-center gap-1.5">
						<h2 id="viz-columns" class="panel-title">Data</h2>
						{#if data.unavailable.length > 0}
							<!-- Datasets with the user's own filters aren't precomputed -->
							<Tooltip.Provider>
								<Tooltip.Root>
									<Tooltip.Trigger
										class="flex size-5 items-center justify-center rounded-full text-muted-foreground hover:text-foreground focus-visible:outline-2 focus-visible:outline-ring"
										aria-label="Only after submitting: {data.unavailable.join(', ')}, which use your own filters"
									>
										<Info class="size-3.5" aria-hidden="true" />
									</Tooltip.Trigger>
									<Tooltip.Content side="right">
										<p class="max-w-64 text-xs font-bold">Only after submitting</p>
										<p class="max-w-64 text-xs">{data.unavailable.join(', ')}, which use your own filters.</p>
									</Tooltip.Content>
								</Tooltip.Root>
							</Tooltip.Provider>
						{/if}
					</div>
					<div class="min-h-0 flex-1 space-y-2 overflow-y-auto">
						{#each layers as layer (layer.key)}
							{@const choice = choices[layer.key]}
							{@const col = columnFor(layer, choice)}
							{@const mapped = mappedLayer === layer.key}
							{@const period = choice ? layer.periods[choice.period] : undefined}
							<!-- Clicking or focusing anywhere in a card maps it, except the hover tick box -->
							<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
							<div
								class="layer-card {mapped ? 'layer-card-mapped' : ''}"
								onclick={(e) => selectLayer(layer.key, e)}
								onfocusin={(e) => selectLayer(layer.key, e)}
							>
								<div class="flex items-center gap-2">
									<button
										type="button"
										class="min-w-0 flex-1 truncate text-left text-sm font-bold text-foreground"
										title={layer.title}
										aria-pressed={mapped}
										aria-label="Map {layer.title}"
									>{layer.title}</button>
									{#if mapped}
										<span class="active-badge">map</span>
									{:else}
										<label class="hover-toggle flex shrink-0 cursor-pointer items-center gap-1.5 text-xs text-muted-foreground">
											<Checkbox
												checked={hoverLayers.has(layer.key)}
												onCheckedChange={(checked) => toggleHover(layer.key, checked)}
											/>
											Show on hover
										</label>
									{/if}
								</div>

								{#if choice}
										<div class="layer-fields">
											<span class="field-label" id="measure-label-{layer.key}">Measure</span>
											<div class="flex flex-wrap gap-x-3 gap-y-0.5" role="radiogroup" aria-labelledby="measure-label-{layer.key}">
												{#each layer.measures as m (m.key)}
													{@const parsed = parseMeasure(m.key, m.description)}
													<label class="flex cursor-pointer items-center gap-1.5 text-xs text-foreground" title={parsed.detail}>
														<input
															type="radio"
															name="measure-{layer.key}"
															value={m.key}
															checked={choice.measure === m.key}
															onchange={() => setChoice(layer.key, { measure: m.key })}
															class="size-3.5 accent-primary"
														/>
														{parsed.label}
													</label>
												{/each}
											</div>

											<label class="field-label" for="period-{layer.key}">Time period</label>
											{#if layer.periods.length > 1}
												<div class="flex items-center gap-2">
													<div class="period-track min-w-0 flex-1">
														<!-- One tick per time period: a single value is picked, not a range -->
														{#each layer.periods as p, i (p.key)}
															<span
																class="period-tick {computed(layer.cells[choice.measure]?.[p.key]) ? '' : 'period-tick-missing'}"
																style="--at: {i / (layer.periods.length - 1)}"
																aria-hidden="true"
															></span>
														{/each}
														<input
															id="period-{layer.key}"
															type="range"
															min="0"
															max={layer.periods.length - 1}
															step="1"
															value={choice.period}
															oninput={(e) => setChoice(layer.key, { period: Number(e.currentTarget.value) })}
															aria-valuetext={period?.label}
															title="{layer.periods[0].label} to {layer.periods[layer.periods.length - 1].label}"
															class="period-slider"
														/>
													</div>
													<span class="period-value">{period?.label}</span>
												</div>
											{:else}
												<span id="period-{layer.key}" class="text-xs text-foreground">{period?.label}</span>
											{/if}
										</div>

									{@const colProgress = col ? data.col_progress[col] : undefined}
									{#if colProgress && colProgress.done + colProgress.failed < colProgress.total}
										<p class="mt-1 text-xs text-muted-foreground tabular-nums">
											Still computing this one: {colProgress.done.toLocaleString()} of {colProgress.total.toLocaleString()} features.
										</p>
									{:else if !computed(col)}
										<p class="mt-1 text-xs text-muted-foreground">No results for this measure and time period.</p>
									{:else if col && partialCols.has(col)}
										<p class="mt-1 flex items-center gap-1.5 text-xs text-warning-text">
											<AlertCircle class="size-3.5 shrink-0" aria-hidden="true" />
											Only some features have a value; the rest are grey.
										</p>
									{/if}

								{/if}
							</div>
						{/each}
					</div>
				</section>

			{/if}

			<!-- With the Data list showing, this note is a tooltip on its header -->
			{#if data.unavailable.length > 0 && !(activeTab === 'map' && data.columns.some(computed))}
				<p class="shrink-0 rounded-md bg-band p-2.5 text-xs text-muted-foreground" role="note">
					<strong class="text-foreground">Only after submitting:</strong>
					{data.unavailable.join(', ')}, which use your own filters.
				</p>
			{/if}

			{#if activeTab === 'map'}
				<Button variant="outline" size="sm" class="shrink-0 self-start" onclick={saveImage} disabled={!mapReady} title="Save the map as a PNG">
					<Download />
					Save image
				</Button>
			{:else}
				<Button
					variant="outline"
					size="sm"
					class="shrink-0 self-start"
					onclick={() => chartPanel?.exportAll()}
					disabled={!chartPanel || chartCount === 0 || exportingCharts}
					title="Save every chart as a PNG, in one zip file"
				>
					<Download />
					{exportingCharts ? 'Saving…' : 'Save images'}
				</Button>
			{/if}
		{/if}
	</RequestPanel>

	<div class="step-main relative flex min-w-0 flex-1 flex-col">
		<DetailBack label={activeTab === 'map' ? 'Styling' : 'Options'} class="absolute left-4 top-4 z-20 shadow-card" />
		<div class="relative min-h-0 flex-1">
			<div bind:this={mapContainer} class="h-full w-full {activeTab !== 'map' ? 'invisible pointer-events-none' : ''}"></div>
			{#if loading && !data && $canVisualize}
				<!-- Over the empty map while the selection's data loads; the sidebar
				     says the same for screen readers -->
				<div class="pointer-events-none absolute inset-0 z-10 flex items-center justify-center" aria-hidden="true">
					<Loading label="Loading the data for your selection…" class="card-surface px-6 py-5" />
				</div>
			{:else if activeTab === 'map' && mapLoading}
				<!-- While the values for a newly shown column load -->
				<div class="pointer-events-none absolute inset-0 z-10 flex items-center justify-center">
					<Loading label="Loading values…" class="card-surface px-6 py-5" />
				</div>
			{/if}
			{#if failedOnScreen.length}
				<div class="card-surface absolute left-1/2 top-4 z-20 flex -translate-x-1/2 items-center gap-3 px-4 py-2 text-sm" role="alert">
					<span>
						{failedOnScreen.length === 1
							? `Values for ${columnLabel(failedOnScreen[0])} didn't load.`
							: `Values for ${failedOnScreen.length} columns didn't load.`}
					</span>
					<Button size="sm" variant="outline" onclick={retryValues}>Try again</Button>
				</div>
			{/if}
			{#if activeTab === 'map' && data?.columns.some(computed)}
				<!-- Map styling, over the map's top right -->
				<div class="absolute right-3 top-3 z-20 flex gap-2">
					<DropdownMenu.Root>
						<DropdownMenu.Trigger>
							{#snippet child({ props })}
								<Button {...props} variant="outline" size="sm" class="bg-card shadow-card" title="Colors: {PALETTES[currentPalette].label}">
									<Palette />
									Colors
								</Button>
							{/snippet}
						</DropdownMenu.Trigger>
						<DropdownMenu.Content align="end" class="w-72">
							<DropdownMenu.RadioGroup bind:value={currentPalette}>
								{#each Object.entries(PALETTES) as [key, p] (key)}
									<DropdownMenu.RadioItem value={key}>
										<span class="flex h-3 w-16 shrink-0 overflow-hidden rounded-sm" aria-hidden="true">
											{#each p.colors as color (color)}<span class="flex-1" style:background={color}></span>{/each}
										</span>
										{p.label}
									</DropdownMenu.RadioItem>
								{/each}
							</DropdownMenu.RadioGroup>
						</DropdownMenu.Content>
					</DropdownMenu.Root>
					<DropdownMenu.Root>
						<DropdownMenu.Trigger>
							{#snippet child({ props })}
								<Button {...props} variant="outline" size="sm" class="bg-card shadow-card" title="Classes: {METHOD_LABELS[currentMethod]}">
									<ChartColumnIncreasing />
									Classes
								</Button>
							{/snippet}
						</DropdownMenu.Trigger>
						<DropdownMenu.Content align="end" class="w-56">
							<DropdownMenu.RadioGroup value={currentMethod} onValueChange={(v) => (currentMethod = v as typeof currentMethod)}>
								{#each Object.entries(METHOD_LABELS) as [key, label] (key)}
									<DropdownMenu.RadioItem value={key}>{label}</DropdownMenu.RadioItem>
								{/each}
							</DropdownMenu.RadioGroup>
						</DropdownMenu.Content>
					</DropdownMenu.Root>
				</div>
			{/if}
			{#if activeTab === 'map' && currentBreaks && activeColumn}
				<div class="card-surface absolute bottom-6 left-3 z-10 w-56 p-3">
					<!-- The title folds the legend away. Long names and column ids wrap
					     inside the card instead of running out of it. -->
					<button
						type="button"
						class="flex w-full items-start justify-between gap-2 text-left [overflow-wrap:anywhere] focus-visible:outline-2 focus-visible:outline-ring {legendOpen ? 'mb-1.5' : ''}"
						aria-expanded={legendOpen}
						aria-controls="map-legend-body"
						title={legendOpen ? 'Hide the legend' : 'Show the legend'}
						onclick={() => (legendOpen = !legendOpen)}
					>
						<span class="min-w-0">
							<span class="block text-sm font-bold text-balance text-foreground">
								{colInfo[activeColumn]?.layer ?? prettyColumn(activeColumn)}
							</span>
							{#if colInfo[activeColumn]}
								<span class="mt-0.5 block text-xs text-muted-foreground">
									{[colInfo[activeColumn].measure, colInfo[activeColumn].period].filter(Boolean).join(' · ')}
								</span>
							{/if}
						</span>
						<ChevronDown class="mt-0.5 size-4 shrink-0 text-muted-foreground transition-transform {legendOpen ? 'rotate-180' : ''}" aria-hidden="true" />
					</button>
					{#if legendOpen}
					<div id="map-legend-body">
					<MapLegend palette={PALETTES[currentPalette].colors} breaks={currentBreaks} />
					{#if stats}
						<button
							type="button"
							class="mt-2.5 flex w-full items-center justify-between gap-2 border-t pt-2 text-left text-xs font-bold text-muted-foreground hover:text-foreground focus-visible:outline-2 focus-visible:outline-ring"
							aria-expanded={statsOpen}
							aria-controls="map-summary"
							onclick={() => (statsOpen = !statsOpen)}
						>
							Summary
							<ChevronDown class="size-3.5 transition-transform {statsOpen ? 'rotate-180' : ''}" aria-hidden="true" />
						</button>
						{#if statsOpen}
							<dl id="map-summary" class="stats-grid mt-1.5">
								<div><dt class="stat-label">Min</dt><dd class="stat-value">{fmt(stats.min)}</dd></div>
								<div><dt class="stat-label">Max</dt><dd class="stat-value">{fmt(stats.max)}</dd></div>
								<div><dt class="stat-label">Mean</dt><dd class="stat-value">{fmt(stats.mean)}</dd></div>
								<div><dt class="stat-label">Features</dt><dd class="stat-value">{stats.n.toLocaleString()}</dd></div>
							</dl>
						{/if}
					{/if}
					</div>
					{/if}
				</div>
			{/if}
			{#if chartsOpened && data}
				<div
					class="absolute inset-0 z-10 overflow-auto bg-background {activeTab !== 'charts' ? 'invisible pointer-events-none' : ''}"
				>
					{#await loadChartPanel()}
						<Loading label="Loading charts…" class="h-full justify-center" />
					{:then { default: ChartPanel }}
						<ChartPanel
							data={chartData ?? data}
							inlineExport={false}
							bind:this={chartPanel}
							bind:chartCount
							bind:exporting={exportingCharts}
							onColumns={(cols) => (chartCols = cols)}
							initialCards={savedCharts}
							onCards={(cards) => (chartCards = cards)}
						/>
						{#if chartsLoading}
							<!-- While the values for the charts' columns load -->
							<div class="absolute inset-0 flex items-center justify-center bg-background">
								<Loading label="Loading charts…" />
							</div>
						{/if}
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
	.layer-card {
		cursor: pointer;
		border: 1px solid var(--border);
		border-radius: 6px;
		padding: 6px 8px;
	}
	.layer-card:not(.layer-card-mapped):hover { background: var(--muted); }
	.layer-card-mapped {
		border-color: var(--primary);
		background: var(--accent);
	}
	/* Labels in one column, controls in the other */
	.layer-fields {
		display: grid;
		grid-template-columns: auto minmax(0, 1fr);
		align-items: center;
		gap: 4px 10px;
		margin-top: 4px;
	}
	.field-label {
		font-size: var(--text-xs);
		font-weight: 700;
		color: var(--muted-foreground);
	}
	.period-value {
		font-family: var(--font-ui);
		font-size: var(--text-sm);
		font-weight: 700;
		color: var(--foreground);
		font-variant-numeric: tabular-nums;
	}
	/* A single-value slider: a plain track with a tick per period, and only
	   the handle in the accent colour, so it doesn't read as a range. */
	.period-track {
		--thumb: 14px;
		position: relative;
		height: 18px;
	}
	.period-track::before {
		content: '';
		position: absolute;
		left: calc(var(--thumb) / 2);
		right: calc(var(--thumb) / 2);
		top: 50%;
		height: 2px;
		transform: translateY(-50%);
		background: color-mix(in oklab, var(--muted-foreground) 45%, transparent);
	}
	.period-tick {
		position: absolute;
		top: 50%;
		left: calc(var(--thumb) / 2 + (100% - var(--thumb)) * var(--at));
		width: 2px;
		height: 8px;
		transform: translate(-50%, -50%);
		background: var(--muted-foreground);
		border-radius: 1px;
	}
	/* Not computed yet for this measure */
	.period-tick-missing { opacity: 0.35; }
	.period-slider {
		position: relative;
		width: 100%;
		height: 18px;
		margin: 0;
		background: transparent;
		appearance: none;
		-webkit-appearance: none;
		cursor: pointer;
	}
	.period-slider::-webkit-slider-runnable-track { height: 18px; background: transparent; }
	.period-slider::-moz-range-track { height: 18px; background: transparent; }
	.period-slider::-webkit-slider-thumb {
		-webkit-appearance: none;
		width: var(--thumb);
		height: var(--thumb);
		margin-top: calc((18px - var(--thumb)) / 2);
		border-radius: 9999px;
		background: var(--primary);
		border: 2px solid var(--background);
		box-shadow: 0 0 0 1px var(--primary);
	}
	.period-slider::-moz-range-thumb {
		width: var(--thumb);
		height: var(--thumb);
		border-radius: 9999px;
		background: var(--primary);
		border: 2px solid var(--background);
		box-shadow: 0 0 0 1px var(--primary);
	}
	.period-slider:focus-visible { outline: none; }
	.period-slider:focus-visible::-webkit-slider-thumb { box-shadow: 0 0 0 1px var(--primary), 0 0 0 4px var(--ring); }
	.period-slider:focus-visible::-moz-range-thumb { box-shadow: 0 0 0 1px var(--primary), 0 0 0 4px var(--ring); }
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
		grid-template-columns: repeat(2, 1fr);
		gap: 6px 12px;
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
