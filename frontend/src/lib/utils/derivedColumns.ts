import type { SelectionLayer, SelectionPayload } from '#lib/api.js';
import { evaluateFormula, formulaColumns, parseFormula, type FormulaExpr } from '../formula';
import { numericValue } from '../viz';

/**
 * Derived columns (GEO-200): a dataset's change between two periods, and
 * custom indices, computed in the browser from the real columns the page
 * fetches. Their ids start with `~`, which no real column's does; the parts
 * are URI-encoded (`.` and `~` too) and joined with `~`, then a `.suffix`
 * the charts show as the field name.
 */

export type ShowMode = 'year' | 'diff' | 'pct';
export type ChangeMode = Exclude<ShowMode, 'year'>;

/** One input of an index: a dataset's measure at a fixed period, or (null) at the index's own period */
export interface IndexTerm {
	/** The dataset's layer key */
	layer: string;
	measure: string;
	/** A period key of that dataset, or null for "Same year" */
	period: string | null;
}

export interface IndexDef {
	id: string;
	name: string;
	/** Over the term letters, as `parseFormula` reads it */
	formula: string;
	terms: Record<string, IndexTerm>;
}

/** The one period of an index whose terms are all fixed */
export const FIXED_PERIOD = '~fixed';
export const LETTERS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'.split('');

const enc = (s: string) => encodeURIComponent(s).replace(/\./g, '%2E').replace(/~/g, '%7E');

export function newIndexId(): string {
	return Math.random().toString(36).slice(2, 10);
}

export function isDerived(col: string): boolean {
	return col.startsWith('~');
}

export function indexLayerKey(id: string): string {
	return `~idxlayer~${enc(id)}`;
}

export function isIndexLayer(key: string): boolean {
	return key.startsWith('~idxlayer~');
}

export function indexColumn(id: string, period: string): string {
	return `~idx~${enc(id)}~${enc(period)}.index`;
}

export function changeColumn(layer: string, measure: string, from: string, to: string, mode: ChangeMode): string {
	const suffix = mode === 'pct' ? 'percent_change' : 'difference';
	return `~chg~${[layer, measure, from, to].map(enc).join('~')}~${mode}.${suffix}`;
}

export type Derived =
	| { kind: 'idx'; id: string; period: string }
	| { kind: 'chg'; layer: string; measure: string; from: string; to: string; mode: ChangeMode };

export function parseDerived(col: string): Derived | null {
	if (!isDerived(col)) return null;
	const dot = col.indexOf('.');
	const parts = (dot < 0 ? col : col.slice(0, dot)).split('~').slice(1);
	try {
		if (parts[0] === 'idx' && parts.length === 3) {
			return { kind: 'idx', id: decodeURIComponent(parts[1]), period: decodeURIComponent(parts[2]) };
		}
		if (parts[0] === 'chg' && parts.length === 6 && (parts[5] === 'diff' || parts[5] === 'pct')) {
			const [layer, measure, from, to] = parts.slice(1, 5).map(decodeURIComponent);
			return { kind: 'chg', layer, measure, from, to, mode: parts[5] };
		}
	} catch {
		return null;
	}
	return null;
}

/** A column that shows an index, or a change built on one */
export function dependsOnIndex(col: string, id: string): boolean {
	const d = parseDerived(col);
	if (!d) return false;
	return d.kind === 'idx' ? d.id === id : d.layer === indexLayerKey(id);
}

/** The letters a formula uses, once each; none when it doesn't parse */
export function usedLetters(def: IndexDef): string[] {
	try {
		return [...new Set(formulaColumns(parseFormula(def.formula)))].filter((n) => /^[A-Z]$/.test(n));
	} catch {
		return [];
	}
}

/**
 * An index's periods: the labels every Same-year term's dataset has (period
 * keys differ between datasets, labels don't), in the first such dataset's
 * order; or one fixed period when every term has its own.
 */
export function indexPeriods(def: IndexDef, layers: SelectionLayer[]): { key: string; label: string }[] {
	const following = usedLetters(def)
		.map((letter) => def.terms[letter])
		.filter((t): t is IndexTerm => !!t && t.period === null);
	if (!following.length) return [{ key: FIXED_PERIOD, label: 'One value' }];
	const lists = following.map((t) => layers.find((l) => l.key === t.layer)?.periods.map((p) => p.label) ?? []);
	const labels = lists[0].filter((label) => lists.every((list) => list.includes(label)));
	return [...new Set(labels)].map((label) => ({ key: label, label }));
}

/** The real column each term reads at an index period; null when its dataset has none */
export function termColumns(def: IndexDef, period: string, layers: SelectionLayer[]): Record<string, string | null> {
	const out: Record<string, string | null> = {};
	for (const [letter, term] of Object.entries(def.terms)) {
		const layer = layers.find((l) => l.key === term.layer);
		const key = term.period ?? layer?.periods.find((p) => p.label === period)?.key;
		out[letter] = (layer && key && layer.cells[term.measure]?.[key]) || null;
	}
	return out;
}

/** An index as a layer, so the cards, popup and charts treat it like a dataset */
export function indexLayer(def: IndexDef, layers: SelectionLayer[]): SelectionLayer {
	const periods = indexPeriods(def, layers);
	return {
		key: indexLayerKey(def.id),
		dataset: `~index:${def.id}`,
		version: null,
		title: def.name,
		measures: [{ key: 'index', description: def.name }],
		periods,
		cells: { index: Object.fromEntries(periods.map((p) => [p.key, indexColumn(def.id, p.key)])) }
	};
}

function layerFor(key: string, layers: SelectionLayer[], indices: IndexDef[]): SelectionLayer | undefined {
	const found = layers.find((l) => l.key === key);
	if (found) return found;
	const def = indices.find((i) => indexLayerKey(i.id) === key);
	return def ? indexLayer(def, layers) : undefined;
}

/**
 * The columns a derived column is computed from, one level down: real
 * columns, or an index's columns for a change of an index. `layers` are the
 * request's datasets.
 */
export function inputsOf(col: string, layers: SelectionLayer[], indices: IndexDef[]): string[] {
	const d = parseDerived(col);
	if (!d) return [];
	if (d.kind === 'chg') {
		const cells = layerFor(d.layer, layers, indices)?.cells[d.measure] ?? {};
		return [cells[d.from], cells[d.to]].filter((c): c is string => !!c);
	}
	const def = indices.find((i) => i.id === d.id);
	if (!def) return [];
	const cols = termColumns(def, d.period, layers);
	return usedLetters(def)
		.map((letter) => cols[letter])
		.filter((c): c is string => !!c);
}

/** Whether every input of a derived column resolves to a column that exists */
function hasAllInputs(col: string, layers: SelectionLayer[], indices: IndexDef[]): boolean {
	const d = parseDerived(col);
	if (!d) return false;
	if (d.kind === 'chg') {
		const cells = layerFor(d.layer, layers, indices)?.cells[d.measure] ?? {};
		return !!cells[d.from] && !!cells[d.to];
	}
	const def = indices.find((i) => i.id === d.id);
	if (!def) return false;
	const letters = usedLetters(def);
	const cols = termColumns(def, d.period, layers);
	return letters.length > 0 && letters.every((letter) => !!cols[letter]);
}

/** Every real column `cols` need: real ones as they are, derived ones expanded */
export function realInputs(cols: string[], layers: SelectionLayer[], indices: IndexDef[]): string[] {
	const out = new Set<string>();
	const visit = (col: string, depth: number) => {
		if (!isDerived(col)) {
			out.add(col);
			return;
		}
		if (depth > 3) return;
		for (const input of inputsOf(col, layers, indices)) visit(input, depth + 1);
	};
	for (const col of cols) visit(col, 0);
	return [...out];
}

export function changeValue(from: number | null, to: number | null, mode: ChangeMode): number | null {
	if (from === null || to === null) return null;
	const value = mode === 'diff' ? to - from : from === 0 ? null : ((to - from) / Math.abs(from)) * 100;
	return value !== null && Number.isFinite(value) ? value : null;
}

/** An index's value for one feature, from its terms' columns; null when it has none */
function indexValue(expr: FormulaExpr | null, cols: Record<string, string | null>, record: Record<string, unknown>): number | null {
	if (!expr) return null;
	const vars: Record<string, number | null> = {};
	for (const [letter, c] of Object.entries(cols)) vars[letter] = c ? numericValue(record[c]) : null;
	const value = evaluateFormula(expr, vars);
	return value !== null && Number.isFinite(value) ? value : null;
}

/**
 * How many features would have a value for an index at a period, read
 * straight from its inputs (for the dialog's preview, without copying every
 * feature as `withDerived` does)
 */
export function countIndexValues(data: SelectionPayload, def: IndexDef, period: string): number {
	let expr: FormulaExpr;
	try {
		expr = parseFormula(def.formula);
	} catch {
		return 0;
	}
	const real = data.layers.filter((l) => !isIndexLayer(l.key));
	const cols = termColumns(def, period, real);
	let n = 0;
	for (const record of Object.values(data.features)) if (indexValue(expr, cols, record) !== null) n++;
	return n;
}

function progressOf(inputs: string[], progress: SelectionPayload['col_progress']) {
	const known = inputs.map((c) => progress[c]);
	if (!known.length || known.some((p) => !p)) return { total: 0, done: 0, failed: 0 };
	return {
		total: Math.max(...known.map((p) => p.total)),
		done: Math.min(...known.map((p) => p.done)),
		failed: Math.max(...known.map((p) => p.failed))
	};
}

/**
 * `data` with its indices added as layers, every index column listed (so the
 * charts can pick them, with progress from their inputs), the change columns
 * in `wanted` listed, and values for the derived columns in `wanted`. A
 * missing or non-numeric input, a division by zero, or a % change from 0 is
 * null. `data` itself is never changed.
 */
export function withDerived(data: SelectionPayload, indices: IndexDef[], wanted: string[]): SelectionPayload {
	const wantedDerived = wanted.filter(isDerived);
	if (!indices.length && !wantedDerived.length) return data;
	const real = data.layers.filter((l) => !isIndexLayer(l.key));
	const all = [...real, ...indices.map((def) => indexLayer(def, real))];
	const columns = [...data.columns];
	const listed = new Set(columns);
	const col_groups = { ...data.col_groups };
	const col_descriptions = { ...data.col_descriptions };
	const col_dataset_titles = { ...data.col_dataset_titles };
	const col_temporal = { ...data.col_temporal };
	const col_progress = { ...data.col_progress };

	const list = (col: string, group: string, title: string, description: string, temporal: string | null) => {
		if (!listed.has(col)) {
			columns.push(col);
			listed.add(col);
			col_groups[group] = [...(col_groups[group] ?? []), col];
		}
		col_dataset_titles[col] = title;
		col_descriptions[col] = description;
		if (temporal) col_temporal[col] = temporal;
		col_progress[col] = hasAllInputs(col, real, indices)
			? progressOf(inputsOf(col, real, indices), col_progress)
			: { total: 0, done: 0, failed: 0 };
	};

	// Index columns first, so a change of an index sees their progress
	for (const def of indices) {
		for (const p of indexPeriods(def, real)) {
			list(indexColumn(def.id, p.key), `${def.name} · index`, def.name, def.name, p.key === FIXED_PERIOD ? null : p.label);
		}
	}
	for (const col of wantedDerived) {
		const d = parseDerived(col);
		if (d?.kind !== 'chg') continue;
		const layer = all.find((l) => l.key === d.layer);
		if (!layer) continue;
		const label = (key: string) => layer.periods.find((p) => p.key === key)?.label ?? key;
		const what = d.mode === 'pct' ? '% change' : 'Difference';
		list(col, `${layer.title} · change`, layer.title, `${what} ${label(d.from)}–${label(d.to)}`, null);
	}

	// What to compute: the wanted derived columns, and the index columns a wanted change reads
	const needed = new Set<string>();
	for (const col of wantedDerived) {
		const d = parseDerived(col);
		if (!d) continue;
		needed.add(col);
		if (d.kind === 'chg') for (const input of inputsOf(col, real, indices)) if (isDerived(input)) needed.add(input);
	}
	const order = [...needed].sort(
		(a, b) => Number(parseDerived(a)?.kind === 'chg') - Number(parseDerived(b)?.kind === 'chg')
	);
	const exprs = new Map<string, FormulaExpr | null>();
	for (const def of indices) {
		try {
			exprs.set(def.id, parseFormula(def.formula));
		} catch {
			exprs.set(def.id, null);
		}
	}

	// Nothing to compute: share the records instead of copying them all
	let features = data.features;
	if (order.length) {
		features = {};
		for (const [id, record] of Object.entries(data.features)) features[id] = { ...record };
	}
	const records = Object.values(features);
	for (const col of order) {
		const d = parseDerived(col)!;
		if (d.kind === 'idx') {
			const def = indices.find((i) => i.id === d.id);
			const expr = def ? exprs.get(def.id) : null;
			const cols = def ? termColumns(def, d.period, real) : {};
			for (const record of records) record[col] = indexValue(expr ?? null, cols, record);
		} else {
			const cells = all.find((l) => l.key === d.layer)?.cells[d.measure] ?? {};
			const fromCol = cells[d.from];
			const toCol = cells[d.to];
			for (const record of records) {
				record[col] = changeValue(
					fromCol ? numericValue(record[fromCol]) : null,
					toCol ? numericValue(record[toCol]) : null,
					d.mode
				);
			}
		}
	}

	return {
		...data,
		layers: all,
		columns,
		col_groups,
		col_descriptions,
		col_dataset_titles,
		col_temporal,
		col_progress,
		features
	};
}
