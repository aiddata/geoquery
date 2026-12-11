import { describe, expect, test } from 'bun:test';
import type { SelectionPayload } from '#lib/api.js';
import { cardColumns, mergeColumns, mergeValues, planValueFetches } from './selectionColumns';

function payload(columns: string[], features: SelectionPayload['features']): SelectionPayload {
	return {
		fc_names: ['fc'],
		columns,
		col_groups: {},
		col_descriptions: {},
		col_dataset_titles: {},
		col_temporal: {},
		col_progress: {},
		features,
		bbox: null,
		unavailable: [],
		progress: { total: 0, done: 0, failed: 0, pending: 0 },
		computing: false,
		warnings: [],
		layers: []
	};
}

describe('mergeColumns', () => {
	test('keeps values for columns the response did not ask for', () => {
		const prev = payload(['a', 'b'], { '1': { name: 'One', fc: 'fc', a: 1, b: 2 } });
		const next = payload(['a', 'b'], { '1': { name: 'One', fc: 'fc', a: 10 } });

		const merged = mergeColumns(prev, next, ['a']);

		expect(merged.features['1']).toEqual({ name: 'One', fc: 'fc', a: 10, b: 2 });
	});

	test('takes the response for the columns it asked for, even where it has no value', () => {
		const prev = payload(['a'], { '1': { name: 'One', fc: 'fc', a: 1 } });
		const next = payload(['a'], { '1': { name: 'One', fc: 'fc' } });

		expect(mergeColumns(prev, next, ['a']).features['1']).toEqual({ name: 'One', fc: 'fc' });
	});

	test('drops columns no longer listed, and starts fresh without a previous payload', () => {
		const prev = payload(['gone'], { '1': { name: 'One', fc: 'fc', gone: 1 } });
		const next = payload(['a'], { '1': { name: 'One', fc: 'fc', a: 3 } });

		expect(mergeColumns(prev, next, []).features['1']).toEqual({ name: 'One', fc: 'fc', a: 3 });
		expect(mergeColumns(null, next, [])).toBe(next);
	});
});

describe('mergeValues', () => {
	test('fills in the columns fetched and leaves the rest', () => {
		const data = payload(['a', 'b'], {
			'1': { name: 'One', fc: 'fc', b: 2 },
			'2': { name: 'Two', fc: 'fc', a: 5, b: 3 }
		});

		const merged = mergeValues(data, { '1': { a: 1 } }, ['a']);

		expect(merged.features['1']).toEqual({ name: 'One', fc: 'fc', a: 1, b: 2 });
		// No value came for feature 2: an old one isn't kept
		expect(merged.features['2']).toEqual({ name: 'Two', fc: 'fc', b: 3 });
		expect(merged.columns).toEqual(['a', 'b']);
	});
});

describe('cardColumns', () => {
	test('lists every column the cards draw, once', () => {
		expect(
			cardColumns([
				{ id: '1', type: 'histogram', column: 'a' },
				{ id: '2', type: 'scatter', xCol: 'a', yCol: 'b' },
				{ id: '3', type: 'time_series', datasetKey: 'd', columns: ['c', 'd'], aggregateMode: 'mean' },
				{ id: '4', type: 'correlation', columns: ['d', 'e'] },
				{ id: '5', type: 'top_bar', column: '' }
			]).sort()
		).toEqual(['a', 'b', 'c', 'd', 'e']);
	});
});

describe('planValueFetches', () => {
	const layerOf = { a1: 'A', a2: 'A', b1: 'B', c1: 'C' };

	test('groups columns by dataset, one request each', () => {
		expect(planValueFetches(['a1', 'b1', 'a2'], layerOf, null, 3)).toEqual([['a1', 'a2'], ['b1']]);
	});

	test("puts the mapped column's dataset first", () => {
		expect(planValueFetches(['a1', 'b1', 'c1'], layerOf, 'c1', 3)).toEqual([['c1'], ['a1'], ['b1']]);
	});

	test('starts no more requests than there are free slots', () => {
		expect(planValueFetches(['a1', 'b1', 'c1'], layerOf, 'b1', 1)).toEqual([['b1']]);
		expect(planValueFetches(['a1'], layerOf, null, 0)).toEqual([]);
	});

	test('a column with no known dataset is fetched on its own', () => {
		expect(planValueFetches(['x', 'a1'], layerOf, null, 3)).toEqual([['x'], ['a1']]);
	});
});
