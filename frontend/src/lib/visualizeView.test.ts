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
