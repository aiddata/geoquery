import { describe, expect, test } from 'bun:test';
import type { SelectionPayload } from '#lib/api.js';
import { selectionFeatures, withNames } from './selectionColumns';

describe('selectionFeatures (GEO-225)', () => {
	test('lists each set’s features with the values sent for them', () => {
		const features = selectionFeatures({ adm1: [1, 2], adm2: [3] }, { 2: { 'r.mean': 4.5 } });
		expect(features).toEqual({
			1: { name: 'Feature 1', fc: 'adm1' },
			2: { name: 'Feature 2', fc: 'adm1', 'r.mean': 4.5 },
			3: { name: 'Feature 3', fc: 'adm2' }
		});
	});

	test('leaves out values for features not in the selection', () => {
		expect(selectionFeatures({ adm1: [1] }, { 9: { 'r.mean': 1 } })).toEqual({ 1: { name: 'Feature 1', fc: 'adm1' } });
	});
});

describe('withNames', () => {
	test('names the features it has names for and keeps the rest', () => {
		const data = { features: selectionFeatures({ adm1: [1, 2] }, { 1: { 'r.mean': 3 } }) } as unknown as SelectionPayload;
		const named = withNames(data, { 1: 'Accra' });
		expect(named.features[1]).toEqual({ name: 'Accra', fc: 'adm1', 'r.mean': 3 });
		expect(named.features[2]).toEqual({ name: 'Feature 2', fc: 'adm1' });
		expect(data.features[1].name).toBe('Feature 1');
	});
});
