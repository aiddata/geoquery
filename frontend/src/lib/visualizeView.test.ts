import { describe, expect, test } from 'bun:test';
import type { SelectionLayer } from '#lib/api.js';
import { layerKeyOf, layerRefs, parseView } from './visualizeView';

const layer = (key: string, dataset: string, version: string | null = null) =>
	({ key, dataset, version, title: dataset, measures: [], periods: [], cells: {} }) as SelectionLayer;

describe('layer refs', () => {
	test('name layers by dataset and version, counting repeats', () => {
		const refs = layerRefs([layer('0:ntl', 'ntl'), layer('1:acled', 'acled', 'Riots'), layer('2:ntl', 'ntl')]);
		expect(refs.get('0:ntl')).toEqual({ dataset: 'ntl', version: null, n: 0 });
		expect(refs.get('1:acled')).toEqual({ dataset: 'acled', version: 'Riots', n: 0 });
		expect(refs.get('2:ntl')).toEqual({ dataset: 'ntl', version: null, n: 1 });
	});

	test('find a layer where it sits now, after another is dropped', () => {
		const before = layerRefs([layer('0:pop', 'pop'), layer('1:ntl', 'ntl')]);
		const saved = before.get('1:ntl')!;
		const after = layerRefs([layer('0:ntl', 'ntl')]);
		expect(layerKeyOf(after, saved)).toBe('0:ntl');
		expect(layerKeyOf(after, before.get('0:pop'))).toBeNull();
		expect(layerKeyOf(after, null)).toBeNull();
	});
});

describe('parseView', () => {
	test('keeps what is well formed', () => {
		const view = parseView({
			tab: 'charts',
			mapped: { dataset: 'ntl', version: null, n: 0 },
			hover: [{ dataset: 'ntl', n: 0 }, 'junk'],
			choices: [{ layer: { dataset: 'ntl' }, measure: 'mean', period: 'ntl_2020' }, { layer: {}, measure: 'x' }],
			palette: 'viridis',
			method: 'jenks',
			charts: [{ id: 'a', type: 'histogram', column: 'c' }, 5],
			camera: { center: [1, 2], zoom: 3 }
		});
		expect(view).toEqual({
			tab: 'charts',
			mapped: { dataset: 'ntl', version: null, n: 0 },
			hover: [{ dataset: 'ntl', version: null, n: 0 }],
			choices: [{ layer: { dataset: 'ntl', version: null, n: 0 }, measure: 'mean', period: 'ntl_2020' }],
			palette: 'viridis',
			method: 'jenks',
			charts: [{ id: 'a', type: 'histogram', column: 'c' }],
			camera: { center: [1, 2], zoom: 3, bearing: 0, pitch: 0 }
		});
	});

	test('fills in the rest, and refuses what is not a view', () => {
		expect(parseView({})).toEqual({
			tab: 'map', mapped: null, hover: [], choices: [], palette: null, method: null, charts: null, camera: null
		});
		expect(parseView(null)).toBeNull();
		expect(parseView([1])).toBeNull();
	});
});

describe('views with change and indices (GEO-200)', () => {
	const ntl = { dataset: 'ntl', version: null, n: 0 };
	const pop = { dataset: 'pop', version: null, n: 0 };
	const base = { tab: 'map', palette: null, method: null, charts: null, camera: null };

	test('round-trip', () => {
		const view = {
			...base,
			mapped: { index: 0 },
			hover: [{ index: 0 }, ntl],
			choices: [{ layer: ntl, measure: 'mean', period: 'ntl_2020', show: 'pct', from: 'ntl_2015' }],
			indices: [
				{
					id: 'k3x9_a-1',
					name: 'Lights per person',
					formula: 'A / B',
					terms: { A: { layer: ntl, measure: 'mean', period: null }, B: { layer: pop, measure: 'sum', period: 'pop_2020' } },
					show: 'diff',
					period: '2020',
					from: '2015'
				}
			]
		};
		expect(parseView(view)).toEqual(view as never);
	});

	test('malformed parts are dropped', () => {
		const parsed = parseView({
			...base,
			mapped: { index: 3 },
			hover: [{ index: 2 }, { index: 0 }, { index: -1 }],
			choices: [{ layer: ntl, measure: 'mean', period: 'ntl_2020', show: 'ratio', from: 5 }],
			indices: [
				{ name: 'No formula', terms: { A: { layer: ntl, measure: 'mean', period: null } } },
				{ name: 'Bad term', formula: 'A', terms: { AB: { layer: ntl, measure: 'mean', period: null } } },
				{ name: 'Kept', formula: 'A', terms: { A: { layer: ntl, measure: 'mean', period: null }, b: {} } }
			]
		})!;
		expect(parsed.mapped).toBeNull();
		// Index 2, the one kept, is now index 0; index 0 was dropped
		expect(parsed.hover).toEqual([{ index: 0 }]);
		expect(parsed.choices).toEqual([{ layer: ntl, measure: 'mean', period: 'ntl_2020' }]);
		expect(parsed.indices).toEqual([{ name: 'Kept', formula: 'A', terms: { A: { layer: ntl, measure: 'mean', period: null } } }]);
	});

	test('targets keep pointing at the same index when an earlier one is dropped', () => {
		const a = { name: 'A', formula: 'A', terms: { A: { layer: ntl, measure: 'mean', period: null } } };
		const b = { name: 'B', formula: 'A', terms: { A: { layer: pop, measure: 'sum', period: null } } };
		const parsed = parseView({
			...base,
			mapped: { index: 2 },
			hover: [{ index: 0 }, { index: 1 }, { index: 2 }, ntl],
			choices: [],
			indices: [a, { name: 'Broken' }, b]
		})!;
		expect(parsed.indices).toEqual([a, b]);
		expect(parsed.mapped).toEqual({ index: 1 });
		expect(parsed.hover).toEqual([{ index: 0 }, { index: 1 }, ntl]);
	});

	test('index ids are kept only when well formed', () => {
		const index = { name: 'A', formula: 'A', terms: { A: { layer: ntl, measure: 'mean', period: null } } };
		const parsed = parseView({
			...base,
			mapped: null,
			hover: [],
			choices: [],
			indices: [{ ...index, id: 'ok_1' }, { ...index, id: 'not ok' }, { ...index, id: 'x'.repeat(41) }]
		})!;
		expect(parsed.indices!.map((i) => i.id)).toEqual(['ok_1', undefined, undefined]);
	});

	test('old views have no indices', () => {
		expect('indices' in parseView({ ...base, mapped: ntl, hover: [], choices: [] })!).toBe(false);
	});
});
