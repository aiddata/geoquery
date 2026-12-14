import type { FeatureValues, SelectionPayload, VisualizationFeature } from '#lib/api.js';
import type { ChartCard } from '#lib/components/viz/chartTypes.js';

/**
 * The Visualize step asks for values only for the columns it shows (GEO-219).
 * `next` holds values for the columns in `sent`; the values `prev` already had
 * for other columns are kept, so a response that didn't ask for a column
 * doesn't erase it. A column no longer computed for the selection is dropped.
 */
export function mergeColumns(
	prev: SelectionPayload | null,
	next: SelectionPayload,
	sent: Iterable<string>
): SelectionPayload {
	if (!prev) return next;
	const asked = new Set(sent);
	const carried = next.columns.filter((col) => !asked.has(col));
	if (!carried.length) return next;
	const features: SelectionPayload['features'] = {};
	for (const [id, record] of Object.entries(next.features)) {
		const old = prev.features[id];
		if (!old) {
			features[id] = record;
			continue;
		}
		const merged = { ...record };
		for (const col of carried) if (col in old) merged[col] = old[col];
		features[id] = merged;
	}
	return { ...next, features };
}

/**
 * `data` with the values of `columns` replaced by `values` (per feature id,
 * from fetchSelectionValues). A feature missing from `values` has none.
 */
export function mergeValues(
	data: SelectionPayload,
	values: Record<string, Record<string, string | number | null>>,
	columns: string[]
): SelectionPayload {
	const features: SelectionPayload['features'] = {};
	for (const [id, record] of Object.entries(data.features)) {
		const merged = { ...record };
		for (const col of columns) {
			const value = values[id]?.[col];
			if (value === undefined) delete merged[col];
			else merged[col] = value;
		}
		features[id] = merged;
	}
	return { ...data, features };
}

/**
 * The selection's features as the page keeps them, from the reply's ids per
 * boundary set and its values per feature id. Names are filled in later, for
 * the charts (fetchSelectionNames, in #lib/api); until then a feature is "Feature <id>",
 * as the server names a feature without one.
 */
export function selectionFeatures(
	featureFcs: Record<string, number[]>,
	values: FeatureValues
): Record<string, VisualizationFeature> {
	const features: Record<string, VisualizationFeature> = {};
	for (const [fc, ids] of Object.entries(featureFcs)) {
		for (const id of ids) features[id] = { name: `Feature ${id}`, fc, ...values[id] };
	}
	return features;
}

/**
 * `data` with its features named from `names` (per feature id, from
 * fetchSelectionNames), for the charts; a feature not in `names` keeps the
 * name it has (GEO-225).
 */
export function withNames(data: SelectionPayload, names: Record<string, string>): SelectionPayload {
	const features: SelectionPayload['features'] = {};
	for (const [id, record] of Object.entries(data.features)) {
		features[id] = id in names ? { ...record, name: names[id] } : record;
	}
	return { ...data, features };
}

/** The columns a set of chart cards draws */
export function cardColumns(cards: ChartCard[]): string[] {
	const cols = new Set<string>();
	for (const card of cards) {
		if (card.type === 'time_series' || card.type === 'correlation') card.columns.forEach((c) => cols.add(c));
		else if (card.type === 'scatter') [card.xCol, card.yCol].forEach((c) => cols.add(c));
		else cols.add(card.column);
	}
	cols.delete('');
	return [...cols];
}

/** `cards` without `drop`'s columns: series leave multi-column charts, and charts left with nothing go */
export function withoutColumns(cards: ChartCard[], drop: (col: string) => boolean): ChartCard[] {
	return cards.flatMap((card): ChartCard[] => {
		if (card.type === 'time_series' || card.type === 'correlation') {
			const columns = card.columns.filter((c) => !drop(c));
			return columns.length ? [{ ...card, columns }] : [];
		}
		if (card.type === 'scatter') return drop(card.xCol) || drop(card.yCol) ? [] : [card];
		return drop(card.column) ? [] : [card];
	});
}

/**
 * Which values requests to start next. Columns are grouped by dataset, one
 * request each, so a dataset that is slow to read (one being reset, say)
 * doesn't hold up the others; the mapped column's dataset goes first, and no
 * more requests start than there are free `slots`. The rest wait their turn,
 * and are dropped if they leave the screen first.
 */
export function planValueFetches(
	missing: string[],
	layerOf: Record<string, string>,
	active: string | null,
	slots: number
): string[][] {
	const groups = new Map<string, string[]>();
	for (const col of missing) {
		const key = layerOf[col] ?? `col:${col}`;
		const group = groups.get(key);
		if (group) group.push(col);
		else groups.set(key, [col]);
	}
	const ordered = [...groups.values()];
	const first = active ? ordered.findIndex((cols) => cols.includes(active)) : -1;
	if (first > 0) ordered.unshift(...ordered.splice(first, 1));
	return ordered.slice(0, Math.max(slots, 0));
}
