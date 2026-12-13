import { describe, expect, test } from 'bun:test';
import type { FCRef } from '#lib/stores/selection.js';
import { selectionFeatureCount } from './selectionSize';

const fc = (id: number, feature_count?: number | null): FCRef => ({
	id,
	name: `fc${id}`,
	title: null,
	short_name: null,
	feature_count
});

describe('selectionFeatureCount', () => {
	test('nothing selected holds no features', () => {
		expect(selectionFeatureCount(null)).toBe(0);
	});

	test('adds up the boundary sets', () => {
		const sel = { mode: 'multi' as const, fcs: [fc(1, 1200), fc(2, 340)], resolvedFeatureIds: [] };
		expect(selectionFeatureCount(sel)).toBe(1540);
	});

	test('a whole single set is its count; clicked features are just those', () => {
		expect(selectionFeatureCount({ mode: 'single', fc: fc(1, 500), featureIds: [], resolvedFeatureIds: [] })).toBe(500);
		expect(selectionFeatureCount({ mode: 'single', fc: fc(1, 500), featureIds: [7, 8], resolvedFeatureIds: [] })).toBe(2);
	});

	test('unknown when any set has no count', () => {
		const sel = { mode: 'multi' as const, fcs: [fc(1, 1200), fc(2)], resolvedFeatureIds: [] };
		expect(selectionFeatureCount(sel)).toBeNull();
		expect(selectionFeatureCount({ mode: 'single', fc: fc(1, null), featureIds: [], resolvedFeatureIds: [] })).toBeNull();
	});
});
