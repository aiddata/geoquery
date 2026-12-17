/**
 * Dataset groups (GEO-52): a family of datasets shown as one entry with
 * extra dimensions (e.g. WorldPop by sex and age band). Members stay
 * ordinary datasets; everything here is presentation and cart bookkeeping.
 */
import type { DatasetGroupDetail, DatasetGroupMember, DatasetSummary, VaryingField } from '#lib/api.js';
import type { CartItem } from '#lib/stores/cart.js';
import { entryColumns } from './outputColumns.js';
import { compactPeriods } from './periods.js';

export interface GroupInfo {
	name: string;
	title: string;
}

export type DatasetEntry =
	| { kind: 'dataset'; dataset: DatasetSummary }
	| { kind: 'group'; group: GroupInfo; members: DatasetSummary[] };

export type GroupEntry = Extract<DatasetEntry, { kind: 'group' }>;

/** Key for a group wherever dataset names are used as keys (choices, links). */
const GROUP_PREFIX = 'group:';
export const groupKey = (name: string) => `${GROUP_PREFIX}${name}`;
export const groupNameFromKey = (key: string): string | null =>
	key.startsWith(GROUP_PREFIX) ? key.slice(GROUP_PREFIX.length) : null;

/** A member's position in the group's order, dimension by dimension. */
function rank(order: Record<string, string[]>, dims: Record<string, string>): number[] {
	return Object.entries(order).map(([d, values]) => values.indexOf(dims[d] ?? ''));
}

function compareRanks(a: number[], b: number[]): number {
	for (let i = 0; i < Math.max(a.length, b.length); i++) if ((a[i] ?? -1) !== (b[i] ?? -1)) return (a[i] ?? -1) - (b[i] ?? -1);
	return 0;
}

/** The list's entries: datasets as they are, each group's members folded into one entry. */
export function buildEntries(datasets: DatasetSummary[]): DatasetEntry[] {
	const entries: DatasetEntry[] = [];
	const groups = new Map<string, GroupEntry>();
	for (const dataset of datasets) {
		const g = dataset.group;
		if (!g) {
			entries.push({ kind: 'dataset', dataset });
			continue;
		}
		let entry = groups.get(g.name);
		if (!entry) {
			entry = { kind: 'group', group: { name: g.name, title: g.title ?? g.name }, members: [] };
			groups.set(g.name, entry);
			entries.push(entry);
		}
		entry.members.push(dataset);
	}
	for (const entry of groups.values()) {
		entry.members.sort((a, b) => compareRanks(a.group!.rank ?? [], b.group!.rank ?? []));
	}
	return entries;
}

export const entryKey = (e: DatasetEntry) => (e.kind === 'dataset' ? e.dataset.name : groupKey(e.group.name));
export const entryTitle = (e: DatasetEntry) => (e.kind === 'dataset' ? (e.dataset.title ?? e.dataset.name) : e.group.title);
export const entryDatasets = (e: DatasetEntry) => (e.kind === 'dataset' ? [e.dataset] : e.members);

/**
 * Search: the entry's title, any member's title or tag, or a tag of a category
 * whose name matched. `q` must already be lowercased. Member names match too
 * (a plain dataset's name does not, as before groups).
 */
export function entryMatchesSearch(e: DatasetEntry, q: string, categoryTags: Set<string>): boolean {
	if (entryTitle(e).toLowerCase().includes(q)) return true;
	return entryDatasets(e).some(
		(d) =>
			(d.title ?? d.name).toLowerCase().includes(q) ||
			(e.kind === 'group' && d.name.toLowerCase().includes(q)) ||
			d.tags?.some((t) => t.toLowerCase().includes(q) || categoryTags.has(t.toLowerCase()))
	);
}

export function entryInCategory(e: DatasetEntry, wanted: Set<string>): boolean {
	return entryDatasets(e).some((d) => d.tags?.some((t) => wanted.has(t.toLowerCase())));
}

/** The boundary sets the entry covers: for a group, those every reporting member covers. */
export function entryCoverage(e: DatasetEntry): number[] | undefined {
	let common: number[] | undefined;
	for (const d of entryDatasets(e)) {
		const c = d.covered_boundary_sets;
		if (!c) continue;
		common = common ? common.filter((id) => c.includes(id)) : [...c];
	}
	return common;
}

export const entryDateUpdated = (e: DatasetEntry) =>
	entryDatasets(e).reduce((latest, d) => ((d.date_updated ?? '') > latest ? d.date_updated : latest), '');

// ── Selection ──────────────────────────────────────────────────

export interface GroupSelection {
	extractTypes: string[];
	/** Period labels (DatasetGroupDetail.resources[].name) */
	resources: string[];
	/** Ticked values per dimension */
	dimensions: Record<string, string[]>;
}

export function emptyGroupSelection(order: Record<string, string[]>): GroupSelection {
	return { extractTypes: [], resources: [], dimensions: Object.fromEntries(Object.keys(order).map((d) => [d, []])) };
}

type GroupShape = Pick<DatasetGroupDetail, 'order' | 'members' | 'resources' | 'temporal_name'>;

export const groupHasPeriods = (d: Pick<DatasetGroupDetail, 'resources' | 'temporal_name'>) =>
	d.temporal_name !== 'Temporally Invariant' && d.resources.length > 0;

/** The members in the cross product of the ticked dimension values, in the group's order. */
export function selectedMembers(d: GroupShape, sel: GroupSelection): DatasetGroupMember[] {
	return d.members
		.filter((m) => Object.keys(d.order).every((dim) => sel.dimensions[dim]?.includes(m.dimensions[dim])))
		.sort((a, b) => compareRanks(rank(d.order, a.dimensions), rank(d.order, b.dimensions)));
}

export function groupComplete(d: GroupShape, sel: GroupSelection): boolean {
	return (
		sel.extractTypes.length > 0 &&
		Object.keys(d.order).every((dim) => (sel.dimensions[dim]?.length ?? 0) > 0) &&
		(!groupHasPeriods(d) || sel.resources.length > 0) &&
		selectedMembers(d, sel).length > 0
	);
}

/**
 * What the ticks still need before the group joins the request (GEO-163's
 * marks, for a group): a measure, a value in each dimension, a time period.
 * `noData`: everything is ticked, but no ticked combination has data for
 * the ticked periods, so there is nothing to add.
 */
export interface GroupMissing {
	measure: boolean;
	dimensions: string[];
	periods: boolean;
	noData: boolean;
}

export function groupMissing(d: DatasetGroupDetail, sel: GroupSelection): GroupMissing {
	const measure = sel.extractTypes.length === 0;
	const dimensions = Object.keys(d.order).filter((dim) => (sel.dimensions[dim]?.length ?? 0) === 0);
	const periods = groupHasPeriods(d) && sel.resources.length === 0;
	const noData = !measure && dimensions.length === 0 && !periods && groupCartItems(d, sel, []).length === 0;
	return { measure, dimensions, periods, noData };
}

/** "a measure, a Sex value and a time period"; empty when nothing is missing. */
export function groupMissingText(m: GroupMissing): string {
	if (m.noData) return 'a combination of values with data for the periods ticked';
	const parts = [
		m.measure ? 'a measure' : null,
		...m.dimensions.map((dim) => `${/^[aeiou]/i.test(dim) ? 'an' : 'a'} ${dim} value`),
		m.periods ? 'a time period' : null
	].filter((p): p is string => !!p);
	return parts.length <= 2 ? parts.join(' and ') : `${parts.slice(0, -1).join(', ')} and ${parts.at(-1)}`;
}

/** Columns per feature: members × measures × periods. */
export function groupColumns(d: DatasetGroupDetail, sel: GroupSelection): number {
	return groupCartItems(d, sel, []).reduce((n, i) => n + entryColumns(i), 0);
}

/** Anything ticked at all (to tell an untouched group from an unfinished one). */
export const groupStarted = (sel: GroupSelection) =>
	sel.extractTypes.length > 0 || sel.resources.length > 0 || Object.values(sel.dimensions).some((v) => v.length > 0);

/**
 * One ordinary raster cart item per selected member, with that member's
 * resource names. Periods are kept in the group's order; a name the user gave
 * an existing item is kept.
 */
export function groupCartItems(d: DatasetGroupDetail, sel: GroupSelection, existing: CartItem[]): CartItem[] {
	const periods = d.resources.filter((r) => sel.resources.includes(r.name));
	const withPeriods = groupHasPeriods(d);
	const items: CartItem[] = [];
	// Without a measure there is nothing to extract
	if (sel.extractTypes.length === 0) return items;
	for (const m of selectedMembers(d, sel)) {
		const title = m.title ?? m.name;
		const kept = periods.filter((p) => m.resource_names[p.name]);
		// A member without any of the ticked periods has nothing to extract
		if (withPeriods && kept.length === 0) continue;
		items.push({
			customName: existing.find((i) => i.datasetName === m.name)?.customName ?? title,
			datasetName: m.name,
			datasetTitle: title,
			datasetType: d.type,
			processingClass: d.processing_class,
			extractTypes: d.extract_types.map((t) => t.short_name).filter((t) => sel.extractTypes.includes(t)),
			resources: kept.map((p) => m.resource_names[p.name]),
			resourceLabels: kept.map((p) => p.label ?? p.name),
			group: { name: d.name, title: d.title ?? d.name, size: d.members.length, dimensions: { ...m.dimensions } }
		});
	}
	return items;
}

/** The cart's items for this group: tagged with it, or a raster entry for one of its members. */
export function groupItemsIn(d: Pick<DatasetGroupDetail, 'name' | 'members'>, items: CartItem[]): CartItem[] {
	const names = new Set(d.members.map((m) => m.name));
	return items.filter((i) => i.group?.name === d.name || (i.kwargs == null && names.has(i.datasetName)));
}

const sameSet = (a: string[] = [], b: string[] = []) => a.length === b.length && a.every((x) => b.includes(x));

/**
 * True when the cart's items of this group are exactly what the ticks would
 * produce: same members, and per member the same measures and periods.
 */
export function selectionMatchesItems(d: DatasetGroupDetail, sel: GroupSelection, items: CartItem[]): boolean {
	const names = new Set(d.members.map((m) => m.name));
	const mine = groupItemsIn(d, items);
	if (mine.some((i) => i.group?.name === d.name && !names.has(i.datasetName))) return false;
	const expected = groupCartItems(d, sel, items);
	if (mine.length !== expected.length) return false;
	return expected.every((e) => {
		const have = mine.find((i) => i.datasetName === e.datasetName);
		return !!have && sameSet(have.extractTypes, e.extractTypes) && sameSet(have.resources, e.resources);
	});
}

/** The ticks a group's cart items stand for, or null when none of its members is in the cart. */
export function selectionFromItems(d: DatasetGroupDetail, items: CartItem[]): GroupSelection | null {
	const byName = new Map(d.members.map((m) => [m.name, m]));
	const mine = items.filter((i) => i.kwargs == null && byName.has(i.datasetName));
	if (mine.length === 0) return null;
	const dims = Object.fromEntries(
		Object.entries(d.order).map(([dim, values]) => [
			dim,
			values.filter((v) => mine.some((i) => byName.get(i.datasetName)!.dimensions[dim] === v))
		])
	);
	const measures = new Set(mine.flatMap((i) => i.extractTypes ?? []));
	const labels = new Set<string>();
	for (const i of mine) {
		const m = byName.get(i.datasetName)!;
		for (const [label, resource] of Object.entries(m.resource_names)) {
			if (i.resources?.includes(resource)) labels.add(label);
		}
	}
	return {
		extractTypes: d.extract_types.map((t) => t.short_name).filter((t) => measures.has(t)),
		resources: d.resources.map((r) => r.name).filter((r) => labels.has(r)),
		dimensions: dims
	};
}

// ── Review ─────────────────────────────────────────────────────

export type ReviewRow =
	| { kind: 'item'; item: CartItem; index: number }
	| { kind: 'group'; group: NonNullable<CartItem['group']>; items: CartItem[]; indices: number[] };

/** The cart as Review lists it: a group's items as one row, where its first item is. */
export function reviewRows(items: CartItem[]): ReviewRow[] {
	const rows: ReviewRow[] = [];
	const groups = new Map<string, Extract<ReviewRow, { kind: 'group' }>>();
	items.forEach((item, index) => {
		if (!item.group) {
			rows.push({ kind: 'item', item, index });
			return;
		}
		let row = groups.get(item.group.name);
		if (!row) {
			row = { kind: 'group', group: item.group, items: [], indices: [] };
			groups.set(item.group.name, row);
			rows.push(row);
		}
		row.items.push(item);
		row.indices.push(index);
	});
	return rows;
}

/** "Female, Male × 0–1 (2 of 4) · 2015, 2020 · sum → 4 columns" */
export function groupSummaryLine(items: CartItem[], order: Record<string, string[]>): string {
	if (items.length === 0) return '';
	const dims = Object.entries(order)
		.map(([dim, values]) => values.filter((v) => items.some((i) => i.group?.dimensions[dim] === v)).join(', '))
		.join(' × ');
	const size = items[0].group?.size ?? items.length;
	const periods = compactPeriods([...new Set(items.flatMap((i) => i.resourceLabels ?? []))].sort());
	const measures = [...new Set(items.flatMap((i) => i.extractTypes ?? []))];
	const columns = items.reduce((n, i) => n + entryColumns(i), 0);
	const parts = [`${dims} (${items.length} of ${size})`];
	if (periods.length) parts.push(periods.join(', '));
	parts.push(`${measures.join(', ')} → ${columns.toLocaleString()} column${columns === 1 ? '' : 's'}`);
	return parts.join(' · ');
}

// ── Metadata that differs between members ─────────────────────

type VaryShape = Pick<DatasetGroupDetail, 'order' | 'members' | 'varies'>;

/** Whether the group's members have different values of the field. */
export const groupVaries = (d: Pick<DatasetGroupDetail, 'varies'>, field: VaryingField) =>
	(d.varies ?? []).includes(field);

/**
 * The dimension a varying field follows: the first whose every value gives a
 * single value of the field among the members carrying it. Null when the
 * field doesn't vary, or when no one dimension determines it.
 */
export function varyingBy(d: VaryShape, field: VaryingField): string | null {
	if (!groupVaries(d, field)) return null;
	for (const [dim, values] of Object.entries(d.order)) {
		const consistent =
			values.length > 0 &&
			values.every(
				(value) => new Set(d.members.filter((m) => m.dimensions[dim] === value).map((m) => m[field] || null)).size <= 1
			);
		if (consistent) return dim;
	}
	return null;
}

/**
 * {dimension value: the field's value}, in the dimension's order. Empty or
 * missing values are null; values no member carries are left out.
 */
export function valuesByDimension(
	d: VaryShape,
	field: VaryingField,
	dim: string,
	format: (v: string | number) => string | null = String
): Record<string, string | null> {
	const out: Record<string, string | null> = {};
	for (const value of d.order[dim] ?? []) {
		const member = d.members.find((m) => m.dimensions[dim] === value);
		if (!member) continue;
		const raw = member[field];
		out[value] = raw == null || raw === '' ? null : format(raw);
	}
	return out;
}

/**
 * Per-value metadata as one line, values that share a field value merged in
 * order of first appearance: "CH4, CO: 0.05°; NO2: 0.02°". Values with no
 * field value are left out.
 */
export function groupedList(byValue: Record<string, string | null>, separator = '; '): string {
	const merged = new Map<string, string[]>();
	for (const [value, text] of Object.entries(byValue)) {
		if (!text) continue;
		merged.set(text, [...(merged.get(text) ?? []), value]);
	}
	return [...merged].map(([text, values]) => `${values.join(', ')}: ${text}`).join(separator);
}

/** How many datasets the entries hold: each member of a group counts, as on the boundary page. */
export const datasetCount = (entries: DatasetEntry[]) =>
	entries.reduce((n, e) => n + entryDatasets(e).length, 0);
