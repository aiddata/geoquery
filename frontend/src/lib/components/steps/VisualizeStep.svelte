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
	import { cardColumns, mergeColumns, mergeValues, planValueFetches, withNames } from '#lib/utils/selectionColumns.js';
	import { normalizeFormula } from '#lib/formula.js';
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
		fmt, prettyColumn, escapeHtml, computeStats, centeredBreaks, isDiverging, DIVERGING_DEFAULT
	} from '#lib/viz.js';
	import {
		changeColumn,
		countIndexValues,
		dependsOnIndex,
		FIXED_PERIOD,
		indexColumn,
		indexLayer,
		indexLayerKey,
		indexPeriods,
		isDerived,
		isIndexLayer,
		newIndexId,
		parseDerived,
		realInputs,
		usedLetters,
		withDerived,
		type IndexDef,
		type IndexTerm,
		type ShowMode
	} from '#lib/utils/derivedColumns.js';
	import { AlertCircle, ArrowLeft, ChartColumn, ChartColumnIncreasing, ChevronDown, Download, Info, Map as MapIcon, Palette, Pencil, Plus, X } from '@lucide/svelte';
	import * as Tooltip from '#lib/components/ui/tooltip/index.js';
	import * as DropdownMenu from '#lib/components/ui/dropdown-menu/index.js';
	import {
		layerKeyOf,
		layerRefs,
		liveView,
		pendingView,
		type Camera,
		type LayerRef,
		type ViewTarget,
		type VisualizeView
	} from '#lib/visualizeView.js';
	import type { ChartCard } from '#lib/components/viz/chartTypes.js';
	import IndexDialog from '#lib/components/viz/IndexDialog.svelte';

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
	// The columns the charts draw, once they've been opened. Seeded from a
	// saved view's charts, so the change and index columns they draw are in
	// the data when the charts first check their columns against it
	let chartCols = $state<string[]>(savedView?.charts ? cardColumns(savedView.charts) : []);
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
			const sent = first ? untrack(() => fetchColumns) : [...loaded];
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
		if (!viewData) return partial;
		const records = Object.values(viewData.features);
		for (const col of viewData.columns) {
			const missing = records.filter((f) => f[col] === null || f[col] === undefined).length;
			if (missing > 0 && missing < records.length) partial.add(col);
		}
		return partial;
	});

	// ── Styling ───────────────────────────────────────────────────────────────
	// Each dataset shows one measure for one time period; one dataset is
	// mapped, and any can be ticked to show in the hover popup.
	// show and from are set when the card shows a change (GEO-200): `from`
	// is the first period's index, `period` the last
	type Choice = { measure: string; period: number; show?: ShowMode; from?: number };
	const SHOW_OPTIONS: { value: ShowMode; label: string }[] = [
		{ value: 'year', label: 'One year' },
		{ value: 'diff', label: 'Difference' },
		{ value: 'pct', label: '% change' }
	];
	// Custom indices (GEO-200); a share link holds at most this many (recipe.py's MAX_VIEW_INDICES)
	const MAX_INDICES = 10;
	let indices = $state<IndexDef[]>([]);
	let choices = $state<Record<string, Choice>>({});
	let mappedLayer = $state<string | null>(null);
	let hoverLayers = $state<Set<string>>(new Set());

	let indexDialogOpen = $state(false);
	let editingIndex = $state<IndexDef | null>(null);
	// The dialog's index while it's valid: its inputs are fetched for the preview
	let draftIndex = $state<IndexDef | null>(null);

	function indexOf(key: string): IndexDef | undefined {
		return indices.find((i) => indexLayerKey(i.id) === key);
	}

	function openIndexDialog(def: IndexDef | null) {
		editingIndex = def;
		indexDialogOpen = true;
	}

	const draftInputs = $derived.by(() => {
		if (!draftIndex || !data) return [];
		const last = indexPeriods(draftIndex, data.layers).at(-1);
		return last ? realInputs([indexColumn(draftIndex.id, last.key)], data.layers, [draftIndex]) : [];
	});

	function previewOf(def: IndexDef): string {
		if (!data) return '';
		const periods = indexPeriods(def, data.layers);
		const last = periods.at(-1);
		if (!last) return '';
		const fixed = last.key === FIXED_PERIOD;
		const range = fixed ? 'One value' : periods.length > 1 ? `${periods[0].label}–${last.label}` : last.label;
		const inputs = realInputs([indexColumn(def.id, last.key)], data.layers, [def]);
		if (inputs.some((c) => computed(c) && !loadedCols.has(c) && !failedCols.has(c))) return `${range} · Loading values…`;
		// Counted from the inputs: this runs on every keystroke in the dialog
		const n = countIndexValues(data, def, last.key);
		return `${range} · ${n.toLocaleString()} features${fixed ? '' : ` in ${last.label}`} have a value`;
	}

	function saveIndex(saved: IndexDef) {
		// Saved as plain ASCII arithmetic, which share links accept
		const def = { ...saved, formula: normalizeFormula(saved.formula) };
		const old = indices.find((i) => i.id === def.id);
		const exists = !!old;
		const oldPeriods = old && data ? indexPeriods(old, data.layers) : [];
		const newPeriods = data ? indexPeriods(def, data.layers) : [];
		indices = exists ? indices.map((i) => (i.id === def.id ? def : i)) : [...indices, def];
		const key = indexLayerKey(def.id);
		// An edit can change the periods: the card keeps its years by label
		// (an index's period keys are its labels), not by position
		const prev = choices[key];
		const at = (n: number | undefined) =>
			n === undefined || !oldPeriods[n] ? -1 : newPeriods.findIndex((p) => p.key === oldPeriods[n].key);
		const period = prev ? at(prev.period) : -1;
		const from = prev ? at(prev.from) : -1;
		const kept: Choice =
			period >= 0
				? {
						measure: 'index',
						period,
						...(prev?.show && prev.show !== 'year' && from >= 0 && from < period ? { show: prev.show, from } : {})
					}
				: { measure: 'index', period: Math.max(newPeriods.length - 1, 0) };
		choices = { ...choices, [key]: kept };
		if (!exists) mappedLayer = key;
		draftIndex = null;
		// An edit can drop periods: take the index's columns for them out of the charts
		if (exists && data) {
			const periods = new Set(indexPeriods(def, data.layers).map((p) => p.key));
			chartPanel?.removeColumns((col) => {
				if (!dependsOnIndex(col, def.id)) return false;
				const d = parseDerived(col);
				if (d?.kind === 'idx') return !periods.has(d.period);
				if (d?.kind === 'chg') return !periods.has(d.from) || !periods.has(d.to);
				return false;
			});
		}
	}

	function removeIndex(def: IndexDef) {
		const key = indexLayerKey(def.id);
		indices = indices.filter((i) => i.id !== def.id);
		const { [key]: _removed, ...rest } = choices;
		choices = rest;
		hoverLayers = new Set([...hoverLayers].filter((k) => k !== key));
		if (mappedLayer === key) mappedLayer = data?.layers[0]?.key ?? null;
		chartPanel?.removeColumns((col) => dependsOnIndex(col, def.id));
	}

	// "A / B · A = Lightning · Average, B = NDVI · max · 2015"
	function formulaLine(def: IndexDef): string {
		const parts = usedLetters(def).map((letter) => {
			const term = def.terms[letter];
			const layer = data?.layers.find((l) => l.key === term.layer);
			if (!layer) return `${letter} = a dataset no longer in the request`;
			const year = term.period ? layer.periods.find((p) => p.key === term.period)?.label : null;
			return `${letter} = ${layer.title} · ${measureLabel(layer, term.measure)}${year ? ` · ${year}` : ''}`;
		});
		return `${def.formula} · ${parts.join(', ')}`;
	}

	// The request's datasets, then the custom indices as layers of their own
	const layers = $derived(data ? [...data.layers, ...indices.map((def) => indexLayer(def, data!.layers))] : []);

	// A column with at least one feature's result; every planned column is listed
	function computed(col: string | null | undefined): boolean {
		return !!col && (viewData?.col_progress[col]?.done ?? 0) > 0;
	}

	function columnFor(layer: SelectionLayer, choice: Choice | undefined): string | null {
		if (!choice) return null;
		const period = layer.periods[choice.period];
		const col = (period && layer.cells[choice.measure]?.[period.key]) ?? null;
		if (!col || !choice.show || choice.show === 'year' || choice.from === undefined) return col;
		const from = layer.periods[choice.from];
		if (!from || choice.from >= choice.period) return col;
		return changeColumn(layer.key, choice.measure, from.key, period.key, choice.show);
	}

	function measureLabel(layer: SelectionLayer, key: string): string {
		if (isIndexLayer(layer.key)) return '';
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
						period: periodKey === FIXED_PERIOD ? '' : (layer.periods.find((p) => p.key === periodKey)?.label ?? '')
					};
				}
			}
			// The change the card shows, if any
			const col = columnFor(layer, choices[layer.key]);
			const d = col ? parseDerived(col) : null;
			if (col && d?.kind === 'chg') {
				const label = (key: string) => layer.periods.find((p) => p.key === key)?.label ?? key;
				info[col] = {
					layer: layer.title,
					measure: measureLabel(layer, d.measure),
					period: `${d.mode === 'pct' ? '% change' : 'Difference'} ${label(d.from)}–${label(d.to)}`
				};
			}
		}
		return info;
	});

	// "%" after % change values
	function unitOf(col: string | null): string {
		const d = col ? parseDerived(col) : null;
		return d?.kind === 'chg' && d.mode === 'pct' ? '%' : '';
	}

	function formatValue(col: string, value: unknown): string {
		if (value === null || value === undefined) return '—';
		return isDerived(col) ? `${fmt(Number(value))}${unitOf(col)}` : String(value);
	}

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

	// The page's data with the derived columns on screen computed (GEO-200):
	// everything that draws reads this; fetching works on the real columns
	// they need
	// Keyed on text, so it's recomputed (copying every feature) only when the
	// derived set changes, not on each slider move or hover tick
	const derivedKey = $derived(wantedColumns.filter(isDerived).join('\n'));
	const viewData = $derived(data ? withDerived(data, indices, derivedKey ? derivedKey.split('\n') : []) : null);
	const realOf = (cols: (string | null)[]) =>
		realInputs(cols.filter((c): c is string => !!c), data?.layers ?? [], indices);
	const fetchColumns = $derived([...new Set([...realOf(wantedColumns), ...draftInputs])]);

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
		const missing = fetchColumns.filter((col) => needsValues(col) && !fetchingCols.has(col));
		const batches = planValueFetches(missing, colLayer, realOf([activeColumn])[0] ?? null, slots);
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
	const chartData = $derived(viewData && names && namesReady ? withNames(viewData, names.names) : viewData);

	// Waiting on values only for what is in front of the user, so a slow
	// dataset clicked past doesn't keep the map covered
	const mapLoading = $derived(realOf([activeColumn]).some((col) => needsValues(col)));
	const chartsLoading = $derived(!namesReady || realOf(chartCols).some((col) => needsValues(col)));
	const failedOnScreen = $derived(fetchColumns.filter((col) => failedCols.has(col)));

	function retryValues() {
		for (const col of failedOnScreen) failedCols.delete(col);
	}

	// New datasets start on their first computed measure and latest computed
	// period; choices already made are kept as results arrive.
	function syncChoices(next: SelectionLayer[]) {
		const saved = next.length ? takeSavedChoices(next) : null;
		if (saved?.indices.length) indices = saved.indices;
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
		// Custom indices aren't in the server's layers; their cards keep their choices
		for (const def of indices) {
			const key = indexLayerKey(def.id);
			const kept = choices[key] ?? saved?.choices[key];
			if (kept) updated[key] = kept;
		}
		const known = new Set([...next.map((l) => l.key), ...indices.map((def) => indexLayerKey(def.id))]);
		choices = updated;
		if (saved?.mapped) mappedLayer = saved.mapped;
		if (saved) hoverLayers = new Set(saved.hover);
		if (!mappedLayer || !known.has(mappedLayer)) {
			mappedLayer =
				next.find((l) => Object.values(l.cells).some((byPeriod) => Object.values(byPeriod).some(computed)))?.key ??
				next[0]?.key ??
				null;
		}
		hoverLayers = new Set([...hoverLayers].filter((k) => known.has(k)));
	}

	// The saved view's choices, indices, mapped and hover layers, as layer keys,
	// the first time there are layers; those no longer in the request are dropped
	function takeSavedChoices(next: SelectionLayer[]) {
		const view = savedView;
		if (!view) return null;
		// Taken once: polls must not restore it again (indices would come back
		// under new ids, and the saved mapped layer would undo the user's clicks)
		savedView = null;
		const refs = layerRefs(next);
		const saved: Record<string, Choice> = {};
		const changeFrom = (periods: { key: string }[], period: number, show?: ShowMode, from?: string) => {
			const f = from ? periods.findIndex((p) => p.key === from) : -1;
			return show && show !== 'year' && f >= 0 && f < period ? { show, from: f } : {};
		};
		for (const c of view.choices) {
			const key = layerKeyOf(refs, c.layer);
			const layer = next.find((l) => l.key === key);
			const period = layer?.periods.findIndex((p) => p.key === c.period) ?? -1;
			if (key && layer && period >= 0) {
				saved[key] = { measure: c.measure, period, ...changeFrom(layer.periods, period, c.show, c.from) };
			}
		}
		const restored: IndexDef[] = [];
		const indexKeys: (string | null)[] = [];
		for (const vi of view.indices ?? []) {
			const terms: Record<string, IndexTerm> = {};
			let fits = true;
			for (const [letter, t] of Object.entries(vi.terms)) {
				const key = layerKeyOf(refs, t.layer);
				const layer = next.find((l) => l.key === key);
				if (
					!key ||
					!layer ||
					!layer.measures.some((m) => m.key === t.measure) ||
					(t.period !== null && !layer.periods.some((p) => p.key === t.period))
				) {
					fits = false;
					break;
				}
				terms[letter] = { layer: key, measure: t.measure, period: t.period };
			}
			// The saved id, so saved charts of the index still apply
			const id = vi.id && !restored.some((r) => r.id === vi.id) ? vi.id : newIndexId();
			const def: IndexDef = { id, name: vi.name, formula: vi.formula, terms };
			const used = fits ? usedLetters(def) : [];
			const periods = fits ? indexPeriods(def, next) : [];
			if (!used.length || used.some((l) => !(l in terms)) || !periods.length) {
				indexKeys.push(null);
				continue;
			}
			restored.push(def);
			const key = indexLayerKey(def.id);
			indexKeys.push(key);
			const found = periods.findIndex((p) => p.key === vi.period);
			const period = found >= 0 ? found : periods.length - 1;
			saved[key] = { measure: 'index', period, ...changeFrom(periods, period, vi.show, vi.from) };
		}
		const keyOf = (t: ViewTarget | null) =>
			!t ? null : 'index' in t ? (indexKeys[t.index] ?? null) : layerKeyOf(refs, t);
		const mapped = keyOf(view.mapped);
		// A mapped change with no saved palette gets the diverging one, as
		// switching a card off One year does
		const show = mapped ? saved[mapped]?.show : undefined;
		if (show && show !== 'year' && !(view.palette && view.palette in PALETTES)) currentPalette = DIVERGING_DEFAULT;
		return {
			choices: saved,
			indices: restored,
			mapped,
			hover: view.hover.map(keyOf).filter((k): k is string => !!k)
		};
	}

	function setChoice(key: string, patch: Partial<Choice>) {
		choices = { ...choices, [key]: { ...choices[key], ...patch } };
	}

	// Off One year, the range starts at the first period and ends at the one
	// picked (or the last, when that was the first); the palette turns
	// diverging, since a change runs either side of zero
	function setShow(layer: SelectionLayer, show: ShowMode) {
		const choice = choices[layer.key];
		if (!choice) return;
		const was = choice.show ?? 'year';
		if (show === 'year') return setChoice(layer.key, { show });
		let { from, period } = choice;
		if (from === undefined || from >= period) {
			from = 0;
			if (period === 0) period = layer.periods.length - 1;
		}
		setChoice(layer.key, { show, from, period });
		if (was === 'year' && !isDiverging(currentPalette)) currentPalette = DIVERGING_DEFAULT;
	}

	// The handles can't meet: from stays before to
	function setFrom(layer: SelectionLayer, input: HTMLInputElement) {
		const choice = choices[layer.key];
		const from = Math.min(Number(input.value), choice.period - 1);
		setChoice(layer.key, { from });
		input.value = String(from);
	}

	function setTo(layer: SelectionLayer, input: HTMLInputElement) {
		const choice = choices[layer.key];
		const period = Math.max(Number(input.value), (choice.from ?? 0) + 1);
		setChoice(layer.key, { period });
		input.value = String(period);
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
	let chartPanel = $state<{ exportAll: () => Promise<void>; removeColumns: (drop: (col: string) => boolean) => void } | null>(null);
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
		// Leaving for Other options and coming back (e.g. Map it → Chart it)
		// remounts the step: hand the current view back so indices, change
		// settings and the rest come back as they were. A share link opened
		// meanwhile has already set its own view, which wins
		if (!get(pendingView)) pendingView.set(get(liveView));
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
			const record = viewData?.features[String(feature.properties?.id ?? id)];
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
			// An index has no measure: its name labels the row instead
			const label = info?.measure || info?.layer || prettyColumn(col);
			const meta = info ? [info.measure ? info.layer : '', info.period].filter(Boolean).join(' · ') : '';
			if (meta) lines.push(`<div class="popup-desc">${escapeHtml(meta)}</div>`);
			lines.push(
				`<div class="popup-row${col === activeColumn ? ' popup-row-active' : ''}"><span class="popup-col">${escapeHtml(label)}</span><span class="popup-val">${escapeHtml(formatValue(col, value))}</span></div>`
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
		const values = viewData && activeColumn
			? Object.values(viewData.features)
					.map((f) => f[activeColumn!])
					.filter((v) => v !== null && v !== undefined && !isNaN(Number(v)))
					.map(Number)
			: [];
		if (!viewData || !activeColumn || values.length === 0) {
			stats = null;
			currentBreaks = null;
			paintAll(NO_VALUE_COLOR);
			return;
		}
		let breaks: number[];
		const change = parseDerived(activeColumn)?.kind === 'chg';
		if (currentMethod === 'equal' && change && isDiverging(currentPalette)) breaks = centeredBreaks(values, 5);
		else if (currentMethod === 'quantile') breaks = quantileBreaks(values, 5);
		else if (currentMethod === 'equal') breaks = equalBreaks(values, 5);
		else breaks = (await import('simple-statistics')).jenks(values, 5) as number[];
		const palette = PALETTES[currentPalette].colors;
		for (const fc of fcOnMap) {
			if (!m.getLayer(fcFillId(fc))) continue;
			const expr = buildColorExpression(fc, activeColumn, breaks, palette, viewData.features);
			m.setPaintProperty(fcFillId(fc), 'fill-color', expr as maplibregl.ExpressionSpecification);
		}
		currentBreaks = breaks;
		stats = computeStats(values);
	}

	$effect(() => {
		void activeColumn; void currentPalette; void currentMethod; void fcOnMap; void viewData;
		if (mapReady) void applyColors();
	});

	// What the page shows, for Copy share link (GEO-215): datasets by name,
	// not by position, so the link still applies if the cart changes
	$effect(() => {
		if (!data?.layers.length) {
			liveView.set(null);
			return;
		}
		const refs = layerRefs(data.layers);
		const changeOf = (layer: SelectionLayer, choice: Choice | undefined) =>
			choice?.show && choice.show !== 'year' && choice.from !== undefined && layer.periods[choice.from]
				? { show: choice.show, from: layer.periods[choice.from].key }
				: {};
		// Each saved index's position, by layer key: an index whose dataset has
		// gone is left out, so positions follow the saved list, not `indices`
		const indexPos = new Map<string, number>();
		const savedIndices = indices.flatMap((def) => {
			const terms: Record<string, { layer: LayerRef; measure: string; period: string | null }> = {};
			for (const [letter, t] of Object.entries(def.terms)) {
				const ref = refs.get(t.layer);
				if (!ref) return [];
				terms[letter] = { layer: ref, measure: t.measure, period: t.period };
			}
			const key = indexLayerKey(def.id);
			const layer = layers.find((l) => l.key === key);
			const choice = choices[key];
			const period = layer && choice ? layer.periods[choice.period]?.key : undefined;
			indexPos.set(key, indexPos.size);
			return [
				{
					id: def.id,
					name: def.name,
					formula: def.formula,
					terms,
					...(period ? { period } : {}),
					...(layer ? changeOf(layer, choice) : {})
				}
			];
		});
		const target = (key: string): ViewTarget | null => {
			if (!isIndexLayer(key)) return refs.get(key) ?? null;
			const n = indexPos.get(key);
			return n !== undefined ? { index: n } : null;
		};
		liveView.set({
			tab: activeTab,
			mapped: mappedLayer ? target(mappedLayer) : null,
			hover: [...hoverLayers].flatMap((k) => target(k) ?? []),
			choices: data.layers.flatMap((layer) => {
				const choice = choices[layer.key];
				const period = choice && layer.periods[choice.period];
				const ref = refs.get(layer.key);
				return choice && period && ref
					? [{ layer: ref, measure: choice.measure, period: period.key, ...changeOf(layer, choice) }]
					: [];
			}),
			...(savedIndices.length ? { indices: savedIndices } : {}),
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
					<div class="mb-1 flex items-center gap-1.5">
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
							{@const changing = (choice?.show ?? 'year') !== 'year' && choice?.from !== undefined}
							{@const def = indexOf(layer.key)}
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
										class="min-w-0 flex-1 truncate text-left text-sm font-bold text-foreground {def ? 'italic' : ''}"
										title={layer.title}
										aria-pressed={mapped}
										aria-label="Map {layer.title}"
									>{layer.title}</button>
									{#if def}
										<span class="hover-toggle flex shrink-0 items-center">
											<Button variant="ghost" size="icon-sm" class="size-6" aria-label="Edit {def.name}" onclick={() => openIndexDialog(def)}>
												<Pencil class="size-3.5" />
											</Button>
											<Button
												variant="ghost"
												size="icon-sm"
												class="size-6 hover:text-destructive"
												aria-label="Remove {def.name}"
												onclick={() => removeIndex(def)}
											>
												<X class="size-3.5" />
											</Button>
										</span>
									{/if}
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
								{#if def}
									<p class="mt-0.5 text-xs text-muted-foreground [overflow-wrap:anywhere]">{formulaLine(def)}</p>
								{/if}

								{#if choice}
										<div class="layer-fields">
											{#if !def}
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
													{/if}

													{#if layer.periods.length > 1}
													<span class="field-label" id="show-label-{layer.key}">Show</span>
												<div class="show-switch" role="radiogroup" aria-labelledby="show-label-{layer.key}">
													{#each SHOW_OPTIONS as opt (opt.value)}
														<button
															type="button"
															role="radio"
															aria-checked={(choice.show ?? 'year') === opt.value}
															class="show-option"
															onclick={() => setShow(layer, opt.value)}
														>{opt.label}</button>
													{/each}
												</div>
											{/if}

											<label class="field-label" for="period-{layer.key}">{changing ? 'Years' : 'Time period'}</label>
											{#if layer.periods.length > 1 && changing}
												<div class="flex items-center gap-2">
													<span class="period-value">{layer.periods[choice.from ?? 0]?.label}</span>
													<div class="period-track min-w-0 flex-1">
														{#each layer.periods as p, i (p.key)}
															<span
																class="period-tick {computed(layer.cells[choice.measure]?.[p.key]) ? '' : 'period-tick-missing'}"
																style="--at: {i / (layer.periods.length - 1)}"
																aria-hidden="true"
															></span>
														{/each}
														<input
															type="range"
															min="0"
															max={layer.periods.length - 1}
															step="1"
															value={choice.from}
															style:z-index={(choice.from ?? 0) > (layer.periods.length - 1) / 2 ? 3 : 1}
															oninput={(e) => setFrom(layer, e.currentTarget)}
															aria-label="First year for {layer.title}"
															aria-valuetext={layer.periods[choice.from ?? 0]?.label}
															class="period-slider period-slider-dual"
														/>
														<input
															id="period-{layer.key}"
															type="range"
															min="0"
															max={layer.periods.length - 1}
															step="1"
															value={choice.period}
															style:z-index="2"
															oninput={(e) => setTo(layer, e.currentTarget)}
															aria-label="Last year for {layer.title}"
															aria-valuetext={period?.label}
															class="period-slider period-slider-dual"
														/>
													</div>
													<span class="period-value">{period?.label}</span>
												</div>
											{:else if layer.periods.length > 1}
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
											{#if def && layer.periods.length > 1}
												<p class="col-span-2 text-xs text-muted-foreground">
													Years all inputs have: {layer.periods[0].label}–{layer.periods[layer.periods.length - 1].label}
												</p>
											{/if}
										</div>

									{@const colProgress = col ? viewData?.col_progress[col] : undefined}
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
						{#if data && data.layers.length}
							{@const full = indices.length >= MAX_INDICES}
							<!-- The title is on a wrapper: a disabled button takes no pointer events -->
							<span
								class="inline-block"
								title={full ? `Up to ${MAX_INDICES} custom indices: remove one to add another.` : undefined}
							>
								<Button variant="link" size="xs" class="px-0" disabled={full} onclick={() => openIndexDialog(null)}>
									<Plus />Add custom index
								</Button>
							</span>
						{/if}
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
							{#if colInfo[activeColumn] && (colInfo[activeColumn].measure || colInfo[activeColumn].period)}
								<span class="mt-0.5 block text-xs text-muted-foreground">
									{[colInfo[activeColumn].measure, colInfo[activeColumn].period].filter(Boolean).join(' · ')}
								</span>
							{/if}
						</span>
						<ChevronDown class="mt-0.5 size-4 shrink-0 text-muted-foreground transition-transform {legendOpen ? 'rotate-180' : ''}" aria-hidden="true" />
					</button>
					{#if legendOpen}
					<div id="map-legend-body">
					<MapLegend palette={PALETTES[currentPalette].colors} breaks={currentBreaks} unit={unitOf(activeColumn)} />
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
								<div><dt class="stat-label">Min</dt><dd class="stat-value">{fmt(stats.min)}{unitOf(activeColumn)}</dd></div>
								<div><dt class="stat-label">Max</dt><dd class="stat-value">{fmt(stats.max)}{unitOf(activeColumn)}</dd></div>
								<div><dt class="stat-label">Mean</dt><dd class="stat-value">{fmt(stats.mean)}{unitOf(activeColumn)}</dd></div>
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

<IndexDialog
	bind:open={indexDialogOpen}
	layers={data?.layers ?? []}
	editing={editingIndex}
	takenNames={indices.filter((i) => i.id !== editingIndex?.id).map((i) => i.name)}
	preview={previewOf}
	onDraft={(def) => (draftIndex = def)}
	onSave={saveIndex}
/>

<style>
	.panel-title {
		font-family: var(--font-heading);
		font-size: var(--text-sm);
		font-weight: 700;
		color: var(--foreground);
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
	/* One year | Difference | % change (GEO-200) */
	.show-switch {
		display: inline-flex;
		justify-self: start;
		border: 1px solid var(--border);
		border-radius: 4px;
		overflow: hidden;
	}
	.show-option {
		padding: 1px 8px;
		font-size: var(--text-xs);
		color: var(--muted-foreground);
	}
	.show-option[aria-checked='true'] {
		background: var(--primary);
		color: var(--primary-foreground);
		font-weight: 700;
	}
	.show-option:focus-visible { outline: 2px solid var(--ring); outline-offset: -2px; }
	/* Two handles on one track: the second input lies over the first, and only the thumbs take clicks.
	   To is on top (z-index 2) unless From is in the right half (z-index 3), so near either end
	   the thumb that can still move isn't covered by the other */
	.period-slider-dual { pointer-events: none; }
	.period-slider-dual + .period-slider-dual { position: absolute; left: 0; top: 0; }
	.period-slider-dual::-webkit-slider-thumb { pointer-events: auto; }
	.period-slider-dual::-moz-range-thumb { pointer-events: auto; }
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
