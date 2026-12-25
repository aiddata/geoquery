import { describe, expect, test } from 'bun:test';
import type { DatasetGroupDetail, DatasetGroupMember, DatasetSummary, VaryingField } from '#lib/api.js';
import type { CartItem } from '#lib/stores/cart.js';
import {
	buildEntries,
	datasetCount,
	groupedList,
	valuesByDimension,
	varyingBy,
	emptyGroupSelection,
	entryCoverage,
	entryInCategory,
	entryKey,
	entryMatchesSearch,
	groupCartItems,
	groupColumns,
	groupComplete,
	groupItemsIn,
	groupMissing,
	groupMissingText,
	groupKey,
	groupNameFromKey,
	groupStarted,
	selectionMatchesItems,
	entryDateUpdated,
	groupSummaryLine,
	reviewRows,
	selectedMembers,
	selectionFromItems
} from './datasetGroups';

const ORDER = { Sex: ['Female', 'Male'], 'Age band': ['0–1', '1–4'] };

function summary(name: string, extra: Partial<DatasetSummary> = {}): DatasetSummary {
	return {
		id: 1, name, title: name.toUpperCase(), description: null, type: 'raster',
		processing_class: 'zonal_stats', tags: [], source_name: null, source_url: null,
		license: null, license_url: null, citation: null, temporal_name: null,
		temporal_type: null, temporal_start: null, temporal_end: null,
		date_updated: '2026-01-01', bbox: null, ...extra
	};
}

const member = (name: string, sex: string, band: string, extra: Partial<DatasetSummary> = {}) =>
	summary(name, { group: { name: 'wp', title: 'WorldPop', rank: [ORDER.Sex.indexOf(sex), ORDER['Age band'].indexOf(band)], dimensions: { Sex: sex, 'Age band': band } }, ...extra });

function detail(): DatasetGroupDetail {
	const m = (name: string, sex: string, band: string) => ({
		name, title: `WorldPop: ${sex}, ${band}`, dimensions: { Sex: sex, 'Age band': band },
		resource_names: { '2015': `${name}_2015`, '2020': `${name}_2020` }
	});
	return {
		name: 'wp', title: 'WorldPop', description: null, type: 'raster', processing_class: 'zonal_stats',
		temporal_name: 'Datetime', temporal_type: 'year', order: ORDER,
		extract_types: [{ short_name: 'sum', description: '' }, { short_name: 'mean', description: '' }],
		resources: [
			{ id: null, name: '2015', label: '2015', path: '', temporal: '2015-01-01' },
			{ id: null, name: '2020', label: '2020', path: '', temporal: '2020-01-01' }
		],
		members: [m('wp_f0', 'Female', '0–1'), m('wp_f1', 'Female', '1–4'), m('wp_m0', 'Male', '0–1'), m('wp_m1', 'Male', '1–4')]
	} as unknown as DatasetGroupDetail;
}

describe('buildEntries', () => {
	test('folds members into one entry at the first member, ordered by order', () => {
		const entries = buildEntries([
			summary('a'), member('wp_m1', 'Male', '1–4'), summary('b'), member('wp_f0', 'Female', '0–1'), member('wp_f1', 'Female', '1–4')
		]);
		expect(entries.map(entryKey)).toEqual(['a', groupKey('wp'), 'b']);
		const group = entries[1];
		expect(group.kind).toBe('group');
		if (group.kind === 'group') {
			expect(group.members.map((m) => m.name)).toEqual(['wp_f0', 'wp_f1', 'wp_m1']);
			expect(group.group.title).toBe('WorldPop');
		}
	});
});

describe('matching', () => {
	const [group] = buildEntries([member('wp_f0', 'Female', '0–1', { tags: ['Population'] }), member('wp_m0', 'Male', '0–1')]);
	test('search matches the group title, a member title or tag, or a category tag', () => {
		expect(entryMatchesSearch(group, 'worldpop', new Set())).toBe(true);
		expect(entryMatchesSearch(group, 'wp_m0', new Set())).toBe(true);
		expect(entryMatchesSearch(group, 'popul', new Set())).toBe(true);
		expect(entryMatchesSearch(group, 'demog', new Set(['population']))).toBe(true);
		expect(entryMatchesSearch(group, 'rain', new Set())).toBe(false);
	});
	test('a category matches when any member has a wanted tag', () => {
		expect(entryInCategory(group, new Set(['population']))).toBe(true);
		expect(entryInCategory(group, new Set(['climate']))).toBe(false);
	});
});

describe('entryCoverage', () => {
	test('is the least-covered member', () => {
		const [group] = buildEntries([
			member('wp_f0', 'Female', '0–1', { covered_boundary_sets: [1, 2] }),
			member('wp_m0', 'Male', '0–1', { covered_boundary_sets: [1] })
		]);
		expect(entryCoverage(group)).toEqual([1]);
		const [plain] = buildEntries([summary('a')]);
		expect(entryCoverage(plain)).toBeUndefined();
	});
});

describe('selection', () => {
	const d = detail();
	test('selected members are the cross product of the ticks', () => {
		const sel = { extractTypes: ['sum'], resources: ['2015'], dimensions: { Sex: ['Male', 'Female'], 'Age band': ['0–1'] } };
		expect(selectedMembers(d, sel).map((m) => m.name)).toEqual(['wp_f0', 'wp_m0']);
		expect(groupColumns(d, sel)).toBe(2);
	});
	test('complete needs a measure, a value per dimension and a period', () => {
		const sel = emptyGroupSelection(d.order);
		expect(sel).toEqual({ extractTypes: [], resources: [], dimensions: { Sex: [], 'Age band': [] } });
		expect(groupComplete(d, { ...sel, extractTypes: ['sum'], resources: ['2015'], dimensions: { Sex: ['Male'], 'Age band': [] } })).toBe(false);
		expect(groupComplete(d, { extractTypes: ['sum'], resources: [], dimensions: { Sex: ['Male'], 'Age band': ['0–1'] } })).toBe(false);
		expect(groupComplete(d, { extractTypes: ['sum'], resources: ['2015'], dimensions: { Sex: ['Male'], 'Age band': ['0–1'] } })).toBe(true);
	});
	test('a group without periods needs none', () => {
		const invariant = { ...d, temporal_name: 'Temporally Invariant', resources: [] };
		expect(groupComplete(invariant, { extractTypes: ['sum'], resources: [], dimensions: { Sex: ['Male'], 'Age band': ['0–1'] } })).toBe(true);
	});
});

describe('cart items', () => {
	const d = detail();
	const sel = { extractTypes: ['sum'], resources: ['2020', '2015'], dimensions: { Sex: ['Female'], 'Age band': ['0–1', '1–4'] } };
	test('one raster item per selected member, with its resource names', () => {
		const items = groupCartItems(d, sel, [{ customName: 'Girls', datasetName: 'wp_f0' } as CartItem]);
		expect(items.map((i) => i.datasetName)).toEqual(['wp_f0', 'wp_f1']);
		expect(items[0]).toEqual({
			customName: 'Girls', datasetName: 'wp_f0', datasetTitle: 'WorldPop: Female, 0–1', datasetType: 'raster',
			processingClass: 'zonal_stats', extractTypes: ['sum'], resources: ['wp_f0_2015', 'wp_f0_2020'],
			resourceLabels: ['2015', '2020'],
			group: { name: 'wp', title: 'WorldPop', size: 4, dimensions: { Sex: 'Female', 'Age band': '0–1' } }
		});
		expect(items[1].customName).toBe('WorldPop: Female, 1–4');
	});
	test('ticks rebuild from the items', () => {
		const items = groupCartItems(d, sel, []);
		const other = { customName: 'x', datasetName: 'other', datasetTitle: 'x', datasetType: 'raster', processingClass: 'zonal_stats', extractTypes: ['max'] };
		expect(selectionFromItems(d, [other, ...items])).toEqual({
			extractTypes: ['sum'], resources: ['2015', '2020'], dimensions: { Sex: ['Female'], 'Age band': ['0–1', '1–4'] }
		});
		expect(selectionFromItems(d, [other])).toBeNull();
	});
});

describe('review', () => {
	const d = detail();
	const items = groupCartItems(d, { extractTypes: ['sum'], resources: ['2015', '2020'], dimensions: { Sex: ['Female', 'Male'], 'Age band': ['0–1'] } }, []);
	const plain = { customName: 'a', datasetName: 'a', datasetTitle: 'A', datasetType: 'raster', processingClass: 'zonal_stats' };
	test('group items collapse into one row at the first item', () => {
		const rows = reviewRows([plain, items[0], plain, items[1]]);
		expect(rows.map((r) => r.kind)).toEqual(['item', 'group', 'item']);
		const g = rows[1];
		if (g.kind === 'group') {
			expect(g.indices).toEqual([1, 3]);
			expect(g.group.name).toBe('wp');
		}
	});
	test('summary line', () => {
		expect(groupSummaryLine(items, ORDER)).toBe('Female, Male × 0–1 (2 of 4) · 2015, 2020 · sum → 4 columns');
	});
});

describe('review fixes', () => {
	const d = detail();
	const full = { extractTypes: ['sum'], resources: ['2015', '2020'], dimensions: { Sex: ['Female', 'Male'], 'Age band': ['0–1', '1–4'] } };
	const plainEntry = buildEntries([summary('rain', { tags: ['Climate'], date_updated: '2027-01-01' })])[0];

	test('complete needs at least one selected member', () => {
		const fewer = { ...d, members: d.members.filter((m) => m.name !== 'wp_m1') };
		const sel = { extractTypes: ['sum'], resources: ['2015'], dimensions: { Sex: ['Male'], 'Age band': ['1–4'] } };
		expect(groupComplete(d, sel)).toBe(true);
		expect(groupComplete(fewer, sel)).toBe(false);
	});

	test('selectionMatchesItems', () => {
		const items = groupCartItems(d, full, []);
		expect(selectionMatchesItems(d, full, items)).toBe(true);
		const uneven = items.filter((i) => ['wp_f0', 'wp_m1'].includes(i.datasetName));
		expect(selectionMatchesItems(d, full, uneven)).toBe(false);
		const mixed = items.map((i, n) => (n === 0 ? { ...i, extractTypes: ['mean'] } : i));
		expect(selectionMatchesItems(d, full, mixed)).toBe(false);
		const stray = [...items, { ...items[0], datasetName: 'wp_gone' }];
		expect(selectionMatchesItems(d, full, stray)).toBe(false);
	});

	test('a member lacking the selected periods is skipped and not counted', () => {
		const partial = { ...d, members: d.members.map((m) => (m.name === 'wp_m1' ? { ...m, resource_names: {} } : m)) };
		const items = groupCartItems(partial, full, []);
		expect(items.map((i) => i.datasetName)).toEqual(['wp_f0', 'wp_f1', 'wp_m0']);
		expect(groupColumns(partial, full)).toBe(6);
	});

	test('an invariant group has no periods', () => {
		const inv = {
			...d, temporal_name: 'Temporally Invariant', resources: [],
			members: d.members.map((m) => ({ ...m, resource_names: { none: `${m.name}_none` } }))
		};
		const sel = { extractTypes: ['sum', 'mean'], resources: [], dimensions: { Sex: ['Male'], 'Age band': ['0–1'] } };
		const items = groupCartItems(inv, sel, []);
		expect(items).toHaveLength(1);
		expect(items[0].resources).toEqual([]);
		expect(groupColumns(inv, sel)).toBe(2);
		expect(groupSummaryLine(items, ORDER)).toBe('Male × 0–1 (1 of 4) · sum, mean → 2 columns');
	});

	test('summary line compacts periods', () => {
		const line = (labels: string[]) =>
			groupSummaryLine(
				[{ customName: 'x', datasetName: 'a', datasetTitle: 'x', datasetType: 'raster', processingClass: 'zonal_stats', extractTypes: ['sum'], resources: labels, resourceLabels: labels,
					group: { name: 'wp', title: 'W', size: 4, dimensions: { Sex: 'Male', 'Age band': '0–1' } } }],
				ORDER
			);
		expect(line(['2015', '2016', '2017', '2020'])).toBe('Male × 0–1 (1 of 4) · 2015, 2016, 2017, 2020 · sum → 4 columns');
		expect(line(['2015', '2016', '2017'])).toBe('Male × 0–1 (1 of 4) · 2015–2017 · sum → 3 columns');
		expect(line(['199501', '199502', '199503'])).toBe('Male × 0–1 (1 of 4) · 1995 January – 1995 March · sum → 3 columns');
	});

	test('coverage is the intersection of reporting members', () => {
		const [g] = buildEntries([
			member('wp_f0', 'Female', '0–1', { covered_boundary_sets: [1, 2] }),
			member('wp_m0', 'Male', '0–1', { covered_boundary_sets: [2, 3] }),
			member('wp_m1', 'Male', '1–4')
		]);
		expect(entryCoverage(g)).toEqual([2]);
	});

	test('selectionFromItems ignores kwargs items', () => {
		const kw = { customName: 'k', datasetName: 'wp_f0', datasetTitle: 'k', datasetType: 'raster', processingClass: 'zonal_stats', kwargs: {} };
		expect(selectionFromItems(d, [kw])).toBeNull();
	});

	test('plain dataset entries', () => {
		expect(entryMatchesSearch(plainEntry, 'rain', new Set())).toBe(true); // via title RAIN
		expect(entryInCategory(plainEntry, new Set(['climate']))).toBe(true);
		expect(entryInCategory(plainEntry, new Set(['x']))).toBe(false);
		const named = buildEntries([summary('abc', { title: 'Zed' })])[0];
		expect(entryMatchesSearch(named, 'abc', new Set())).toBe(false);
		expect(entryDateUpdated(plainEntry)).toBe('2027-01-01');
	});

	test('key and started helpers', () => {
		expect(groupNameFromKey(groupKey('wp'))).toBe('wp');
		expect(groupNameFromKey('wp')).toBeNull();
		expect(groupStarted(emptyGroupSelection(ORDER))).toBe(false);
		expect(groupStarted({ ...emptyGroupSelection(ORDER), resources: ['2015'] })).toBe(true);
	});
});

describe('missing', () => {
	test('lists what the ticks still need', () => {
		const d = detail();
		const m = groupMissing(d, emptyGroupSelection(ORDER));
		expect(m).toEqual({ measure: true, dimensions: ['Sex', 'Age band'], periods: true, noData: false });
		expect(groupMissingText(m)).toBe('a measure, a Sex value, an Age band value and a time period');
		const two = groupMissing(d, { extractTypes: ['sum'], resources: [], dimensions: { Sex: ['Male'], 'Age band': [] } });
		expect(groupMissingText(two)).toBe('an Age band value and a time period');
	});

	test('nothing missing once complete', () => {
		const m = groupMissing(detail(), { extractTypes: ['sum'], resources: ['2015'], dimensions: { Sex: ['Male'], 'Age band': ['0–1'] } });
		expect(m).toEqual({ measure: false, dimensions: [], periods: false, noData: false });
		expect(groupMissingText(m)).toBe('');
	});

	test('noData when no ticked member has a ticked period', () => {
		const d = detail();
		for (const m of d.members) m.resource_names = { '2020': `${m.name}_2020` };
		const m = groupMissing(d, { extractTypes: ['sum'], resources: ['2015'], dimensions: { Sex: ['Male'], 'Age band': ['0–1'] } });
		expect(m.noData).toBe(true);
		expect(groupMissingText(m)).not.toBe('');
	});

	test('no periods needed for a temporally invariant group', () => {
		const d = { ...detail(), temporal_name: 'Temporally Invariant' } as DatasetGroupDetail;
		expect(groupMissing(d, emptyGroupSelection(ORDER)).periods).toBe(false);
	});
});

describe('groupItemsIn', () => {
	test('tagged items and untagged member rasters, not features or others', () => {
		const items = [
			{ datasetName: 'wp_f0', group: { name: 'wp' } },
			{ datasetName: 'wp_m1' },
			{ datasetName: 'wp_m0', kwargs: {} },
			{ datasetName: 'other' },
			{ datasetName: 'gone', group: { name: 'wp' } }
		] as unknown as CartItem[];
		expect(groupItemsIn(detail(), items).map((i) => i.datasetName)).toEqual(['wp_f0', 'wp_m1', 'gone']);
	});
});

describe('groupCartItems without a measure', () => {
	test('adds nothing when no measure is ticked', () => {
		const sel = { extractTypes: [], resources: ['2015'], dimensions: { Sex: ['Male'], 'Age band': ['0–1'] } };
		expect(groupCartItems(detail(), sel, [])).toEqual([]);
		expect(groupColumns(detail(), sel)).toBe(0);
	});
});

describe('member metadata that varies', () => {
	const m = (name: string, dims: Record<string, string>, extra: Partial<DatasetGroupMember> = {}): DatasetGroupMember => ({
		name, title: null, dimensions: dims, resource_names: {}, ...extra
	});
	const VARIABLE = { Variable: ['Precipitation', 'Temperature'] };
	const cru = {
		order: VARIABLE,
		varies: ['variable_description'] as VaryingField[],
		members: [
			m('pre', { Variable: 'Precipitation' }, { variable_description: 'mm' }),
			m('tmp', { Variable: 'Temperature' }, { variable_description: '°C' })
		]
	};
	const TWO = { Source: ['GEBCO', 'SRTM'], Variable: ['Elevation', 'Slope'] };
	const terrain = (units: string[]) => ({
		order: TWO,
		varies: ['variable_description'] as VaryingField[],
		members: [
			m('a', { Source: 'GEBCO', Variable: 'Elevation' }, { variable_description: units[0] }),
			m('b', { Source: 'GEBCO', Variable: 'Slope' }, { variable_description: units[1] }),
			m('c', { Source: 'SRTM', Variable: 'Elevation' }, { variable_description: units[2] }),
			m('d', { Source: 'SRTM', Variable: 'Slope' }, { variable_description: units[3] })
		]
	});

	test('a field that does not vary follows no dimension', () => {
		expect(varyingBy(cru, 'details')).toBeNull();
		expect(varyingBy({ ...cru, varies: undefined }, 'variable_description')).toBeNull();
	});

	test('units follow the one dimension', () => {
		expect(varyingBy(cru, 'variable_description')).toBe('Variable');
		expect(valuesByDimension(cru, 'variable_description', 'Variable')).toEqual({ Precipitation: 'mm', Temperature: '°C' });
	});

	test('with two dimensions, the one that determines the field', () => {
		expect(varyingBy(terrain(['m', 'degrees', 'm', 'degrees']), 'variable_description')).toBe('Variable');
		expect(varyingBy(terrain(['m', 'degrees', 'degrees', 'm']), 'variable_description')).toBeNull();
	});

	test('values are formatted and empty ones are null', () => {
		const d = {
			order: VARIABLE,
			varies: ['resolution', 'details'] as VaryingField[],
			members: [
				m('pre', { Variable: 'Precipitation' }, { resolution: 0.5, details: '' }),
				m('tmp', { Variable: 'Temperature' }, { resolution: 0.25, details: 'Notes' })
			]
		};
		expect(valuesByDimension(d, 'resolution', 'Variable', (v) => `${v}°`)).toEqual({ Precipitation: '0.5°', Temperature: '0.25°' });
		expect(valuesByDimension(d, 'details', 'Variable')).toEqual({ Precipitation: null, Temperature: 'Notes' });
	});

	test('groupedList merges values that share a field value', () => {
		expect(groupedList({ CH4: '0.05°', CO: '0.05°', NO2: '0.02°', SO2: null })).toBe('CH4, CO: 0.05°; NO2: 0.02°');
		expect(groupedList({ A: 'x', B: 'y' }, '\n')).toBe('A: x\nB: y');
		expect(groupedList({ A: null })).toBe('');
	});

	test('datasetCount counts every member of a group', () => {
		const entries = buildEntries([summary('plain'), member('wp_f0', 'Female', '0–1'), member('wp_m0', 'Male', '0–1')]);
		expect(entries.length).toBe(2);
		expect(datasetCount(entries)).toBe(3);
		expect(datasetCount([])).toBe(0);
	});
});
