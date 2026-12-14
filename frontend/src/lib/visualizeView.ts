import { writable } from 'svelte/store';
import type { SelectionLayer } from '#lib/api.js';
import type { ChartCard } from '#lib/components/viz/chartTypes.js';
import type { ShowMode } from './utils/derivedColumns';

/**
 * Map & Visualize's settings, saved with a share link made there (GEO-215):
 * the recipe's optional `view` (backend/analytics/recipe.py checks its shape).
 * Opening the link applies whatever still fits the request as the viewer sees
 * it; anything that doesn't (a dataset since dropped, a period gone) falls back
 * to the page's defaults.
 */
export interface VisualizeView {
	tab: 'map' | 'charts';
	/** The mapped dataset, or index */
	mapped: ViewTarget | null;
	/** Datasets and indices ticked to show in the hover popup */
	hover: ViewTarget[];
	/** Each dataset's measure and period, by their keys */
	choices: ViewChoice[];
	/** Custom indices; absent in views without any */
	indices?: ViewIndex[];
	palette: string | null;
	method: 'quantile' | 'equal' | 'jenks' | null;
	/** The charts tab's charts; null when it was never opened (its defaults) */
	charts: ChartCard[] | null;
	camera: Camera | null;
}

/** A dataset's measure and period; with show and from when it shows a change (GEO-200) */
export interface ViewChoice {
	layer: LayerRef;
	measure: string;
	period: string;
	show?: ShowMode;
	/** The change's first period, by key */
	from?: string;
}

/** A custom index (GEO-200); its terms' datasets named like any layer */
export interface ViewIndex {
	/** The page's id for it, so saved charts of it still apply; absent in older views */
	id?: string;
	name: string;
	formula: string;
	terms: Record<string, { layer: LayerRef; measure: string; period: string | null }>;
	show?: ShowMode;
	/** The index's period (a label, or "~fixed") and a change's first period */
	period?: string;
	from?: string;
}

/** A dataset, or one of the view's indices by position */
export type ViewTarget = LayerRef | { index: number };

/**
 * A layer named by what it is, not where it sits, since a dataset can be
 * dropped by the time a link is opened: its dataset, its feature version (or
 * null), and which of the layers with both it is, from 0.
 */
export interface LayerRef {
	dataset: string;
	version: string | null;
	n: number;
}

export interface Camera {
	center: [number, number];
	zoom: number;
	bearing: number;
	pitch: number;
}

/** Each layer's ref, by layer key. */
export function layerRefs(layers: SelectionLayer[]): Map<string, LayerRef> {
	const seen = new Map<string, number>();
	const refs = new Map<string, LayerRef>();
	for (const layer of layers) {
		const id = `${layer.dataset}\u0000${layer.version ?? ''}`;
		const n = seen.get(id) ?? 0;
		seen.set(id, n + 1);
		refs.set(layer.key, { dataset: layer.dataset, version: layer.version ?? null, n });
	}
	return refs;
}

/** The key of the layer a ref names, or null when there's no such layer now. */
export function layerKeyOf(refs: Map<string, LayerRef>, ref: LayerRef | null | undefined): string | null {
	if (!ref) return null;
	for (const [key, r] of refs) {
		if (r.dataset === ref.dataset && r.version === (ref.version ?? null) && r.n === ref.n) return key;
	}
	return null;
}

const isObject = (v: unknown): v is Record<string, unknown> => !!v && typeof v === 'object' && !Array.isArray(v);

function parseRef(v: unknown): LayerRef | null {
	if (!isObject(v) || typeof v.dataset !== 'string') return null;
	const version = typeof v.version === 'string' ? v.version : null;
	const n = Number.isInteger(v.n) && (v.n as number) >= 0 ? (v.n as number) : 0;
	return { dataset: v.dataset, version, n };
}

/** As recipe.py's INDEX_ID */
const INDEX_ID = /^[A-Za-z0-9_-]{1,40}$/;
const SHOWS: ShowMode[] = ['year', 'diff', 'pct'];
const parseShow = (v: unknown): ShowMode | undefined => (SHOWS.includes(v as ShowMode) ? (v as ShowMode) : undefined);

function parseIndex(v: unknown): ViewIndex | null {
	if (!isObject(v) || typeof v.name !== 'string' || typeof v.formula !== 'string' || !isObject(v.terms)) return null;
	const terms: ViewIndex['terms'] = {};
	for (const [letter, t] of Object.entries(v.terms)) {
		if (!/^[A-Z]$/.test(letter) || !isObject(t)) continue;
		const layer = parseRef(t.layer);
		if (!layer || typeof t.measure !== 'string' || !(t.period === null || typeof t.period === 'string')) continue;
		terms[letter] = { layer, measure: t.measure, period: t.period };
	}
	if (!Object.keys(terms).length) return null;
	const show = parseShow(v.show);
	return {
		...(typeof v.id === 'string' && INDEX_ID.test(v.id) ? { id: v.id } : {}),
		name: v.name,
		formula: v.formula,
		terms,
		...(show ? { show } : {}),
		...(typeof v.period === 'string' ? { period: v.period } : {}),
		...(typeof v.from === 'string' ? { from: v.from } : {})
	};
}

/** A stored view, checked: null if it isn't one; parts that aren't well formed are left out. */
export function parseView(value: unknown): VisualizeView | null {
	if (!isObject(value)) return null;
	const list = (v: unknown) => (Array.isArray(v) ? v : []);
	const camera = isObject(value.camera) &&
		Array.isArray(value.camera.center) &&
		value.camera.center.length === 2 &&
		value.camera.center.every((n) => typeof n === 'number') &&
		typeof value.camera.zoom === 'number'
		? {
				center: value.camera.center as [number, number],
				zoom: value.camera.zoom,
				bearing: typeof value.camera.bearing === 'number' ? value.camera.bearing : 0,
				pitch: typeof value.camera.pitch === 'number' ? value.camera.pitch : 0
			}
		: null;
	// Malformed indices are dropped; targets follow the ones kept to their new
	// positions, and those pointing at a dropped one are dropped too
	const parsed = list(value.indices).map(parseIndex);
	const indices = parsed.filter((i): i is ViewIndex => !!i);
	let kept = 0;
	const position = parsed.map((i) => (i ? kept++ : -1));
	const parseTarget = (v: unknown): ViewTarget | null => {
		if (!isObject(v) || !('index' in v)) return parseRef(v);
		const n = Number.isInteger(v.index) ? (position[v.index as number] ?? -1) : -1;
		return n >= 0 ? { index: n } : null;
	};
	return {
		tab: value.tab === 'charts' ? 'charts' : 'map',
		mapped: parseTarget(value.mapped),
		hover: list(value.hover).map(parseTarget).filter((r): r is ViewTarget => !!r),
		choices: list(value.choices).flatMap((c) => {
			const layer = isObject(c) ? parseRef(c.layer) : null;
			return layer && typeof c.measure === 'string' && typeof c.period === 'string'
				? [
						{
							layer,
							measure: c.measure,
							period: c.period,
							...(parseShow(c.show) ? { show: parseShow(c.show) } : {}),
							...(typeof c.from === 'string' ? { from: c.from } : {})
						}
					]
				: [];
		}),
		palette: typeof value.palette === 'string' ? value.palette : null,
		method: value.method === 'quantile' || value.method === 'equal' || value.method === 'jenks' ? value.method : null,
		charts: Array.isArray(value.charts)
			? value.charts.filter((c): c is ChartCard => isObject(c) && typeof c.type === 'string')
			: null,
		camera,
		...(indices.length ? { indices } : {})
	};
}

/** A view from a link, for Map & Visualize to apply when it opens; it takes it once. */
export const pendingView = writable<VisualizeView | null>(null);

/** What Map & Visualize shows now, for Copy share link; null when it isn't open. */
export const liveView = writable<VisualizeView | null>(null);
